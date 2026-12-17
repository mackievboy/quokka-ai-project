"""Mock transport coverage, optionally using the hash-pinned producer wheel."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.resources import files
from importlib.util import find_spec
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from app.services.ad_execution import Artifact, ExecutionError, StageLease, StageResult, prepare_input
from app.services.ad_execution_sql import ExecutionRepository
from app.services.llm_ad_stages import LLMAdContracts, LLMAdStages, SNSPostImage
from app.services.llm_client import LLMClientError
from app.services.pipeline import ExecutionWorker
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPError
from test_service_adapters import BINDING, FINAL, SNAPSHOT, credential, settings


META=dict(model='synthetic-private-model',elapsed_seconds=.1,input_tokens=10,output_tokens=5,
          prompt_version='original-version',future={'provenance':'keep exactly'})
BRIEF=dict(brief=dict(brief_version='v6z6',store={'name':'Synthetic','intro':'Synthetic intro'},
    product='Synthetic meal',how_to_eat=None,owner_notes=[],future={'source':'unchanged'}),issues=[],meta=META)
POST=dict(post='Synthetic caption',short_post='Synthetic short',landing_intro='Synthetic introduction',
    hashtags=['#synthetic'],issues=[],meta=[{**deepcopy(META),'step':step} for step in ('generate','edit','judge')])
OFFICIAL_WHEEL_AVAILABLE = find_spec('quokka_llm_contracts') is not None


def wheel_vectors(function):
    path = files('quokka_llm_contracts') / 'vectors' / f'{function}.json'
    return json.loads(path.read_text(encoding='utf-8'))['cases']


class FakeRules:
    """Wiring stub, deliberately not a replacement for producer-owned validators."""
    def __init__(self):
        self.requests=[];self.responses=[];self.images=[];self.limits_pass=True

    def request(self,stage,payload):
        self.requests.append((stage,deepcopy(payload)))
        if stage=='post':
            return len(payload['engine']['sns_copy'])<=50 and len(payload['engine']['sns_concept'])<=800
        return True

    def response(self,stage,request,response):
        self.responses.append((stage,deepcopy(request),deepcopy(response)))
        request.clear();response.clear()  # approved callbacks receive owned copies
        return True

    def limits(self,request,response):
        return self.limits_pass

    def image(self,binding,artifact,body):
        self.images.append((binding,artifact,body))
        return True

    def contracts(self):
        return LLMAdContracts(self.request,self.response,self.limits,self.image)


class AdStageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.received=[];self.replies=[]
        self.prepared=prepare_input(SNAPSHOT)
        self.prepared['store']['intro']='Synthetic intro'
        self.binding=BINDING.revision_binding()
        self.image=SNSPostImage(BINDING,Artifact('sns_final','image/png',len(FINAL),hashlib.sha256(FINAL).hexdigest()),
            FINAL,dict(sns_copy='Real engine copy',sns_concept='Real engine scene'))
        self.rules=FakeRules()
        self.credentials=AsyncMock(return_value=credential())
        self.handler=None
        async def transport(request):
            self.received.append(request)
            if self.handler:return await self.handler(request)
            return httpx.Response(200,json=self.replies.pop(0))
        self.http=await self.enterAsyncContext(ServiceHTTP(settings('https://llm.example.invalid'),transport=httpx.MockTransport(transport)))
        self.adapter=LLMAdStages(self.http,self.rules.contracts(),credentials=self.credentials)

    async def brief(self,response=None):
        self.replies.append(deepcopy(BRIEF if response is None else response))
        return await self.adapter.call('brief',self.binding,self.prepared,1)

    async def post(self,brief,response=None,**changes):
        self.replies.append(deepcopy(POST if response is None else response))
        return await self.adapter.call('post',changes.pop('binding',self.binding),
            changes.pop('prepared',self.prepared),1,brief=brief,image=changes.pop('image',self.image),**changes)

    def worker_lease(self, stage):
        post_image = (self.image.binding, self.image.artifact) if stage == 'post' else None
        return StageLease(self.binding, stage, uuid4(), uuid4(), datetime.now(timezone.utc) + timedelta(seconds=5),
                          deepcopy(self.prepared), None, post_image)

    def mock_worker(self, stages, producer):
        repository = AsyncMock()
        repository.claim_stage.side_effect = [*stages, None]
        repository.claim.return_value = None
        repository.authorize_stage.return_value = True
        return ExecutionWorker(repository, producer, AsyncMock()), repository

    async def worker_post(self, lease, body, remaining, brief):
        binding, artifact = lease.post_image
        image = replace(self.image, binding=binding, artifact=artifact, body=body)
        return await self.adapter.call('post', lease.binding, lease.prepared_input, remaining, brief=brief, image=image)

    def test_official_wheel_assembly_rejects_missing_or_incompatible_packages(self):
        for package_version, brief_version in ((None, None), ('0.2.0', 'v6z6'), ('0.1.0', 'v6z5')):
            with self.subTest(package=package_version, brief=brief_version):
                package = None if package_version is None else SimpleNamespace(
                    VERSION=package_version, BRIEF_VERSION=brief_version,
                    validate_request=self.rules.request, validate_response=self.rules.response,
                    post_limits=self.rules.limits,
                )
                with patch.dict(sys.modules, {'quokka_llm_contracts': package}):
                    with self.assertRaises(ExecutionError) as caught:
                        LLMAdStages.from_official_wheel(
                            self.http, credentials=self.credentials, verify_image=self.rules.image
                        )
                self.assertEqual(caught.exception.code, 'LLM_CONTRACT_REQUIRED')
        self.credentials.assert_not_awaited()
        self.assertEqual(self.received, [])

    def use_official_wheel(self):
        self.adapter = LLMAdStages.from_official_wheel(
            self.http, credentials=self.credentials, verify_image=self.rules.image
        )
        cases = wheel_vectors('validate_response')
        brief, post = (
            next(case for case in cases
                 if case['stage'] == stage and case['expected'] and not case['response']['issues'])
            for stage in ('brief', 'post')
        )
        self.prepared = deepcopy(brief['request'])
        self.image = replace(self.image, engine=deepcopy(post['request']['engine']))
        return deepcopy(brief['response']), deepcopy(post['response'])

    @unittest.skipUnless(OFFICIAL_WHEEL_AVAILABLE, 'The opt-in v6z6 wheel is not installed')
    def test_official_wheel_matches_all_released_vectors(self):
        import quokka_llm_contracts as package

        self.use_official_wheel()
        functions = (
            ('validate_request', package.explain_request, ('stage', 'payload')),
            ('validate_response', package.explain_response, ('stage', 'request', 'response')),
            ('post_limits', package.explain_post_limits, ('request', 'response')),
        )
        total = 0
        for name, explain, keys in functions:
            validate = getattr(self.adapter.contracts, name)
            self.assertIs(validate, getattr(package, name))
            for case in wheel_vectors(name):
                with self.subTest(function=name, name=case['name']):
                    args = [case[key] for key in keys]
                    self.assertIs(validate(*args), case['expected'])
                    self.assertEqual(explain(*args), case['codes'])
                total += 1
        self.assertEqual(total, 85)

    @unittest.skipUnless(OFFICIAL_WHEEL_AVAILABLE, 'The opt-in v6z6 wheel is not installed')
    async def test_official_wheel_handles_brief_and_post_through_mock_worker(self):
        brief_response, post_response = self.use_official_wheel()
        self.replies.extend((brief_response, post_response))
        saved = {}

        async def save(lease, result):
            self.assertEqual(result.binding, lease.binding)
            saved[lease.stage] = result

        async def brief(lease, remaining):
            return await self.adapter.call('brief', lease.binding, lease.prepared_input, remaining)

        async def image(lease, remaining):
            self.assertEqual(saved['brief'].response, brief_response)
            return StageResult(lease.binding, 'image', lease.operation_id, {'accepted': True})

        async def post(lease, body, remaining):
            return await self.worker_post(lease, body, remaining, saved['brief'])

        producer = SimpleNamespace(
            brief=brief, submit_image=image, fetch=AsyncMock(return_value=(FINAL, 'image/png')), post=post
        )
        worker, repository = self.mock_worker(
            [self.worker_lease(stage) for stage in ('brief', 'image', 'post')], producer
        )
        repository.finish_stage.side_effect = save
        for _ in range(3):
            self.assertTrue(await worker.run_once())
        self.assertFalse(await worker.run_once())

        self.assertEqual([request.url.path for request in self.received], ['/brief', '/post'])
        self.assertEqual(json.loads(self.received[-1].content)['brief'], brief_response['brief'])
        self.assertEqual(saved['post'].response, post_response)
        self.assertEqual(saved['post'].sns_binding, self.image.binding)
        self.assertTrue(saved['post'].decision.required_checks_passed)
        self.assertFalse(saved['post'].held)

    @unittest.skipUnless(OFFICIAL_WHEEL_AVAILABLE, 'The opt-in v6z6 wheel is not installed')
    async def test_official_wheel_rejects_wrong_facts_and_holds_hard_limit_failures(self):
        brief_response, post_response = self.use_official_wheel()
        different_place = deepcopy(brief_response)
        different_place['brief']['today']['place'] = '다른 장소'
        with self.assertRaises(ExecutionError) as invalid_facts:
            await self.brief(different_place)
        self.assertEqual(invalid_facts.exception.code, 'INVALID_LLM_RESULT')
        brief = await self.brief(brief_response)

        oversize_engine = replace(self.image, engine={**self.image.engine, 'sns_copy': '가' * 51})
        with self.assertRaises(ExecutionError) as invalid_request:
            await self.adapter.call('post', self.binding, self.prepared, 1, brief=brief, image=oversize_engine)
        self.assertEqual(invalid_request.exception.code, 'LLM_INPUT_REJECTED')
        self.assertEqual([request.url.path for request in self.received], ['/brief', '/brief'])

        post_response['short_post'] = '가' * 81
        result = await self.post(brief, post_response)
        self.assertTrue(result.held)
        self.assertFalse(result.decision.required_checks_passed)
        self.assertEqual(result.response, post_response)

    async def test_mock_worker_passes_v6z6_brief_through_image_fixture_to_post(self):
        held_issue = {'field': 'image', 'code': 'IMAGE_UNSUPPORTED_CLAIM', 'message': 'synthetic issue'}
        for issues in ([], [held_issue]):
            with self.subTest(held=bool(issues)):
                self.received.clear()
                post_response = {**deepcopy(POST), 'issues': issues}
                self.replies.extend((deepcopy(BRIEF), post_response))
                saved = {}

                async def save(lease, result):
                    self.assertEqual((result.binding, result.stage), (lease.binding, lease.stage))
                    saved[lease.stage] = result

                async def brief(lease, remaining):
                    return await self.adapter.call('brief', lease.binding, lease.prepared_input, remaining)

                async def image(lease, remaining):
                    self.assertEqual(saved['brief'].response, BRIEF)
                    return StageResult(lease.binding, 'image', lease.operation_id, {'accepted': True})

                async def post(lease, body, remaining):
                    self.assertEqual(saved['image'].response, {'accepted': True})
                    return await self.worker_post(lease, body, remaining, saved['brief'])

                source = AsyncMock(return_value=(FINAL, 'image/png'))
                producer = SimpleNamespace(brief=brief, submit_image=image, fetch=source, post=post)
                worker, repository = self.mock_worker([self.worker_lease(stage) for stage in ('brief', 'image', 'post')],
                                                      producer)
                repository.finish_stage.side_effect = save

                self.assertTrue(await worker.run_once())
                self.assertTrue(await worker.run_once())
                self.assertTrue(await worker.run_once())
                self.assertFalse(await worker.run_once())

                self.assertEqual(list(saved), ['brief', 'image', 'post'])
                self.assertEqual([request.url.path for request in self.received], ['/brief', '/post'])
                self.assertEqual(json.loads(self.received[-1].content)['brief'], BRIEF['brief'])
                self.assertEqual(saved['post'].response, post_response)
                self.assertEqual(saved['post'].sns_binding, self.image.binding)
                self.assertEqual(saved['post'].artifact_sha256, self.image.artifact.sha256)
                self.assertEqual(saved['post'].held, bool(issues))
                source.assert_awaited_once()
                repository.stage_uncertain.assert_not_awaited()

    async def test_mock_worker_marks_lost_post_reply_unknown_and_does_not_send_again(self):
        brief = await self.brief()
        self.received.clear()

        async def lost_reply(request):
            raise httpx.ReadTimeout('synthetic lost response')

        async def post(lease, body, remaining):
            return await self.worker_post(lease, body, remaining, brief)

        self.handler = lost_reply
        lease = self.worker_lease('post')
        producer = SimpleNamespace(fetch=AsyncMock(return_value=(FINAL, 'image/png')), post=post)
        worker, repository = self.mock_worker([lease], producer)
        with self.assertRaises(ExecutionError) as error:
            await worker.run_once()
        self.assertEqual(error.exception.code, 'EXECUTION_NEEDS_RECONCILIATION')
        self.assertFalse(await worker.run_once())
        self.assertEqual([request.url.path for request in self.received], ['/post'])
        repository.stage_uncertain.assert_awaited_once_with(lease)
        repository.finish_stage.assert_not_awaited()

    async def test_legacy_repository_refuses_v6z6_envelopes_before_sql(self):
        brief = await self.brief()
        post = await self.post(brief)
        pool = AsyncMock()
        repository = ExecutionRepository(pool)
        for result in (brief, post):
            with self.subTest(stage=result.stage):
                lease = self.worker_lease(result.stage)
                with self.assertRaises(ExecutionError) as error:
                    await repository.finish_stage(lease, result)
                self.assertEqual(error.exception.code, 'MISBOUND_STAGE_RESULT')

                legacy = StageResult(lease.binding, lease.stage, lease.operation_id, result.response)
                with self.assertRaises(ExecutionError) as error:
                    await repository.finish_stage(lease, legacy)
                self.assertEqual(error.exception.code, 'INVALID_LLM_RESULT')
        pool.acquire.assert_not_called()

    async def test_brief_has_no_image_and_post_keeps_entire_brief_engine_and_meta(self):
        brief=await self.brief()
        result=await self.post(brief)
        first,second=[json.loads(r.content) for r in self.received]
        self.assertEqual(set(first),{'store','today'})
        self.assertEqual(first['store']['intro'],'Synthetic intro')
        self.assertEqual(set(second),{'store','today','brief','engine','image'})
        self.assertNotIn('intro',second['store'])
        self.assertEqual(second['brief'],BRIEF['brief'])
        self.assertEqual(second['engine'],self.image.engine)
        self.assertEqual(result.response,POST)
        self.assertEqual(brief.response,BRIEF)
        self.assertEqual(result.sns_binding,BINDING)
        self.assertEqual(result.artifact_sha256,self.image.artifact.sha256)
        self.assertFalse(result.held)
        self.assertEqual(len(self.rules.images),1)
        self.assertNotIn('Synthetic',repr(result))
        owned=result.response;owned['meta'][0]['future'].clear()
        self.assertEqual(result.response,POST)
        self.assertTrue(all(r.headers['authorization'].startswith('Bearer ') for r in self.received))

    async def test_brief_issues_hold_and_prevent_post_before_credentials_or_http(self):
        brief=await self.brief({**BRIEF,'issues':[dict(field='product',code='TOO_LONG',message='original')]})
        self.assertTrue(brief.held)
        with self.assertRaises(ExecutionError) as caught:await self.post(brief)
        self.assertEqual(caught.exception.code,'LLM_INPUT_REJECTED')
        self.assertEqual(len(self.received),1)
        self.assertEqual(self.credentials.await_count,1)

    async def test_post_warnings_are_preserved_and_do_not_grant_approval(self):
        brief=await self.brief()
        response={**POST,'issues':[dict(field='hashtags',code='HASHTAG_TOO_FEW',message='original warning')]}
        result=await self.post(brief,response)
        self.assertFalse(result.held)
        self.assertEqual(result.decision.warnings,(('hashtags','HASHTAG_TOO_FEW'),))
        self.assertEqual(result.response,response)
        self.assertFalse(hasattr(result,'publish_eligible'))

    async def test_post_fact_unknown_and_mixed_issues_hold(self):
        brief=await self.brief()
        for field,code in [('post','FACT_CHECK_FAILED'),('landing_intro','FACT_UNCHECKED'),
                ('image','IMAGE_UNSUPPORTED_CLAIM'),('post','UNRECOGNIZED'),('short_post','EMOJI_MAX')]:
            with self.subTest(code=code):
                result=await self.post(brief,{**POST,'issues':[dict(field=field,code=code,message='original')]})
                self.assertTrue(result.held)

    async def test_hard_limits_fail_even_with_no_issues_or_only_warnings(self):
        brief=await self.brief();self.rules.limits_pass=False
        result=await self.post(brief)
        self.assertTrue(result.held)
        self.assertFalse(result.decision.required_checks_passed)
        self.assertEqual(result.response['issues'],[])

    async def test_wrong_revision_snapshot_or_source_image_never_reaches_http(self):
        brief=await self.brief()
        other=deepcopy(self.prepared);other['today']['place']='Different'
        for change in [dict(binding=replace(self.binding,revision=2)),dict(prepared=other),
                dict(image=replace(self.image,binding=replace(BINDING,attempt=2,revision=2))),
                dict(image=replace(self.image,binding=replace(BINDING,channel='landing'))),
                dict(image=replace(self.image,body=FINAL+b'tamper')),
                dict(image=replace(self.image,artifact=replace(self.image.artifact,sha256='f'*64))),
                dict(image=replace(self.image,engine={'sns_copy':'x'*51,'sns_concept':'actual'}))]:
            with self.subTest(change=list(change)):
                with self.assertRaises(ExecutionError) as caught:await self.post(brief,**change)
                self.assertEqual(caught.exception.code,'LLM_INPUT_REJECTED')
        self.assertEqual(len(self.received),1)

    async def test_private_fields_and_unsupported_stage_are_rejected_before_token(self):
        for change in [dict(business_number='never send'),dict(photo={'data':'private'}),dict(source_token='private')]:
            with self.subTest(change=change),self.assertRaises(ExecutionError):
                await self.adapter.call('brief',self.binding,{**self.prepared,**change},1)
        with self.assertRaises(ExecutionError):await self.adapter.call('generate',self.binding,self.prepared,1)
        self.credentials.assert_not_awaited();self.assertEqual(self.received,[])

    async def test_rejects_wrong_version_normalization_and_bad_meta(self):
        for response in [{**BRIEF,'brief':{**BRIEF['brief'],'brief_version':'v6w'}},
                {**BRIEF,'meta':{**META,'elapsed_seconds':True}},
                {**BRIEF,'meta':{**META,'input_tokens':True}},
                {**BRIEF,'meta':[]},{**BRIEF,'content':BRIEF['brief'],'brief':None}]:
            with self.subTest(response=response),self.assertRaises(ExecutionError) as caught:
                await self.brief(response)
            self.assertEqual(caught.exception.code,'INVALID_LLM_RESULT')

    async def test_post_requires_exact_current_three_call_order(self):
        brief=await self.brief()
        for meta in [META,POST['meta'][:2],list(reversed(POST['meta']))]:
            with self.subTest(meta=meta),self.assertRaises(ExecutionError) as caught:
                await self.post(brief,{**POST,'meta':meta})
            self.assertEqual(caught.exception.code,'INVALID_LLM_RESULT')

    async def test_async_or_non_strict_callbacks_cannot_bypass_contract(self):
        async def invalid(*args):return True
        with self.assertRaises(ExecutionError):replace(self.rules.contracts(),validate_request=invalid)
        self.adapter=LLMAdStages(self.http,replace(self.rules.contracts(),validate_request=lambda *args:1),credentials=self.credentials)
        with self.assertRaises(ExecutionError):await self.adapter.call('brief',self.binding,self.prepared,1)
        self.assertEqual(self.received,[])

    async def test_image_requires_actual_validator_strict_success(self):
        brief=await self.brief()
        self.adapter=LLMAdStages(self.http,replace(self.rules.contracts(),verify_image=lambda *args:None),credentials=self.credentials)
        with self.assertRaises(ExecutionError):await self.post(brief)
        self.assertEqual(len(self.received),1)

    async def test_owned_request_and_result_ignore_callback_and_caller_mutation(self):
        async def token_provider(stage,left):
            self.prepared['store']['name']='Caller changed after await'
            return credential()
        original=deepcopy(self.prepared)
        self.adapter=LLMAdStages(self.http,self.rules.contracts(),credentials=token_provider)
        result=await self.brief()
        self.assertEqual(json.loads(self.received[0].content),original)
        self.assertEqual(result.response,BRIEF)

    async def test_credential_failure_is_safe_and_has_no_http(self):
        self.credentials.side_effect=RuntimeError('private credential text')
        with self.assertRaises(ExecutionError) as caught:await self.brief()
        self.assertEqual(caught.exception.code,'LLM_AUTH_UNAVAILABLE')
        self.assertNotIn('private',str(caught.exception));self.assertEqual(self.received,[])

    async def test_credential_time_is_inside_total_budget(self):
        async def slow(*args):await asyncio.sleep(.1);return credential()
        adapter=LLMAdStages(self.http,self.rules.contracts(),credentials=slow)
        with self.assertRaises(ServiceHTTPError) as caught:
            await adapter.call('brief',self.binding,self.prepared,.01)
        self.assertEqual(caught.exception.request_state,'not_sent')
        self.assertEqual(self.received,[])

    async def test_stage_timeout_respects_endpoint_limit_and_shorter_caller_or_http_budget(self):
        brief = await self.brief()
        cases = (
            ('brief', 300, 240, 90),
            ('post', 300, 240, 200),
            ('post', 35, 240, 35),
            ('brief', 300, 45, 45),
        )
        for stage, remaining, http_timeout, expected in cases:
            with self.subTest(stage=stage, remaining=remaining, http_timeout=http_timeout):
                self.replies.append(deepcopy(BRIEF if stage == 'brief' else POST))
                inputs = {} if stage == 'brief' else {'brief': brief, 'image': self.image}
                with (
                    patch.object(self.http, 'settings', replace(self.http.settings, timeout_seconds=http_timeout)),
                    patch('app.services.llm_ad_stages.asyncio.timeout', wraps=asyncio.timeout) as timeout,
                ):
                    await self.adapter.call(stage, self.binding, self.prepared, remaining, **inputs)
                self.assertEqual(timeout.call_args_list[0].args, (expected,))
                self.assertLessEqual(self.received[-1].extensions['timeout']['read'], expected)

    async def test_http_timeout_does_not_retry_or_claim_remote_termination(self):
        brief = await self.brief()

        async def slow(request):
            await asyncio.sleep(.25)
            return httpx.Response(200, json=BRIEF)

        self.handler = slow
        for stage, inputs in (('brief', {}), ('post', {'brief': brief, 'image': self.image})):
            with self.subTest(stage=stage):
                self.received.clear()
                with self.assertRaises(ServiceHTTPError) as caught:
                    await self.adapter.call(stage, self.binding, self.prepared, .1, **inputs)
                self.assertEqual(caught.exception.request_state, 'unknown')
                self.assertEqual([request.url.path for request in self.received], ['/' + stage])

    async def test_late_synchronous_validation_cannot_return_success(self):
        loop = asyncio.get_running_loop()
        loop_time = loop.time
        validation_elapsed = 0

        def slow(*args):
            nonlocal validation_elapsed
            validation_elapsed = 10
            return True

        adapter = LLMAdStages(self.http, replace(self.rules.contracts(), validate_response=slow),
                              credentials=self.credentials)
        self.replies.append(deepcopy(BRIEF))
        with patch.object(loop, 'time', new=lambda: loop_time() + validation_elapsed):
            with self.assertRaises(ServiceHTTPError) as caught:
                await adapter.call('brief', self.binding, self.prepared, 5)
        self.assertEqual(caught.exception.request_state,'response_received')

    async def test_cancellation_propagates_without_http_or_retry(self):
        entered=asyncio.Event()
        async def pending(*args):entered.set();await asyncio.Future()
        adapter=LLMAdStages(self.http,self.rules.contracts(),credentials=pending)
        task=asyncio.create_task(adapter.call('brief',self.binding,self.prepared,1))
        await entered.wait();task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(self.received,[])

    async def test_new_error_paths_are_sanitized_and_provider_messages_not_exposed(self):
        brief=await self.brief()
        value={'error':{'code':'INVALID_REQUEST','message':'SECRET upstream message','fields':[
            'brief.product','brief.owner_notes[0].text','engine.sns_copy','image.data','today.place',
            'brief.https://private.invalid/?token=secret','brief.owner_notes[999999].text',
            'brief.product','photo','appeal','experience.when','store.intro']}}
        async def error(request):return httpx.Response(400,json=value)
        self.handler=error
        with self.assertRaises(LLMClientError) as caught:await self.post(brief)
        self.assertEqual(caught.exception.fields,('brief.product','brief.owner_notes[0].text','engine.sns_copy','image.data','today.place'))
        self.assertNotIn('SECRET',str(caught.exception))

    async def test_provider_error_statuses_use_existing_failure_mapping_without_retry(self):
        for status,code,kind in [(500,'GENERATION_REFUSED','refused'),(500,'INTERNAL_ERROR','remote_error'),(503,'SERVICE_UNAVAILABLE','unavailable')]:
            async def error(request):return httpx.Response(status,json={'error':{'code':code,'message':'private','fields':[]}})
            self.handler=error
            with self.subTest(status=status,code=code),self.assertRaises(LLMClientError) as caught:
                await self.adapter.call('brief',self.binding,self.prepared,1)
            self.assertEqual(caught.exception.kind,kind)
        self.assertEqual(len(self.received),3)

    async def test_confirmed_401_in_post_holds_without_replaying_the_stage(self):
        brief = await self.brief()
        lease = self.worker_lease('post')
        producer = SimpleNamespace(fetch=AsyncMock(return_value=(FINAL, 'image/png')),
                                   post=lambda value, body, remaining: self.worker_post(value, body, remaining, brief))
        worker, repository = self.mock_worker([lease], producer)

        async def rejected(request):
            return httpx.Response(401, json={'error': {
                'code': 'UNAUTHORIZED', 'message': 'private message', 'fields': [],
            }})

        self.handler = rejected
        with self.assertRaises(ExecutionError) as caught:
            await worker.run_once()
        self.assertEqual(caught.exception.code, 'LLM_AUTH_REJECTED')
        self.assertNotIn('private message', str(caught.exception))
        self.assertFalse(await worker.run_once())
        self.assertEqual([request.url.path for request in self.received], ['/brief', '/post'])
        repository.hold_stage.assert_awaited_once_with(lease, None)
        repository.stage_uncertain.assert_not_awaited()
        repository.finish_stage.assert_not_awaited()

    async def test_non_llm_401_keeps_the_worker_outcome_unknown(self):
        lease = self.worker_lease('brief')
        producer = SimpleNamespace(brief=lambda value, remaining: self.adapter.call(
            'brief', value.binding, value.prepared_input, remaining,
        ))
        worker, repository = self.mock_worker([lease], producer)

        async def rejected(request):
            return httpx.Response(401, text='Proxy authentication required')

        self.handler = rejected
        with self.assertRaises(ExecutionError) as caught:
            await worker.run_once()
        self.assertEqual(caught.exception.code, 'EXECUTION_NEEDS_RECONCILIATION')
        self.assertFalse(await worker.run_once())
        self.assertEqual([request.url.path for request in self.received], ['/brief'])
        repository.hold_stage.assert_not_awaited()
        repository.stage_uncertain.assert_awaited_once_with(lease)
