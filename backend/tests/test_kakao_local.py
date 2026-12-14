"""Exercise the Kakao Local boundary with MockTransport and synthetic values."""

import asyncio
import json
import logging
import unittest

import httpx

from app.services.kakao_local import (
    KakaoLocalClient,
    KakaoLocalError,
    KakaoLocalInputError,
    KakaoLocalSettings,
)


KEY = "synthetic-kakao-key"
QUERY = "가상 광장 & x=1"


def page(*rows, is_end=True):
    return {"documents": list(rows), "meta": {"is_end": is_end}}


def address_row(**overrides):
    return {"address_name": "가상 지번 주소", "x": "127.1", "y": "37.2", **overrides}


class BlockedBody(httpx.AsyncByteStream):
    def __init__(self):
        self.entered = asyncio.Event()
        self.closed = False

    async def __aiter__(self):
        self.entered.set()
        await asyncio.Event().wait()
        yield b""

    async def aclose(self):
        self.closed = True


class KakaoLocalTests(unittest.IsolatedAsyncioTestCase):
    def client(self, handler, *, timeout=1.0):
        return KakaoLocalClient(KakaoLocalSettings(KEY, timeout, timeout),
                                transport=httpx.MockTransport(handler))

    async def test_address_get_prefers_road_address_and_maps_coordinate_order(self):
        def handler(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.scheme, "https")
            self.assertEqual(request.url.host, "dapi.kakao.com")
            self.assertEqual(request.url.path, "/v2/local/search/address.json")
            self.assertEqual(dict(request.url.params), {"query": QUERY, "page": "2", "size": "10"})
            self.assertEqual(request.headers["Authorization"], "KakaoAK " + KEY)
            self.assertNotIn(KEY, str(request.url))
            self.assertEqual(request.content, b"")
            return httpx.Response(200, json=page(
                address_row(road_address={"address_name": "가상 도로명 주소"}),
                address_row(road_address=None), is_end=False,
            ))

        async with self.client(handler) as client:
            result = await client.search("address", f"  {QUERY}  ", page=2, size=10)
        self.assertEqual(result.next_page, 3)
        road, lot = result.items
        self.assertEqual((road.name, road.address, road.latitude, road.longitude),
                         ("가상 도로명 주소", "가상 도로명 주소", 37.2, 127.1))
        self.assertEqual(lot.address, "가상 지번 주소")

    async def test_keyword_selects_display_fields_and_does_not_reuse_cookies(self):
        calls = []

        def handler(request):
            calls.append(request.url.path)
            self.assertNotIn("cookie", request.headers)
            return httpx.Response(200, headers={"Set-Cookie": "ignored=1; Path=/"}, json=page(
                address_row(place_name="가상 공원", road_address_name="", phone="synthetic-phone"),
                address_row(place_name="가상 광장", road_address_name="가상로 1", place_url="hidden"),
            ))

        async with self.client(handler) as client:
            result = await client.search("keyword", QUERY, size=2)
            await client.search("keyword", QUERY, size=2)
        self.assertEqual(calls, ["/v2/local/search/keyword.json"] * 2)
        self.assertEqual([(item.name, item.address) for item in result.items],
                         [("가상 공원", "가상 지번 주소"), ("가상 광장", "가상로 1")])
        self.assertIsNone(result.next_page)
        self.assertFalse(hasattr(result.items[0], "phone"))
        self.assertFalse(hasattr(result.items[1], "place_url"))

    async def test_empty_results_and_last_allowed_page(self):
        def handler(request):
            body = page() if request.url.params["page"] == "1" else page(address_row(), is_end=False)
            return httpx.Response(200, json=body)

        async with self.client(handler) as client:
            empty = await client.search("address", QUERY, size=1)
            last = await client.search("address", QUERY, page=45, size=1)
        self.assertEqual(empty.items, ())
        self.assertIsNone(empty.next_page)
        self.assertEqual(len(last.items), 1)
        self.assertIsNone(last.next_page)

    async def test_display_text_accepts_200_unicode_characters_and_emoji_joiners(self):
        name = "가" * 197 + "👩\u200d🍳"
        address = "나" * 200
        data = page(address_row(place_name=name, road_address_name=address))
        async with self.client(lambda _: httpx.Response(200, json=data)) as client:
            result = await client.search("keyword", QUERY, size=1)
        self.assertEqual(result.items[0].name, name)
        self.assertEqual(result.items[0].address, address)

    async def test_invalid_display_text_rejects_the_page_with_a_safe_error(self):
        sentinel = "synthetic-upstream-display"
        for kind, fields in (
            ("keyword", {"place_name": sentinel + "\n"}),
            ("keyword", {"place_name": "가" * 201}),
            ("keyword", {"road_address_name": sentinel + "\x85"}),
            ("keyword", {"road_address_name": "가" * 201}),
            ("keyword", {"address_name": sentinel + "\u202e", "road_address_name": "가상로 1"}),
            ("address", {"address_name": sentinel + "\x00"}),
            ("address", {"address_name": "가" * 201}),
            ("address", {"road_address": {"address_name": sentinel + "\u2028"}}),
            ("address", {"road_address": {"address_name": "가" * 201}}),
            ("address", {"road_address": {"address_name": sentinel + "\ud800"}}),
        ):
            data = page(address_row(**{"place_name": "가상 장소", **fields}))
            body = json.dumps(data, ensure_ascii=True).encode("ascii")
            with self.subTest(kind=kind, fields=tuple(fields)):
                async with self.client(lambda _: httpx.Response(
                    200, content=body, headers={"Content-Type": "application/json"},
                )) as client:
                    with self.assertRaises(KakaoLocalError) as caught:
                        await client.search(kind, QUERY, size=1)
                    self.assertEqual(caught.exception.code, "KAKAO_LOCAL_INVALID_RESPONSE")
                    self.assertNotIn(sentinel, str(caught.exception))

    async def test_invalid_query_and_provider_limits_send_no_request(self):
        async with self.client(lambda _: self.fail("Unexpected HTTP request")) as client:
            for kind, query, page_number, size, field in (
                ("https://private.invalid", QUERY, 1, 1, "kind"),
                ("address", " ", 1, 1, "query"),
                ("address", "가" * 171, 1, 1, "query"),
                ("address", "가상\n광장", 1, 1, "query"),
                ("address", "\ud800", 1, 1, "query"),
                ("address", QUERY, True, 1, "page"),
                ("address", QUERY, 46, 1, "page"),
                ("address", QUERY, 1, 31, "size"),
                ("keyword", QUERY, 1, 16, "size"),
            ):
                with self.subTest(field=field), self.assertRaises(KakaoLocalInputError) as caught:
                    await client.search(kind, query, page=page_number, size=size)
                self.assertEqual(caught.exception.field, field)

    async def test_invalid_upstream_payload_is_not_empty_success(self):
        responses = (
            httpx.Response(200, json=page(address_row(x="NaN"))),
            httpx.Response(200, json=page(address_row(y="127.1"))),
            httpx.Response(200, json=page(address_row(x=127.1))),
            httpx.Response(200, json=page(address_row(address_name=""))),
            httpx.Response(200, json=page(is_end=1)),
            httpx.Response(200, json=page(is_end=False)),
            httpx.Response(200, json=page(address_row(), address_row())),
            httpx.Response(200, content=b'{"meta":{"is_end":true,"is_end":false},"documents":[]}',
                           headers={"Content-Type": "application/json"}),
            httpx.Response(200, json=page(), headers={"Content-Length": "1"}),
            httpx.Response(200, stream=httpx.ByteStream(b"not decoded"),
                           headers={"Content-Type": "application/json", "Content-Encoding": "gzip"}),
            httpx.Response(200, content=b"x" * (256 * 1024 + 1),
                           headers={"Content-Type": "application/json"}),
            httpx.Response(200, stream=httpx.ByteStream(b"x" * (256 * 1024 + 1)),
                           headers={"Content-Type": "application/json"}),
            httpx.Response(200, text="synthetic HTML"),
        )
        for response in responses:
            with self.subTest(headers=response.headers):
                async with self.client(lambda _: response) as client:
                    with self.assertRaises(KakaoLocalError) as caught:
                        await client.search("address", QUERY, size=1)
                    self.assertEqual(caught.exception.code, "KAKAO_LOCAL_INVALID_RESPONSE")

    async def test_statuses_fail_without_retry_redirect_or_provider_text(self):
        for status, code in ((401, "AUTHENTICATION_FAILED"), (403, "AUTHENTICATION_FAILED"),
                             (429, "RATE_LIMITED"), (503, "UNAVAILABLE"),
                             (400, "REQUEST_REJECTED"), (302, "REQUEST_REJECTED")):
            calls = []

            def handler(request):
                calls.append(request)
                return httpx.Response(status, headers={"Location": "https://unrelated.invalid"},
                                      text="synthetic provider body")

            with self.subTest(status=status):
                async with self.client(handler) as client:
                    with self.assertRaises(KakaoLocalError) as caught:
                        await client.search("keyword", QUERY, size=1)
                self.assertEqual(caught.exception.code, f"KAKAO_LOCAL_{code}")
                self.assertNotIn("synthetic provider body", str(caught.exception))
                self.assertEqual(len(calls), 1)

    async def test_total_timeout_and_cancellation_close_response(self):
        for cancel in (False, True):
            stream = BlockedBody()
            headers = {"Content-Type": "application/json"}
            async with self.client(lambda _: httpx.Response(200, headers=headers, stream=stream),
                                   timeout=1 if cancel else 0.05) as client:
                task = asyncio.create_task(client.search("address", QUERY, size=1))
                await asyncio.wait_for(stream.entered.wait(), timeout=1)
                if cancel:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    with self.assertRaises(KakaoLocalError) as caught:
                        await asyncio.wait_for(task, timeout=1)
                    self.assertEqual(caught.exception.code, "KAKAO_LOCAL_TIMEOUT")
                self.assertTrue(stream.closed)

    async def test_query_and_credentials_are_absent_from_http_logs(self):
        # The real transport registers this logger during client creation.
        trace_logger = logging.getLogger("httpcore.http11")

        def handler(request):
            trace_logger.debug("private trace %s %s", request.url, KEY)
            return httpx.Response(200, json=page())

        async with self.client(handler) as client:
            with self.assertNoLogs(level="DEBUG"):
                await client.search("keyword", "synthetic-private-query", size=1)
            with self.assertLogs("httpx", level="INFO") as captured:
                transport = httpx.MockTransport(lambda _: httpx.Response(200))
                async with httpx.AsyncClient(transport=transport) as unrelated:
                    await unrelated.get("https://unrelated.invalid")
            self.assertIn("unrelated.invalid", captured.output[0])
        self.assertNotIn(KEY, repr(KakaoLocalSettings(KEY, 1, 1)))
