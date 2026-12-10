"""NTS request/response, secrecy and resource regressions; all HTTP is MockTransport."""

import asyncio
import json
import runpy
import traceback
import unittest
from unittest.mock import patch

import httpx

from app.core.config import NtsSettings
from app.services import nts
from app.services.nts import (BASE_URL, BusinessState, NtsClient, NtsInputError, NtsServiceError,
    normalize_business_number, normalize_opening_date, normalize_representative)

NUMBER = "0000000001"
KEY = "synthetic-nts-key-must-not-leak"
NAME = "SYNTHETIC REPRESENTATIVE"


def status_item(code="01", tax="01", end=""):
    return {"b_no": NUMBER, "b_stt_cd": code, "tax_type_cd": tax, "end_dt": end}


def status_body(item=None, count=1):
    return {"status_code": "OK", "request_cnt": 1, "match_cnt": count, "data": [item or status_item()]}


def validation_body(valid="01", status=None):
    item = {"b_no": NUMBER, "valid": valid, "request_param": {"p_nm": NAME, "b_no": NUMBER}}
    if valid == "01":
        item["status"] = status_item() if status is None else status
    return {"status_code": "OK", "request_cnt": 1, "valid_cnt": 1 if valid == "01" else 0, "data": [item]}


class TrackedTransport(httpx.MockTransport):
    def __init__(self, handler):
        super().__init__(handler)
        self.closed = False

    async def aclose(self):
        self.closed = True
        await super().aclose()


class BodyStream(httpx.AsyncByteStream):
    def __init__(self, chunks=(), *, block=False):
        self.chunks, self.block = chunks, block
        self.closed = False
        self.entered = asyncio.Event()

    async def __aiter__(self):
        self.entered.set()
        for chunk in self.chunks:
            yield chunk
        if self.block:
            await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


class NtsInputTests(unittest.TestCase):
    def test_normalization_preserves_leading_zero_and_valid_calendar_date(self):
        self.assertEqual(normalize_business_number(" 000-00-00001 "), NUMBER)
        self.assertEqual(normalize_opening_date("2000-02-29"), "20000229")
        self.assertEqual(normalize_representative(" " + NAME + " "), NAME)

    def test_invalid_inputs_use_fixed_errors_without_echo(self):
        cases = [(normalize_business_number, [None, 1, "secret-number", "１２３４５６７８９０", "000000001", "0-000000001"]),
                 (normalize_opening_date, [None, "secret-date", "20250229", "2000-2-29", "00000101"]),
                 (normalize_representative, [None, " ", "secret\nname", "x" * 101, "\ud800"])]
        for function, values in cases:
            for value in values:
                with self.subTest(function=function.__name__), self.assertRaises(NtsInputError) as caught:
                    function(value)
                self.assertNotIn("secret", str(caught.exception))

    def test_import_has_no_environment_or_http_client_creation(self):
        with patch("app.core.config._read_environment") as environment, patch("httpx.AsyncClient") as client:
            runpy.run_path(nts.__file__)
            environment.assert_not_called()
            client.assert_not_called()


