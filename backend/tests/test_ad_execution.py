"""Synthetic-only execution/storage regressions. No local .env or live services."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx

from app.services.ad_execution import (Artifact, Binding, Budgets, ExecutionError, Lease,
    Observation, EnginePin, StageLease, StageResult, WorkflowPlan, prepare_input, image_artifacts,
    observation_json, parse_observation, snapshot_hash)
from app.services.pipeline import ExecutionWorker
from app.services.storage import R2PrivateStore, WriteCredentials

NOW = datetime.now(timezone.utc)
BODY = b'synthetic-private-image-bytes'
SHA = hashlib.sha256(BODY).hexdigest()
ENGINE = EnginePin('X-024',SHA)
BINDING = Binding(UUID(int=1),UUID(int=2),1,'sns',1,UUID(int=3),SHA,UUID(int=4),SHA,UUID(int=8),1,ENGINE)
ARTIFACT = Artifact('sns_final','image/jpeg',len(BODY),SHA)
OBSERVATION = Observation(BINDING,'rendered',UUID(int=5),(ARTIFACT,))
LEASE = Lease(BINDING,UUID(int=6),NOW+timedelta(seconds=60),10,20,NOW+timedelta(seconds=60))
ENDPOINT = 'https://'+'a'*32+'.r2.cloudflarestorage.com'
BRIEF_RESPONSE={'content':{'keep':['food shape'],'visual':['warm color'],'appeal':'Synthetic appeal',
    'experience':{'when':['after work'],'who':['friends'],'feeling':['hungry']},'mood':'none'},'issues':[]}
POST_RESPONSE={'content':{'image_read':{'lettering':['Synthetic'],'scene':'Food','message':'Meal','fact_check':[]},
    'instagram_caption':'Synthetic caption','landing_intro':'Synthetic introduction','hashtags':['#synthetic']},'issues':[]}


def receipt():
    return dict(object_key=ARTIFACT.object_key(BINDING),content_type=ARTIFACT.content_type,
        byte_length=ARTIFACT.byte_length,sha256=ARTIFACT.sha256,verified_at=NOW.isoformat())


class ModelTests(TestCase):
    def test_snapshot_canonicalization_and_sensitive_repr(self):
        self.assertEqual(snapshot_hash({'b':1,'a':'가'}),snapshot_hash({'a':'가','b':1}))
        for value in (BINDING,ARTIFACT,OBSERVATION,Budgets(60,20,10,2)):
            self.assertNotIn(SHA,repr(value))
            self.assertNotIn('primary',repr(value))

    def test_round_trip_and_identity_cannot_be_lost(self):
        self.assertEqual(parse_observation(observation_json(OBSERVATION)),OBSERVATION)
        for value in ({},None,'{}','[]'):
            with self.assertRaises(ExecutionError):
                parse_observation(value)

    def test_invalid_budgets_evidence_and_paths_rejected(self):
        for args in ((True,1,1,1),(10,20,1,1),(10,1,1,6),(0,1,1,1)):
            with self.assertRaises(ExecutionError): Budgets(*args)
        for name in ('../secret','https://host','primary.jpg','', 'A'):
            with self.assertRaises(ExecutionError): replace(ARTIFACT,name=name)
        for change in (dict(retry_safe=True),dict(artifacts=()),dict(outcome='unknown'),dict(artifacts=(ARTIFACT,ARTIFACT))):
            with self.assertRaises(ExecutionError): replace(OBSERVATION,**change)

    def test_object_keys_are_scoped_and_versioned(self):
        first = ARTIFACT.object_key(BINDING)
        self.assertIn(f'stores/{BINDING.store_id}/ad-jobs/{BINDING.job_id}/revisions/1/sns/1/',first)
        for change in (dict(channel='landing'),dict(revision=2),dict(attempt=2),dict(dispatch_id=uuid4())):
            self.assertNotEqual(first,ARTIFACT.object_key(replace(BINDING,**change)))


class WorkerTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.repo,self.producer,self.storage = AsyncMock(),AsyncMock(),AsyncMock()
        self.producer.mode='synthetic'
        self.repo.claim_stage.return_value=None
        self.repo.claim.return_value=LEASE
        self.repo.reconcile_claim.return_value=LEASE
        self.repo.may_store.return_value=True
        self.producer.lookup_channel.return_value=OBSERVATION
        self.producer.lookup_channel.return_value=OBSERVATION
        self.producer.fetch.return_value=(BODY,'image/jpeg')
        self.storage.ensure.return_value=receipt()
        self.storage.verify_existing.return_value=receipt()
        self.worker=ExecutionWorker(self.repo,self.producer,self.storage,clock=lambda:NOW)

    async def test_normal_completion_requires_durable_observation_and_verified_storage(self):
        order=[]
        async def observe(*args): order.append('observed')
        async def store(*args,**kwargs): order.append('verified'); return receipt()
        self.repo.observe.side_effect=observe
        self.storage.ensure.side_effect=store
        await self.worker.run_once()
        self.assertEqual(order,['observed','verified'])
        self.repo.complete.assert_awaited_once_with(LEASE,[receipt()])
        self.producer.submit_image.assert_not_called()

    async def test_timeout_is_uncertain_and_does_not_repeat_generation(self):
        self.producer.lookup_channel.side_effect=TimeoutError('SYNTHETIC_SECRET')
        with self.assertRaises(ExecutionError) as caught: await self.worker.run_once()
        self.assertNotIn('SYNTHETIC_SECRET',str(caught.exception))
        self.producer.lookup_channel.assert_awaited_once()
        self.repo.uncertain.assert_awaited_once_with(LEASE)
        self.repo.complete.assert_not_called()

    async def test_misbound_remote_result_never_reaches_storage(self):
        self.producer.lookup_channel.return_value=replace(OBSERVATION,binding=replace(BINDING,revision=2))
        with self.assertRaises(ExecutionError): await self.worker.run_once()
        self.storage.ensure.assert_not_called()
        self.repo.uncertain.assert_awaited_once()

    async def test_reconciliation_only_looks_up_existing_dispatch(self):
        await self.worker.reconcile(BINDING.dispatch_id)
        self.producer.submit_image.assert_not_called()
        self.producer.lookup_channel.assert_awaited_once()
        self.repo.complete.assert_awaited_once()

    async def test_storage_recovery_reuses_durable_manifest_after_image_and_write_deadline(self):
        recovery=replace(LEASE,observation=OBSERVATION,execution_deadline=NOW-timedelta(seconds=1))
        self.repo.reconcile_claim.return_value=recovery
        self.assertTrue(await self.worker.reconcile(BINDING.dispatch_id,storage_only=True))
        self.assertEqual(self.producer.mock_calls,[])
        self.storage.ensure.assert_not_called()
        self.storage.verify_existing.assert_awaited_once_with(BINDING,ARTIFACT,60)
        self.repo.complete.assert_awaited_once_with(recovery,[receipt()])

    async def test_storage_only_requires_persisted_rendered_manifest(self):
        with self.assertRaises(ExecutionError) as caught:
            await self.worker.reconcile(BINDING.dispatch_id,storage_only=True)
        self.assertEqual(caught.exception.code,'STORAGE_MANIFEST_REQUIRED')
        self.repo.uncertain.assert_awaited_once_with(LEASE)
        self.repo.complete.assert_not_called()
        self.assertEqual(self.storage.mock_calls,[])
        self.assertEqual(self.producer.mock_calls,[])

    async def test_recovery_with_a_missing_object_keeps_partial_result_unknown(self):
        another=Artifact('sns_base_art','image/png',len(BODY),SHA)
        recovery=replace(LEASE,observation=replace(OBSERVATION,artifacts=(ARTIFACT,another)))
        self.repo.reconcile_claim.return_value=recovery
        self.storage.verify_existing.side_effect=[receipt(),ExecutionError('STORAGE_NOT_OBSERVED')]
        with self.assertRaises(ExecutionError) as caught:
            await self.worker.reconcile(BINDING.dispatch_id,storage_only=True)
        self.assertEqual(caught.exception.code,'STORAGE_NOT_OBSERVED')
        self.repo.uncertain.assert_awaited_once_with(recovery)
        self.repo.complete.assert_not_called()
        self.storage.ensure.assert_not_called()
        self.assertEqual(self.producer.mock_calls,[])

    async def test_recovery_rechecks_authority_after_get_before_completion(self):
        recovery=replace(LEASE,observation=OBSERVATION)
        self.repo.reconcile_claim.return_value=recovery
        self.repo.may_store.side_effect=[True,True,False]
        self.assertFalse(await self.worker.reconcile(BINDING.dispatch_id,storage_only=True))
        self.repo.hold.assert_awaited_once_with(recovery)
        self.repo.complete.assert_not_called()
        self.assertEqual(self.producer.mock_calls,[])

    async def test_unknown_observation_is_requeried_instead_of_treated_as_final(self):
        self.repo.reconcile_claim.return_value=replace(LEASE,observation=Observation(BINDING,'unknown',uuid4()))
        await self.worker.reconcile(BINDING.dispatch_id)
        self.producer.submit_image.assert_not_called()
        self.producer.lookup_channel.assert_awaited_once()
        self.repo.complete.assert_awaited_once()

    async def test_cancel_supersession_or_revocation_preserves_rendered_result(self):
        self.repo.may_store.return_value=False
        await self.worker.run_once()
        self.repo.observe.assert_awaited_once()
        self.repo.hold.assert_awaited_once()
        self.storage.ensure.assert_not_called()
        self.repo.complete.assert_not_called()

    async def test_failed_held_unknown_cancelled_observations_do_not_store(self):
        for outcome in ('failed','held','unknown','cancelled'):
            with self.subTest(outcome=outcome):
                self.producer.lookup_channel.return_value=Observation(BINDING,outcome,uuid4(),observed_at=NOW)
                await self.worker.run_once()
        self.storage.ensure.assert_not_called()
        self.repo.complete.assert_not_called()

    async def test_corrupt_bytes_do_not_reach_put_or_completion(self):
        self.producer.fetch.return_value=(b'wrong','image/jpeg')
        await self.worker.run_once()
        self.repo.hold.assert_awaited_once_with(LEASE,reason='ARTIFACT_INTEGRITY_MISMATCH')
        self.repo.uncertain.assert_not_called()
        self.storage.ensure.assert_not_called()
        self.repo.complete.assert_not_called()

    async def test_verified_generation_r2_integrity_failure_is_held(self):
        self.storage.ensure.side_effect=ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
        self.assertTrue(await self.worker.run_once())
        self.repo.observe.assert_awaited_once_with(LEASE,OBSERVATION)
        self.repo.hold.assert_awaited_once_with(LEASE,reason='ARTIFACT_INTEGRITY_MISMATCH')
        self.repo.uncertain.assert_not_called()
        self.repo.complete.assert_not_called()
        self.producer.submit_image.assert_not_called()
        self.producer.retry_channel.assert_not_called()

    async def test_reconcile_of_verified_manifest_can_hold_without_recreating(self):
        recovery=replace(LEASE,observation=OBSERVATION)
        self.repo.reconcile_claim.return_value=recovery
        self.storage.verify_existing.side_effect=ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
        self.assertFalse(await self.worker.reconcile(BINDING.dispatch_id))
        self.repo.hold.assert_awaited_once_with(recovery,reason='ARTIFACT_INTEGRITY_MISMATCH')
        self.repo.complete.assert_not_called()
        self.storage.ensure.assert_not_called()
        self.assertEqual(self.producer.mock_calls,[])

    async def test_uncommitted_terminal_result_must_not_release_capacity(self):
        self.repo.observe.side_effect=ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
        with self.assertRaises(ExecutionError): await self.worker.run_once()
        self.repo.uncertain.assert_awaited_once()
        self.repo.hold.assert_not_called()
        self.storage.ensure.assert_not_called()

    async def test_ambiguous_storage_errors_keep_unknown(self):
        for code in ('STORAGE_NOT_OBSERVED','STORAGE_UNAVAILABLE','STORAGE_READ_UNCERTAIN'):
            self.repo.uncertain.reset_mock()
            self.storage.ensure.side_effect=ExecutionError(code)
            with self.assertRaises(ExecutionError): await self.worker.run_once()
            self.repo.uncertain.assert_awaited_once()
        self.repo.hold.assert_not_called()

    async def test_caller_cancellation_propagates_after_uncertainty_is_recorded(self):
        self.producer.lookup_channel.side_effect=asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError): await self.worker.run_once()
        self.repo.uncertain.assert_awaited_once()

    async def test_empty_queue_does_not_call_provider(self):
        self.repo.claim.return_value=None
        self.assertFalse(await self.worker.run_once())
        self.producer.submit_image.assert_not_called()


class R2WriteTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.objects,self.requests={},[]
        self.now=NOW
        async def credentials(key,remaining):
            return WriteCredentials(key,'SYNTHETIC_ACCESS','SYNTHETIC_SECRET','SYNTHETIC_SESSION',NOW+timedelta(seconds=60))
        self.credentials=credentials
        self.put_loses_response=False
        self.put_refused=False
        self.race_content=None
        self.get_status=None
        self.get_mime='image/jpeg'
        self.slow_get=False
        async def handler(request):
            self.requests.append(request)
            path=request.url.path
            if request.method=='PUT':
                self.assertEqual(request.headers['if-none-match'],'*')
                self.assertIn('if-none-match',request.headers['authorization'])
                if self.put_refused: return httpx.Response(503)
                if self.race_content is not None:
                    self.objects[path]=self.race_content
                    return httpx.Response(412)
                if path in self.objects: return httpx.Response(412)
                self.objects[path]=request.content
                if self.put_loses_response: raise httpx.ReadError('SYNTHETIC_SECRET',request=request)
                return httpx.Response(200)
            if self.slow_get:
                self.now=NOW+timedelta(seconds=90)
            if self.get_status: return httpx.Response(self.get_status,headers={'location':'https://attacker.invalid'})
            if path not in self.objects: return httpx.Response(404)
            return httpx.Response(200,content=self.objects[path],headers={'content-type':self.get_mime})
        self.store=await R2PrivateStore(ENDPOINT,'private-test',credentials,max_bytes=1024,
            transport=httpx.MockTransport(handler),clock=lambda:self.now).__aenter__()
        self.addAsyncCleanup(self.store.__aexit__)

    async def ensure(self,deadline=None):
        return await self.store.ensure(BINDING,ARTIFACT,BODY,2,write_deadline=deadline or NOW+timedelta(seconds=30))

    async def test_backend_put_then_authenticated_get_with_integrity_receipt(self):
        result=await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])
        self.assertEqual(result['sha256'],SHA)
        self.assertEqual(result['verified_at'],NOW.isoformat())
        for r in self.requests:
            self.assertIn('authorization',r.headers)
            self.assertNotIn('SYNTHETIC',str(r.url))
        self.assertNotIn('SYNTHETIC',repr(await self.credentials('key',1)))

    async def test_lost_put_response_is_confirmed_without_second_put(self):
        self.put_loses_response=True
        await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])

    async def test_recovery_get_of_existing_object_never_puts(self):
        await self.ensure()
        self.requests.clear()
        await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_verify_existing_requires_authenticated_get_and_the_persisted_digest(self):
        key='/private-test/'+ARTIFACT.object_key(BINDING)
        self.objects[key]=BODY
        self.assertEqual(await self.store.verify_existing(BINDING,ARTIFACT,2),receipt())
        self.assertIn('authorization',self.requests[0].headers)
        for body,code in ((b'X'*len(BODY),'ARTIFACT_INTEGRITY_MISMATCH'),
                          (None,'STORAGE_NOT_OBSERVED')):
            if body is None:
                del self.objects[key]
            else:
                self.objects[key]=body
            with self.assertRaises(ExecutionError) as caught:
                await self.store.verify_existing(BINDING,ARTIFACT,2)
            self.assertEqual(caught.exception.code,code)
        self.assertEqual([r.method for r in self.requests],['GET','GET','GET'])

    async def test_existing_wrong_bytes_are_never_overwritten(self):
        self.objects['/private-test/'+ARTIFACT.object_key(BINDING)]=b'corrupt'
        with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_conditional_race_still_requires_matching_get(self):
        for content in (BODY,b'corrupt'):
            self.objects.clear(); self.requests.clear(); self.race_content=content
            if content==BODY: await self.ensure()
            else:
                with self.assertRaises(ExecutionError): await self.ensure()
            self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])

    async def test_put_failure_does_not_count_as_stored(self):
        self.put_refused=True
        with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])

    async def test_expired_total_budget_can_only_read_existing_objects(self):
        with self.assertRaises(ExecutionError): await self.ensure(NOW-timedelta(seconds=1))
        self.assertEqual([r.method for r in self.requests],['GET'])
        self.objects['/private-test/'+ARTIFACT.object_key(BINDING)]=BODY
        await self.ensure(NOW-timedelta(seconds=1))

    async def test_deadline_rechecked_after_initial_get_before_put(self):
        self.slow_get=True
        with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_redirect_unavailable_and_auth_errors_never_write(self):
        for status in (302,401,403,500):
            self.requests.clear(); self.get_status=status
            with self.assertRaises(ExecutionError) as caught: await self.ensure()
            self.assertEqual(caught.exception.code,'STORAGE_READ_UNCERTAIN')
            self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_mime_and_oversized_body_are_rejected(self):
        key='/private-test/'+ARTIFACT.object_key(BINDING)
        self.objects[key]=BODY
        self.get_mime='text/html'
        with self.assertRaises(ExecutionError) as caught: await self.ensure()
        self.assertEqual(caught.exception.code,'ARTIFACT_INTEGRITY_MISMATCH')
        self.get_mime='image/jpeg'; self.objects[key]=BODY+b'x'
        with self.assertRaises(ExecutionError) as caught: await self.ensure()
        self.assertEqual(caught.exception.code,'ARTIFACT_INTEGRITY_MISMATCH')

    async def test_wrong_key_and_expired_credentials_never_send(self):
        for key,expires in (('other',NOW+timedelta(seconds=60)),(ARTIFACT.object_key(BINDING),NOW)):
            async def credentials(unused,remaining):
                return WriteCredentials(key,'ACCESS','SECRET','SESSION',expires)
            self.store.credentials=credentials
            with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual(self.requests,[])

    async def test_private_http_logging_does_not_expose_path_or_credentials(self):
        logger=logging.getLogger('httpx')
        class Capture(logging.Handler):
            def __init__(self): super().__init__(); self.messages=[]
            def emit(self,record): self.messages.append(record.getMessage())
        capture=Capture(); old=logger.level; logger.setLevel(logging.DEBUG); logger.addHandler(capture)
        try: await self.ensure()
        finally: logger.setLevel(old); logger.removeHandler(capture)
        self.assertEqual(capture.messages,[])


class RevisionStageTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.repo,self.producer,self.storage=AsyncMock(),AsyncMock(),AsyncMock()
        self.stage=StageLease(BINDING.revision_binding(),'brief',uuid4(),uuid4(),NOW+timedelta(seconds=30),
            {'store':{},'today':{}},None)
        self.repo.claim_stage.return_value=self.stage
        self.worker=ExecutionWorker(self.repo,self.producer,self.storage,clock=lambda:NOW)

    def result(self,stage,response):
        return StageResult(stage.binding,stage.stage,stage.operation_id,response)

    async def test_brief_is_finished_durably_before_any_image_call(self):
        result=self.result(self.stage,BRIEF_RESPONSE)
        self.producer.brief.return_value=result
        await self.worker.run_once()
        self.repo.finish_stage.assert_awaited_once_with(self.stage,result)
        self.producer.submit_image.assert_not_called()
        self.producer.lookup_channel.assert_not_called()

    async def test_image_submission_receives_saved_brief_and_shared_binding(self):
        stage=replace(self.stage,stage='image',brief_response=BRIEF_RESPONSE)
        self.repo.claim_stage.return_value=stage
        self.producer.submit_image.return_value=self.result(stage,{'accepted':True})
        await self.worker.run_once()
        self.producer.brief.assert_not_called()
        self.producer.submit_image.assert_awaited_once_with(stage,30)

    async def test_image_reconciliation_never_submits_again(self):
        stage=replace(self.stage,stage='image',brief_response=BRIEF_RESPONSE)
        self.repo.reconcile_image_stage.return_value=stage
        self.producer.lookup_image.return_value=self.result(stage,{'accepted':True})
        await self.worker.reconcile_image(stage.binding.job_id,1)
        self.producer.submit_image.assert_not_called()
        self.producer.lookup_image.assert_awaited_once()

    async def test_post_uses_exact_sns_image_and_saved_brief(self):
        stage=replace(self.stage,stage='post',brief_response=BRIEF_RESPONSE,post_image=(BINDING,ARTIFACT))
        self.repo.claim_stage.return_value=stage
        self.producer.fetch.return_value=(BODY,'image/jpeg')
        self.producer.post.return_value=self.result(stage,POST_RESPONSE)
        await self.worker.run_once()
        self.producer.post.assert_awaited_once_with(stage,BODY,30)
        self.producer.brief.assert_not_called()
        self.producer.submit_image.assert_not_called()

    async def test_post_oversized_or_wrong_type_is_held_before_fetch_or_call(self):
        for artifact in (replace(ARTIFACT,byte_length=5*1024*1024+1),replace(ARTIFACT,content_type='image/svg+xml')):
            stage=replace(self.stage,stage='post',brief_response=BRIEF_RESPONSE,post_image=(BINDING,artifact))
            self.repo.claim_stage.return_value=stage
            await self.worker.run_once()
            self.repo.hold_stage.assert_awaited_with(stage,'POST_IMAGE_NOT_ELIGIBLE')
        self.producer.fetch.assert_not_called()
        self.producer.post.assert_not_called()
        self.repo.stage_uncertain.assert_not_called()

    async def test_post_source_integrity_failure_is_held_without_llm_call(self):
        stage=replace(self.stage,stage='post',brief_response=BRIEF_RESPONSE,post_image=(BINDING,ARTIFACT))
        self.repo.claim_stage.return_value=stage
        self.producer.fetch.return_value=(b'corrupt','image/jpeg')
        await self.worker.run_once()
        self.repo.hold_stage.assert_awaited_once_with(stage,'ARTIFACT_INTEGRITY_MISMATCH')
        self.producer.post.assert_not_called()
        self.repo.stage_uncertain.assert_not_called()

    async def test_fetch_adapter_integrity_rejection_also_holds_post(self):
        stage=replace(self.stage,stage='post',brief_response=BRIEF_RESPONSE,post_image=(BINDING,ARTIFACT))
        self.repo.claim_stage.return_value=stage
        self.producer.fetch.side_effect=ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
        await self.worker.run_once()
        self.repo.hold_stage.assert_awaited_once()
        self.producer.post.assert_not_called()

    async def test_received_invalid_llm_shape_is_held_without_resubmission(self):
        self.producer.brief.return_value=self.result(self.stage,{'content':{},'issues':[]})
        self.repo.finish_stage.side_effect=ExecutionError('INVALID_LLM_RESULT')
        await self.worker.run_once()
        self.repo.hold_stage.assert_awaited_once_with(self.stage,'INVALID_LLM_RESULT')
        self.repo.stage_uncertain.assert_not_called()
        self.producer.brief.assert_awaited_once()

    async def test_llm_response_loss_is_unknown_without_lookup_or_retry(self):
        for kind in ('brief','post'):
            with self.subTest(kind=kind):
                stage=replace(self.stage,stage=kind,brief_response=BRIEF_RESPONSE,
                              post_image=(BINDING,ARTIFACT) if kind=='post' else None)
                self.repo.claim_stage.return_value=stage
                self.producer.fetch.return_value=(BODY,'image/jpeg')
                getattr(self.producer,kind).side_effect=TimeoutError('SYNTHETIC_PRIVATE_ERROR')
                with self.assertRaises(ExecutionError): await self.worker.run_once()
                self.repo.stage_uncertain.assert_awaited_with(stage)
        self.producer.lookup_image.assert_not_called()
        self.producer.retry_channel.assert_not_called()

    async def test_llm_auth_rejection_holds_the_stage_without_remote_reconciliation(self):
        for kind in ('brief', 'post'):
            post_image = (BINDING, ARTIFACT) if kind == 'post' else None
            stage = replace(self.stage, stage=kind, post_image=post_image)
            self.repo.claim_stage.return_value = stage
            self.producer.fetch.return_value = (BODY, 'image/jpeg')
            producer_stage = getattr(self.producer, kind)
            producer_stage.side_effect = ExecutionError('LLM_AUTH_REJECTED')
            with self.subTest(stage=kind), self.assertRaises(ExecutionError) as caught:
                await self.worker.run_once()
            self.assertEqual(caught.exception.code, 'LLM_AUTH_REJECTED')
            self.repo.hold_stage.assert_awaited_with(stage, None)
            producer_stage.assert_awaited_once()
        self.assertEqual(self.repo.hold_stage.await_count, 2)
        self.repo.finish_stage.assert_not_awaited()
        self.repo.stage_uncertain.assert_not_awaited()

    async def test_retry_dispatch_only_retries_one_channel_without_brief_or_post(self):
        self.repo.claim_stage.return_value=None
        changed=replace(BINDING,attempt=2,dispatch_id=uuid4())
        self.repo.claim.return_value=replace(LEASE,binding=changed)
        self.producer.retry_channel.return_value=replace(OBSERVATION,binding=changed)
        self.repo.may_store.return_value=False
        await self.worker.run_once()
        self.producer.retry_channel.assert_awaited_once()
        self.producer.brief.assert_not_called()
        self.producer.post.assert_not_called()
        self.producer.submit_image.assert_not_called()

    async def test_stage_cancellation_propagates_with_unknown_recorded(self):
        self.producer.brief.side_effect=asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError): await self.worker.run_once()
        self.repo.stage_uncertain.assert_awaited_once_with(self.stage)

    async def test_revoked_engine_or_membership_after_claim_blocks_paid_call(self):
        self.repo.authorize_stage.return_value=False
        await self.worker.run_once()
        self.producer.brief.assert_not_called()
        self.producer.submit_image.assert_not_called()

    async def test_revoked_retry_dispatch_cannot_call_remote_retry(self):
        self.repo.claim_stage.return_value=None
        self.repo.claim.return_value=replace(LEASE,binding=replace(BINDING,attempt=2))
        self.repo.may_retry_dispatch.return_value=False
        await self.worker.run_once()
        self.producer.retry_channel.assert_not_called()
        self.repo.hold.assert_awaited_once()


class ReviewContractTests(TestCase):
    def test_review_snapshot_utf8_hash_vector(self):
        vector={'store':{'id':'00000000-0000-4000-8000-000000000001'},'schema_version':1,'mood':'없음'}
        self.assertEqual(snapshot_hash(vector),'dd9af819ff12dc5cd045e1410c6e491be6424c6e766e1cbf504af78ab867a567')

    def test_terminal_observation_requires_time_and_preserves_engine_and_mapping(self):
        with self.assertRaises(ExecutionError): Observation(BINDING,'cancelled',uuid4())
        observation=Observation(BINDING,'cancelled',uuid4(),observed_at=NOW)
        self.assertEqual(parse_observation(observation_json(observation)),observation)
        self.assertNotEqual(replace(BINDING,image_revision=2),BINDING)
        self.assertNotEqual(replace(BINDING,engine=EnginePin('X-025',SHA)),BINDING)

    def test_thumbnail_filename_mapping_keeps_sns_lineage(self):
        meta={'final.png':dict(content_type='image/png',byte_length=3,sha256=SHA),
            'app-512.jpg':dict(content_type='image/jpeg',byte_length=3,sha256='a'*64,
                               width=512,height=512,derived_from_sha256=SHA)}
        self.assertEqual([a.name for a in image_artifacts('sns',meta)],['sns_final','app_thumbnail'])
        meta['app-512.jpg']['derived_from_sha256']='b'*64
        with self.assertRaises(ExecutionError): image_artifacts('sns',meta)

    def test_all_issues_and_image_fact_checks_hold_without_losing_content(self):
        stage=StageResult(BINDING.revision_binding(),'brief',uuid4(),BRIEF_RESPONSE)
        self.assertFalse(stage.validated_response()[1])
        response={**BRIEF_RESPONSE,'issues':[{'field':'mood','code':'EMPTY','message':'SYNTHETIC_PRIVATE'}]}
        value,held=replace(stage,response=response).validated_response()
        self.assertTrue(held)
        self.assertEqual(value['content'],BRIEF_RESPONSE['content'])
        self.assertNotIn('SYNTHETIC_PRIVATE',str(value))
        response={'content':{**POST_RESPONSE['content'],'image_read':{'fact_check':['unverified claim']}},'issues':[]}
        self.assertTrue(StageResult(stage.binding,'post',uuid4(),response).validated_response()[1])

    def test_preflight_is_lossless_and_rejects_missing_place_long_input_and_sold_out(self):
        from test_owner_ad_jobs import SNAPSHOT
        import copy
        source=copy.deepcopy(SNAPSHOT); source['session']['place_name']='Synthetic square'
        value=prepare_input(source)
        self.assertEqual(value['today']['featured']['price'],0)
        self.assertNotIn('snapshot_sha256',value)
        for field,bad in (('mood','x'*21),('promotion','x'*101)):
            invalid=copy.deepcopy(source); invalid[field]=bad
            with self.assertRaises(ExecutionError) as caught: prepare_input(invalid)
            self.assertIn('today.'+field,caught.exception.fields)
        invalid=copy.deepcopy(source); invalid['session']['place_name']=None
        with self.assertRaises(ExecutionError): prepare_input(invalid)
        invalid=copy.deepcopy(source); invalid['menus'][0]['is_sold_out']=True
        with self.assertRaises(ExecutionError): prepare_input(invalid)
