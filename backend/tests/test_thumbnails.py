"""Thumbnail relay, origin gate and signed R2 GET regressions. Synthetic only."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID
import httpx
from fastapi import FastAPI
from app.main import create_app
from app.api.thumbnails import create_thumbnail_router, NoStoreImages
from app.core.r2_issuer import R2IssuerSettings
from app.core.thumbnails import public_origin, load_thumbnail_settings
from app.services.r2_issuer import R2ReadCredentials
from app.services.r2_reader import R2ObjectReader, signed_headers
from app.services.thumbnails import ThumbnailAsset, ThumbnailRuntime, ImageUnavailable, CredentialsExpired
from app.services.public_read_source import PublicReadRuntime
from test_public_read_api import snapshot, store, NOW, SyntheticSource
from app.core.cursor import CursorCodec

BODY = b"\xff\xd8synthetic-approved-jpeg\xff\xd9"
SID, AID = UUID(int=1), UUID(int=801)
ASSET = ThumbnailAsset(AID,SID,f"stores/{SID}/thumbnails/{AID}.jpg","image/jpeg",len(BODY),hashlib.sha256(BODY).hexdigest())

class Repository:
    def __init__(self):
        self.asset, self.calls = ASSET, 0
    async def load(self, store_id, asset_id, remaining):
        self.calls += 1
        return self.asset if self.asset and (store_id,asset_id)==(self.asset.store_id,self.asset.id) else None

class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.repo=Repository()
        self.issuer=AsyncMock()
        self.issuer.issue_read.return_value=R2ReadCredentials(ASSET.object_key,"SYNTHETIC_KEY","SYNTHETIC_SECRET","SYNTHETIC_SESSION",
                                                           datetime.now(timezone.utc)+timedelta(seconds=120))
        self.reader=AsyncMock()
        self.reader.read.return_value=BODY
        self.runtime=ThumbnailRuntime(self.repo,self.issuer,self.reader,1024)
        self.app=create_app(thumbnail_runtime=self.runtime)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url="https://public.invalid")
        self.addAsyncCleanup(self.client.aclose)
        self.url=f"/stores/{SID}/thumbnails/{AID}"

    async def test_public_200_private_metadata_not_exposed_and_no_conditional_shortcut(self):
        for headers in ({},{"if-none-match":"*","range":"bytes=0-1"}):
            response=await self.client.get(self.url,headers=headers)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.content,BODY)
            self.assertEqual(response.headers["cache-control"],"no-store")
            self.assertEqual(response.headers["content-type"],"image/jpeg")
            self.assertNotIn("etag",response.headers)
        self.assertEqual(self.repo.calls,4)

    async def test_revocation_replacement_nonpublic_and_cross_store_uniform_404(self):
        initial=await self.client.get(self.url)
        self.assertEqual(initial.status_code,200)
        self.repo.asset=None
        for path in (self.url,f"/stores/{UUID(int=2)}/thumbnails/{AID}"):
            response=await self.client.get(path)
            self.assertEqual(response.status_code,404)
            self.assertEqual(response.json()["error"]["code"],"IMAGE_NOT_FOUND")
            self.assertEqual(response.headers["cache-control"],"no-store")

    async def test_mid_read_revocation_discards_bytes(self):
        async def read(*args):
            self.repo.asset=None
            return BODY
        self.reader.read.side_effect=read
        response=await self.client.get(self.url)
        self.assertEqual(response.status_code,404)
        self.assertNotIn(BODY,response.content)

    async def test_failures_length_hash_mismatch_and_limits_are_safe_503(self):
        for body in (b"",BODY+b"x",b"not a jpeg",b"\xff\xd8incorrect\xff\xd9"):
            self.reader.read.return_value=body
            response=await self.client.get(self.url)
            self.assertEqual(response.status_code,503)
            self.assertEqual(response.headers["cache-control"],"no-store")
            self.assertNotIn("SYNTHETIC",response.text)
        self.reader.read.side_effect=RuntimeError("SYNTHETIC_SECRET")
        self.assertEqual((await self.client.get(self.url)).status_code,503)
        self.reader.read.side_effect=None
        self.runtime.max_bytes=1
        self.assertEqual((await self.client.get(self.url)).status_code,503)

    async def test_issuer_401_or_403_not_forwarded_to_public_or_404(self):
        self.issuer.issue_read.side_effect=RuntimeError("SYNTHETIC_AUTH")
        response=await self.client.get(self.url)
        self.assertEqual(response.status_code,503)
        self.reader.read.assert_not_awaited()

    async def test_only_proven_expiry_gets_one_reissue_with_shared_budget(self):
        self.runtime.clock=lambda: datetime.now(timezone.utc)+timedelta(seconds=130)
        self.reader.read.side_effect=[CredentialsExpired(),BODY]
        self.assertEqual((await self.client.get(self.url)).status_code,200)
        self.assertEqual(self.issuer.issue_read.await_count,2)
        budgets=[call.kwargs["remaining_seconds"] for call in self.issuer.issue_read.await_args_list]
        self.assertLessEqual(budgets[1],budgets[0])
        self.reader.read.side_effect=CredentialsExpired()
        self.issuer.issue_read.reset_mock()
        self.assertEqual((await self.client.get(self.url)).status_code,503)
        self.assertEqual(self.issuer.issue_read.await_count,2)

    async def test_unconfirmed_expiry_no_retry(self):
        self.reader.read.side_effect=CredentialsExpired()
        self.assertEqual((await self.client.get(self.url)).status_code,503)
        self.assertEqual(self.issuer.issue_read.await_count,1)


    async def test_database_failures_before_and_after_r2_are_safe_503(self):
        for calls in ([RuntimeError("private-database")], [ASSET, RuntimeError("private-database")]):
            with patch.object(self.repo, "load", AsyncMock(side_effect=calls)):
                result = await self.client.get(self.url)
                self.assertEqual(result.status_code, 503)
                self.assertEqual(result.headers["cache-control"], "no-store")
                self.assertNotIn("private-database", result.text)
                self.assertNotIn(BODY, result.content)

    async def test_both_database_checks_share_the_original_budget(self):
        remaining = []
        # Replace this module's clock reference, not time.monotonic globally:
        # asyncio's own deadlines still use the real event-loop clock.
        ticks = iter((0, 1, 10, 10, 20, 20, 30, 30))
        async def load(store_id, asset_id, seconds):
            remaining.append(seconds)
            await asyncio.sleep(0)
            return ASSET
        with (patch.object(self.repo, "load", side_effect=load),
              patch("app.services.thumbnails.time", SimpleNamespace(monotonic=lambda: next(ticks)))):
            response = await self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(remaining, [5, 4])

    async def test_issuer_and_r2_stalls_obey_stage_deadlines(self):
        from app.services.thumbnails import Budget
        async def stalled(*args, **kwargs):
            await asyncio.Event().wait()
        for target in (self.issuer.issue_read, self.reader.read):
            target.side_effect = stalled
            with patch("app.services.thumbnails.Budget", side_effect=lambda seconds: Budget(0.01)):
                async with asyncio.timeout(1):
                    result = await self.client.get(self.url)
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.headers["cache-control"], "no-store")
            target.side_effect = None

    async def test_cancellation_propagates(self):
        started=asyncio.Event()
        async def pending(*args):
            started.set()
            await asyncio.Event().wait()
        self.reader.read.side_effect=pending
        task=asyncio.create_task(self.runtime.get(SID,AID))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_invalid_ids_query_and_method_are_no_store(self):
        for path in ("/stores/invalid/thumbnails/invalid", self.url+"?url=https://private.invalid"):
            result=await self.client.get(path)
            self.assertEqual(result.status_code,400)
            self.assertEqual(result.headers["cache-control"],"no-store")
        result=await self.client.post(self.url)
        self.assertEqual(result.status_code,405)
        self.assertEqual(result.headers["cache-control"],"no-store")

    async def test_default_app_and_constructor_have_no_activation_or_io(self):
        with patch("app.main.open_database") as db:
            self.assertNotIn("/stores/{store_id}/thumbnails/{asset_id}", create_app().openapi()["paths"])
        db.assert_not_called()

    async def test_url_gate_and_null_without_current_asset(self):
        source=SyntheticSource(snapshot([store(thumbnail_asset_id=AID)]))
        cursor=CursorCodec(b"synthetic-key-material-12345678901","test","v1",lambda:NOW)
        for origin in (None,"https://public.invalid"):
            runtime=PublicReadRuntime(source,cursor,thumbnail_origin=origin)
            app=create_app(public_read_runtime=runtime)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="https://public.invalid") as client:
                for path in ("/stores",f"/stores/{SID}"):
                    result=(await client.get(path)).json()
                    item=result["items"][0] if path=="/stores" else result["item"]
                    expected=None if origin is None else origin+self.url
                    self.assertEqual(item["thumbnail_url"],expected)
                source.data=snapshot([store()])
                self.assertIsNone((await client.get("/stores")).json()["items"][0]["thumbnail_url"])
                source.data=snapshot([store(thumbnail_asset_id=AID)])


class R2ReaderTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_only_signed_headers_no_redirect_and_bounded_body(self):
        requests=[]
        def reply(request):
            requests.append(request)
            return httpx.Response(200,content=BODY,headers={"content-type":"image/jpeg"})
        creds=R2ReadCredentials(ASSET.object_key,"SYNTHETIC_KEY","SYNTHETIC_SECRET","SYNTHETIC_SESSION",
                               datetime.now(timezone.utc)+timedelta(seconds=120))
        async with R2ObjectReader("https://"+"0"*32+".r2.cloudflarestorage.com","dev-bucket",
                                  transport=httpx.MockTransport(reply)) as reader:
            self.assertEqual(await reader.read(ASSET,creds,1),BODY)
        request=requests[0]
        self.assertEqual(request.method,"GET")
        self.assertEqual(request.url.query,b"")
        self.assertEqual(request.url.path,"/dev-bucket/"+ASSET.object_key)
        self.assertEqual(request.headers["x-amz-security-token"],creds.session_token)
        self.assertNotIn(creds.secret_access_key,request.headers["authorization"])
        self.assertIn("/auto/s3/aws4_request",request.headers["authorization"])
        for status in (302,403,404,500):
            async with R2ObjectReader("https://"+"0"*32+".r2.cloudflarestorage.com","dev-bucket",
                transport=httpx.MockTransport(lambda r:httpx.Response(status))) as reader:
                with self.assertRaises(ImageUnavailable):
                    await reader.read(ASSET,creds,1)

    async def test_ssrf_and_origin_validation(self):
        for endpoint in ("http://private","https://127.0.0.1","https://"+"0"*32+".r2.cloudflarestorage.com?x=secret"):
            with self.assertRaises(ValueError):
                R2ObjectReader(endpoint,"dev-bucket")
        for value in ("http://public.invalid","https://secret@public.invalid","https://public.invalid/path"):
            with self.assertRaises(ValueError):
                public_origin(value)
        self.assertIsNone(load_thumbnail_settings(None,{}).origin)
        with self.assertRaises(ValueError):
            load_thumbnail_settings(None,{"THUMBNAIL_URLS_ENABLED":"true"})


    async def test_reader_caps_actual_bytes_and_checks_type_and_expiration(self):
        creds=R2ReadCredentials(ASSET.object_key,"SYNTHETIC_KEY","SYNTHETIC_SECRET","SYNTHETIC_SESSION",
                               datetime.now(timezone.utc)+timedelta(seconds=120))
        for body, media in ((BODY+b"x","image/jpeg"),(BODY,"text/html")):
            async with R2ObjectReader("https://"+"0"*32+".r2.cloudflarestorage.com","dev-bucket",
                transport=httpx.MockTransport(lambda r:httpx.Response(200,content=body,headers={"content-type":media}))) as reader:
                with self.assertRaises(ImageUnavailable):
                    await reader.read(ASSET,creds,1)
        async with R2ObjectReader("https://"+"0"*32+".r2.cloudflarestorage.com","dev-bucket",
            transport=httpx.MockTransport(lambda r:httpx.Response(200,content=BODY))) as reader:
            with self.assertRaises(CredentialsExpired):
                await reader.read(ASSET,replace(creds,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)),1)

    async def test_new_issuer_close_cancel_is_not_swallowed_by_active_failure(self):
        from app.services.r2_issuer import R2IssuerClient
        import ssl
        from pathlib import Path
        import tempfile
        settings=R2IssuerSettings("https://issuer.invalid/internal/r2/temporary-credentials",
                                 Path(tempfile.gettempdir()).resolve()/"synthetic.crt","SYNTHETIC_TOKEN")
        closing=asyncio.Event()
        transport=httpx.MockTransport(lambda r:httpx.Response(401))
        async def wait_close():
            closing.set()
            await asyncio.Event().wait()
        transport.aclose=wait_close
        with patch("app.services.r2_issuer._tls_context",return_value=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)):
            async def operation():
                async with R2IssuerClient(settings,transport=transport) as client:
                    await client.issue_read(str(SID),str(AID))
            task=asyncio.create_task(operation())
            await asyncio.wait_for(closing.wait(),1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(task.cancelled())

    async def test_private_r2_exchange_not_in_http_logs_and_other_logs_survive(self):
        credentials=R2ReadCredentials(ASSET.object_key,"SYNTHETIC_KEY","SYNTHETIC_SECRET","SYNTHETIC_SESSION",
                               datetime.now(timezone.utc)+timedelta(seconds=120))
        async with R2ObjectReader("https://"+"0"*32+".r2.cloudflarestorage.com","dev-bucket",
            transport=httpx.MockTransport(lambda r:httpx.Response(200,content=BODY,headers={"content-type":"image/jpeg"}))) as reader:
            with self.assertNoLogs("httpx",level=logging.DEBUG):
                await reader.read(ASSET,credentials,1)
            with self.assertLogs("httpx",level=logging.INFO) as captured:
                logging.getLogger("httpx").info("ordinary request")
            self.assertIn("ordinary request",captured.output[0])
