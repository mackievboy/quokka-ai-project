"""Current LLM wire consumer regressions; all outbound HTTP uses MockTransport."""

import asyncio
import copy
from dataclasses import replace
import inspect
import json
import logging
import runpy
import traceback
import unittest
from unittest.mock import patch

import httpx

from app.services import llm_client
from app.services.llm_client import LLMClient, LLMClientConfigurationError, LLMClientError, LLMClientSettings

PRIVATE_INPUT = "SYNTHETIC_PRIVATE_OWNER_INPUT"
PRIVATE_OUTPUT = "SYNTHETIC_PRIVATE_PROVIDER_CONTENT"
SECRET = "SYNTHETIC_SECRET_NEVER_EXPOSE"
SETTINGS = LLMClientSettings("https://llm.example.invalid/generate", 1, 0.1, 4096, 8192, 2)
REQUEST = {"store": {"name": PRIVATE_INPUT, "category": "분식", "menus": [{"name": "가상메뉴", "price": 0}]},
           "today": {"featured": {"name": "가상메뉴", "price": None}, "place": "가상광장",
                     "start_at": "2026-12-07T17:00:00+09:00", "end_at": "2026-12-07T22:00:00+09:00"}}
RESPONSE = {"content": {"analysis": PRIVATE_OUTPUT, "concept": "synthetic concept", "ad_title": "가상제목",
    "promo_copy": "가상문구", "instagram_caption": "synthetic caption", "hashtags": ["#가상"],
    "landing_intro": "synthetic intro", "image_prompt": {"positive": "empty background", "negative": "food, text"}},
    "issues": [], "meta": {"model": "fake", "elapsed_seconds": 0.1, "input_tokens": 10, "output_tokens": 20}}


class TrackedTransport(httpx.MockTransport):
    def __init__(self, handler):
        super().__init__(handler)
        self.closed = False
        self.fail_close = False

    async def aclose(self):
        self.closed = True
        if self.fail_close:
            raise RuntimeError(SECRET)
        await super().aclose()


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks=(), *, delay=0, pause=False):
        self.chunks, self.delay, self.pause = chunks, delay, pause
        self.started = asyncio.Event()
        self.closed = False

    async def __aiter__(self):
        self.started.set()
        if self.pause:
            await asyncio.Event().wait()
        for chunk in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield chunk

    async def aclose(self):
        self.closed = True


class LLMSettingsTests(unittest.TestCase):
    def test_only_explicit_https_generate_endpoint_without_credentials_or_query(self):
        for endpoint in (None, "", "http://llm.invalid/generate", "https://llm.invalid/other",
                         "https://llm.invalid/generate/", "https://llm.invalid/generate?key=" + SECRET,
                         "https://" + SECRET + "@llm.invalid/generate", "https://llm.invalid/generate#fragment",
                         "https://llm.invalid:99999/generate", "https://llm.invalid/\ngenerate"):
            with self.subTest(kind=type(endpoint).__name__), self.assertRaises(LLMClientConfigurationError) as caught:
                replace(SETTINGS, endpoint=endpoint)
            self.assertNotIn(SECRET, str(caught.exception))
        self.assertNotIn("llm.example", repr(SETTINGS))

    def test_all_budgets_are_explicit_positive_and_connect_is_within_total(self):
        for field in ("timeout_seconds", "connect_timeout_seconds"):
            for value in (None, True, 0, -1, "1", float("inf"), float("nan"), 10**400):
                with self.subTest(field=field, kind=type(value).__name__), self.assertRaises(LLMClientConfigurationError):
                    replace(SETTINGS, **{field: value})
        for field in ("max_request_bytes", "max_response_bytes", "max_connections"):
            for value in (None, True, 0, -1, 1.5):
                with self.subTest(field=field, value=value), self.assertRaises(LLMClientConfigurationError):
                    replace(SETTINGS, **{field: value})
        with self.assertRaises(LLMClientConfigurationError):
            replace(SETTINGS, connect_timeout_seconds=2)

    def test_import_does_not_read_environment_or_create_http_clients(self):
        with (patch("os.getenv") as env, patch("httpx.AsyncClient") as client,
              patch("httpx.AsyncHTTPTransport") as transport):
            runpy.run_path(llm_client.__file__)
            env.assert_not_called()
            client.assert_not_called()
            transport.assert_not_called()


class LLMClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.reply = lambda request: httpx.Response(200, json=RESPONSE)

        async def handler(request):
            self.requests.append(request)
            response = self.reply(request)
            return await response if inspect.isawaitable(response) else response

        self.transport = TrackedTransport(handler)
        self.client = await LLMClient(SETTINGS, transport=self.transport).__aenter__()

    async def asyncTearDown(self):
        await self.client.__aexit__()

    async def failure(self, kind, payload=REQUEST):
        with self.assertRaises(LLMClientError) as caught:
            await self.client.generate(payload)
        self.assertEqual(caught.exception.kind, kind)
        rendered = "".join(traceback.format_exception(caught.exception)) + repr(caught.exception)
        for secret in (SECRET, PRIVATE_INPUT, PRIVATE_OUTPUT, "llm.example.invalid"):
            self.assertNotIn(secret, rendered)
        return caught.exception

    async def test_one_post_preserves_private_result_and_does_not_add_auth_or_mutate_input(self):
        original = copy.deepcopy(REQUEST)
        result = await self.client.generate(REQUEST)
        self.assertEqual(REQUEST, original)
        self.assertEqual(result.content, RESPONSE["content"])
        self.assertEqual(result.issues, ())
        self.assertEqual(result.meta, RESPONSE["meta"])
        self.assertNotIn(PRIVATE_OUTPUT, repr(result))
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(str(request.url), SETTINGS.endpoint)
        self.assertEqual(json.loads(request.content), REQUEST)
        self.assertNotIn("authorization", request.headers)
        self.assertEqual(request.headers["accept-encoding"], "identity")

    async def test_200_with_issues_is_preserved_without_auto_regeneration_or_business_validation(self):
        body = copy.deepcopy(RESPONSE)
        body["content"]["ad_title"] = "가" * 13
        body["issues"] = [{"field": "ad_title", "code": "TOO_LONG", "message": "synthetic issue"}]
        self.reply = lambda request: httpx.Response(200, json=body)
        # The caller/LLM own business limits. This client must not truncate or
        # select menus, clamp prices, fill null prices or invent calendar policy.
        payload = copy.deepcopy(REQUEST)
        payload["store"]["name"] = "가" * 50
        payload["store"]["menus"] = [{"name": "가상메뉴", "price": 100000000}] * 11
        result = await self.client.generate(payload)
        self.assertEqual(result.issues, tuple(body["issues"]))
        self.assertEqual(result.content["ad_title"], "가" * 13)
        self.assertEqual(json.loads(self.requests[0].content), payload)
        self.assertEqual(len(self.requests), 1)

    async def test_private_columns_nested_values_non_json_and_extra_fields_never_leave_client(self):
        variants = [None, [], {**REQUEST, "token": SECRET}]
        for path, value in ((["store", "business_number"], SECRET),
                            (["store", "name"], {"token": SECRET}),
                            (["store", "menus", 0, "token"], SECRET),
                            (["today", "featured", "token"], SECRET),
                            (["today", "featured", "name"], {"token": SECRET}),
                            (["today", "featured", "price"], True),
                            (["today", "mood"], {"token": SECRET}),
                            (["today", "start_at"], float("nan"))):
            payload = copy.deepcopy(REQUEST)
            current = payload
            for key in path[:-1]:
                current = current[key]
            current[path[-1]] = value
            variants.append(payload)
        variants.append({**REQUEST, "today": set()})
        cyclic = copy.deepcopy(REQUEST)
        cyclic["today"]["featured"] = cyclic
        variants.append(cyclic)
        variants.append({**REQUEST, "store": {**REQUEST["store"], "name": "\ud800"}})
        for payload in variants:
            await self.failure("invalid_input", payload)
        self.assertEqual(self.requests, [])

    async def test_actual_utf8_request_boundary_is_checked_before_http(self):
        size = len(json.dumps(REQUEST, ensure_ascii=False, separators=(",", ":")).encode())
        self.client.settings = replace(SETTINGS, max_request_bytes=size)
        await self.client.generate(REQUEST)
        self.client.settings = replace(SETTINGS, max_request_bytes=size-1)
        await self.failure("invalid_input")
        self.assertEqual(len(self.requests), 1)

    async def test_status_code_pairs_and_only_allowlisted_error_fields_are_preserved(self):
        for status, code, kind in ((400, "INVALID_REQUEST", "input_rejected"),
                                  (500, "GENERATION_REFUSED", "refused"),
                                  (500, "INTERNAL_ERROR", "remote_error"),
                                  (503, "SERVICE_UNAVAILABLE", "unavailable")):
            self.reply = lambda request: httpx.Response(status, json={"error": {"code": code,
                "message": SECRET, "fields": ["store.name", "today.featured.price", "store.menus[0].price",
                    "store.menus[1].name", SECRET, "store.menus[" + "9" * 5000 + "].name", "store.name"]}})
            error = await self.failure(kind)
            self.assertEqual(error.http_status, status)
            self.assertEqual(error.fields, ("store.name", "today.featured.price", "store.menus[0].price") if status == 400 else ())
        self.assertEqual(len(self.requests), 4)

    async def test_unknown_http_status_and_redirect_do_not_follow_or_retry(self):
        for status in (201, 202, 302, 307, 401, 403, 404, 405, 429, 502, 504):
            self.reply = lambda request: httpx.Response(status, text=SECRET,
                headers={"location": "https://other.invalid/" + SECRET})
            before = len(self.requests)
            error = await self.failure("http_error")
            self.assertEqual(error.http_status, status)
            self.assertEqual(len(self.requests), before + 1)

    async def test_malformed_200_shapes_metadata_and_unknown_fields_are_rejected(self):
        variants = [None, [], {}, {**RESPONSE, "extra": SECRET}]
        for key in RESPONSE:
            variants.append({k: v for k, v in RESPONSE.items() if k != key})
        for path, value in ((["content", "analysis"], None), (["content", "extra"], SECRET),
            (["content", "hashtags"], [True]), (["content", "image_prompt"], {}),
            (["issues"], [{"field": "ad_title", "code": "TOO_LONG"}]), (["issues"], None),
            (["meta", "elapsed_seconds"], -1), (["meta", "elapsed_seconds"], True),
            (["meta", "elapsed_seconds"], 10**400), (["meta", "input_tokens"], True),
            (["meta", "output_tokens"], -1), (["meta", "model"], None)):
            body = copy.deepcopy(RESPONSE)
            current = body
            for key in path[:-1]:
                current = current[key]
            current[path[-1]] = value
            variants.append(body)
        for body in variants:
            self.reply = lambda request: httpx.Response(200, json=body)
            await self.failure("invalid_response")

    async def test_malformed_errors_do_not_expose_upstream_messages(self):
        for body in ({"detail": SECRET}, {"error": {"code": SECRET, "message": SECRET, "fields": []}},
                     {"error": {"code": "INVALID_REQUEST", "message": SECRET, "fields": [True]}},
                     {"error": {"code": "INTERNAL_ERROR", "message": SECRET, "fields": []}}):
            self.reply = lambda request: httpx.Response(400, json=body)
            await self.failure("invalid_response")

    async def test_invalid_json_encoding_duplicates_and_content_type_close_stream(self):
        for content, headers in ((b'not-json', {"content-type":"application/json"}),
            (b'\xff', {"content-type":"application/json"}),
            (b'{"x":1,"x":2}', {"content-type":"application/json"}),
            (b'{"meta":NaN}', {"content-type":"application/json"}),
            (b'{}', {"content-type":"text/html"}),
            (b'{}', {"content-type":"application/json", "content-encoding":"gzip"})):
            stream = Stream([content])
            self.reply = lambda request: httpx.Response(200, stream=stream, headers=headers)
            await self.failure("invalid_response")
            self.assertTrue(stream.closed)

    async def test_actual_response_limit_stops_early_and_accepts_exact_boundary(self):
        body = json.dumps(RESPONSE, ensure_ascii=False, separators=(",", ":")).encode()
        self.client.settings = replace(SETTINGS, max_response_bytes=len(body))
        self.reply = lambda request: httpx.Response(200, content=body, headers={"content-type":"application/json", "content-length":"1"})
        await self.client.generate(REQUEST)
        stream = Stream([body, b" "])
        self.reply = lambda request: httpx.Response(200, stream=stream, headers={"content-type":"application/json", "content-length":"1"})
        await self.failure("invalid_response")
        self.assertTrue(stream.closed)

    async def test_total_deadline_includes_headers_and_entire_body_without_retry(self):
        self.client.settings = replace(SETTINGS, timeout_seconds=0.02, connect_timeout_seconds=0.01)
        async def delayed_headers(request):
            await asyncio.Event().wait()
        self.reply = delayed_headers
        await self.failure("timeout")
        stream = Stream([b"{", b" ", b"}"], delay=0.015)
        self.reply = lambda request: httpx.Response(200, stream=stream, headers={"content-type":"application/json"})
        await self.failure("timeout")
        self.assertTrue(stream.closed)
        self.assertEqual(len(self.requests), 2)

    async def test_cancellation_closes_response_and_same_client_is_reusable(self):
        stream = Stream(pause=True)
        self.reply = lambda request: httpx.Response(200, stream=stream, headers={"content-type":"application/json"})
        task = asyncio.create_task(self.client.generate(REQUEST))
        await asyncio.wait_for(stream.started.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(stream.closed)
        self.reply = lambda request: httpx.Response(200, json=RESPONSE)
        await self.client.generate(REQUEST)

    async def test_transport_timeouts_connection_and_unexpected_failures_are_safe_and_single_attempt(self):
        for exception, kind in ((httpx.ReadTimeout(SECRET), "timeout"),
                                (httpx.ConnectError(SECRET), "connection_error"),
                                (RuntimeError(SECRET), "internal_error")):
            def reply(request):
                raise exception
            self.reply = reply
            await self.failure(kind)
        self.assertEqual(len(self.requests), 3)

    async def test_concurrent_calls_are_isolated_and_response_cookies_are_never_forwarded(self):
        async def reply(request):
            payload = json.loads(request.content)
            await asyncio.sleep(0)
            body = copy.deepcopy(RESPONSE)
            body["content"]["ad_title"] = payload["store"]["name"]
            return httpx.Response(200, json=body, headers={"set-cookie":"private=" + SECRET + "; Path=/"})
        self.reply = reply
        payloads = [{**REQUEST, "store": {**REQUEST["store"], "name": name}} for name in ("first", "second")]
        results = await asyncio.gather(*(self.client.generate(payload) for payload in payloads))
        self.assertEqual([r.content["ad_title"] for r in results], ["first", "second"])
        await self.client.generate(REQUEST)
        self.assertTrue(all("cookie" not in request.headers for request in self.requests))

    async def test_http_logs_and_error_representations_never_include_payloads(self):
        with self.assertLogs("httpx", logging.INFO) as logs:
            await self.client.generate(REQUEST)
        for secret in (PRIVATE_INPUT, PRIVATE_OUTPUT, SECRET):
            self.assertNotIn(secret, str(logs.output))

    async def test_lifecycle_rejects_use_before_after_or_double_enter_and_closes_transport(self):
        unused = LLMClient(SETTINGS, transport=self.transport)
        with self.assertRaises(LLMClientError):
            await unused.generate(REQUEST)
        with self.assertRaises(LLMClientError):
            await self.client.__aenter__()
        await self.client.generate(REQUEST)
        await self.client.__aexit__()
        self.assertTrue(self.transport.closed)
        await self.failure("unavailable")

    async def test_failed_initialization_and_close_hide_raw_exceptions(self):
        transport = TrackedTransport(lambda request: httpx.Response(200, json=RESPONSE))
        candidate = LLMClient(SETTINGS, transport=transport)
        with patch("httpx.AsyncClient", side_effect=RuntimeError(SECRET)):
            with self.assertRaises(LLMClientError) as caught:
                await candidate.__aenter__()
        self.assertNotIn(SECRET, "".join(traceback.format_exception(caught.exception)))
        self.assertTrue(transport.closed)
        self.transport.fail_close = True
        with self.assertRaises(LLMClientError) as caught:
            await self.client.__aexit__()
        self.assertNotIn(SECRET, "".join(traceback.format_exception(caught.exception)))

    async def test_default_transport_enforces_tls_no_env_no_redirects_and_no_retry(self):
        transport = TrackedTransport(lambda request: httpx.Response(200, json=RESPONSE))
        constructor = httpx.AsyncClient
        with (patch("httpx.AsyncHTTPTransport", return_value=transport) as factory,
              patch("httpx.AsyncClient", wraps=constructor) as client_factory):
            async with LLMClient(SETTINGS) as client:
                await client.generate(REQUEST)
        self.assertEqual(factory.call_args.kwargs["retries"], 0)
        self.assertTrue(factory.call_args.kwargs["verify"])
        self.assertFalse(factory.call_args.kwargs["trust_env"])
        self.assertTrue(client_factory.call_args.kwargs["verify"])
        self.assertFalse(client_factory.call_args.kwargs["follow_redirects"])
        self.assertFalse(client_factory.call_args.kwargs["trust_env"])
        self.assertTrue(transport.closed)
