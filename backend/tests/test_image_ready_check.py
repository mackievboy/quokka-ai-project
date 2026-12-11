"""Readiness-only checks: no DB, registry, jobs, model or private configuration."""
from datetime import datetime, timedelta, timezone
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch, AsyncMock
from uuid import uuid4

import httpx

from app.services.ad_execution import EnginePin, ExecutionError
from app.services.image_client import ImageRoute
from app.services.image_ready_check import check_image_ready
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPSettings


class ImageReadyCheckTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.route = ImageRoute(uuid4(), 'synthetic-scope', EnginePin('X-050-rc1', 'a'*64), 'live', 1)
        self.credential = ServiceCredential('synthetic-service-token', datetime.now(timezone.utc)+timedelta(minutes=5))
        self.settings = ServiceHTTPSettings('https://image.invalid', 2, 1, 1, 4096, 1)
        self.requests = []
        self.validator = Mock(return_value=True)
        self.body = dict(status='ready', mode='personal-live', engine_version=self.route.engine.version,
                         new_generation_admission=False, simulated_transport=False)
        self.headers = {
            'X-Image-Store-Id': str(self.route.store_id),
            'X-Image-Engine-Version': self.route.engine.version,
            'X-Image-Engine-Sha256': self.route.engine.package_sha256,
            'X-Image-Execution-Mode': 'personal-live',
            'X-Image-Runtime-Revision': 'x051-ocr-service-rc2',
            'X-Image-Runtime-Sha256': 'b'*64,
        }
        self.status = 200

    async def run_check(self, **changes):
        def handler(request):
            self.requests.append(request)
            return httpx.Response(self.status, json=self.body, headers=self.headers)
        async with ServiceHTTP(self.settings, transport=httpx.MockTransport(handler)) as http:
            return await check_image_ready(http, changes.pop('route', self.route),
                changes.pop('credential', self.credential),
                **dict(runtime_revision='x051-ocr-service-rc2', runtime_sha256='b'*64,
                       ready_validator=self.validator, timeout_seconds=2, **changes))

    async def test_exactly_one_authenticated_get_and_safe_summary(self):
        result = await self.run_check()
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual((request.method, request.url.path, request.content), ('GET', '/readyz', b''))
        self.assertEqual(request.headers['authorization'], 'Bearer '+self.credential.token)
        self.assertNotIn('x-image-runtime-revision', request.headers)
        self.assertNotIn('job_id', str(request.url))
        self.assertTrue(result['admission_closed'])
        self.assertNotIn(self.route.scope, str(result))
        self.assertNotIn(self.credential.token, str(result))
        self.validator.assert_called_once()
        self.assertIs(self.validator.call_args.args[0], self.route)

    async def test_open_admission_simulation_and_nonboolean_flags_rejected(self):
        for key, value in [('new_generation_admission', True), ('new_generation_admission', 0),
                           ('simulated_transport', True), ('simulated_transport', 0),
                           ('status', 'not-ready'), ('mode', 'archive'), ('engine_version', 'other')]:
            with self.subTest(key=key, value=value):
                before = self.body.copy()
                self.body[key] = value
                with self.assertRaises(ExecutionError): await self.run_check()
                self.body = before
        self.validator.assert_not_called()

    async def test_all_six_header_mismatches_fail_before_validator(self):
        for key in list(self.headers):
            saved = self.headers.pop(key)
            with self.subTest(key=key), self.assertRaises(ExecutionError):
                await self.run_check()
            self.headers[key] = saved
        self.validator.assert_not_called()

    async def test_duplicate_runtime_header_rejected(self):
        self.headers = list(self.headers.items()) + [('X-Image-Runtime-Sha256', 'b'*64)]
        with self.assertRaises(ExecutionError): await self.run_check()
        self.validator.assert_not_called()

    async def test_expired_credential_sends_no_request(self):
        expired = replace(self.credential, expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
        with self.assertRaises(ExecutionError): await self.run_check(credential=expired)
        self.assertEqual(self.requests, [])

    async def test_callback_failure_is_sanitized(self):
        self.validator.side_effect = ValueError('PRIVATE_TOKEN_OR_URL')
        with self.assertRaises(ExecutionError) as caught: await self.run_check()
        self.assertNotIn('PRIVATE', str(caught.exception))
        self.assertEqual(caught.exception.code, 'IMAGE_READY_CHECK_REJECTED')

    async def test_redirect_is_not_followed_and_no_retry(self):
        self.status = 302
        with self.assertRaises(ExecutionError): await self.run_check()
        self.assertEqual(len(self.requests), 1)

    async def test_archive_route_is_rejected_before_http(self):
        with self.assertRaises(ExecutionError): await self.run_check(route=replace(self.route, mode='archive'))
        self.assertEqual(self.requests, [])


class ImageReadyCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / 'scripts/check_image_ready.py'
        spec = importlib.util.spec_from_file_location('_image_ready_command_test', path)
        cls.command = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.command)

    def test_duplicate_profile_keys_fail_before_credentials_or_network(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / 'private.json'
            profile.write_text('{"origin":"PRIVATE_A","origin":"PRIVATE_B"}', encoding='utf-8')
            with self.assertRaises(ValueError): self.command.load_profile(profile)

    def test_tampered_package_fails_before_import(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'RC2_HANDOFF_SHA256SUMS').write_text('0'*64+'  untrusted.py\n', encoding='utf-8')
            (root / 'untrusted.py').write_text('raise AssertionError("must not execute")\n', encoding='utf-8')
            with self.assertRaises(ValueError): self.command.load_validator(root, uuid4(), 'synthetic')

    def test_command_failure_does_not_print_private_exception(self):
        import io
        from contextlib import redirect_stderr
        output = io.StringIO()
        with patch.object(self.command.sys, 'argv', ['check', '--profile', 'private.json',
                    '--verified-handoff-root', 'private-package']), \
                patch.object(self.command, 'run', AsyncMock(side_effect=ValueError('PRIVATE_TOKEN'))), \
                redirect_stderr(output):
            self.assertEqual(self.command.main(), 1)
        self.assertNotIn('PRIVATE_TOKEN', output.getvalue())
