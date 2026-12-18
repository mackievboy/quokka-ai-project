"""Post-login diagnostic with real synthetic signatures and Mock HTTP only."""
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import getpass
import importlib.util
import io
import json
import logging
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import patch
from uuid import UUID
import warnings

import httpx

from app.main import create_app
from app.schemas.ad_jobs import StoreView
from app.security.jwt import JwtVerifier
from app.services.ad_jobs import OwnerRuntime
from test_auth import SETTINGS, USER_ID, jwk, token

spec = importlib.util.spec_from_file_location('owner_auth_runtime_check',
    Path(__file__).resolve().parents[1] / 'scripts/check_owner_auth_runtime.py')
check = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = check
spec.loader.exec_module(check)
ORIGIN = 'https://owner.example.invalid'
STORE = '00000000-0000-4000-8000-000000000001'


class StoreRepository:
    def __init__(self):
        self.actors = []

    async def list_stores(self, actor, **kwargs):
        self.actors.append(actor)
        if str(actor) != USER_ID:
            return [], None
        return [StoreView(id=STORE, name='Synthetic', category_code='food')], None


class RuntimeCheckTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.jwks = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={'keys': [jwk()]})))
        self.addAsyncCleanup(self.jwks.aclose)
        self.verifier = JwtVerifier(SETTINGS, self.jwks)
        self.requests = []
        self.settings = check.CheckSettings(ORIGIN)

    async def verify_response(self, response, *, access_token=None, settings=None):
        async def handler(request):
            self.requests.append(request)
            if 'authorization' not in request.headers:
                return httpx.Response(401, headers={'cache-control': 'no-store',
                    'set-cookie': 'private-cookie=not-forwarded; Path=/'})
            return response
        return await check.verify_access(settings or self.settings, self.verifier, access_token or token(),
            transport=httpx.MockTransport(handler))

    def page(self, body=None, **headers):
        return httpx.Response(200, json=body or {'items': [], 'next_after': None},
            headers={'cache-control': 'no-store', **headers})

    async def test_signed_kakao_profile_uses_sub_in_existing_owner_router(self):
        repo = StoreRepository()
        app = create_app(owner_runtime=OwnerRuntime(self.verifier, repo))
        # Provider/user profile metadata is not membership or administrator proof.
        access_token = token(claims={'app_metadata': {'provider': 'kakao'},
            'user_metadata': {'id': 'kakao-user', 'role': 'admin', 'store_id': 'other-store'}})
        result = await check.verify_access(self.settings, self.verifier, access_token,
            transport=httpx.ASGITransport(app=app))
        self.assertTrue(result['has_store_membership'])
        self.assertEqual(repo.actors, [UUID(USER_ID)])
        self.assertNotIn(USER_ID, json.dumps(result))
        self.assertNotIn(STORE, json.dumps(result))
        self.assertNotIn(access_token, repr(result))

    async def test_authenticated_user_without_membership_is_successful_empty_list(self):
        repo = StoreRepository()
        app = create_app(owner_runtime=OwnerRuntime(self.verifier, repo))
        access_token = token(claims={'sub': '22222222-2222-4222-8222-222222222222',
            'app_metadata': {'provider': 'kakao'}, 'user_metadata': {'owner': True}})
        result = await check.verify_access(self.settings, self.verifier, access_token,
            transport=httpx.ASGITransport(app=app))
        self.assertTrue(result['jwt_verified'])
        self.assertTrue(result['owner_api_authenticated'])
        self.assertFalse(result['has_store_membership'])

    async def test_invalid_or_wrong_issuer_token_is_not_forwarded(self):
        for value in ('kakao-access-token', token(claims={'iss': 'https://wrong.invalid/auth/v1'}),
                      token(claims={'exp': 1}), token(claims={'aud': 'wrong-audience'})):
            with self.subTest(value_kind='synthetic'), self.assertRaises(check.CheckError) as caught:
                await self.verify_response(self.page(), access_token=value)
            self.assertEqual(caught.exception.code, 'JWT_REJECTED')
        self.assertEqual(self.requests, [])

    async def test_jwks_failure_is_not_owner_authentication_rejection(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(503))) as client:
            verifier = JwtVerifier(SETTINGS, client)
            with self.assertRaises(check.CheckError) as caught:
                await check.verify_access(self.settings, verifier, token())
        self.assertEqual(caught.exception.code, 'JWKS_UNAVAILABLE')
        self.assertEqual(self.requests, [])

    async def test_two_readonly_probes_have_limit_one_no_cookies_and_verified_tls(self):
        original = ssl.create_default_context
        contexts = []
        def context(*args, **kwargs):
            value = original(*args, **kwargs)
            contexts.append(value)
            return value
        access_token = token()
        with patch.object(check.ssl, 'create_default_context', side_effect=context):
            await self.verify_response(self.page(), access_token=access_token)
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn('authorization', self.requests[0].headers)
        self.assertEqual(self.requests[1].headers['authorization'], 'Bearer ' + access_token)
        for request in self.requests:
            self.assertEqual(request.method, 'GET')
            self.assertEqual(str(request.url), ORIGIN + '/owner/stores?limit=1')
            self.assertNotIn(access_token, str(request.url))
            self.assertNotIn('cookie', request.headers)
        self.assertTrue(all(c.check_hostname and c.verify_mode == ssl.CERT_REQUIRED for c in contexts))

    async def test_redirect_and_errors_do_not_retry_or_forward_remote_details(self):
        cases = {302: 'OWNER_UNEXPECTED_STATUS', 401: 'OWNER_AUTHENTICATION_REJECTED',
            403: 'OWNER_ACCESS_OR_ROUTE_REJECTED', 404: 'OWNER_ACCESS_OR_ROUTE_REJECTED',
            429: 'OWNER_RATE_LIMITED', 503: 'OWNER_SERVICE_UNAVAILABLE'}
        for status, code in cases.items():
            self.requests.clear()
            with self.assertRaises(check.CheckError) as caught:
                await self.verify_response(httpx.Response(status, text='SYNTHETIC_PRIVATE_TOKEN',
                    headers={'location': 'https://attacker.invalid'}))
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn('SYNTHETIC_PRIVATE_TOKEN', repr(caught.exception))
            self.assertEqual(len(self.requests), 2)

    async def test_unprotected_wrong_route_or_redirect_never_receives_token(self):
        for status in (200, 302, 404, 503):
            requests = []
            def handler(request):
                requests.append(request)
                return httpx.Response(status, headers={'location': 'https://attacker.invalid'})
            with self.assertRaises(check.CheckError) as caught:
                await check.verify_access(self.settings, self.verifier, token(),
                    transport=httpx.MockTransport(handler))
            self.assertEqual(caught.exception.code, 'OWNER_AUTH_GUARD_FAILED')
            self.assertEqual(len(requests), 1)
            self.assertNotIn('authorization', requests[0].headers)

    async def test_bad_content_encoding_cache_and_bounded_json_reject(self):
        encoded = self.page()
        encoded.headers['content-encoding'] = 'br'
        cases = [
            (httpx.Response(200, json={'items': [], 'next_after': None}), 'OWNER_CACHE_POLICY_FAILED'),
            (self.page(**{'content-type': 'text/html'}), 'OWNER_RESPONSE_INVALID'),
            (encoded, 'OWNER_RESPONSE_INVALID'),
            (httpx.Response(200, content=b'x' * (check.MAX_RESPONSE_BYTES + 1),
                headers={'cache-control': 'no-store', 'content-type': 'application/json'}), 'OWNER_RESPONSE_TOO_LARGE'),
            (self.page({'items': [], 'next_after': None, 'private': 'hidden'}), 'OWNER_RESPONSE_INVALID'),
            (httpx.Response(200, content=b'{"items":[],"items":[],"next_after":null}',
                headers={'cache-control': 'no-store', 'content-type': 'application/json'}), 'OWNER_RESPONSE_INVALID'),
            (self.page({'items': [], 'next_after': STORE}), 'OWNER_RESPONSE_INVALID'),
        ]
        for response, code in cases:
            with self.subTest(code=code), self.assertRaises(check.CheckError) as caught:
                await self.verify_response(response)
            self.assertEqual(caught.exception.code, code)

    async def test_timeout_and_caller_cancel_close_stream(self):
        for cancel in (False, True):
            started = asyncio.Event()
            closed = asyncio.Event()
            class Stream(httpx.AsyncByteStream):
                async def __aiter__(self):
                    started.set()
                    await asyncio.Event().wait()
                    yield b''
                async def aclose(self):
                    closed.set()
            response = httpx.Response(200, stream=Stream(),
                headers={'cache-control': 'no-store', 'content-type': 'application/json'})
            task = asyncio.create_task(self.verify_response(response,
                settings=check.CheckSettings(ORIGIN, 1 if cancel else .02)))
            await started.wait()
            if cancel:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError): await task
            else:
                with self.assertRaises(check.CheckError) as caught: await task
                self.assertEqual(caught.exception.code, 'OWNER_TIMEOUT')
            self.assertTrue(closed.is_set())

    async def test_close_failure_preserves_owner_error_and_invalidates_success(self):
        original = httpx.AsyncClient
        def client(**kwargs):
            value = original(**kwargs)
            close = value.aclose
            async def fail():
                await close()
                raise RuntimeError('SYNTHETIC_PRIVATE_TOKEN')
            value.aclose = fail
            return value
        for status, code in ((401, 'OWNER_AUTHENTICATION_REJECTED'), (200, 'OWNER_CLIENT_FAILED')):
            response = self.page() if status == 200 else httpx.Response(status)
            with patch.object(check.httpx, 'AsyncClient', side_effect=client):
                with self.assertRaises(check.CheckError) as caught: await self.verify_response(response)
            self.assertEqual(caught.exception.code, code)


