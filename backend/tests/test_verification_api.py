"""PR #44 HTTP/auth/provider integration; generated JWT keys and MockTransport only."""

import asyncio
import json
import logging
import unittest
from unittest.mock import patch
from uuid import UUID

import httpx

from app.api.verification import PATH
from app.main import create_app
from app.schemas.verification import VerificationInput
from app.security.jwt import JwtVerifier
from app.security.verification_limits import VerificationLimiter
from app.services.nts import BusinessValidation, NtsClient
from app.services.verification import VerificationForbidden, VerificationRuntime
from test_auth import SETTINGS, jwk, token
from test_nts import KEY, NAME, NUMBER, validation_body
from app.core.config import NtsSettings

VALUES = dict(business_number=NUMBER, opening_date="2000-02-29", representative_name=NAME)


class PausedStream(httpx.AsyncByteStream):
    def __init__(self, *, block_close=False):
        self.started = asyncio.Event()
        self.closing = asyncio.Event()
        self.closed = False
        self.allow_close = asyncio.Event()
        if not block_close:
            self.allow_close.set()

    async def __aiter__(self):
        self.started.set()
        await asyncio.Event().wait()
        yield b""

    async def aclose(self):
        self.closing.set()
        await self.allow_close.wait()
        self.closed = True


class VerificationAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.jwks_failure = False
        self.provider = lambda request: httpx.Response(200, json=validation_body())
        self.now = 0.0

        async def keys(request):
            if self.jwks_failure:
                raise httpx.ConnectError("synthetic-private-jwks-host")
            return httpx.Response(200, json={"keys": [jwk()]})

        async def nts(request):
            self.calls.append(request)
            return self.provider(request)

        self.jwks = httpx.AsyncClient(transport=httpx.MockTransport(keys))
        self.nts = await NtsClient(NtsSettings(KEY), transport=httpx.MockTransport(nts)).__aenter__()
        self.runtime = VerificationRuntime(JwtVerifier(SETTINGS, self.jwks), self.nts,
            VerificationLimiter(clock=lambda: self.now))
        self.app = create_app(verification_runtime=self.runtime)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(self.app), base_url="https://test.invalid")
        self.headers = {"authorization": "Bearer " + token()}

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.nts.__aexit__()
        await self.jwks.aclose()

    async def post(self, **kwargs):
        kwargs.setdefault("headers", self.headers)
        if "content" not in kwargs and "json" not in kwargs:
            kwargs["json"] = VALUES
        return await self.http.post(PATH, **kwargs)

    def error(self, response, status, code, fields=None):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["content-type"], "application/json")
        error = response.json()["error"]
        self.assertEqual(set(error), {"code", "message", "fields"})
        self.assertEqual(error["code"], code)
        self.assertEqual(error["fields"], [] if fields is None else fields)
        for secret in (KEY, NUMBER, NAME, self.headers["authorization"]):
            self.assertNotIn(secret, response.text)

    async def test_real_jwt_and_provider_normalization_minimal_success(self):
        response = await self.post(json=dict(business_number="000-00-00001",
            opening_date="2000-02-29", representative_name=" " + NAME + " "))
        self.assertEqual(response.json(), {"item": {"matched": True, "business_state": "active"}})
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(json.loads(self.calls[0].content), {"businesses": [
            {"b_no": NUMBER, "start_dt": "20000229", "p_nm": NAME}]})
        self.assertEqual(len(self.runtime.limiter._attempts), 1)

    async def test_all_provider_states_and_explicit_null_on_mismatch(self):
        for code, state in (("01", "active"), ("02", "suspended"), ("03", "closed")):
            body = validation_body()
            body["data"][0]["status"]["b_stt_cd"] = code
            self.provider = lambda request: httpx.Response(200, json=body)
            self.assertEqual((await self.post()).json(), {"item": {"matched": True, "business_state": state}})
        self.now = 60
        self.provider = lambda request: httpx.Response(200, json=validation_body("02"))
        self.assertEqual((await self.post()).json(), {"item": {"matched": False, "business_state": None}})

    async def test_missing_invalid_expired_claims_and_duplicate_authorization_block_provider(self):
        headers = [{}, {"authorization": "Bearer invalid"}, {"authorization": "Basic synthetic"},
            {"authorization": "Bearer " + token(claims={"exp": 1})},
            {"authorization": "Bearer " + token(remove=("sub",))},
            [("authorization", self.headers["authorization"])] * 2]
        for value in headers:
            self.error(await self.post(headers=value), 401, "AUTHENTICATION_REQUIRED")
        self.assertEqual(self.calls, [])
        self.assertEqual(len(self.runtime.limiter._attempts), 0)

    async def test_jwks_failure_is_503_and_never_calls_provider(self):
        self.jwks_failure = True
        self.error(await self.post(), 503, "VERIFICATION_UNAVAILABLE")
        self.assertEqual(self.calls, [])

    async def test_strict_fields_calendar_and_normalizer_errors_never_consume_quota(self):
        for field, value in (("business_number", 123), ("business_number", True),
            ("business_number", "１２３４５６７８９０"), ("opening_date", "20250229"),
            ("opening_date", None), ("representative_name", ""),
            ("representative_name", "x" * 101), ("representative_name", "x\ny"),
            ("representative_name", "\ud800")):
            with self.subTest(field=field, kind=type(value).__name__):
                # ensure_ascii lets an invalid surrogate reach JSON parsing safely.
                body = json.dumps({**VALUES, field: value}).encode()
                response = await self.post(content=body, headers={**self.headers, "content-type": "application/json"})
                self.error(response, 422, "VALIDATION_ERROR", [field])
        for field in VALUES:
            self.error(await self.post(json={k: v for k, v in VALUES.items() if k != field}),
                       422, "VALIDATION_ERROR", [field])
        self.assertEqual(self.calls, [])
        self.assertEqual(len(self.runtime.limiter._attempts), 0)

    async def test_extra_fields_duplicate_json_invalid_encoding_shape_and_media_type(self):
        for body in (b'not-json', b'{"private-extra":1}', b'null', b'[]', b'"text"',
                     b'{"business_number":"a","business_number":"b"}', b'{"x":NaN}', b'\xff',
                     b'[' * 1100 + b']' * 1100):
            self.error(await self.post(content=body, headers={**self.headers, "content-type": "application/json"}),
                       422, "VALIDATION_ERROR")
        self.error(await self.post(json={**VALUES, "user_id": "untrusted"}), 422, "VALIDATION_ERROR")
        self.error(await self.post(content=json.dumps(VALUES), headers=self.headers), 422, "VALIDATION_ERROR")
        self.error(await self.http.post(PATH + "?user_id=untrusted", json=VALUES, headers=self.headers),
                   422, "VALIDATION_ERROR")
        self.assertEqual(self.calls, [])

    async def test_actual_utf8_bytes_4096_pass_4097_reject_even_with_false_content_length(self):
        body = json.dumps({**VALUES, "representative_name": "가상 대표자"}, ensure_ascii=False).encode()
        headers = {**self.headers, "content-type": "application/json", "content-length": "1"}
        exact = body + b" " * (4096 - len(body))
        self.assertEqual((await self.post(content=exact, headers=headers)).status_code, 200)
        self.error(await self.post(content=exact + b" ", headers=headers), 413, "REQUEST_TOO_LARGE")
        self.assertEqual(len(self.calls), 1)

    async def test_chunked_body_limit_without_content_length_and_early_stop(self):
        visited = []
        async def content():
            for chunk in (b" " * 2000, b" " * 2097, b"never-read"):
                visited.append(len(chunk))
                yield chunk
        response = await self.post(content=content(), headers={**self.headers, "content-type": "application/json"})
        self.error(response, 413, "REQUEST_TOO_LARGE")
        self.assertEqual(visited, [2000, 2097])
        self.assertEqual(self.calls, [])

    async def test_provider_http_errors_are_not_retried_or_disguised_as_mismatch(self):
        for status in (401, 403, 429, 500, 503, 400, 302):
            self.now += 60
            self.provider = lambda request: httpx.Response(status, text=KEY + NUMBER + NAME)
            before = len(self.calls)
            self.error(await self.post(), 503, "VERIFICATION_UNAVAILABLE")
            self.assertEqual(len(self.calls), before + 1)

    async def test_invalid_provider_response_is_502(self):
        self.provider = lambda request: httpx.Response(200, json={"provider-private": KEY})
        self.error(await self.post(), 502, "VERIFICATION_INVALID_RESPONSE")

    async def test_user_and_global_rate_limits_retry_after_and_input_failures(self):
        for _ in range(3):
            self.assertEqual((await self.post()).status_code, 200)
        response = await self.post()
        self.error(response, 429, "VERIFICATION_RATE_LIMITED")
        self.assertEqual(response.headers["retry-after"], "60")
        self.assertEqual(len(self.calls), 3)
        self.now = 60
        for index in range(10):
            headers = {"authorization": "Bearer " + token(claims={"sub": str(UUID(int=index + 1))})}
            for _ in range(3):
                self.assertEqual((await self.post(headers=headers)).status_code, 200)
        headers = {"authorization": "Bearer " + token(claims={"sub": str(UUID(int=99))})}
        self.error(await self.post(headers=headers), 429, "VERIFICATION_RATE_LIMITED")
        self.assertEqual(len(self.calls), 33)

    async def test_overall_deadline_includes_jwt_and_never_calls_provider(self):
        self.runtime.deadline_seconds = 0.01
        async def slow_verify(value):
            await asyncio.Event().wait()
        with patch.object(self.runtime.verifier, "verify", side_effect=slow_verify):
            self.error(await self.post(), 504, "VERIFICATION_TIMEOUT")
        self.assertEqual(self.calls, [])

    async def test_overall_timeout_closes_stream_and_allows_next_call(self):
        stream = PausedStream()
        self.provider = lambda request: httpx.Response(200, headers={"content-type": "application/json"}, stream=stream)
        self.runtime.deadline_seconds = 0.02
        self.error(await self.post(), 504, "VERIFICATION_TIMEOUT")
        self.assertTrue(stream.closed)
        self.assertEqual(len(self.runtime.limiter._active), 0)
        self.provider = lambda request: httpx.Response(200, json=validation_body())
        self.assertEqual((await self.post()).status_code, 200)

    async def test_provider_own_timeout_is_504_with_cleanup(self):
        stream = PausedStream()
        self.nts.settings = NtsSettings(KEY, 0.01)
        self.provider = lambda request: httpx.Response(200, headers={"content-type": "application/json"}, stream=stream)
        self.error(await self.post(), 504, "VERIFICATION_TIMEOUT")
        self.assertTrue(stream.closed)

    async def test_caller_cancel_keeps_slot_until_stream_cleanup_finishes(self):
        stream = PausedStream(block_close=True)
        self.provider = lambda request: httpx.Response(200, headers={"content-type": "application/json"}, stream=stream)
        task = asyncio.create_task(self.post())
        try:
            await asyncio.wait_for(stream.started.wait(), 1)
            task.cancel()
            await asyncio.wait_for(stream.closing.wait(), 1)
            response = await self.post()
            self.error(response, 429, "VERIFICATION_RATE_LIMITED")
            self.assertNotIn("retry-after", response.headers)
        finally:
            stream.allow_close.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(stream.closed)
        self.provider = lambda request: httpx.Response(200, json=validation_body())
        self.assertEqual((await self.post()).status_code, 200)

    async def test_three_global_slots_and_user_slot_reject_without_provider_call(self):
        streams = [PausedStream() for _ in range(3)]
        self.provider = lambda request: httpx.Response(200, headers={"content-type": "application/json"}, stream=streams[len(self.calls) - 1])
        tasks = []
        try:
            for i in range(3):
                headers = {"authorization": "Bearer " + token(claims={"sub": str(UUID(int=100+i))})}
                tasks.append(asyncio.create_task(self.post(headers=headers)))
                await asyncio.wait_for(streams[i].started.wait(), 1)
            self.error(await self.post(), 429, "VERIFICATION_RATE_LIMITED")
            self.assertEqual(len(self.calls), 3)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        self.assertTrue(all(stream.closed for stream in streams))
        self.assertEqual(len(self.runtime.limiter._active), 0)

    async def test_unexpected_exception_and_reserved_forbidden_are_safe(self):
        self.provider = lambda request: (_ for _ in ()).throw(RuntimeError(KEY + NUMBER + NAME))
        # NtsClient sanitizes unexpected outbound failures to unavailable.
        self.error(await self.post(), 503, "VERIFICATION_UNAVAILABLE")
        with patch.object(self.runtime, "validate", side_effect=RuntimeError(KEY + NUMBER + NAME)):
            with self.assertLogs("app.api.verification", logging.ERROR) as logs:
                self.error(await self.post(), 500, "INTERNAL_ERROR")
            self.assertNotIn(KEY, str(logs.output))
        with patch.object(self.runtime, "validate", side_effect=VerificationForbidden()):
            self.error(await self.post(), 403, "VERIFICATION_FORBIDDEN")

    async def test_input_repr_logs_and_openapi_do_not_expose_inputs_and_default_app_stays_off(self):
        self.assertNotIn(NUMBER, repr(VerificationInput(**VALUES)))
        with self.assertLogs("httpx", logging.INFO) as logs:
            self.assertEqual((await self.post()).status_code, 200)
        for secret in (KEY, NUMBER, NAME, self.headers["authorization"]):
            self.assertNotIn(secret, str(logs.output))
        schema = self.app.openapi()
        operation = schema["paths"][PATH]["post"]
        self.assertTrue(operation["security"])
        self.assertEqual(operation["requestBody"]["content"]["application/json"]["schema"]["required"], list(VALUES))
        self.assertNotIn(PATH, create_app().openapi()["paths"])
        self.assertEqual((await self.http.get("/health")).json(), {"status": "ok"})
        self.assertEqual((await self.http.get(PATH)).headers["cache-control"], "no-store")

    async def test_bad_internal_result_never_becomes_success(self):
        with patch.object(self.nts, "validate", return_value=BusinessValidation(NUMBER, True, None)):
            self.error(await self.post(), 502, "VERIFICATION_INVALID_RESPONSE")
