"""Fake transport/validators only. Actual producer-schema probe is separate."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services.ad_execution import Artifact, ExecutionError, prepare_input
from app.services.llm_ad_stages import LLMAdContracts, LLMAdStages, SNSPostImage
from app.services.llm_client import LLMClientError
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPError
from test_service_adapters import BINDING, FINAL, SNAPSHOT, credential, settings


META=dict(model='synthetic-private-model',elapsed_seconds=.1,input_tokens=10,output_tokens=5,
          prompt_version='original-version',future={'provenance':'keep exactly'})
BRIEF=dict(brief=dict(brief_version='v6z6',store={'name':'Synthetic','intro':'Synthetic intro'},
    product='Synthetic meal',how_to_eat=None,owner_notes=[],future={'source':'unchanged'}),issues=[],meta=META)
POST=dict(post='Synthetic caption',short_post='Synthetic short',landing_intro='Synthetic introduction',
    hashtags=['#synthetic'],issues=[],meta=[{**deepcopy(META),'step':step} for step in ('generate','edit','judge')])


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