class InputAndCLITests(unittest.TestCase):
    def test_origin_rejects_http_credentials_paths_query_and_invalid_budget(self):
        for value in ('http://owner.invalid', 'https://user:SECRET@owner.invalid',
                      ORIGIN + '/callback', ORIGIN + '?token=SECRET', ORIGIN + '#SECRET',
                      ORIGIN + '\n', 'https://owner.invalid\\attacker'):
            with self.assertRaises(check.CheckError): check.CheckSettings(value)
        for value in (0, -1, 31, True, float('nan'), float('inf')):
            with self.assertRaises(check.CheckError): check.CheckSettings(ORIGIN, value)

    def test_stdin_is_bounded_and_does_not_accept_empty_input(self):
        self.assertEqual(check.read_token(io.StringIO('synthetic.jwt.token\r\n')), 'synthetic.jwt.token')
        for value in ('', 'x' * (check.MAX_TOKEN_BYTES + 1)):
            with self.assertRaises(check.CheckError): check.read_token(io.StringIO(value))

    def test_tty_refuses_echoing_getpass_fallback(self):
        stream = io.StringIO()
        stream.isatty = lambda: True
        def insecure(*args): warnings.warn('SECRET', getpass.GetPassWarning)
        with patch.object(check.getpass, 'getpass', side_effect=insecure):
            with self.assertRaises(check.CheckError) as caught: check.read_token(stream)
        self.assertEqual(caught.exception.code, 'TOKEN_INPUT_UNAVAILABLE')

    def test_misplaced_token_argument_is_not_echoed_by_argparse(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = check.main(['--api-origin', ORIGIN, '--token', 'SYNTHETIC_PRIVATE_TOKEN'])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(out.getvalue())['category'], 'CHECK_ARGUMENTS_INVALID')
        self.assertNotIn('SYNTHETIC_PRIVATE_TOKEN', out.getvalue() + err.getvalue())

    def test_main_uses_only_process_jwt_settings_and_outputs_safe_summary(self):
        out, err = io.StringIO(), io.StringIO()
        observed = []
        async def run(settings, value):
            observed.append((settings.api_origin, value))
            logging.getLogger('httpx').critical('SYNTHETIC_PRIVATE_TOKEN')
            return dict(status='passed', jwt_verified=True, owner_api_authenticated=True,
                        has_store_membership=False)
        previous = logging.root.manager.disable
        with patch.object(check, 'read_token', return_value='SYNTHETIC_PRIVATE_TOKEN'), \
                patch.object(check, 'run', side_effect=run), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(check.main(['--api-origin', ORIGIN]), 0)
        self.assertEqual(observed, [(ORIGIN, 'SYNTHETIC_PRIVATE_TOKEN')])
        self.assertEqual(logging.root.manager.disable, previous)
        self.assertNotIn('SYNTHETIC_PRIVATE_TOKEN', out.getvalue() + err.getvalue())
        self.assertFalse(json.loads(out.getvalue())['has_store_membership'])

    def test_run_does_not_load_env_file_or_database(self):
        from contextlib import asynccontextmanager
        sentinel = object()
        @asynccontextmanager
        async def verifier(settings): yield sentinel
        with patch.object(check, 'load_jwt_settings', return_value=SETTINGS) as loader, \
                patch.object(check, 'jwt_verifier', verifier), \
                patch.object(check, 'verify_access', return_value={'status': 'passed'}) as verify:
            self.assertEqual(asyncio.run(check.run(check.CheckSettings(ORIGIN), 'opaque')), {'status': 'passed'})
        loader.assert_called_once_with(env_file=None)
        verify.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
