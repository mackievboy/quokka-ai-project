"""Candidate transport conformance; synthetic inputs, no live Image/DB/AI calls."""
import base64
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.services.ad_execution import Artifact, ExecutionError, prepare_input
from app.services.image_client import ImageAccess
from app.services.service_http import ServiceHTTP, ServiceHTTPError
from app.services.v6z6_image_http import NativeHTTPRoute, PROFILE, RUNTIME, V6ImageHTTP
from test_llm_ad_execution import lease, result
from test_service_adapters import BINDING, PHOTO, SNAPSHOT, credential, settings


class NativeHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.binding = BINDING.revision_binding()
        self.route = NativeHTTPRoute(self.binding, 'synthetic-store', 'c'*64, 'd'*64)
        self.headers = {
            'X-Image-Store-Id': str(self.binding.store_id),
            'X-Image-Engine-Version': self.binding.engine.version,
            'X-Image-Engine-Sha256': self.binding.engine.package_sha256,
            'X-Image-Execution-Mode': 'personal-live',
            'X-Image-Runtime-Revision': RUNTIME, 'X-Image-Runtime-Sha256': 'c'*64,
            'Cache-Control': 'no-store'}
        self.readiness = dict(status='ready', mode='personal-live', engine_version=self.binding.engine.version,
            runtime=RUNTIME, runtime_sha256='c'*64, generation_ready=False, launcher_ready=True,
            new_generation_admission=False, simulated_transport=False)
        self.status = dict(status='rendered', image_job_id=str(self.binding.image_job_id), image_revision=1,
            retry_safe=False, rendition=PROFILE, runtime_sha256='d'*64, simulated_transport=False,
            receipt={'synthetic': True})
        self.accepted = dict(status='accepted', image_job_id=str(self.binding.image_job_id), image_revision=1)
        self.prepared = prepare_input(SNAPSHOT)
        self.brief = result(lease())
        self.brief = replace(self.brief, request_sha256=self.brief.prepared_sha256,
            body=b'{ "brief": {}, "issues": [], "meta": [] }\n')
        self.request = dict(binding=self.route.input_binding, snapshot=deepcopy(SNAPSHOT), prepared=self.prepared,
            job=dict(product='Synthetic meal', facts='Synthetic', year=2026, state='ready',
                business=dict(mark='Synthetic', place='Synthetic', price='0', date='Synthetic', time='Synthetic')),
            photo_base64=base64.b64encode(PHOTO).decode())
        self.requests = []
        self.reply = None
        def handler(request):
            self.requests.append(request)
            if self.reply:
                return self.reply(request)
            value = self.readiness if request.url.path.endswith('/readyz') else (
                self.accepted if request.method == 'POST' else self.status)
            return httpx.Response(202 if request.method == 'POST' else 200, json=value, headers=self.headers)
        self.http = await self.enterAsyncContext(ServiceHTTP(settings(), transport=httpx.MockTransport(handler)))
        self.credentials = AsyncMock(return_value=ImageAccess(self.binding.store_id, self.route.scope, credential()))
        # Only a transport fixture: real receipt/provenance adapter remains a deployment prerequisite.
        self.validate = lambda binding, value: binding == self.binding and value == self.status
        self.verify_bytes = lambda meta, body, **kw: None
        self.client = V6ImageHTTP(self.http, self.route, self.credentials, self.validate, self.verify_bytes)

    async def test_closed_preflight_sends_six_pins_to_scoped_readiness(self):
        await self.client.ready(self.binding, 2)
        request = self.requests[0]
        self.assertEqual(request.url.path, '/stores/synthetic-store/readyz')
        for key, value in self.headers.items():
            if key != 'Cache-Control': self.assertEqual(request.headers[key], value)
        self.assertEqual(self.credentials.await_args.args[1], 'readyz')

    async def test_submit_carries_exact_brief_bytes_and_native_intake(self):
        self.readiness['new_generation_admission'] = True
        await self.client.submit(self.binding, self.request, self.brief, 2)
        self.assertEqual([r.method for r in self.requests], ['GET', 'POST'])
        payload = json.loads(self.requests[-1].content)
        self.assertEqual(set(payload), {'request', 'brief_body_base64'})
        self.assertEqual(payload['request'], self.request)
        self.assertEqual(base64.b64decode(payload['brief_body_base64']), self.brief.body)
        self.assertEqual(self.requests[-1].url.path, self.client.path)

    async def test_closed_admission_prevents_post(self):
        with self.assertRaises(ExecutionError):
            await self.client.submit(self.binding, self.request, self.brief, 2)
        self.assertEqual([r.method for r in self.requests], ['GET'])

    async def test_bad_binding_snapshot_photo_prepared_owner_rejected_before_auth(self):
        bad = []
        for key in ('binding', 'snapshot', 'prepared', 'job', 'photo_base64'):
            changed = deepcopy(self.request)
            if key == 'binding': changed[key]['image_revision'] = True
            elif key == 'snapshot': changed[key]['promotion'] = 'changed'
            elif key == 'prepared': changed[key]['today']['place'] = 'changed'
            elif key == 'job': changed[key]['design_brief'] = {}
            else: changed[key] = base64.b64encode(b'other photo').decode()
            bad.append(changed)
        for changed in bad:
            with self.subTest(changed=changed.keys()), self.assertRaises(ExecutionError):
                await self.client.submit(self.binding, changed, self.brief, 2)
        self.credentials.assert_not_awaited()
        self.assertFalse(self.requests)

    async def test_wrong_brief_binding_stage_or_request_hash_does_not_call_service(self):
        for brief in (replace(self.brief, binding=replace(self.binding, revision=2)),
                replace(self.brief, stage='post'), replace(self.brief, request_sha256='e'*64)):
            with self.assertRaises(ExecutionError):
                await self.client.submit(self.binding, self.request, brief, 2)
        self.credentials.assert_not_awaited()

    async def test_lookup_uses_read_operation_and_distinct_worker_body_pin(self):
        self.assertEqual(await self.client.lookup(self.binding, 2), self.status)
        self.assertEqual(self.credentials.await_args.args[1], 'reconcile')
        self.assertEqual(self.requests[0].url.path, self.client.path)

    async def test_bad_receipt_profile_worker_pin_simulation_or_identity_rejected(self):
        for key, value in [('runtime_sha256', 'c'*64), ('rendition', 'lossless_pad_4_5_v1'),
                ('simulated_transport', True), ('image_revision', True), ('image_job_id', str(uuid4())),
                ('retry_safe', True)]:
            original = self.status[key]
            self.status[key] = value
            with self.subTest(key=key), self.assertRaises(ExecutionError):
                await self.client.lookup(self.binding, 2)
            self.status[key] = original

    async def test_mandatory_receipt_validator_can_reject_matching_headers(self):
        self.client.validate_status = lambda *args: False
        with self.assertRaises(ExecutionError): await self.client.lookup(self.binding, 2)

    async def test_no_store_missing_pin_wrong_pin_and_duplicate_pin_fail_closed(self):
        original = dict(self.headers)
        for key in original:
            self.headers.pop(key)
            with self.subTest(key=key), self.assertRaises(ServiceHTTPError):
                await self.client.ready(self.binding, 2)
            self.headers = dict(original)
        self.headers['X-Image-Runtime-Sha256'] = 'f'*64
        with self.assertRaises(ServiceHTTPError): await self.client.ready(self.binding, 2)
        self.reply = lambda request: httpx.Response(200, json=self.readiness,
            headers=list(original.items())+[('X-Image-Runtime-Sha256', 'c'*64)])
        with self.assertRaises(ServiceHTTPError): await self.client.ready(self.binding, 2)

    async def test_readiness_requires_launcher_not_simulated_and_expected_admission(self):
        for key, value in [('launcher_ready', False), ('simulated_transport', True),
                ('generation_ready', 'false'), ('runtime_sha256', 'd'*64), ('new_generation_admission', True)]:
            original = self.readiness[key]
            self.readiness[key] = value
            with self.subTest(key=key), self.assertRaises(ExecutionError):
                await self.client.ready(self.binding, 2)
            self.readiness[key] = original

    async def test_credential_and_binding_scope_cannot_be_inferred_from_request(self):
        with self.assertRaises(ExecutionError): await self.client.lookup(replace(self.binding, job_id=uuid4()), 2)
        self.credentials.assert_not_awaited()
        self.credentials.return_value = ImageAccess(self.binding.store_id, 'foreign', credential())
        with self.assertRaises(ExecutionError): await self.client.lookup(self.binding, 2)
        self.assertFalse(self.requests)

    async def test_post_response_loss_has_no_automatic_resubmission(self):
        self.readiness['new_generation_admission'] = True
        def reply(request):
            if request.method == 'POST': raise httpx.ReadTimeout('SYNTHETIC', request=request)
            value = self.readiness if request.url.path.endswith('/readyz') else self.status
            return httpx.Response(200, json=value, headers=self.headers)
        self.reply = reply
        with self.assertRaises(ServiceHTTPError) as caught:
            await self.client.submit(self.binding, self.request, self.brief, 2)
        self.assertEqual(caught.exception.request_state, 'unknown')
        await self.client.lookup(self.binding, 2)
        self.assertEqual(sum(r.method == 'POST' for r in self.requests), 1)

    async def test_lost_acceptance_reply_recovers_same_job_and_asset_with_closed_readiness(self):
        self.readiness['new_generation_admission'] = True
        accepted = [False]
        body = b'synthetic-png-wire-fixture'
        sha = hashlib.sha256(body).hexdigest()
        artifact = Artifact('sns_final', 'image/png', len(body), sha, 1, 1)

        def reply(request):
            if request.method == 'POST':
                accepted[0] = True
                self.readiness['new_generation_admission'] = False
                raise httpx.ReadTimeout('SYNTHETIC_LOST_ACCEPTANCE', request=request)
            if request.url.path.endswith('/readyz'):
                if accepted[0]:
                    return httpx.Response(503)
                return httpx.Response(200, json=self.readiness, headers=self.headers)
            if request.url.path.endswith('/assets/final.png'):
                return httpx.Response(200, content=body, headers={**self.headers,
                    'Content-Type': 'image/png', 'ETag': '"'+sha+'"'})
            return httpx.Response(200, json=self.status, headers=self.headers)

        self.reply = reply
        with self.assertRaises(ServiceHTTPError) as caught:
            await self.client.submit(self.binding, self.request, self.brief, 2)
        self.assertEqual(caught.exception.request_state, 'unknown')
        await self.client.lookup(self.binding, 2)
        self.assertEqual(await self.client.asset(self.binding, artifact, 2), (body, 'image/png'))
        self.assertEqual([(r.method, r.url.path) for r in self.requests], [
            ('GET', '/stores/synthetic-store/readyz'), ('POST', self.client.path),
            ('GET', self.client.path), ('GET', self.client.path+'/assets/final.png')])

    async def test_duplicate_409_is_not_retried_or_treated_as_generated(self):
        self.readiness['new_generation_admission'] = True
        self.reply = lambda req: httpx.Response(409 if req.method == 'POST' else 200,
            json={'error':'LOOKUP_ONLY'} if req.method == 'POST' else self.readiness, headers=self.headers)
        with self.assertRaises(ServiceHTTPError) as caught:
            await self.client.submit(self.binding, self.request, self.brief, 2)
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(sum(r.method == 'POST' for r in self.requests), 1)

    async def test_asset_checks_manifest_hash_mime_length_etag_and_decoder(self):
        artifact = Artifact('sns_final', 'image/png', len(PHOTO), hashlib.sha256(PHOTO).hexdigest(), 2, 2)
        headers = {**self.headers, 'Content-Type':'image/png', 'ETag':'"'+artifact.sha256+'"'}
        self.reply = lambda req: httpx.Response(200, content=PHOTO, headers=headers)
        self.assertEqual(await self.client.asset(self.binding, artifact, 2), (PHOTO, 'image/png'))
        self.assertTrue(self.requests[-1].url.path.endswith('/assets/final.png'))
        for key, value in [('ETag', '"'+'f'*64+'"'), ('Content-Type','image/jpeg'), ('Content-Length','1')]:
            altered = {**headers, key:value}
            self.reply = lambda req: httpx.Response(200, content=PHOTO, headers=altered)
            with self.subTest(key=key), self.assertRaises(ExecutionError):
                await self.client.asset(self.binding, artifact, 2)
        self.reply = lambda req: httpx.Response(200, content=PHOTO, headers=headers)
        self.client.verify_bytes = lambda *args, **kw: False
        with self.assertRaises(ExecutionError): await self.client.asset(self.binding, artifact, 2)

    async def test_legacy_runtime_headers_are_response_only_by_default(self):
        runtime = {k.lower():v for k,v in self.headers.items() if k.startswith('X-Image-Runtime')}
        pins = {k:v for k,v in self.headers.items() if k.startswith('X-Image') and 'Runtime' not in k}
        await self.http.request('GET', '/readyz', remaining=2, pin_headers=pins, runtime_headers=runtime)
        self.assertNotIn('x-image-runtime-revision', self.requests[-1].headers)
        self.assertNotIn('x-image-runtime-sha256', self.requests[-1].headers)
