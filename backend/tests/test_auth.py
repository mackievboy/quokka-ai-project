"""Real signature verification using generated fake keys; all HTTP uses MockTransport."""

import asyncio
import base64
import dataclasses
import json
import time
import traceback
import unittest
from unittest.mock import patch
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from starlette.requests import Request

from app.core.config import JwtSettings
from app.security.dependencies import authentication_dependency
from app.security.errors import AuthenticationUnavailable, InvalidAccessToken, MissingAccessToken
from app.security.jwks import MAX_JWKS_BYTES
from app.security.jwt import MAX_TOKEN_BYTES, JwtVerifier, jwt_verifier

EC_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
USER_ID = "11111111-1111-4111-8111-111111111111"
SETTINGS = JwtSettings("https://auth.example.invalid", "authenticated", ("ES256", "RS256"))


def jwk(key=EC_KEY, kid="key-1", algorithm="ES256"):
    parser = jwt.algorithms.ECAlgorithm if algorithm == "ES256" else jwt.algorithms.RSAAlgorithm
    return {**parser.to_jwk(key.public_key(), as_dict=True), "kid": kid, "alg": algorithm, "use": "sig"}


def token(key=EC_KEY, kid="key-1", algorithm="ES256", claims=None, remove=(), headers=None):
    now = int(time.time())
    payload = {"iss": SETTINGS.issuer, "aud": SETTINGS.audience,
               "sub": USER_ID, "iat": now - 5, "exp": now + 60}
    payload.update(claims or {})
    for name in remove:
        payload.pop(name)
    return jwt.encode(payload, key, algorithm=algorithm, headers={"kid": kid, **(headers or {})})


class PausedJwksStream(httpx.AsyncByteStream):
    """Hold a fake JWKS response open until the test releases or cancels it."""

    def __init__(self, keys):
        self.body = json.dumps({"keys": keys}).encode()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def __aiter__(self):
        self.started.set()
        await self.release.wait()
        yield self.body


class JwtVerificationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.responses = []
        self.now = [1000.0]

        async def handler(request):
            self.requests.append(request)
            await asyncio.sleep(0)
            if self.responses:
                response = self.responses.pop(0)
                if isinstance(response, Exception):
                    raise response
                return response
            return httpx.Response(200, json={"keys": [jwk(), jwk(RSA_KEY, "rsa-key", "RS256")]})

        self.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.verifier = JwtVerifier(SETTINGS, self.client, clock=lambda: self.now[0])

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_valid_es256_and_rs256_return_only_verified_identity(self):
        for key, kid, algorithm in ((EC_KEY, "key-1", "ES256"), (RSA_KEY, "rsa-key", "RS256")):
            principal = await self.verifier.verify(token(key, kid, algorithm))
            self.assertEqual(principal.user_id, UUID(USER_ID))
            self.assertNotIn(USER_ID, repr(principal))
            self.assertFalse(hasattr(principal, "role"))
            self.assertFalse(hasattr(principal, "token"))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(str(self.requests[0].url), SETTINGS.jwks_url)
        self.assertNotIn("authorization", self.requests[0].headers)
        self.assertNotIn("apikey", self.requests[0].headers)

    async def test_expired_future_wrong_claims_and_types_are_rejected(self):
        now = int(time.time())
        cases = [
            {"exp": now - 1}, {"iat": now + 60}, {"nbf": now + 60},
            {"iss": "https://other.example.invalid/auth/v1"},
            {"iss": SETTINGS.issuer + "/attacker"}, {"aud": "other-project"},
            {"aud": None}, {"aud": {}}, {"sub": "not-a-uuid"}, {"sub": 123},
            {"iat": True}, {"iat": str(now - 10)}, {"exp": str(now + 60)},
            {"exp": float("inf")}, {"exp": float("nan")},
        ]
        for claims in cases:
            with self.subTest(claims=claims):
                with self.assertRaises(InvalidAccessToken):
                    await self.verifier.verify(token(claims=claims))

    async def test_required_claims_cannot_be_missing(self):
        for name in ("iss", "aud", "sub", "exp", "iat"):
            with self.subTest(name=name):
                with self.assertRaises(InvalidAccessToken):
                    await self.verifier.verify(token(remove=(name,)))

    async def test_signature_tampering_and_other_key_are_rejected(self):
        encoded = token()
        head, payload, signature = encoded.split(".")
        raw = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        raw["sub"] = "22222222-2222-4222-8222-222222222222"
        changed = base64.urlsafe_b64encode(json.dumps(raw).encode()).rstrip(b"=").decode()
        for bad in (head + "." + changed + "." + signature, token(OTHER_KEY)):
            with self.assertRaises(InvalidAccessToken):
                await self.verifier.verify(bad)

    async def test_payload_metadata_does_not_grant_admin_or_store_permission(self):
        principal = await self.verifier.verify(token(claims={"user_metadata": {"admin": True, "store_id": "fake"}}))
        self.assertEqual(principal.user_id, UUID(USER_ID))
        self.assertFalse(hasattr(principal, "admin"))
        self.assertFalse(hasattr(principal, "store_id"))

    async def test_audience_array_uses_explicit_expected_audience(self):
        principal = await self.verifier.verify(token(claims={"aud": ["other", "authenticated"]}))
        self.assertEqual(principal.user_id, UUID(USER_ID))

    async def test_disallowed_algorithms_and_remote_key_headers_do_not_fetch(self):
        candidates = [token(key="fake-secret-" * 4, algorithm="HS256")]
        for headers in ({"jku": "https://attacker.invalid/keys"}, {"x5u": "https://attacker.invalid/cert"},
                        {"jwk": jwk(OTHER_KEY)}, {"crit": ["b64"]}, {"kid": ""}):
            candidates.append(token(headers=headers))
        for value in candidates:
            with self.assertRaises(InvalidAccessToken):
                await self.verifier.verify(value)
        self.assertEqual(self.requests, [])

    async def test_malformed_and_oversized_tokens_do_not_fetch_or_leak(self):
        for value in (None, "", "sb_secret_fake", "a.b.c", "a.b.", "fake token", "a" * (MAX_TOKEN_BYTES + 1)):
            with self.assertRaises(InvalidAccessToken) as caught:
                await self.verifier.verify(value)
            self.assertNotIn("sb_secret_fake", str(caught.exception))
        self.assertEqual(self.requests, [])

    async def test_concurrent_verification_coalesces_initial_fetch(self):
        encoded = token()
        users = await asyncio.gather(*(self.verifier.verify(encoded) for _ in range(20)))
        self.assertTrue(all(user.user_id == UUID(USER_ID) for user in users))
        self.assertEqual(len(self.requests), 1)

    async def test_unknown_kid_flood_is_throttled_and_new_key_refreshes(self):
        await self.verifier.verify(token())
        for index in range(10):
            with self.assertRaises(InvalidAccessToken):
                await self.verifier.verify(token(kid=f"unknown-{index}"))
        self.assertEqual(len(self.requests), 1)
        self.now[0] += 31
        self.responses.append(httpx.Response(200, json={"keys": [jwk(OTHER_KEY, "rotated")]}))
        principal = await self.verifier.verify(token(OTHER_KEY, "rotated"))
        self.assertEqual(principal.user_id, UUID(USER_ID))
        self.assertEqual(len(self.requests), 2)

    async def test_expired_cache_never_falls_back_to_stale_keys(self):
        await self.verifier.verify(token())
        self.now[0] += 301
        self.responses.append(httpx.ReadTimeout("fake_sensitive_error"))
        for _ in range(2):
            with self.assertRaises(AuthenticationUnavailable):
                await self.verifier.verify(token())
        self.assertEqual(len(self.requests), 2)

    async def test_removed_key_is_rejected_after_refresh(self):
        await self.verifier.verify(token())
        self.now[0] += 301
        self.responses.append(httpx.Response(200, json={"keys": [jwk(OTHER_KEY, "rotated")]}))
        with self.assertRaises(InvalidAccessToken):
            await self.verifier.verify(token())

    async def test_failed_unknown_key_refresh_remains_unavailable_during_cooldown(self):
        await self.verifier.verify(token())
        self.now[0] += 31
        self.responses.append(httpx.Response(503))
        for kid in ("new-1", "new-2"):
            with self.assertRaises(AuthenticationUnavailable):
                await self.verifier.verify(token(kid=kid))
        # A still-valid cached key can continue to verify during this failed refresh.
        self.assertEqual((await self.verifier.verify(token())).user_id, UUID(USER_ID))
        self.assertEqual(len(self.requests), 2)

    async def test_cancelled_refresh_is_unavailable_until_retry_and_then_recovers(self):
        await self.verifier.verify(token())
        self.now[0] += 31
        stream = PausedJwksStream([jwk(OTHER_KEY, "rotated")])
        response = httpx.Response(200, stream=stream)
        self.responses.append(response)
        refresh = asyncio.create_task(self.verifier.verify(token(OTHER_KEY, "rotated")))
        try:
            await asyncio.wait_for(stream.started.wait(), 1)
        finally:
            refresh.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await refresh
        self.assertTrue(response.is_closed)
        # Cancellation did not establish whether the new key/token was valid.
        for kid in ("rotated", "another-new-key"):
            with self.assertRaises(AuthenticationUnavailable):
                await self.verifier.verify(token(OTHER_KEY, kid))
        self.assertEqual((await self.verifier.verify(token())).user_id, UUID(USER_ID))
        self.assertEqual(len(self.requests), 2)
        self.now[0] += 31
        self.responses.append(httpx.Response(200, json={"keys": [jwk(OTHER_KEY, "rotated")]}))
        self.assertEqual((await self.verifier.verify(token(OTHER_KEY, "rotated"))).user_id, UUID(USER_ID))
        with self.assertRaises(InvalidAccessToken):
            await self.verifier.verify(token(kid="still-unknown"))
        self.assertEqual(len(self.requests), 3)

    async def test_cancelled_refresh_never_uses_expired_keys(self):
        await self.verifier.verify(token())
        self.now[0] += 301
        stream = PausedJwksStream([jwk()])
        response = httpx.Response(200, stream=stream)
        self.responses.append(response)
        refresh = asyncio.create_task(self.verifier.verify(token()))
        try:
            await asyncio.wait_for(stream.started.wait(), 1)
        finally:
            refresh.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await refresh
        self.assertTrue(response.is_closed)
        with self.assertRaises(AuthenticationUnavailable):
            await self.verifier.verify(token())
        self.assertEqual(len(self.requests), 2)

    async def test_cancelling_waiter_does_not_interrupt_shared_key_fetch(self):
        stream = PausedJwksStream([jwk()])
        response = httpx.Response(200, stream=stream)
        self.responses.append(response)
        leader = asyncio.create_task(self.verifier.verify(token()))
        waiter = None
        try:
            await asyncio.wait_for(stream.started.wait(), 1)
            waiter = asyncio.create_task(self.verifier.verify(token()))
            await asyncio.sleep(0)
            waiter.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiter
            stream.release.set()
            self.assertEqual((await asyncio.wait_for(leader, 1)).user_id, UUID(USER_ID))
            self.assertEqual((await self.verifier.verify(token())).user_id, UUID(USER_ID))
            self.assertEqual(len(self.requests), 1)
            self.assertTrue(response.is_closed)
        finally:
            for task in (leader, waiter):
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_timeout_redirect_and_invalid_json_are_sanitized(self):
        encoded = token()
        for response in (httpx.ReadTimeout("fake_sensitive_error"),
                         httpx.Response(302, headers={"Location": "https://attacker.invalid/"}),
                         httpx.Response(200, text="fake_sensitive_error"), httpx.Response(500)):
            with self.subTest(response=type(response).__name__):
                self.now[0] += 31
                self.responses.append(response)
                with self.assertRaises(AuthenticationUnavailable) as caught:
                    await self.verifier.verify(encoded)
                rendered = "".join(traceback.format_exception(caught.exception))
                self.assertNotIn(encoded, rendered)
                self.assertNotIn("fake_sensitive_error", rendered)
        self.assertTrue(all(str(request.url) == SETTINGS.jwks_url for request in self.requests))

    async def test_total_fetch_deadline_closes_slow_response(self):
        class SlowStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'{"keys":['
                await asyncio.sleep(10)
                yield b"]}"

        response = httpx.Response(200, stream=SlowStream())
        self.responses.append(response)
        verifier = JwtVerifier(dataclasses.replace(SETTINGS, request_timeout=0.05), self.client)
        with self.assertRaises(AuthenticationUnavailable):
            await verifier.verify(token())
        self.assertTrue(response.is_closed)

    async def test_empty_malformed_duplicate_private_or_oversized_jwks_are_rejected(self):
        bad_payloads = [None, [], {}, {"keys": []}, {"keys": [None]},
                        {"keys": [jwk(), jwk()]}, {"keys": [{**jwk(), "d": "fake_private"}]},
                        {"keys": [jwk()] * 65}, {"keys": [{**jwk(), "x": "invalid"}]},
                        {"keys": [{**jwk(), "alg": "RS256"}]}]
        for payload in bad_payloads:
            self.now[0] += 31
            self.responses.append(httpx.Response(200, json=payload))
            with self.assertRaises(AuthenticationUnavailable):
                await self.verifier.verify(token())
        self.now[0] += 31
        self.responses.append(httpx.Response(200, content=b" " * (MAX_JWKS_BYTES + 1)))
        with self.assertRaises(AuthenticationUnavailable):
            await self.verifier.verify(token())

    async def test_weak_rsa_and_compressed_jwks_are_rejected(self):
        weak_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        for response in (
            httpx.Response(200, json={"keys": [jwk(weak_key, "weak", "RS256")]}),
            httpx.Response(200, headers={"Content-Encoding": "gzip"}),
        ):
            self.now[0] += 31
            self.responses.append(response)
            with self.assertRaises(AuthenticationUnavailable):
                await self.verifier.verify(token())

    async def test_dependency_reads_only_one_bearer_header(self):
        dependency = authentication_dependency(self.verifier)
        encoded = token()
        request = Request({"type": "http", "headers": [(b"authorization", ("bEaReR " + encoded).encode())]})
        self.assertEqual((await dependency(request)).user_id, UUID(USER_ID))
        for headers, error in (
            ([], MissingAccessToken), ([(b"cookie", ("access_token=" + encoded).encode())], MissingAccessToken),
            ([(b"authorization", b"Basic fake")], InvalidAccessToken),
            ([(b"authorization", b"Bearer fake"), (b"authorization", b"Bearer fake")], InvalidAccessToken),
            ([(b"authorization", b"Bearer")], InvalidAccessToken),
        ):
            with self.subTest(error=error.__name__):
                with self.assertRaises(error):
                    await dependency(Request({"type": "http", "headers": headers}))

    async def test_client_lifecycle_is_closed_and_tls_is_not_disabled(self):
        with patch("app.security.jwt.httpx.AsyncClient", return_value=self.client) as factory:
            async with jwt_verifier(SETTINGS) as verifier:
                self.assertEqual((await verifier.verify(token())).user_id, UUID(USER_ID))
            self.assertTrue(self.client.is_closed)
            self.assertTrue(factory.call_args.kwargs["verify"])
            self.assertFalse(factory.call_args.kwargs["follow_redirects"])
            self.assertFalse(factory.call_args.kwargs["trust_env"])

    async def test_dependency_preserves_key_outage_as_a_separate_failure(self):
        self.responses.append(httpx.Response(503))
        dependency = authentication_dependency(self.verifier)
        request = Request({"type": "http", "headers": [(b"authorization", ("Bearer " + token()).encode())]})
        with self.assertRaises(AuthenticationUnavailable):
            await dependency(request)
