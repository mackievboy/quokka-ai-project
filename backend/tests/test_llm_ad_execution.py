"""Versioned durable record and opt-in producer checks; no live services."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,patch
from uuid import UUID,uuid4

import httpx
from asyncpg.pgproto.pgproto import UUID as DatabaseUUID

from app.services.ad_execution import Artifact,ExecutionError,StageInputRejected,StageLease,StageResult,prepare_input
from app.services.ad_execution_sql import ExecutionRepository
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_producer import V6ImageBridge,V6ExecutionProducer,assemble_worker
from app.services.llm_ad_results import V6StageResult,encode_result,decode_result
from app.services.llm_ad_stages import LLMAdStages,LLMAdResult,SNSPostImage
from app.services.llm_issue_policy import classify_issues
from app.services.service_http import ServiceHTTP,ServiceHTTPError,json_bytes
from test_llm_ad_stages import BRIEF,POST,FakeRules
from test_service_adapters import BINDING,FINAL,SNAPSHOT,context,settings,credential


def lease(stage='brief'):
    artifact=Artifact('sns_final','image/png',len(FINAL),hashlib.sha256(FINAL).hexdigest())
    return StageLease(BINDING.revision_binding(),stage,uuid4(),uuid4(),
        datetime.now(timezone.utc)+timedelta(seconds=10),prepare_input(SNAPSHOT),None,
        (BINDING,artifact) if stage=='post' else None)


def result(value,response=None,*,passed=True):
    response=deepcopy((BRIEF if value.stage=='brief' else POST) if response is None else response)
    return LLMAdResult(value.stage,value.binding,
        hashlib.sha256(json_bytes(value.prepared_input,32768,sort_keys=True)).hexdigest(),
        'e'*64,json_bytes(response,65536),classify_issues(value.stage,response,required_checks_passed=passed),
        value.post_image[0] if value.post_image else None,value.post_image[1].sha256 if value.post_image else None)


class V6LeaseBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_source_preserves_database_ids_as_exact_stdlib_uuids(self):
        value = lease('post')
        identifiers = ('store_id','job_id','source_asset_id','image_job_id','dispatch_id')
        database_binding = replace(value.post_image[0], **{
            name: DatabaseUUID(str(getattr(value.post_image[0],name))) for name in identifiers})
        self.assertTrue(all(type(getattr(database_binding,name)) is DatabaseUUID
                            for name in identifiers))
        database_value = replace(value,
            prepared_input={'_backend_llm_format':'v6z6','request':value.prepared_input},
            post_image=(database_binding,value.post_image[1]))
        with patch.object(ExecutionRepository,'_stage_lease',AsyncMock(return_value=database_value)):
            actual = await V6ExecutionRepository(AsyncMock())._stage_lease(None,{})
        self.assertEqual(actual.prepared_input,value.prepared_input)
        self.assertEqual(actual.post_image,value.post_image)
        self.assertIs(actual.post_image[1],value.post_image[1])
        self.assertTrue(all(type(getattr(actual.post_image[0],name)) is UUID
                            for name in identifiers))
        self.assertTrue(all(type(getattr(database_binding,name)) is DatabaseUUID
                            for name in identifiers))


class V6ResultTests(unittest.TestCase):
    def test_record_roundtrip_preserves_complete_json_meta_and_private_binding(self):
        for stage in ('brief','post'):
            with self.subTest(stage=stage):
                value=lease(stage); original=result(value)
                response,record=encode_result(value,V6StageResult(value.operation_id,original))
                restored=decode_result(value,stage,response,record)
                self.assertEqual(restored.response,original.response)
                self.assertEqual(restored.binding,original.binding)
                self.assertEqual(restored.decision,original.decision)
                self.assertEqual(restored.sns_binding,original.sns_binding)
                self.assertNotIn('Synthetic',repr(restored))

    def test_commit_rejects_wrong_operation_binding_input_and_image(self):
        value=lease('post'); original=result(value)
        for altered in (replace(original,prepared_sha256='a'*64),
                replace(original,binding=replace(original.binding,revision=2)),
                replace(original,artifact_sha256='a'*64),replace(original,sns_binding=replace(BINDING,attempt=2)),
                replace(original,stage='brief'),replace(original,body=b'not-json')):
            with self.subTest(altered=altered),self.assertRaises(ExecutionError):
                encode_result(value,V6StageResult(value.operation_id,altered))
        with self.assertRaises(ExecutionError):encode_result(value,V6StageResult(uuid4(),original))

    def test_saved_record_rejects_tampering_version_body_or_decision(self):
        value=lease('post'); original=result(value)
        response,record=encode_result(value,V6StageResult(value.operation_id,original))
        for change in ({'contracts_version':'9'}, {'response_sha256':'a'*64},
                {'prepared_sha256':'a'*64}, {'decision':{'warnings':[['post','FAKE']], 'holds':[], 'required_checks_passed':True}}):
            with self.subTest(change=change),self.assertRaises(ExecutionError):
                decode_result(value,'post',response,{**record,**change})
        with self.assertRaises(ExecutionError):decode_result(value,'post',{**response,'post':'tampered'},record)

    def test_failed_hard_check_is_preserved_even_when_issues_are_empty(self):
        value=lease('post'); original=result(value,passed=False)
        response,record=encode_result(value,V6StageResult(value.operation_id,original))
        restored=decode_result(value,'post',response,record)
        self.assertTrue(restored.held)
        self.assertFalse(restored.decision.required_checks_passed)
        self.assertEqual(restored.response['issues'],[])

    def test_owned_body_survives_jsonb_key_order_and_large_numeric_representation(self):
        value=lease(); response=deepcopy(BRIEF)
        response['meta']['future']['large']=1e20
        original=result(value,response)
        parsed,record=encode_result(value,V6StageResult(value.operation_id,original))
        # PostgreSQL JSONB can reorder keys and expand exponent-form numbers.
        projected={key:parsed[key] for key in reversed(parsed)}
        projected['meta']['future']['large']=100000000000000000000
        restored=decode_result(value,'brief',projected,record,body=original.body)
        self.assertEqual(restored.body,original.body)
        self.assertIs(type(restored.response['meta']['future']['large']),float)


class V6ProducerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests=[]; self.loss=False
        async def transport(request):
            self.requests.append(request)
            if self.loss:raise httpx.ReadTimeout('synthetic-private',request=request)
            return httpx.Response(200,json=BRIEF if request.url.path=='/brief' else POST)
        self.http=await self.enterAsyncContext(ServiceHTTP(settings('https://llm.example.invalid'),
            transport=httpx.MockTransport(transport)))
        self.adapter=LLMAdStages(self.http,FakeRules().contracts(),credentials=AsyncMock(return_value=credential()))
        self.repository=V6ExecutionRepository(AsyncMock())
        self.resolve=AsyncMock(return_value=context())
        self.bridge=V6ImageBridge(*(AsyncMock() for _ in range(6)),generation_ready=True)
        self.producer=V6ExecutionProducer(self.adapter,self.repository,self.resolve,self.bridge)

    def test_offline_or_missing_image_bridge_cannot_assemble_live_worker(self):
        with self.assertRaises(ExecutionError) as caught:
            assemble_worker(self.repository,self.adapter,self.resolve,replace(self.bridge,generation_ready=False),AsyncMock())
        self.assertEqual(caught.exception.code,'V6_IMAGE_GENERATION_NOT_READY')
        self.assertEqual(self.requests,[])

    async def test_brief_calls_real_adapter_and_returns_bound_commit(self):
        value=lease()
        commit=await self.producer.brief(value,1)
        self.assertEqual(commit.operation_id,value.operation_id)
        response,_=encode_result(value,commit)
        self.assertEqual(response,BRIEF)
        self.assertEqual([r.url.path for r in self.requests],['/brief'])

    async def test_scoped_repository_rejects_replacement_binding_before_sql(self):
        value=lease(); scoped=V6ExecutionRepository(AsyncMock(),target_binding=value.binding)
        different=replace(value.binding,image_job_id=uuid4())
        with self.assertRaises(ExecutionError):await scoped.claim_stage(trial_binding=different)
        with self.assertRaises(ExecutionError):await scoped._locked_stage(AsyncMock(),replace(value,binding=different))
        scoped.pool.acquire.assert_not_called()

    async def test_changed_business_source_blocks_llm_before_http(self):
        source=context();source.record['input_snapshot']['session']['place_name']='changed'
        self.resolve.return_value=source
        with self.assertRaises(ExecutionError):await self.producer.brief(lease(),1)
        self.assertEqual(self.requests,[])

    async def test_approved_facts_reach_brief_and_remain_bound_to_saved_provenance(self):
        source = context()
        facts = source.submission['job']['facts']
        prepared = prepare_input(SNAPSHOT, featured_description=facts)
        source.submission['prepared'] = deepcopy(prepared)
        self.resolve.return_value = source
        value = replace(lease(), prepared_input=prepared)
        commit = await self.producer.brief(value, 1)
        sent = json.loads(self.requests[0].content)
        self.assertEqual(sent['today']['featured']['description'], facts)
        self.assertNotIn('facts', sent)
        response, record = encode_result(value, commit)
        restored = decode_result(value, 'brief', response, record, body=commit.result.body)
        self.assertEqual(restored.prepared_sha256,
                         hashlib.sha256(json_bytes(prepared,32768,sort_keys=True)).hexdigest())
        self.assertEqual(restored.request_sha256, restored.prepared_sha256)

    async def test_changed_or_dropped_facts_description_blocks_before_credentials(self):
        source = context()
        facts = source.submission['job']['facts']
        prepared = prepare_input(SNAPSHOT, featured_description=facts)
        source.submission['prepared'] = deepcopy(prepared)
        value = replace(lease(), prepared_input=prepared)
        self.resolve.return_value = source
        for change in ('facts', 'description', 'drop'):
            altered = deepcopy(source)
            if change == 'facts':
                altered.submission['job']['facts'] = 'Different approved facts'
            elif change == 'description':
                altered.submission['prepared']['today']['featured']['description'] = 'Invented'
            else:
                del altered.submission['prepared']['today']['featured']['description']
            self.resolve.return_value = altered
            with self.subTest(change=change), self.assertRaises(ExecutionError):
                await self.producer.brief(value, 1)
        self.adapter.credentials.assert_not_awaited()
        self.assertEqual(self.requests, [])

    async def test_image_bridge_receives_full_saved_brief_without_legacy_conversion(self):
        value=lease('image'); saved=result(replace(value,stage='brief'))
        self.repository.saved_result=AsyncMock(return_value=saved)
        self.bridge.submit.return_value=StageResult(value.binding,'image',value.operation_id,{'accepted':True})
        await self.producer.submit_image(value,1)
        self.bridge.submit.assert_awaited_once_with(value,saved,1)
        self.assertEqual(self.requests,[])

    async def test_same_image_lookup_uses_read_authority_without_new_generation_permission(self):
        value=lease('image'); saved=result(replace(value,stage='brief'))
        self.resolve.return_value=replace(context(),can_generate=False)
        self.repository.saved_result=AsyncMock(return_value=saved)
        await self.producer.lookup_image(value,1)
        self.resolve.assert_awaited_once_with(value.binding,purpose='read',remaining=1)
        self.repository.saved_result.assert_awaited_once_with(value,'brief')
        self.bridge.lookup.assert_awaited_once_with(value,saved,1)
        self.bridge.submit.assert_not_awaited()
        self.assertEqual(self.requests,[])

    async def test_post_rehydrates_brief_uses_verified_engine_and_preserves_meta(self):
        value=lease('post'); saved=result(replace(value,stage='brief',post_image=None))
        self.repository.saved_result=AsyncMock(return_value=saved)
        self.bridge.sns_image.return_value=SNSPostImage(*value.post_image,FINAL,
            dict(sns_copy='actual engine copy',sns_concept='actual engine concept'))
        commit=await self.producer.post(value,FINAL,1)
        response,_=encode_result(value,commit)
        self.assertEqual(response,POST)
        self.assertEqual([r.url.path for r in self.requests],['/post'])

    async def test_new_worker_lost_post_reply_is_unknown_without_resubmission(self):
        value=lease('post'); saved=result(replace(value,stage='brief',post_image=None))
        self.repository.saved_result=AsyncMock(return_value=saved)
        self.repository.claim_stage=AsyncMock(side_effect=[value,None])
        self.repository.claim=AsyncMock(return_value=None)
        self.repository.authorize_stage=AsyncMock(return_value=True)
        self.repository.stage_uncertain=AsyncMock()
        self.repository.finish_stage=AsyncMock()
        self.bridge.fetch.return_value=(FINAL,'image/png')
        self.bridge.sns_image.return_value=SNSPostImage(*value.post_image,FINAL,
            dict(sns_copy='copy',sns_concept='concept'))
        self.loss=True
        worker=assemble_worker(self.repository,self.adapter,self.resolve,self.bridge,AsyncMock())
        with self.assertRaises(ExecutionError):await worker.run_once()
        self.assertFalse(await worker.run_once())
        self.repository.stage_uncertain.assert_awaited_once_with(value)
        self.repository.finish_stage.assert_not_awaited()
        self.assertEqual([r.url.path for r in self.requests],['/post'])

    def rejected_worker(self, value):
        self.repository.claim_stage=AsyncMock(return_value=value)
        self.repository.authorize_stage=AsyncMock(return_value=True)
        self.repository.hold_stage=AsyncMock()
        self.repository.stage_uncertain=AsyncMock()
        self.repository.finish_stage=AsyncMock()
        return assemble_worker(self.repository,self.adapter,self.resolve,self.bridge,AsyncMock())

    async def test_local_llm_input_rejection_holds_without_credentials_or_http(self):
        value=lease()
        self.adapter.contracts=replace(self.adapter.contracts,validate_request=lambda *args:False)
        worker=self.rejected_worker(value)
        self.assertTrue(await worker.run_once())
        self.repository.hold_stage.assert_awaited_once_with(value,None)
        self.repository.stage_uncertain.assert_not_awaited()
        self.adapter.credentials.assert_not_awaited()
        self.assertEqual(self.requests,[])

    async def test_receipt_io_and_untyped_errors_keep_post_unknown_without_http(self):
        value=lease('post')
        self.repository.saved_result=AsyncMock(return_value=result(replace(value,stage='brief',post_image=None)))
        self.bridge.fetch.return_value=(FINAL,'image/png')
        for error in (TimeoutError(), OSError(), ExecutionError('POST_IMAGE_NOT_ELIGIBLE')):
            worker=self.rejected_worker(value)
            worker.producer.require_receipt=True
            self.bridge.sns_image.side_effect=error
            with self.subTest(error=type(error).__name__),self.assertRaises(ExecutionError):
                await worker.run_once()
            self.repository.hold_stage.assert_not_awaited()
            self.repository.stage_uncertain.assert_awaited_once_with(value)
        self.adapter.credentials.assert_not_awaited()
        self.assertEqual(self.requests,[])

    async def test_raw_or_misbound_rejection_and_post_result_db_error_do_not_release_unknown(self):
        value=lease('image')
        self.repository.saved_result=AsyncMock(return_value=result(replace(value,stage='brief')))
        for error in (ExecutionError('LLM_INPUT_REJECTED'),ExecutionError('STAGE_INPUT_REJECTED'),
                      StageInputRejected(replace(value,token=uuid4()))):
            worker=self.rejected_worker(value)
            self.bridge.submit.side_effect=error
            with self.subTest(error=type(error).__name__),self.assertRaises(ExecutionError):
                await worker.run_once()
            self.repository.hold_stage.assert_not_awaited()
            self.repository.stage_uncertain.assert_awaited_once_with(value)
        value=lease()
        worker=self.rejected_worker(value)
        self.repository.finish_stage.side_effect=StageInputRejected(value)
        with self.assertRaises(ExecutionError):await worker.run_once()
        self.repository.hold_stage.assert_not_awaited()
        self.repository.stage_uncertain.assert_awaited_once_with(value)
        self.assertEqual([r.url.path for r in self.requests],['/brief'])
        worker=self.rejected_worker(value)
        with patch.object(self.adapter,'call',AsyncMock(side_effect=ServiceHTTPError(
                'LLM_INPUT_REJECTED',request_state='unknown'))):
            with self.assertRaises(ExecutionError):await worker.run_once()
        self.repository.hold_stage.assert_not_awaited()
        self.repository.stage_uncertain.assert_awaited_once_with(value)
