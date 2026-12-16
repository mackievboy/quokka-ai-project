"""Official wheel and decoded PNG against a synthetic, isolated HTTP transport."""
import base64
from copy import deepcopy
from dataclasses import replace
import hashlib
import unittest
from unittest.mock import AsyncMock

import httpx

from app.services.ad_execution import ExecutionError, prepare_input
from app.services.image_candidate import image_json_sha256
from app.services.image_client import ImageAccess
from app.services.service_http import ServiceHTTP
from app.services.v6z6_image_http import NativeHTTPRoute, PROFILE, RUNTIME
from app.services.v6z6_native_bridge import NativeImageBridge, checked_business
from app.services.v6z6_native_status import NativeStatusGuard
from app.services.v6z6_validation import ImageLimits
from test_llm_ad_execution import lease, result
from test_service_adapters import credential, settings
from test_v6z6_validation import material


class NativeBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.binding, source, self.artifact, receipt = material()
        self.route = NativeHTTPRoute(self.binding.revision_binding(), 'synthetic-store', 'c'*64, 'd'*64)
        self.prepared = prepare_input(source.record['input_snapshot'])
        self.business = dict(mark='approved synthetic mark', place='Synthetic place', price='0',
                             date='synthetic date', time='synthetic time')
        self.request = dict(binding=self.route.input_binding,
            snapshot=deepcopy(source.record['input_snapshot']), prepared=deepcopy(self.prepared),
            job=dict(product='Synthetic meal', facts='Synthetic', year=2026, state='ready',
                     business=deepcopy(self.business)),
            photo_base64=base64.b64encode(source.photo_bytes).decode('ascii'))
        self.source_value = replace(source, submission=deepcopy(self.request),
                                    expected_attempts={'sns': 1, 'landing': 1})
        self.brief = replace(result(lease()), binding=self.route.binding)
        self.brief = replace(self.brief, request_sha256=self.brief.prepared_sha256)
        receipt['binding']['owner_sha256'] = image_json_sha256(self.request['job'])
        receipt['image_status'] = 'partial'
        receipt['channels']['landing'] = {'status': 'hold', 'attempt': 1}
        self.status = dict(status='partial', image_job_id=str(self.binding.image_job_id),
            image_revision=1, retry_safe=False, rendition=PROFILE,
            runtime_sha256=self.route.worker_sha256, simulated_transport=False,
            binding=deepcopy(self.route.input_binding),
            brief_body_sha256=hashlib.sha256(self.brief.body).hexdigest(),
            prepared_sha256=self.brief.prepared_sha256,
            intake_owner_sha256=image_json_sha256(self.request['job']),
            native_sns_sha256=self.artifact.sha256, receipt=receipt,
            content={'post_ready': False, 'channels': {'sns': {
                'copy': 'actual synthetic engine copy', 'concept': 'synthetic concept'}}})
        self.ready = dict(status='ready', mode='personal-live', engine_version=self.binding.engine.version,
            runtime=RUNTIME, runtime_sha256=self.route.runtime_sha256, generation_ready=False,
            launcher_ready=True, new_generation_admission=True, simulated_transport=False)
        self.calls = []
        headers = {'X-Image-Store-Id':str(self.binding.store_id),
            'X-Image-Engine-Version':self.binding.engine.version,
            'X-Image-Engine-Sha256':self.binding.engine.package_sha256,
            'X-Image-Execution-Mode':'personal-live',
            'X-Image-Runtime-Revision':RUNTIME,
            'X-Image-Runtime-Sha256':self.route.runtime_sha256,
            'Cache-Control':'no-store'}
        def transport(request):
            self.calls.append(request)
            if request.url.path.endswith('/readyz'):
                return httpx.Response(200, json=self.ready, headers=headers)
            if request.method == 'POST':
                return httpx.Response(202, json={'status':'accepted',
                    'image_job_id':str(self.binding.image_job_id), 'image_revision':1}, headers=headers)
            if request.url.path.endswith('/assets/final.png'):
                return httpx.Response(200, content=self.source_value.photo_bytes, headers={**headers,
                    'Content-Type':'image/png', 'ETag':'"'+self.artifact.sha256+'"'})
            return httpx.Response(200, json=self.status, headers=headers)
        self.http = await self.enterAsyncContext(ServiceHTTP(settings(), transport=httpx.MockTransport(transport)))
        self.source = AsyncMock(return_value=self.source_value)
        self.current = AsyncMock(return_value=deepcopy(self.prepared))
        self.business_projection = AsyncMock(return_value=deepcopy(self.business))
        self.saved_brief = AsyncMock(return_value=self.brief)
        self.credentials = AsyncMock(return_value=ImageAccess(self.binding.store_id,
            self.route.scope, credential()))
        self.bridge = NativeImageBridge(self.http, self.route, self.credentials, self.source,
            self.current, self.business_projection, self.saved_brief, ImageLimits(4096,4096,4096*4096))

    async def test_receipt_rendered_channel_and_official_png_verifier_gate_post(self):
        observed = await self.bridge.lookup_channel(self.binding, 2)
        self.assertEqual(observed.outcome, 'rendered')
        self.assertEqual(observed.artifacts, (self.artifact,))
        self.assertEqual(await self.bridge.fetch(self.binding, self.artifact, 2),
                         (self.source_value.photo_bytes, 'image/png'))
        post = await self.bridge.sns_image(self.binding, self.artifact, self.source_value.photo_bytes, 2)
        self.assertTrue(post.verify_image(self.binding, self.artifact, self.source_value.photo_bytes))
        self.assertEqual(post.image.engine['sns_copy'], 'actual synthetic engine copy')

    async def test_status_rejects_changed_revision_attempt_receipt_sha_and_copy(self):
        guard = NativeStatusGuard(self.route, self.request, self.brief.body, {'sns':1,'landing':1})
        for change in ('revision','attempt','sha','copy','owner','brief','worker'):
            value = deepcopy(self.status)
            if change == 'revision': value['binding']['backend_revision'] = 2
            if change == 'attempt': value['receipt']['channels']['sns']['attempt'] = 2
            if change == 'sha': value['native_sns_sha256'] = 'f'*64
            if change == 'copy': value['content']['channels']['sns']['copy'] = ''
            if change == 'owner': value['intake_owner_sha256'] = 'f'*64
            if change == 'brief': value['brief_body_sha256'] = 'f'*64
            if change == 'worker': value['runtime_sha256'] = 'f'*64
            with self.subTest(change=change), self.assertRaises(ExecutionError):
                guard.validate(self.route.binding, value)

    async def test_current_business_change_blocks_post_before_credentials(self):
        for key in ('mark', 'place', 'price', 'date', 'time'):
            changed = deepcopy(self.business)
            changed[key] += ' changed'
            self.business_projection.return_value = changed
            with self.subTest(key=key), self.assertRaises(ExecutionError):
                await self.bridge.sns_image(self.binding, self.artifact, self.source_value.photo_bytes, 2)
        self.credentials.assert_not_awaited()

    async def test_submit_uses_one_post_and_retry_never_posts(self):
        value = replace(lease('image'), binding=self.route.binding)
        self.assertEqual((await self.bridge.submit(value, self.brief, 2)).response, {'accepted': True})
        self.assertEqual(sum(request.method == 'POST' for request in self.calls), 1)
        with self.assertRaises(ExecutionError):
            await self.bridge.retry_channel(replace(self.binding, attempt=2), 2)
        self.assertEqual(sum(request.method == 'POST' for request in self.calls), 1)

    async def test_business_check_rejects_frozen_current_and_printed_mismatch(self):
        checked_business(self.request, self.prepared, self.business)
        changed = deepcopy(self.prepared)
        changed['today']['featured']['price'] = 1000
        with self.assertRaises(ExecutionError): checked_business(self.request, changed, self.business)
        changed = deepcopy(self.request)
        changed['job']['business']['price'] = '1000'
        with self.assertRaises(ExecutionError): checked_business(changed, self.prepared, self.business)