class NtsClientTests(unittest.IsolatedAsyncioTestCase):
    async def run_status(self, body=None, *, status=200, headers=None, content=None):
        def handler(request):
            return httpx.Response(status, json=status_body() if body is None else body,
                headers=headers) if content is None else httpx.Response(status, content=content, headers=headers)
        transport = TrackedTransport(handler)
        async with NtsClient(NtsSettings(KEY), transport=transport) as client:
            return await client.status(NUMBER)

    async def test_status_uses_fixed_https_header_auth_and_single_json_business(self):
        calls = []
        def handler(request):
            calls.append(request)
            self.assertEqual(request.method, "POST")
            self.assertEqual(str(request.url.copy_with(query=None)), BASE_URL + "/status")
            self.assertEqual(request.headers["Authorization"], "Infuser " + KEY)
            self.assertEqual(dict(request.url.params), {"returnType": "JSON"})
            self.assertNotIn(KEY, str(request.url))
            self.assertEqual(json.loads(request.content), {"b_no": [NUMBER]})
            return httpx.Response(200, json=status_body())
        transport = TrackedTransport(handler)
        async with NtsClient(NtsSettings(KEY), transport=transport) as client:
            result = await client.status("000-00-00001")
        self.assertEqual(len(calls), 1)
        self.assertTrue(transport.closed)
        self.assertEqual(result.state.value, "active")
        self.assertEqual(result.business_number, NUMBER)
        self.assertNotIn(NUMBER, repr(result))

    async def test_suspended_closed_and_unregistered_are_distinct(self):
        for code, tax, end, count, expected in (("02", "01", "", 1, "suspended"),
                ("03", "04", "20260101", 1, "closed"), ("", "", "", 0, "unregistered")):
            result = await self.run_status(status_body(status_item(code, tax, end), count))
            self.assertEqual(result.state.value, expected)
            self.assertEqual(str(result.closed_on) if result.closed_on else None, "2026-01-01" if end else None)

    async def test_optional_zero_match_count_can_be_absent_as_in_actual_provider_response(self):
        body = status_body(status_item("", "", ""), 0)
        del body["match_cnt"]
        result = await self.run_status(body)
        self.assertEqual(result.state.value, "unregistered")

    async def test_validation_normalizes_request_and_does_not_return_echoed_name(self):
        def handler(request):
            self.assertEqual(request.url.path, "/api/nts-businessman/v1/validate")
            self.assertEqual(json.loads(request.content), {"businesses": [{"b_no": NUMBER, "start_dt": "20000229", "p_nm": NAME}]})
            return httpx.Response(200, json=validation_body())
        async with NtsClient(NtsSettings(KEY), transport=TrackedTransport(handler)) as client:
            result = await client.validate("000-00-00001", "2000-02-29", " " + NAME + " ")
        self.assertTrue(result.matched)
        self.assertEqual(result.status.state.value, "active")
        self.assertNotIn(NAME, repr(result))
        self.assertNotIn(NUMBER, repr(result))
        self.assertFalse(hasattr(result, "request_param"))
        self.assertFalse(hasattr(result, "representative_name"))

    async def test_mismatch_is_business_result_and_does_not_grant_owner_permissions(self):
        async with NtsClient(NtsSettings(KEY), transport=TrackedTransport(lambda r: httpx.Response(200, json=validation_body("02")))) as client:
            result = await client.validate(NUMBER, "20000101", NAME)
        self.assertFalse(result.matched)
        self.assertIsNone(result.status)
        self.assertFalse(hasattr(result, "owner_verified"))

    async def test_optional_validation_count_can_be_absent_but_valid_code_is_required(self):
        for valid in ("01", "02"):
            body = validation_body(valid)
            del body["valid_cnt"]
            async with NtsClient(NtsSettings(KEY), transport=TrackedTransport(lambda r: httpx.Response(200, json=body))) as client:
                result = await client.validate(NUMBER, "20000101", NAME)
            self.assertEqual(result.matched, valid == "01")

    async def test_input_failure_happens_before_http(self):
        calls = []
        transport = TrackedTransport(lambda request: calls.append(request))
        async with NtsClient(NtsSettings(KEY), transport=transport) as client:
            for arguments in (("invalid", "20000101", NAME), (NUMBER, "20000230", NAME), (NUMBER, "20000101", "")):
                with self.assertRaises(nts.NtsInputError):
                    await client.validate(*arguments)
        self.assertEqual(calls, [])

    async def test_http_failures_are_typed_never_mismatches_or_retried(self):
        for status, code in ((401, "NTS_AUTHENTICATION_FAILED"), (403, "NTS_AUTHENTICATION_FAILED"),
                (429, "NTS_RATE_LIMITED"), (500, "NTS_UNAVAILABLE"), (503, "NTS_UNAVAILABLE"),
                (302, "NTS_UNAVAILABLE"), (400, "NTS_REQUEST_REJECTED"), (411, "NTS_REQUEST_REJECTED"), (413, "NTS_REQUEST_REJECTED")):
            calls = []
            def handler(request):
                calls.append(request)
                return httpx.Response(status, text=KEY + NUMBER + NAME, headers={"location": "https://unexpected.invalid"})
            async with NtsClient(NtsSettings(KEY), transport=TrackedTransport(handler)) as client:
                with self.assertRaises(nts.NtsServiceError) as caught:
                    await client.status(NUMBER)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(len(calls), 1)
            self.assertNotIn(KEY, "".join(traceback.format_exception(caught.exception)))

    async def test_malformed_status_payloads_are_rejected(self):
        variants = []
        for field, value in (("request_cnt", True), ("request_cnt", 2), ("match_cnt", None), ("match_cnt", 2),
                             ("data", []), ("data", [status_item(), status_item()]), ("status_code", "ERROR")):
            body = status_body()
            body[field] = value
            variants.append(body)
        for field, value in (("b_no", "0000000002"), ("b_stt_cd", "99"), ("b_stt_cd", []),
                             ("tax_type_cd", None), ("tax_type_cd", []), ("end_dt", "20250229")):
            body = status_body()
            body["data"][0][field] = value
            variants.append(body)
        variants += [None, [], status_body(status_item(), 0)]
        for body in variants:
            with self.subTest(kind=type(body).__name__):
                transport = TrackedTransport(lambda request: httpx.Response(200, json=body))
                async with NtsClient(NtsSettings(KEY), transport=transport) as client:
                    with self.assertRaises(nts.NtsServiceError) as caught:
                        await client.status(NUMBER)
                self.assertEqual(caught.exception.code, "NTS_INVALID_RESPONSE")

    async def test_incomplete_or_contradictory_validation_is_not_success(self):
        variants = []
        for field, value in (("valid", "99"), ("valid", []), ("status", None), ("status", {})):
            body = validation_body()
            body["data"][0][field] = value
            variants.append(body)
        body = validation_body()
        body["valid_cnt"] = 0
        variants.append(body)
        body = validation_body("02")
        body["data"][0]["status"] = status_item()
        variants.append(body)
        for body in variants:
            async with NtsClient(NtsSettings(KEY), transport=TrackedTransport(lambda r: httpx.Response(200, json=body))) as client:
                with self.assertRaises(nts.NtsServiceError) as caught:
                    await client.validate(NUMBER, "20000101", NAME)
                self.assertEqual(caught.exception.code, "NTS_INVALID_RESPONSE")

    async def test_invalid_json_duplicate_properties_wrong_content_type_and_oversize(self):
        cases = [(b'not-json', {"content-type": "application/json"}),
                 (b'{"data":[],"data":[]}', {"content-type": "application/json"}),
                 (b'{}', {"content-type": "text/html"}),
                 (b'x' * (nts.MAX_RESPONSE_BYTES + 1), {"content-type": "application/json"}),
                 (b'{}', {"content-type": "application/json", "content-encoding": "gzip"})]
        for content, headers in cases:
            # Use a raw stream so content-encoding is checked before any decoding.
            stream = BodyStream((content,))
            async with NtsClient(NtsSettings(KEY), transport=TrackedTransport(lambda r: httpx.Response(200, headers=headers, stream=stream))) as client:
                with self.assertRaises(nts.NtsServiceError) as caught:
                    await client.status(NUMBER)
            self.assertEqual(caught.exception.code, "NTS_INVALID_RESPONSE")
            self.assertTrue(stream.closed)

    async def test_transport_failure_is_sanitized_and_not_a_negative_validation(self):
        for error in (httpx.ConnectError(KEY + NUMBER), httpx.ReadTimeout(KEY + NAME), RuntimeError(KEY)):
            async def handler(request):
                raise error
            transport = TrackedTransport(handler)
            async with NtsClient(NtsSettings(KEY), transport=transport) as client:
                with self.assertRaises(nts.NtsServiceError) as caught:
                    await client.validate(NUMBER, "20000101", NAME)
            expected = "NTS_TIMEOUT" if isinstance(error, httpx.TimeoutException) else "NTS_UNAVAILABLE"
            self.assertEqual(caught.exception.code, expected)
            self.assertNotIn(KEY, "".join(traceback.format_exception(caught.exception)))
            self.assertTrue(transport.closed)

    async def test_body_deadline_closes_stream_and_client_remains_reusable(self):
        stream = BodyStream(block=True)
        count = 0
        def handler(request):
            nonlocal count
            count += 1
            return (httpx.Response(200, headers={"content-type": "application/json"}, stream=stream)
                    if count == 1 else httpx.Response(200, json=status_body()))
        async with NtsClient(NtsSettings(KEY, 0.02), transport=TrackedTransport(handler)) as client:
            with self.assertRaises(nts.NtsServiceError) as caught:
                await client.status(NUMBER)
            self.assertEqual(caught.exception.code, "NTS_TIMEOUT")
            self.assertTrue(stream.closed)
            self.assertEqual((await client.status(NUMBER)).state.value, "active")

    async def test_caller_cancellation_propagates_and_closes_stream_and_transport(self):
        stream = BodyStream(block=True)
        transport = TrackedTransport(lambda r: httpx.Response(200, headers={"content-type": "application/json"}, stream=stream))
        async with NtsClient(NtsSettings(KEY), transport=transport) as client:
            task = asyncio.create_task(client.status(NUMBER))
            await asyncio.wait_for(stream.entered.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(stream.closed)
        self.assertTrue(transport.closed)

    async def test_normal_httpx_logs_and_return_reprs_do_not_include_key_or_inputs(self):
        async with NtsClient(NtsSettings(KEY), transport=TrackedTransport(lambda r: httpx.Response(200, json=validation_body()))) as client:
            with self.assertLogs("httpx", level="INFO") as logs:
                result = await client.validate(NUMBER, "20000101", NAME)
        text = "".join(logs.output) + repr(result)
        for marker in (KEY, NUMBER, NAME):
            self.assertNotIn(marker, text)

    async def test_client_before_enter_and_after_exit_is_unavailable(self):
        client = NtsClient(NtsSettings(KEY), transport=TrackedTransport(lambda r: httpx.Response(200, json=status_body())))
        with self.assertRaises(nts.NtsServiceError):
            await client.status(NUMBER)
        async with client:
            await client.status(NUMBER)
        with self.assertRaises(nts.NtsServiceError):
            await client.status(NUMBER)

    async def test_failed_close_preserves_original_service_error_timeout_and_cancel(self):
        for original in (NtsServiceError("NTS_INVALID_RESPONSE"), TimeoutError(), asyncio.CancelledError()):
            transport = TrackedTransport(lambda request: httpx.Response(200, json=status_body()))
            async def failed_close():
                transport.closed = True
                raise RuntimeError(KEY)
            transport.aclose = failed_close
            candidate = NtsClient(NtsSettings(KEY), transport=transport)
            with self.assertRaises(type(original)) as caught:
                async with candidate:
                    raise original
            self.assertIs(caught.exception, original)
            self.assertIsNone(candidate._client)
            self.assertTrue(transport.closed)

    async def test_failed_close_without_original_error_is_sanitized(self):
        transport = TrackedTransport(lambda request: httpx.Response(200, json=status_body()))
        async def failed_close():
            raise RuntimeError(KEY)
        transport.aclose = failed_close
        with self.assertRaises(NtsServiceError) as caught:
            async with NtsClient(NtsSettings(KEY), transport=transport):
                pass
        self.assertEqual(caught.exception.code, "NTS_UNAVAILABLE")
        self.assertNotIn(KEY, "".join(traceback.format_exception(caught.exception)))

    async def test_outer_timeout_and_task_cancel_survive_failed_close(self):
        async def operation(started):
            transport = TrackedTransport(lambda request: httpx.Response(200, json=status_body()))
            async def failed_close():
                raise RuntimeError(KEY)
            transport.aclose = failed_close
            async with NtsClient(NtsSettings(KEY), transport=transport):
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

    async def test_request_error_survives_transport_close_failure(self):
        transport = TrackedTransport(lambda request: httpx.Response(200, json={}))
        async def failed_close():
            raise RuntimeError(KEY)
        transport.aclose = failed_close
        with self.assertRaises(NtsServiceError) as caught:
            async with NtsClient(NtsSettings(KEY), transport=transport) as candidate:
                await candidate.validate(NUMBER, "20000101", NAME)
        self.assertEqual(caught.exception.code, "NTS_INVALID_RESPONSE")
        self.assertNotIn(KEY, "".join(traceback.format_exception(caught.exception)))

    async def test_new_cancel_while_closing_after_request_error_preserves_context(self):
        closing = asyncio.Event()
        transport = TrackedTransport(lambda request: httpx.Response(200, json={}))
        async def paused_close():
            transport.closed = True
            closing.set()
            await asyncio.Event().wait()
        transport.aclose = paused_close
        candidate = NtsClient(NtsSettings(KEY), transport=transport)
        async def operation():
            async with candidate:
                await candidate.validate(NUMBER, "20000101", NAME)
        task = asyncio.create_task(operation())
        await asyncio.wait_for(closing.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError) as caught:
            await task
        self.assertTrue(task.cancelled())
        self.assertIsNone(candidate._client)
        self.assertIsInstance(caught.exception.__context__, NtsServiceError)
        self.assertEqual(caught.exception.__context__.code, "NTS_INVALID_RESPONSE")
