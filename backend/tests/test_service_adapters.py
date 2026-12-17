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
from app.services.llm_stages import LLMContracts, LLMStages, _stage_error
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


def pins(route):
    """Synthetic server's expected HTTP binding, independent of request echo."""
    return {'X-Image-Store-Id':str(route.store_id),
            'X-Image-Engine-Version':route.engine.version,
            'X-Image-Engine-Sha256':route.engine.package_sha256,
            'X-Image-Execution-Mode':'archive' if route.mode == 'archive' else 'personal-live'}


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
        assert response == {'status':'ready', 'mode':pins(route)['X-Image-Execution-Mode'], 'engine_version':route.engine.version,
                            'package_sha256':route.engine.package_sha256}


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    def test_stage_error_fields_preserve_legacy_paths_without_private_echo(self):
        fields=['photo','photo.data','photo.media_type','image','image.data','appeal',
            'experience','experience.when','experience.who[0]','today.place','photo.data',
            'SECRET/path?token=private','experience.who[999999]','hero_appeal']
        value={'error':{'code':'INVALID_REQUEST','message':'PRIVATE','fields':fields}}
        brief=_stage_error(value,400,'brief',1)
        post=_stage_error(value,400,'post',1)
        self.assertEqual(brief.fields,('photo','photo.data','photo.media_type','today.place'))
        self.assertEqual(post.fields,('image','image.data','appeal','experience','experience.when','experience.who[0]','today.place'))
        self.assertNotIn('PRIVATE',str(post))

    async def test_stage_400_http_preserves_image_and_experience_errors(self):
        def handler(request):
            return httpx.Response(400,json={'error':{'code':'INVALID_REQUEST','message':'PRIVATE',
                'fields':['image.data','appeal','experience.feeling','PRIVATE_TOKEN']}})
        async with ServiceHTTP(settings('https://llm.example.invalid'),transport=httpx.MockTransport(handler)) as http:
            client=LLMStages(http,self.contracts)
            with self.assertRaises(LLMClientError) as caught:
                await client.call('post',prepare_input(SNAPSHOT),FINAL,'image/png',4,brief=BRIEF)
        self.assertEqual(caught.exception.fields,('image.data','appeal','experience.feeling'))

    async def test_unagreed_new_brief_mapping_is_not_inferred(self):
        changed=deepcopy(BRIEF)
        changed['content'].pop('appeal')
        changed['content'].update(hero_appeal='new schema',visual_appeals=['new schema'])
        with self.assertRaises(ExecutionError):
            await self.llm.call('post',prepare_input(SNAPSHOT),FINAL,'image/png',4,brief=changed)
        self.assertEqual(self.llm_requests,[])

    async def test_generation_401_recognizes_only_the_llm_error_envelope(self):
        requests = []
        replies = [
            {'error': {'code': 'UNAUTHORIZED', 'message': 'private message', 'fields': []}},
            {'error': {'code': 'UNAUTHORIZED', 'message': 'private message', 'fields': []}},
            {'detail': 'gateway unauthorized'},
        ]

        def handler(request):
            requests.append(request)
            return httpx.Response(401, json=replies.pop(0))

        async with ServiceHTTP(settings('https://llm.example.invalid'),
                               transport=httpx.MockTransport(handler)) as http:
            client = LLMStages(http, self.contracts, credentials=AsyncMock(return_value=credential()))
            for stage in ('brief', 'post'):
                with self.subTest(stage=stage), self.assertRaises(ExecutionError) as caught:
                    await client.call(stage, prepare_input(SNAPSHOT), FINAL, 'image/png', 4, brief=BRIEF)
                self.assertEqual(caught.exception.code, 'LLM_AUTH_REJECTED')
                self.assertNotIn('private message', str(caught.exception))
            with self.assertRaises(ServiceHTTPError) as caught:
                await client.call('brief', prepare_input(SNAPSHOT), FINAL, 'image/png', 4)
            self.assertEqual(caught.exception.code, 'SERVICE_HTTP_REJECTED')
            self.assertEqual(caught.exception.status, 401)
            self.assertEqual(caught.exception.request_state, 'response_received')
        self.assertEqual([request.url.path for request in requests], ['/brief', '/post', '/brief'])
        self.assertTrue(all(request.headers['authorization'] == 'Bearer ' + TOKEN for request in requests))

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
        self.server_routes = {str(self.route.store_id):self.route}
        self.response_changes = {}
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
        route = self.server_routes.get(request.headers.get('x-image-store-id'))
        if (route is None or any(request.headers.get_list(k) != [v] for k,v in pins(route).items())
                or (request.url.path != '/readyz'
                    and not request.url.path.startswith(f'/stores/{route.scope}/'))):
            return httpx.Response(409, json={'error':'pin_mismatch'})

        def reply(code=200, *, body=None, content_type='application/json', value=None):
            response = (httpx.Response(code, content=body, headers={'content-type':content_type})
                        if body is not None else httpx.Response(code, json=value))
            response.headers.update(pins(route))
            for key, value in self.response_changes.get(request.url.path, {}).items():
                if value is None:
                    response.headers.pop(key, None)
                else:
                    response.headers[key] = value
            return response

        if request.url.path == '/readyz':
            response = reply(value={'status':'ready', 'mode':'wrong' if self.ready_bad else pins(route)['X-Image-Execution-Mode'],
                'engine_version':route.engine.version, 'package_sha256':route.engine.package_sha256})
            response.headers['set-cookie'] = 'private=not-forwarded; Path=/'
            return response
        if request.url.path.endswith('/assets/final.png'):
            return reply(body=self.asset_body, content_type='image/png')
        if request.method == 'POST':
            if request.url.path.endswith('/retry'):
                self.sns_attempt += 1
                self.sns_state = 'running'
            if self.post_lost:
                raise httpx.ReadTimeout('SYNTHETIC_PRIVATE_PROVIDER_DATA', request=request)
            return reply(202, value={'job_id':str(BINDING.image_job_id)})
        return reply(value=self.status())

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
        self.assertFalse(any(key.startswith('x-image-') for key in self.llm_requests[0].headers))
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
        self.server_routes[str(second.store_id)] = second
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

    async def test_image_operations_send_server_pins_and_keep_retry_identity(self):
        await self.producer.submit_image(self.stage('image'), 4)
        observation = await self.producer.lookup_channel(BINDING, 4)
        await self.producer.fetch(BINDING, observation.artifacts[0], 4)
        # Exercise only the low-level wire primitive; the Producer must never
        # reach it without a future agreed terminal-evidence validator.
        retry_id = uuid4()
        await self.image.retry(BINDING.revision_binding(), 'sns', 1, retry_id, 4)
        for request in self.requests:
            for key, value in pins(self.route).items():
                self.assertEqual(request.headers.get_list(key), [value])
        self.assertEqual(self.requests[-1].url.path,
            self.image.path(BINDING.revision_binding())+'/channels/sns/retry')
        self.assertEqual(json.loads(self.requests[-1].content),
            {'previous_attempt':1, 'retry_id':str(retry_id)})
        self.assertTrue(any('/assets/' in r.url.path for r in self.requests))

    async def test_server_rejects_missing_request_pins_and_partial_pins_never_send(self):
        with self.assertRaises(ServiceHTTPError) as caught:
            await self.image_http.request('GET', '/readyz', credential=credential(), remaining=4)
        self.assertEqual(caught.exception.status, 409)
        self.requests.clear()
        for key in pins(self.route):
            incomplete = pins(self.route)
            del incomplete[key]
            with self.assertRaises(ServiceHTTPError):
                await self.image_http.request('GET', '/readyz', remaining=4, pin_headers=incomplete)
        self.assertEqual(self.requests, [])

    async def test_response_pins_required_on_ready_status_submit_and_asset(self):
        revision = BINDING.revision_binding()
        path = self.image.path(revision)
        calls = (
            ('/readyz', lambda: self.image.ready(revision, 4)),
            (path, lambda: self.image.status(revision, 4)),
            (path, lambda: self.image.submit(revision, self.source.submission, 4)),
            (path+'/assets/final.png', lambda: self.image.asset(revision, 'final.png', 'image/png', len(FINAL), 4)),
        )
        for response_path, call in calls:
            for key in pins(self.route):
                for invalid in (None, 'wrong'):
                    with self.subTest(path=response_path, key=key, value=invalid):
                        self.response_changes = {response_path:{key:invalid}}
                        with self.assertRaises(ServiceHTTPError) as caught:
                            await call()
                        self.assertEqual(caught.exception.code, 'SERVICE_RESPONSE_INVALID')
        self.response_changes = {}

    async def test_asset_length_header_manifest_and_received_length_must_agree(self):
        observation = await self.producer.lookup_channel(BINDING, 4)
        path = self.image.path(BINDING.revision_binding())+'/assets/final.png'
        artifact = observation.artifacts[0]
        for length in (None, '0', str(len(FINAL)-1), str(len(FINAL)+1), 'bad', '1, 1'):
            with self.subTest(length=length):
                self.response_changes = {path:{'content-length':length}}
                with self.assertRaises(ExecutionError) as caught:
                    await self.producer.fetch(BINDING, artifact, 4)
                self.assertEqual(caught.exception.code, 'ARTIFACT_INTEGRITY_MISMATCH')
        self.response_changes = {path:{'content-length':str(len(FINAL))}}
        for body in (FINAL[:-1], FINAL+b'x'):
            self.asset_body = body
            with self.assertRaises(ExecutionError) as caught:
                await self.producer.fetch(BINDING, artifact, 4)
            self.assertEqual(caught.exception.code, 'ARTIFACT_INTEGRITY_MISMATCH')
        self.assertTrue(all(r.method == 'GET' for r in self.requests))

    async def test_all_legacy_terminal_flags_remain_unknown_without_terminal_time(self):
        for state in ('failed', 'cancelled', 'cancel_requested', 'interrupted'):
            self.sns_state, self.sns_retry_safe = state, True
            observation = await self.producer.lookup_channel(BINDING, 4)
            self.assertEqual(observation.outcome, 'unknown')
            self.assertFalse(observation.retry_safe)
            self.assertIsNone(observation.observed_at)
            self.assertEqual(observation.artifacts, ())
        self.assertTrue(all(r.method == 'GET' for r in self.requests))

    async def test_worker_does_not_store_or_finish_legacy_failed_observation(self):
        self.sns_state, self.sns_retry_safe = 'failed', True
        until = datetime.now(timezone.utc)+timedelta(seconds=30)
        lease = Lease(BINDING, uuid4(), until, 10, 10, until)
        repo, storage = AsyncMock(), AsyncMock()
        repo.claim_stage.return_value = None
        repo.claim.return_value = lease
        await ExecutionWorker(repo, self.producer, storage).run_once()
        observation = repo.observe.await_args.args[1]
        self.assertEqual(observation.outcome, 'unknown')
        self.assertFalse(observation.retry_safe)
        self.assertIsNone(observation.observed_at)
        storage.ensure.assert_not_awaited()
        repo.complete.assert_not_awaited()
        self.assertTrue(all(r.method == 'GET' for r in self.requests))

    async def test_saved_rendered_manifest_is_held_on_missing_asset_length(self):
        observation = await self.producer.lookup_channel(BINDING, 4)
        path = self.image.path(BINDING.revision_binding())+'/assets/final.png'
        self.response_changes = {path:{'content-length':None}}
        until = datetime.now(timezone.utc)+timedelta(seconds=30)
        lease = Lease(BINDING, uuid4(), until, 10, 10, until, observation=observation)
        repo, storage = AsyncMock(), AsyncMock()
        repo.claim_stage.return_value = None
        repo.claim.return_value = lease
        repo.may_store.return_value = True
        await ExecutionWorker(repo, self.producer, storage).run_once()
        repo.hold.assert_awaited_once_with(lease, reason='ARTIFACT_INTEGRITY_MISMATCH')
        repo.complete.assert_not_awaited()
        storage.ensure.assert_not_awaited()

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

    async def test_legacy_safe_retry_cannot_authorize_a_new_attempt(self):
        self.sns_state, self.sns_retry_safe = 'failed', True
        self.source = replace(self.source, expected_attempts={'sns':2,'landing':1})
        current = replace(BINDING, attempt=2, dispatch_id=uuid4())
        with self.assertRaises(ExecutionError) as caught:
            await self.producer.retry_channel(current, 4)
        self.assertEqual(caught.exception.code, 'TERMINAL_EVIDENCE_REQUIRED')
        self.assertEqual(self.requests + self.llm_requests, [])
        self.resolve.assert_not_awaited()

    async def test_unknown_and_unsafe_failure_never_retry(self):
        self.source = replace(self.source, expected_attempts={'sns':2,'landing':1})
        for state in ('interrupted', 'running', 'cancelled', 'failed'):
            self.sns_state = state
            self.requests.clear()
            with self.assertRaises(ExecutionError): await self.producer.retry_channel(replace(BINDING, attempt=2), 4)
            self.assertTrue(all(r.method == 'GET' for r in self.requests))

    async def test_archive_preflight_and_reads_without_llm_post_r2_or_operational_worker(self):
        self.image = ImageClient(self.image_http, replace(self.route,mode='archive'), self.get_access,self.rules.ready)
        self.server_routes[str(self.route.store_id)] = replace(self.route,mode='archive')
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
    async def test_bad_pin_or_length_headers_close_before_reading_body(self):
        route = ImageRoute(BINDING.store_id, 'lab', ENGINE, 'live', 1024*1024)
        expected = pins(route)
        base = [*expected.items(), ('content-type','application/json'), ('content-length','2')]
        cases = []
        for key in expected:
            cases.append(base+[(key.lower(), expected[key])])
        for invalid in ('', '-1', '+2', '2, 2', ' 2 ', '99999999999', '0'):
            cases.append([(k,v) for k,v in base if k != 'content-length']+[('content-length',invalid)])
        cases.extend([
            [(k,v) for k,v in base if k != 'content-length'],
            base+[('content-length','2')],
            base+[('transfer-encoding','chunked')],
            base+[('content-type','application/json')],
        ])
        for headers in cases:
            state = {'read':False, 'closed':False}
            class Stream(httpx.AsyncByteStream):
                async def __aiter__(self):
                    state['read'] = True
                    yield b'{}'
                async def aclose(self): state['closed'] = True
            async with ServiceHTTP(settings(), transport=httpx.MockTransport(
                    lambda r:httpx.Response(200, headers=headers, stream=Stream()))) as http:
                with self.assertRaises(ServiceHTTPError) as caught:
                    await http.request('GET', '/readyz', remaining=1, pin_headers=expected)
                self.assertEqual(caught.exception.code, 'SERVICE_RESPONSE_INVALID')
            self.assertEqual(state, {'read':False, 'closed':True})

    async def test_streamed_length_mismatch_and_oversize_are_closed(self):
        route = ImageRoute(BINDING.store_id, 'lab', ENGINE, 'live', 1024*1024)
        for declared, body in (('2', b'{'), ('2', b'{}x'), ('51', b'{}')):
            state = {'closed':False}
            class Stream(httpx.AsyncByteStream):
                async def __aiter__(self): yield body
                async def aclose(self): state['closed'] = True
            headers = {**pins(route), 'content-type':'application/json', 'content-length':declared}
            async with ServiceHTTP(settings(max_response_bytes=50), transport=httpx.MockTransport(
                    lambda r:httpx.Response(200, headers=headers, stream=Stream()))) as http:
                with self.assertRaises(ServiceHTTPError) as caught:
                    await http.request('GET', '/readyz', remaining=1, pin_headers=pins(route))
                self.assertEqual(caught.exception.code,
                    'SERVICE_RESPONSE_TOO_LARGE' if declared == '51' else 'SERVICE_RESPONSE_INVALID')
            self.assertTrue(state['closed'])

    async def test_request_pins_cannot_override_transport_or_auth_headers(self):
        route = ImageRoute(BINDING.store_id, 'lab', ENGINE, 'live', 1024*1024)
        expected = pins(route)
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={})
        bad = [
            {**expected, 'Authorization':'Bearer PRIVATE'},
            {**expected, 'Host':'wrong.invalid'},
            {**expected, 'X-Image-Store-Id':'bad\r\nAuthorization: PRIVATE'},
            {**expected, 'X-Image-Store-Id':1},
            {**expected, 'x-image-store-id':expected['X-Image-Store-Id']},
        ]
        async with ServiceHTTP(settings(), transport=httpx.MockTransport(handler)) as http:
            for headers in bad:
                with self.assertRaises(ServiceHTTPError) as caught:
                    await http.request('GET','/readyz',remaining=1,pin_headers=headers)
                self.assertEqual(caught.exception.request_state, 'not_sent')
                self.assertNotIn('PRIVATE', str(caught.exception))
        self.assertEqual(requests, [])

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
