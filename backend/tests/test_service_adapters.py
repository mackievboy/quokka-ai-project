"""Synthetic private-service integration. No .env, real schemas, DB, or models.

The injected fake validators exercise Backend wiring, not producer-owned
grapheme rules or raster decoders. Those require approved producer packages.
"""
import asyncio
import base64
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import ssl
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx

from app.services.ad_execution import (Binding, EnginePin, ExecutionError, Lease, StageLease,
                                       image_artifacts, prepare_input, snapshot_hash)
from app.services.execution_producer import ExecutionProducer, ImageValidation, PreparedExecution
from app.services.image_client import ImageAccess, ImageClient, ImageRoute
from app.services.llm_client import LLMClientError
from app.services.llm_stages import LLMContracts, LLMStages
from app.services.pipeline import ExecutionWorker
from app.services.service_http import (ServiceCredential, ServiceHTTP, ServiceHTTPError,
                                       ServiceHTTPSettings, json_bytes)

NOW = datetime.now(timezone.utc)
PHOTO = b'\x89PNG\r\n\x1a\nsynthetic-original'
FINAL = b'\x89PNG\r\n\x1a\nsynthetic-final'
SHA = hashlib.sha256(PHOTO).hexdigest()
ENGINE = EnginePin('X-024-art1-rc1', 'a'*64)
BINDING = Binding(UUID(int=1), UUID(int=2), 1, 'sns', 1, UUID(int=3), 'b'*64,
                  UUID(int=4), SHA, UUID(int=5), 1, ENGINE)
SNAPSHOT = {'schema_version': 1, 'store': {'id':str(BINDING.store_id), 'name':'Synthetic',
    'category_code':'food', 'category_name':'Food'},
    'menus':[{'id':str(UUID(int=6)), 'name':'Meal', 'price':0, 'currency':'KRW', 'is_sold_out':False}],
    'featured_menu_id':str(UUID(int=6)), 'session':{'id':str(UUID(int=7)),
        'start_at':'2026-12-12T08:00:00Z', 'end_at':'2026-12-12T12:00:00Z',
        'region_code':None, 'place_name':'Synthetic place', 'latitude':None, 'longitude':None},
    'mood':None, 'promotion':None}
BINDING = replace(BINDING, snapshot_sha256=snapshot_hash(SNAPSHOT))
BRIEF = {'content':{'keep':['shape'], 'visual':['color'], 'appeal':'Synthetic appeal',
    'experience':{'when':['lunch'], 'who':['friends'], 'feeling':['hungry']}, 'mood':'none'}, 'issues':[]}
POST = {'content':{'image_read':{'lettering':[], 'scene':'Food', 'message':'Meal', 'fact_check':[]},
    'instagram_caption':'Synthetic caption', 'landing_intro':'Synthetic introduction',
    'hashtags':['#synthetic']}, 'issues':[]}
META = {'model':'synthetic', 'elapsed_seconds':0.1, 'input_tokens':1, 'output_tokens':2}
TOKEN = 'SYNTHETIC_SERVICE_TOKEN'


def settings(origin='https://image.example.invalid', **overrides):
    return ServiceHTTPSettings(**{'base_url':origin, 'timeout_seconds':5, 'connect_seconds':1,
        'max_request_bytes':8*1024*1024, 'max_response_bytes':1024*1024, 'max_connections':2, **overrides})


def credential():
    return ServiceCredential(TOKEN, datetime.now(timezone.utc)+timedelta(minutes=5))


def context():
    submission = {'job':{'product':'Meal', 'facts':'Synthetic fixture', 'year':2026, 'state':'ready',
                         'business':{'place':'Synthetic place'}, 'design_brief':deepcopy(BRIEF['content'])},
                  'photo_base64':base64.b64encode(PHOTO).decode(), 'photo_sha256':SHA}
    return PreparedExecution(
        record={'id':str(BINDING.job_id), 'store_id':str(BINDING.store_id), 'input_snapshot':deepcopy(SNAPSHOT)},
        photo_asset={'id':str(BINDING.source_asset_id), 'store_id':str(BINDING.store_id), 'sha256':SHA,
                     'content_type':'image/png', 'byte_length':len(PHOTO), 'width':2, 'height':2},
        photo_bytes=PHOTO, can_generate=True, submission=submission,
        submission_sha256=hashlib.sha256(json_bytes(submission, 8*1024*1024, sort_keys=True)).hexdigest(),
        validated_brief={**deepcopy(BRIEF), 'source_sha256':SHA,
                         'input_snapshot_sha256':BINDING.snapshot_sha256}, expected_attempts={'sns':1, 'landing':1})


