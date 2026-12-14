"""Exercise the opt-in SNS connection and read-only development probe."""

import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

import certifi
import httpx

from app.services.sns_http import sns_http_client
from app.services.sns_http_runtime import check_sns_llm_connection, load_sns_http_connection
from app.services.sns_publication import PublicationError


ORIGIN = 'https://llm.invalid:8443/'
TOKEN = 'synthetic-token-for-local-test-only'
VALUES = {'SNS_LLM_ORIGIN': ORIGIN, 'LLM_SERVICE_TOKEN': TOKEN,
          'SNS_LLM_CA_FILE': certifi.where()}


def json_response(status, body):
    return httpx.Response(status, headers={'content-type': 'application/json'},
                          stream=httpx.ByteStream(json.dumps(body).encode()))


class SNSHTTPRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_opt_in_adapter_uses_injected_token_and_verified_tls(self):
        settings = load_sns_http_connection(environ=VALUES)
        self.assertNotIn(TOKEN, repr(settings))
        self.assertTrue(settings.ssl_context.check_hostname)
        self.assertEqual(settings.ssl_context.verify_mode, ssl.CERT_REQUIRED)
        adapter = settings.adapter(
            prepare_source=AsyncMock(), validate_prepare_request=AsyncMock(),
            decode_prepare_response=AsyncMock(),
        )

        def handler(request):
            self.assertEqual(str(request.url), ORIGIN + 'instagram/limit')
            self.assertEqual(request.method, 'GET')
            self.assertEqual(request.headers['authorization'], 'Bearer ' + TOKEN)
            self.assertEqual(request.extensions['timeout']['read'], 180)
            return json_response(200, {'used': 0, 'total': 100, 'window_seconds': 86400, 'remaining': 100})

        with patch('app.services.sns_http.httpx.AsyncHTTPTransport',
                   return_value=httpx.MockTransport(handler)) as transport:
            self.assertEqual((await adapter.limit())['remaining'], 100)
        args = transport.call_args.kwargs
        self.assertIs(args['verify'], settings.ssl_context)
        self.assertFalse(args['trust_env'])
        self.assertEqual(args['retries'], 0)

    async def test_process_environment_overrides_explicit_private_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.env'
            path.write_text('LLM_SERVICE_TOKEN=' + 'x' * 32, encoding='utf-8')
            connection = load_sns_http_connection(path, VALUES)
            self.assertEqual(await connection.token_provider(), TOKEN)

    def test_bad_origin_token_or_ca_fails_without_echoing_inputs(self):
        for invalid in (
            {'SNS_LLM_ORIGIN': 'http://llm.invalid/'},
            {'SNS_LLM_ORIGIN': 'https://name:secret@llm.invalid/'},
            {'SNS_LLM_ORIGIN': 'https://llm.invalid:65536/'},
            {'LLM_SERVICE_TOKEN': 'short-private-value'},
            {'SNS_LLM_CA_FILE': 'unset.crt'},
            {'SNS_LLM_CA_FILE': str(Path(certifi.where()).with_name('missing-ca.crt'))},
        ):
            with self.subTest(field=next(iter(invalid))), self.assertRaises(PublicationError) as caught:
                load_sns_http_connection(environ={**VALUES, **invalid})
            self.assertNotIn(next(iter(invalid.values())), str(caught.exception))
        insecure = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        insecure.check_hostname = False
        insecure.verify_mode = ssl.CERT_NONE
        with self.assertRaises(PublicationError):
            sns_http_client(10, insecure)

    async def test_probe_only_uses_fixed_gets_and_validates_expected_statuses(self):
        connection = load_sns_http_connection(environ=VALUES)
        calls = []

        def handler(request):
            calls.append((request.method, request.url.path, request.headers.get('authorization')))
            if request.url.path == '/health':
                return json_response(200, {'status': 'ok'})
            if 'authorization' not in request.headers:
                return json_response(401, {'error': {'code': 'UNAUTHORIZED'}})
            return json_response(503, {'error': {'code': 'SERVICE_UNAVAILABLE'}})

        result = await check_sns_llm_connection(connection, transport=httpx.MockTransport(handler))
        self.assertEqual(result, {'health': 200, 'limit_without_token': 401, 'limit_with_token': 503})
        self.assertEqual(calls, [('GET', '/health', None), ('GET', '/instagram/limit', None),
                                 ('GET', '/instagram/limit', 'Bearer ' + TOKEN)])

    async def test_probe_rejects_redirect_and_wrong_503_error(self):
        connection = load_sns_http_connection(environ=VALUES)
        calls = []

        def redirected(request):
            calls.append(request)
            return httpx.Response(302, headers={'location': 'https://other.invalid/'})

        with self.assertRaises(PublicationError):
            await check_sns_llm_connection(connection, transport=httpx.MockTransport(redirected))
        self.assertEqual(len(calls), 1)

        def wrong_code(request):
            if request.url.path == '/health':
                return json_response(200, {'status': 'ok'})
            if 'authorization' not in request.headers:
                return json_response(401, {'error': {'code': 'UNAUTHORIZED'}})
            return json_response(503, {'error': {'code': 'OTHER'}})

        with self.assertRaises(PublicationError):
            await check_sns_llm_connection(connection, transport=httpx.MockTransport(wrong_code))
