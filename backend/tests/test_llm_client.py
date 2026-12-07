"""Current LLM wire consumer regressions; all outbound HTTP uses MockTransport."""

import asyncio
import copy
from dataclasses import replace
import inspect
import json
import logging
import pickle
import ssl
from collections.abc import Mapping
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
        class UnreadableEnvironment(Mapping):
            def __getitem__(self, key):
                raise AssertionError("Environment must not be read on import.")
            def __iter__(self):
                raise AssertionError("Environment must not be iterated on import.")
            def __len__(self):
                raise AssertionError("Environment must not be inspected on import.")

        with (patch("os.getenv") as env, patch("os.environ", UnreadableEnvironment()),
              patch("httpx.AsyncClient") as client, patch("httpx.AsyncHTTPTransport") as transport):
            runpy.run_path(llm_client.__file__)
            env.assert_not_called()
            client.assert_not_called()
            transport.assert_not_called()


    def test_configuration_error_can_be_copied_and_pickled(self):
        error = LLMClientConfigurationError()
        for restored in (copy.copy(error), copy.deepcopy(error), pickle.loads(pickle.dumps(error))):
            self.assertIsInstance(restored, LLMClientConfigurationError)
            self.assertEqual(str(restored), str(error))

    def test_explicit_tls_context_requires_certificate_and_hostname_checks(self):
        context = ssl.create_default_context()
        settings = replace(SETTINGS, endpoint="https://llm.invalid/llm/generate", tls_context=context)
        self.assertIs(settings.tls_context, context)
        for bad in (True, "ca.pem", ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)):
            if isinstance(bad, ssl.SSLContext):
                bad.check_hostname = False
            with self.assertRaises(LLMClientConfigurationError):
                replace(SETTINGS, tls_context=bad)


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
        for status in (201, 202, 302, 307, 401, 403, 404, 405, 429):
            self.reply = lambda request: httpx.Response(status, text=SECRET,
                headers={"location": "https://other.invalid/" + SECRET})
            before = len(self.requests)
            error = await self.failure("http_error")
            self.assertEqual(error.http_status, status)
            self.assertEqual(len(self.requests), before + 1)

    async def test_malformed_200_required_shapes_and_metadata_are_rejected(self):
        variants = [None, [], {}]
        for key in RESPONSE:
            variants.append({k: v for k, v in RESPONSE.items() if k != key})
        for path, value in ((["content", "analysis"], None),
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
        await self.failure("client_error")

    async def test_failed_initialization_and_close_hide_raw_exceptions(self):
        transport = TrackedTransport(lambda request: httpx.Response(200, json=RESPONSE))
        candidate = LLMClient(SETTINGS, transport=transport)
        with patch("httpx.AsyncClient", side_effect=RuntimeError(SECRET)):
            with self.assertRaises(LLMClientError) as caught:
                await candidate.__aenter__()
        self.assertNotIn(SECRET, "".join(traceback.format_exception(caught.exception)))
        self.assertEqual(caught.exception.kind, "client_error")
        self.assertTrue(transport.closed)
        self.transport.fail_close = True
        with self.assertRaises(LLMClientError) as caught:
            await self.client.__aexit__()
        self.assertEqual(caught.exception.kind, "client_error")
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


    async def test_close_failure_preserves_original_error_timeout_and_cancellation(self):
        for original in (LLMClientError("refused", http_status=500), TimeoutError(), asyncio.CancelledError()):
            transport = TrackedTransport(lambda request: httpx.Response(200, json=RESPONSE))
            transport.fail_close = True
            candidate = LLMClient(SETTINGS, transport=transport)
            with self.assertRaises(type(original)) as caught:
                async with candidate:
                    raise original
            self.assertIs(caught.exception, original)
            self.assertIsNone(candidate._client)
            self.assertTrue(transport.closed)

    async def test_outer_timeout_and_actual_task_cancel_survive_failed_close(self):
        async def operation(started):
            transport = TrackedTransport(lambda request: httpx.Response(200, json=RESPONSE))
            transport.fail_close = True
            async with LLMClient(SETTINGS, transport=transport):
                started.set()
                await asyncio.Event().wait()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.02):
                await operation(asyncio.Event())
        started = asyncio.Event()
        task = asyncio.create_task(operation(started))
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_gateway_5xx_are_unavailable_without_body_or_automatic_retry(self):
        for status in (500, 501, 502, 503, 504, 599):
            for response in (httpx.Response(status, text=SECRET),
                             httpx.Response(status, content=b"not json", headers={"content-type": "application/json"}),
                             httpx.Response(status, json={"error": {"code": "FUTURE_ERROR", "message": SECRET, "fields": []}})):
                before = len(self.requests)
                self.reply = lambda request: response
                error = await self.failure("unavailable")
                self.assertEqual(error.http_status, status)
                self.assertEqual(error.request_state, "response_received")
                self.assertEqual(len(self.requests), before + 1)

    async def test_additive_response_fields_are_discarded_at_every_object_level(self):
        body = copy.deepcopy(RESPONSE)
        body["future"] = {"private": SECRET}
        body["content"]["future"] = SECRET
        body["content"]["image_prompt"]["future"] = SECRET
        body["meta"]["prompt_version"] = SECRET
        body["issues"] = [{"field": "ad_title", "code": "TOO_LONG", "message": "synthetic", "future": SECRET}]
        self.reply = lambda request: httpx.Response(200, json=body)
        result = await self.client.generate(REQUEST)
        self.assertEqual(result.content, RESPONSE["content"])
        self.assertEqual(result.meta, RESPONSE["meta"])
        self.assertEqual(result.issues, ({"field": "ad_title", "code": "TOO_LONG", "message": "synthetic"},))
        self.assertNotIn(SECRET, str((result.content, result.meta, result.issues)))
        # The result is explicitly mutable and unhashable, owned by this call.
        self.assertIsNone(type(result).__hash__)
        result.content["hashtags"].append("#local")
        self.reply = lambda request: httpx.Response(200, json=RESPONSE)
        following = await self.client.generate(REQUEST)
        self.assertEqual(following.content, RESPONSE["content"])

    async def test_delivery_state_is_conservative_and_never_enables_automatic_retry(self):
        error = await self.failure("invalid_input", {})
        self.assertEqual(error.request_state, "not_sent")
        for exception, kind, state in (
            (httpx.ConnectError(SECRET), "connection_error", "not_sent"),
            (httpx.ConnectTimeout(SECRET), "timeout", "not_sent"),
            (httpx.PoolTimeout(SECRET), "timeout", "not_sent"),
            (httpx.ReadTimeout(SECRET), "timeout", "unknown"),
            (httpx.WriteError(SECRET), "connection_error", "unknown")):
            def reply(request):
                raise exception
            self.reply = reply
            before = len(self.requests)
            error = await self.failure(kind)
            self.assertEqual(error.request_state, state)
            self.assertEqual(len(self.requests), before + 1)

    async def test_custom_tls_context_and_prefixed_path_reach_transport_without_env(self):
        context = ssl.create_default_context()
        settings = replace(SETTINGS, endpoint="https://llm.invalid/llm/generate", tls_context=context)
        transport = TrackedTransport(lambda request: httpx.Response(200, json=RESPONSE))
        constructor = httpx.AsyncClient
        with (patch("httpx.AsyncHTTPTransport", return_value=transport) as factory,
              patch("httpx.AsyncClient", wraps=constructor) as clients):
            async with LLMClient(settings) as candidate:
                await candidate.generate(REQUEST)
        self.assertIs(factory.call_args.kwargs["verify"], context)
        self.assertIs(clients.call_args.kwargs["verify"], context)
        self.assertFalse(factory.call_args.kwargs["trust_env"])
        context.check_hostname = False
        with self.assertRaises(LLMClientConfigurationError):
            async with LLMClient(settings):
                pass

    async def test_additive_error_fields_are_ignored_without_losing_known_failure(self):
        self.reply = lambda request: httpx.Response(400, json={
            "future": SECRET,
            "error": {"code": "INVALID_REQUEST", "message": SECRET,
                      "fields": ["today"], "future": SECRET}})
        error = await self.failure("input_rejected")
        self.assertEqual(error.fields, ("today",))
        self.assertEqual(error.request_state, "response_received")

    async def test_missing_required_keys_still_fail_at_each_nested_level(self):
        for path in (("content", "ad_title"), ("content", "image_prompt", "negative"),
                     ("meta", "model"), ("issues", 0, "message")):
            body = copy.deepcopy(RESPONSE)
            body["issues"] = [{"field": "ad_title", "code": "TOO_LONG", "message": "synthetic"}]
            current = body
            for key in path[:-1]:
                current = current[key]
            del current[path[-1]]
            self.reply = lambda request: httpx.Response(200, json=body)
            await self.failure("invalid_response")

    async def test_local_lifecycle_failures_are_separate_from_remote_503(self):
        candidate = LLMClient(SETTINGS, transport=self.transport)
        with self.assertRaises(LLMClientError) as caught:
            await candidate.generate(REQUEST)
        self.assertEqual(caught.exception.kind, "client_error")
        self.assertEqual(caught.exception.request_state, "not_sent")
        self.reply = lambda request: httpx.Response(503, text=SECRET)
        remote = await self.failure("unavailable")
        self.assertEqual(remote.http_status, 503)
        self.assertEqual(remote.request_state, "response_received")

    async def test_cancel_during_close_is_preserved_or_propagated(self):
        for original in (None, LLMClientError("refused", http_status=500)):
            candidate = LLMClient(SETTINGS, transport=TrackedTransport(
                lambda request: httpx.Response(200, json=RESPONSE)))
            await candidate.__aenter__()
            async def cancelled_close():
                raise asyncio.CancelledError()
            with patch.object(candidate._client, "aclose", side_effect=cancelled_close):
                with self.assertRaises(asyncio.CancelledError):
                    await candidate.__aexit__(type(original) if original is not None else None, original, None)
            self.assertIsNone(candidate._client)

    async def test_generated_refusal_survives_transport_close_failure(self):
        transport = TrackedTransport(lambda request: httpx.Response(500, json={
            "error": {"code": "GENERATION_REFUSED", "message": SECRET, "fields": []}}))
        transport.fail_close = True
        with self.assertRaises(LLMClientError) as caught:
            async with LLMClient(SETTINGS, transport=transport) as candidate:
                await candidate.generate(REQUEST)
        self.assertEqual(caught.exception.kind, "refused")
        self.assertEqual(caught.exception.http_status, 500)
        self.assertEqual(caught.exception.request_state, "response_received")
        self.assertNotIn(SECRET, "".join(traceback.format_exception(caught.exception)))

    async def test_new_cancel_while_closing_after_refusal_propagates_with_original_context(self):
        closing = asyncio.Event()
        transport = TrackedTransport(lambda request: httpx.Response(500, json={
            "error": {"code": "GENERATION_REFUSED", "message": SECRET, "fields": []}}))
        async def paused_close():
            transport.closed = True
            closing.set()
            await asyncio.Event().wait()
        transport.aclose = paused_close
        candidate = LLMClient(SETTINGS, transport=transport)
        async def operation():
            async with candidate:
                await candidate.generate(REQUEST)
        task = asyncio.create_task(operation())
        await asyncio.wait_for(closing.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError) as caught:
            await task
        self.assertTrue(task.cancelled())
        self.assertIsNone(candidate._client)
        self.assertIsInstance(caught.exception.__context__, LLMClientError)
        self.assertEqual(caught.exception.__context__.kind, "refused")
        self.assertEqual(caught.exception.__context__.http_status, 500)

    async def test_successful_generation_then_failed_close_has_unknown_delivery_state(self):
        requests = []
        def reply(request):
            requests.append(request)
            return httpx.Response(200, json=RESPONSE)
        transport = TrackedTransport(reply)
        transport.fail_close = True
        with self.assertRaises(LLMClientError) as caught:
            async with LLMClient(SETTINGS, transport=transport) as candidate:
                result = await candidate.generate(REQUEST)
                self.assertEqual(result.content, RESPONSE["content"])
        self.assertEqual(caught.exception.kind, "client_error")
        self.assertEqual(caught.exception.request_state, "unknown")
        self.assertEqual(len(requests), 1)