class FakeImageRules:
    """Mock package API with #68 function signatures; never a production validator."""
    def __init__(self):
        self.proofs, self.decoded, self.expectations = [], [], []

    def bind(self, owner_job, *, photo_asset, submission, job_id, revision, parent,
             validated_brief, allow_archive_fixture):
        self.proofs.append(deepcopy(validated_brief))
        legacy = hashlib.sha256(json.dumps(owner_job['input_snapshot'], ensure_ascii=False,
                                           sort_keys=True, allow_nan=False).encode()).hexdigest()
        assert validated_brief['input_snapshot_sha256'] == legacy
        return SimpleNamespace(backend_store_id=owner_job['store_id'], backend_job_id=owner_job['id'],
            photo_asset_id=photo_asset['id'], source_sha256=submission['photo_sha256'],
            image_job_id=job_id, image_revision=revision, image_parent_job_id=parent,
            input_snapshot_sha256=legacy, owner_sha256=hashlib.sha256(json.dumps(submission['job'],
                ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest())

    def receipt(self, dispatch, status, expected):
        self.expectations.append(deepcopy(expected))
        assert status['job_id'] == dispatch.image_job_id
        assert status['source_sha256'] == dispatch.source_sha256
        assert status['owner_sha256'] == dispatch.owner_sha256
        assert status['revision'] == dispatch.image_revision
        assert status['parent_job_id'] == dispatch.image_parent_job_id
        assert all(status['channels'][k]['attempt'] == expected[k] for k in ('sns', 'landing'))
        return {'assets':deepcopy(status['assets']), 'channels':deepcopy(status['channels'])}

    def verify(self, asset, body, *, content_type, content_length):
        assert asset['sha256'] == hashlib.sha256(body).hexdigest()
        assert asset['byte_length'] == content_length == len(body)
        assert asset['content_type'] == content_type
        self.decoded.append(asset['sha256'])

    def ready(self, binding, response, route):
        assert response == {'mode':route.mode, 'engine_version':route.engine.version,
                            'package_sha256':route.engine.package_sha256}


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests, self.llm_requests, self.validated_requests = [], [], []
        self.source = context()
        self.rules = FakeImageRules()
        self.mode = 'live'
        self.sns_state, self.sns_attempt, self.sns_retry_safe = 'rendered', 1, False
        self.post_lost = False
        self.asset_body = FINAL
        self.ready_bad = False
        self.image_http = await ServiceHTTP(settings(), transport=httpx.MockTransport(self.image_handler)).__aenter__()
        self.llm_http = await ServiceHTTP(settings('https://llm.example.invalid/llm'),
                                          transport=httpx.MockTransport(self.llm_handler)).__aenter__()
        self.addAsyncCleanup(self.image_http.__aexit__)
        self.addAsyncCleanup(self.llm_http.__aexit__)
        self.route = ImageRoute(BINDING.store_id, 'lab', ENGINE, self.mode, 1024*1024)
        self.access = ImageAccess(BINDING.store_id, 'lab', credential())
        self.get_access = AsyncMock(side_effect=lambda *args: self.access)
        self.image = ImageClient(self.image_http, self.route, self.get_access, self.rules.ready)
        self.contracts = LLMContracts(self.validate_request, lambda stage, value: value)
        self.llm = LLMStages(self.llm_http, self.contracts)
        self.resolve = AsyncMock(side_effect=lambda *args, **kwargs: self.source)
        self.producer = ExecutionProducer(self.llm, self.image, self.resolve,
            ImageValidation(self.rules.bind, self.rules.receipt, self.rules.verify, True))

    def validate_request(self, stage, payload):
        self.validated_requests.append((stage, deepcopy(payload)))
        assert set(payload) == ({'store','today','photo'} if stage == 'brief' else
                                 {'store','today','image','appeal','experience'})

    def stage(self, name):
        return StageLease(BINDING.revision_binding(), name, uuid4(), uuid4(),
            datetime.now(timezone.utc)+timedelta(seconds=30), prepare_input(SNAPSHOT),
            None if name == 'brief' else deepcopy(BRIEF))

    def status(self):
        job = self.source.submission['job']
        owner_sha = hashlib.sha256(json.dumps(job, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()
        return {'job_id':str(BINDING.image_job_id), 'source_sha256':SHA, 'owner_sha256':owner_sha,
            'revision':1, 'parent_job_id':None, 'published':False,
            'channels':{'sns':{'status':self.sns_state, 'attempt':self.sns_attempt, 'retry_safe':self.sns_retry_safe},
                        'landing':{'status':'running', 'attempt':1, 'retry_safe':False}},
            'assets':{'final.png':{'content_type':'image/png','byte_length':len(FINAL),
                                  'sha256':hashlib.sha256(FINAL).hexdigest(), 'width':2, 'height':2}}}

    def image_handler(self, request):
        self.requests.append(request)
        if request.url.path == '/readyz':
            return httpx.Response(200, json={'mode':'wrong' if self.ready_bad else self.image.mode,
                'engine_version':ENGINE.version, 'package_sha256':ENGINE.package_sha256},
                headers={'set-cookie':'private=not-forwarded; Path=/'})
        if request.url.path.endswith('/assets/final.png'):
            return httpx.Response(200, content=self.asset_body, headers={'content-type':'image/png'})
        if request.method == 'POST':
            if request.url.path.endswith('/retry'):
                self.sns_attempt += 1
                self.sns_state = 'running'
            if self.post_lost:
                raise httpx.ReadTimeout('SYNTHETIC_PRIVATE_PROVIDER_DATA', request=request)
            return httpx.Response(202, json={'job_id':str(BINDING.image_job_id)})
        return httpx.Response(200, json=self.status())

    def llm_handler(self, request):
        self.llm_requests.append(request)
        value = BRIEF if request.url.path.endswith('/brief') else POST
        return httpx.Response(200, json={**deepcopy(value), 'meta':{**META, 'private':'excluded'}})

    async def test_brief_uses_original_bytes_and_only_llm_wire_fields(self):
        result = await self.producer.brief(self.stage('brief'), 4)
        self.assertEqual(result.validated_response(), (BRIEF, False))
        payload = json.loads(self.llm_requests[0].content)
        self.assertEqual(base64.b64decode(payload['photo']['data']), PHOTO)
        self.assertEqual(set(payload), {'store','today','photo'})
        self.assertEqual(str(self.llm_requests[0].url), 'https://llm.example.invalid/llm/brief')
        self.assertNotIn('authorization', self.llm_requests[0].headers)
        self.assertEqual(len(self.requests), 1)  # readyz only

    async def test_submit_then_read_same_persisted_id_and_legacy_copy_only(self):
        original = deepcopy(self.source.validated_brief)
        result = await self.producer.submit_image(self.stage('image'), 4)
        self.assertEqual(result.validated_response(), ({'accepted':True}, False))
        self.assertEqual([r.method for r in self.requests], ['GET','POST','GET'])
        self.assertTrue(all(str(BINDING.image_job_id) in r.url.path for r in self.requests[1:]))
        self.assertEqual(json.loads(self.requests[1].content), self.source.submission)
        self.assertEqual(self.source.validated_brief, original)
        self.assertNotEqual(self.rules.proofs[0]['input_snapshot_sha256'], original['input_snapshot_sha256'])

    async def test_lost_submit_reply_worker_unknown_then_restart_read_only(self):
        repo = AsyncMock()
        stage = self.stage('image')
        repo.claim_stage.return_value = stage
        repo.authorize_stage.return_value = True
        worker = ExecutionWorker(repo, self.producer, AsyncMock())
        self.post_lost = True
        with self.assertRaises(ExecutionError): await worker.run_once()
        repo.stage_uncertain.assert_awaited_once_with(stage)
        repo.finish_stage.assert_not_called()
        self.requests.clear()
        self.post_lost = False
        await self.producer.lookup_image(stage, 4)
        self.assertEqual([r.method for r in self.requests], ['GET','GET'])
        self.assertEqual(self.requests[-1].url.path.rsplit('/',1)[-1], str(BINDING.image_job_id))

    async def test_post_uses_final_sns_bytes_and_saved_brief(self):
        artifact = image_artifacts('sns', self.status()['assets'])[0]
        stage = replace(self.stage('post'), post_image=(BINDING, artifact))
        result = await self.producer.post(stage, FINAL, 4)
        self.assertEqual(result.validated_response(), (POST, False))
        payload = json.loads(self.llm_requests[0].content)
        self.assertEqual(base64.b64decode(payload['image']['data']), FINAL)
        self.assertEqual(payload['appeal'], BRIEF['content']['appeal'])
        self.assertEqual(set(payload), {'store','today','image','appeal','experience'})

    async def test_real_adapter_worker_sequence_brief_image_sns_storage_then_post(self):
        """Real HTTP adapters/worker with mock network, source and persistence."""
        artifact = image_artifacts('sns', self.status()['assets'])[0]
        until = datetime.now(timezone.utc)+timedelta(seconds=30)
        lease = Lease(BINDING, uuid4(), until, 10, 10, until)
        stages = [self.stage('brief'), self.stage('image'), None,
                  replace(self.stage('post'), post_image=(BINDING, artifact))]
        repo, storage = AsyncMock(), AsyncMock()
        repo.claim_stage.side_effect = stages
        repo.claim.return_value = lease
        repo.authorize_stage.return_value = True
        repo.may_store.return_value = True
        events = []
        async def finish(stage, result):
            projected, held = result.validated_response()
            self.assertFalse(held)
            events.append(stage.stage)
        async def complete(value, receipts): events.append('stored_sns')
        repo.finish_stage.side_effect = finish
        repo.complete.side_effect = complete
        storage.ensure.return_value = {'verified':True}
        worker = ExecutionWorker(repo, self.producer, storage)
        for _ in stages: self.assertTrue(await worker.run_once())
        self.assertEqual(events, ['brief','image','stored_sns','post'])
        self.assertEqual([r.url.path.rsplit('/',1)[-1] for r in self.llm_requests], ['brief','post'])
        self.assertEqual(len([r for r in self.requests if r.method == 'POST']), 1)
        storage.ensure.assert_awaited_once()
        repo.stage_uncertain.assert_not_called()
        repo.uncertain.assert_not_called()

    async def test_changed_saved_brief_and_false_decoder_never_send(self):
        wrong = deepcopy(BRIEF);wrong['content']['appeal'] = 'wrong revision'
        for stage in ('image','post'):
            value=replace(self.stage(stage),brief_response=wrong)
            if stage == 'post':
                value=replace(value,post_image=(BINDING,image_artifacts('sns',self.status()['assets'])[0]))
            with self.assertRaises(ExecutionError):
                if stage == 'image': await self.producer.submit_image(value,4)
                else: await self.producer.post(value,FINAL,4)
        self.producer.validation = replace(self.producer.validation,verify_bytes=lambda *args,**kwargs:False)
        with self.assertRaises(ExecutionError): await self.producer.brief(self.stage('brief'),4)
        self.assertEqual(self.requests,[])
        self.assertEqual(self.llm_requests,[])

    async def test_budget_includes_resolver_and_ready_credentials(self):
        async def blocked(*args,**kwargs): await asyncio.Event().wait()
        self.resolve.side_effect=blocked
        with self.assertRaises(TimeoutError): await self.producer.brief(self.stage('brief'),.02)
        self.assertEqual(self.requests,[])
        self.assertEqual(self.llm_requests,[])

    async def test_revocation_during_ready_blocks_paid_request(self):
        self.resolve.side_effect = [self.source, replace(self.source,can_generate=False)]
        with self.assertRaises(ExecutionError): await self.producer.brief(self.stage('brief'),4)
        self.assertEqual([r.method for r in self.requests],['GET'])
        self.assertEqual(self.llm_requests,[])

    async def test_multiple_store_routes_are_explicit_and_credentials_do_not_cross(self):
        second = replace(self.route,store_id=UUID(int=99),scope='other-lab')
        routes = {self.route.store_id:self.route,second.store_id:second}
        async def access(binding,purpose,remaining):
            return ImageAccess(binding.store_id,routes[binding.store_id].scope,credential())
        client = ImageClient(self.image_http,routes,access,self.rules.ready)
        bound = replace(BINDING.revision_binding(),store_id=second.store_id)
        await client.ready(bound,4)
        await client.status(bound,4)
        self.assertIn('/stores/other-lab/',self.requests[-1].url.path)
        with self.assertRaises(ExecutionError):
            await client.ready(replace(bound,store_id=UUID(int=100)),4)
        with self.assertRaises(ExecutionError):
            ImageClient(self.image_http,{**routes,UUID(int=100):replace(second,store_id=UUID(int=100),mode='archive')},access,self.rules.ready)

    async def test_issuer_exception_cannot_expose_secret(self):
        async def failed(*args): raise ValueError('SYNTHETIC_PRIVATE_SECRET')
        self.image.credentials=failed
        with self.assertRaises(ExecutionError) as caught: await self.image.ready(BINDING.revision_binding(),4)
        self.assertNotIn('SYNTHETIC_PRIVATE_SECRET',str(caught.exception))
        client=LLMStages(self.llm_http,self.contracts,credentials=failed)
        with self.assertRaises(ExecutionError) as caught:
            await client.call('brief',prepare_input(SNAPSHOT),PHOTO,'image/png',4)
        self.assertNotIn('SYNTHETIC_PRIVATE_SECRET',str(caught.exception))
        self.assertEqual(self.requests+self.llm_requests,[])

    async def test_cross_store_source_hash_changed_input_and_revocation_never_call(self):
        sources = [replace(self.source, can_generate=False),
            replace(self.source, photo_asset={**self.source.photo_asset,'store_id':str(UUID(int=99))}),
            replace(self.source, photo_bytes=PHOTO+b'changed')]
        for source in sources:
            self.source = source
            with self.assertRaises(ExecutionError): await self.producer.brief(self.stage('brief'), 4)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.llm_requests, [])

    async def test_unpersisted_submission_or_wrong_brief_never_submits(self):
        for source in (replace(self.source, submission_sha256='0'*64),
                       replace(self.source, validated_brief={**self.source.validated_brief,'source_sha256':'0'*64})):
            self.source = source
            with self.assertRaises(ExecutionError): await self.producer.submit_image(self.stage('image'), 4)
        self.assertEqual(self.requests, [])

    async def test_revision_edit_cannot_fall_back_to_new_generation_post(self):
        for stage in ('brief','image'):
            value=replace(self.stage(stage), binding=replace(BINDING.revision_binding(),image_revision=2),
                          image_parent_job_id=uuid4())
            with self.assertRaises(ExecutionError) as caught:
                if stage == 'brief': await self.producer.brief(value,4)
                else: await self.producer.submit_image(value,4)
            self.assertEqual(caught.exception.code,'IMAGE_REVISION_NOT_SUPPORTED')
        self.assertEqual(self.requests+self.llm_requests,[])

    async def test_wrong_scope_expired_token_engine_and_ready_pin_fail_closed(self):
        self.access = replace(self.access, scope='different')
        with self.assertRaises(ExecutionError): await self.producer.brief(self.stage('brief'), 4)
        self.assertEqual(self.requests, [])
        self.access = ImageAccess(BINDING.store_id, 'lab', ServiceCredential(TOKEN, NOW-timedelta(seconds=1)))
        with self.assertRaises(ExecutionError): await self.producer.brief(self.stage('brief'), 4)
        self.assertEqual(self.requests, [])
        self.access = ImageAccess(BINDING.store_id, 'lab', credential())
        self.ready_bad = True
        with self.assertRaises(ExecutionError): await self.producer.brief(self.stage('brief'), 4)
        self.assertEqual(self.llm_requests, [])
        with self.assertRaises(ExecutionError):
            await self.image.ready(replace(BINDING.revision_binding(), engine=EnginePin('wrong','a'*64)), 4)

    async def test_channel_observation_and_fetch_use_current_attempt_and_verified_bytes(self):
        observation = await self.producer.lookup_channel(BINDING, 4)
        self.assertEqual(observation.outcome, 'rendered')
        artifact = observation.artifacts[0]
        self.assertEqual(await self.producer.fetch(BINDING, artifact, 4), (FINAL, 'image/png'))
        self.assertTrue(self.rules.decoded)
        self.assertEqual(self.rules.expectations[-1], {'sns':1,'landing':1})
        self.assertTrue(all('cookie' not in r.headers for r in self.requests))
        self.assertTrue(all(r.headers['authorization'] == 'Bearer '+TOKEN for r in self.requests))

    async def test_stale_attempt_and_corrupt_artifact_do_not_regenerate(self):
        observation = await self.producer.lookup_channel(BINDING, 4)
        self.requests.clear()
        self.sns_attempt = 2
        with self.assertRaises(ExecutionError): await self.producer.fetch(BINDING, observation.artifacts[0], 4)
        self.assertTrue(all('/assets/' not in r.url.path for r in self.requests))
        self.sns_attempt = 1
        self.asset_body = b'x'*len(FINAL)
        with self.assertRaises(ExecutionError) as caught:
            await self.producer.fetch(BINDING, observation.artifacts[0], 4)
        self.assertEqual(caught.exception.code, 'ARTIFACT_INTEGRITY_MISMATCH')
        self.assertTrue(all(r.method == 'GET' for r in self.requests))

    async def test_safe_retry_is_explicit_same_job_previous_attempt_and_stable_retry_id(self):
        self.sns_state, self.sns_retry_safe = 'failed', True
        self.source = replace(self.source, expected_attempts={'sns':2,'landing':1})
        current = replace(BINDING, attempt=2, dispatch_id=uuid4())
        result = await self.producer.retry_channel(current, 4)
        posts = [r for r in self.requests if r.method == 'POST']
        self.assertEqual(len(posts), 1)
        self.assertEqual(json.loads(posts[0].content), {'previous_attempt':1,'retry_id':str(current.dispatch_id)})
        self.assertIn(str(BINDING.image_job_id), posts[0].url.path)
        self.assertEqual(result.outcome, 'unknown')

    async def test_unknown_and_unsafe_failure_never_retry(self):
        self.source = replace(self.source, expected_attempts={'sns':2,'landing':1})
        for state in ('interrupted', 'running', 'cancelled', 'failed'):
            self.sns_state = state
            self.requests.clear()
            with self.assertRaises(ExecutionError): await self.producer.retry_channel(replace(BINDING, attempt=2), 4)
            self.assertTrue(all(r.method == 'GET' for r in self.requests))

    async def test_archive_preflight_and_reads_without_llm_post_r2_or_operational_worker(self):
        self.image = ImageClient(self.image_http, replace(self.route,mode='archive'), self.get_access,self.rules.ready)
        self.producer.image = self.image
        self.source = replace(self.source, can_generate=False)
        result = await self.producer.preflight(BINDING.revision_binding(), 4)
        self.assertEqual(result['mode'], 'archive')
        observation = await self.producer.lookup_channel(BINDING, 4)
        await self.producer.fetch(BINDING, observation.artifacts[0], 4)
        for stage in ('brief', 'image', 'post'):
            with self.assertRaises(ExecutionError):
                method = {'brief':self.producer.brief,'image':self.producer.submit_image,'post':None}[stage]
                if method: await method(self.stage(stage), 4)
                else: await self.producer.post(self.stage(stage), FINAL, 4)
        with self.assertRaises(ExecutionError): ExecutionWorker(AsyncMock(), self.producer, AsyncMock())
        self.assertTrue(all(r.method == 'GET' for r in self.requests))
        self.assertEqual(self.llm_requests, [])

    async def test_llm_required_validator_rejection_cannot_send_and_does_not_mutate_wire(self):
        def reject(stage, value): raise ValueError('SYNTHETIC_PRIVATE_INPUT')
        self.llm.contracts = LLMContracts(reject, lambda stage,value:value)
        with self.assertRaises(ExecutionError) as caught:
            await self.llm.call('brief', prepare_input(SNAPSHOT), PHOTO, 'image/png', 4)
        self.assertNotIn('SYNTHETIC_PRIVATE_INPUT', str(caught.exception))
        self.assertEqual(self.llm_requests, [])
        def mutate(stage, value): value['today']['place'] = 'wrong'
        self.llm.contracts = LLMContracts(mutate, lambda stage,value:value)
        await self.llm.call('brief', prepare_input(SNAPSHOT), PHOTO, 'image/png', 4)
        self.assertEqual(json.loads(self.llm_requests[0].content)['today']['place'], 'Synthetic place')

    async def test_llm_wrong_mime_oversized_and_issue_brief_never_send(self):
        for body,mime in ((PHOTO,'image/jpeg'), (PHOTO+b'x'*(5*1024*1024),'image/png')):
            with self.assertRaises(ExecutionError):
                await self.llm.call('brief', prepare_input(SNAPSHOT), body, mime, 4)
        with self.assertRaises(ExecutionError):
            await self.llm.call('post', prepare_input(SNAPSHOT), FINAL, 'image/png', 4,
                brief={**BRIEF, 'issues':[{'field':'appeal','code':'held'}]})
        self.assertEqual(self.llm_requests, [])

    async def test_llm_known_errors_keep_safe_categories_without_retries(self):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(400, json={'error':{'code':'INVALID_REQUEST','message':'PRIVATE',
                'fields':['today.place','PRIVATE']}})
        async with ServiceHTTP(settings('https://llm.example.invalid'), transport=httpx.MockTransport(handler)) as http:
            client = LLMStages(http, self.contracts)
            with self.assertRaises(LLMClientError) as caught:
                await client.call('brief', prepare_input(SNAPSHOT), PHOTO, 'image/png', 4)
        self.assertEqual(caught.exception.kind, 'input_rejected')
        self.assertEqual(caught.exception.fields, ('today.place',))
        self.assertNotIn('PRIVATE', str(caught.exception))
        self.assertEqual(len(calls), 1)


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_redirect_cookie_status_and_expired_credentials(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(302, headers={'location':'https://wrong.invalid','set-cookie':'private=1'})
        async with ServiceHTTP(settings(), transport=httpx.MockTransport(handler)) as http:
            for _ in range(2):
                with self.assertRaises(ServiceHTTPError):
                    await http.request('POST','/brief',payload={},credential=credential(),remaining=1)
            with self.assertRaises(ServiceHTTPError):
                await http.request('GET','/readyz',remaining=1,
                    credential=ServiceCredential(TOKEN,NOW-timedelta(days=1)))
        self.assertEqual(len(requests), 2)
        self.assertTrue(all('cookie' not in r.headers for r in requests))

    async def test_json_integrity_size_encoding_and_raw_json_assets(self):
        for response in (httpx.Response(200, content=b'{"x":1,"x":2}',headers={'content-type':'application/json'}),
                         httpx.Response(200, content=b'{"x":NaN}',headers={'content-type':'application/json'}),
                         httpx.Response(200, content=b'x'*50,headers={'content-type':'application/json'}),
                         httpx.Response(200, stream=httpx.ByteStream(b'not-decoded'),
                            headers={'content-type':'application/json','content-encoding':'gzip'})):
            async with ServiceHTTP(settings(max_response_bytes=30), transport=httpx.MockTransport(lambda r:response)) as http:
                with self.assertRaises(ServiceHTTPError): await http.request('GET','/readyz',remaining=1)
        async with ServiceHTTP(settings(), transport=httpx.MockTransport(lambda r:httpx.Response(200,
                content=b'{"x":1}',headers={'content-type':'application/json'}))) as http:
            self.assertEqual(await http.request('GET','/asset.json',remaining=1,decode_json=False),b'{"x":1}')

    async def test_connection_and_lost_reply_categories(self):
        for error,state in ((httpx.ConnectError,'not_sent'), (httpx.ReadTimeout,'unknown')):
            def handler(request): raise error('SYNTHETIC_PRIVATE_TOKEN',request=request)
            async with ServiceHTTP(settings(),transport=httpx.MockTransport(handler)) as http:
                with self.assertRaises(ServiceHTTPError) as caught:
                    await http.request('POST','/brief',payload={},remaining=1)
            self.assertEqual(caught.exception.request_state,state)
            self.assertNotIn('SYNTHETIC_PRIVATE_TOKEN',str(caught.exception))

    async def test_timeout_and_cancel_close_response(self):
        for cancel in (True,False):
            started,closed = asyncio.Event(),asyncio.Event()
            class Stream(httpx.AsyncByteStream):
                async def __aiter__(self):
                    started.set()
                    await asyncio.Event().wait()
                    yield b''
                async def aclose(self): closed.set()
            async with ServiceHTTP(settings(),transport=httpx.MockTransport(lambda r:httpx.Response(200,
                    stream=Stream(),headers={'content-type':'application/json'}))) as http:
                task=asyncio.create_task(http.request('GET','/readyz',remaining=1 if cancel else .03))
                await started.wait()
                if cancel:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError): await task
                else:
                    with self.assertRaises(ServiceHTTPError): await task
                self.assertTrue(closed.is_set())

    async def test_no_private_http_logs(self):
        capture=[]
        class Handler(logging.Handler):
            def emit(self,record): capture.append(record.getMessage())
        logger=logging.getLogger('httpx');old=logger.level;handler=Handler()
        logger.setLevel(logging.DEBUG);logger.addHandler(handler)
        try:
            async with ServiceHTTP(settings(),transport=httpx.MockTransport(lambda r:httpx.Response(200,json={}))) as http:
                await http.request('GET','/private-job',remaining=1,credential=credential())
        finally:
            logger.removeHandler(handler);logger.setLevel(old)
        self.assertEqual(capture,[])

    async def test_credential_expiry_rechecked_before_transport(self):
        moments=iter([NOW,NOW+timedelta(seconds=10)])
        requests=[]
        def handler(r):
            requests.append(r)
            return httpx.Response(200,json={})
        async with ServiceHTTP(settings(),transport=httpx.MockTransport(handler),clock=lambda:next(moments)) as http:
            with self.assertRaises(ExecutionError):
                await http.request('POST','/brief',payload={},remaining=4,
                    credential=ServiceCredential(TOKEN,NOW+timedelta(seconds=5)))
        self.assertEqual(requests,[])

    async def test_invalid_configuration_tls_paths_and_required_contracts(self):
        for url in ('http://host.invalid','https://u:secret@host.invalid','https://host.invalid?key=secret',
                    'https://host.invalid/../other','https://host.invalid/%2fother','https://host.invalid\\other'):
            with self.assertRaises(ExecutionError): settings(url)
        insecure=ssl.create_default_context();insecure.check_hostname=False
        with self.assertRaises(ExecutionError): settings(tls_context=insecure)
        async with ServiceHTTP(settings(),transport=httpx.MockTransport(lambda r:httpx.Response(200,json={}))) as http:
            for path in ('//other.invalid','/../other','/secret?token=x','/bad%2fpath'):
                with self.assertRaises(ExecutionError): await http.request('GET',path,remaining=1)
        with self.assertRaises(ExecutionError): LLMContracts(None,None)
        with self.assertRaises(ExecutionError): ImageValidation(None,None,None,True)
        self.assertNotIn(TOKEN,repr(credential()))


if __name__ == '__main__':
    unittest.main()
