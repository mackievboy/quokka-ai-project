"""Only synthetic data. No real DB, R2, Instagram or publish attempts."""
from datetime import datetime, timedelta, timezone
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx

from app.api.sns_owner import instagram_router
from app.owner_result_dev import result_app
from app.security.jwt import AuthenticatedUser
from app.services.ad_jobs import OwnerRuntime
from app.services.sns_owner import OwnerInstagram, approved_input
from app.services.sns_preparation import PreparationLease
from app.services.sns_publication import SendClaim
from app.services.sns_publication import PreparedPublication, PublicationError, fingerprint
from test_owner_result_api import empty_lifespan
from test_service_adapters import SNAPSHOT as TEMPLATE, BINDING

SNAPSHOT = deepcopy(TEMPLATE)
NOW = datetime.now(timezone.utc)
SNAPSHOT["session"].update(start_at=NOW.isoformat(), end_at=(NOW+timedelta(hours=2)).isoformat())


class OwnerInstagramTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor = uuid4()
        self.store, self.job = BINDING.store_id, BINDING.job_id
        self.approval = dict(id=uuid4(), approved_by=self.actor, account_id="123",
            store_id=self.store, job_id=self.job, revision=1, sns_attempt=1,
            asset_id=uuid4(), asset_sha256="c"*64, source_png_sha256="d"*64,
            input_snapshot_sha256=fingerprint(SNAPSHOT), revoked_at=None,
            approved_at=datetime.now(timezone.utc)-timedelta(minutes=1),
            valid_until=datetime.now(timezone.utc)+timedelta(hours=1))
        self.view = dict(state="stored", current_revision=1, confirmed_revision=1,
            channels=[dict(channel="sns", state="stored", attempt=1)],
            confirmed_result=dict(revision=1, instagram_caption="Owner text", hashtags=["#food"]),
            assets=dict(sns_final=SimpleNamespace(sha256="d"*64, content_type="image/png")))
        self.args = self.actor, self.store, self.job
        self.source = approved_input(*self.args, "123", self.view, self.approval, SNAPSHOT)
        self.plan = PreparedPublication(self.source.spec.request_id, "123", "987", "Final caption",
            self.source.spec.items, (0,), (), self.source.spec.valid_until)
        self.saved = dict(plan=self.plan.data(), state="prepared", plan_hash=self.plan.sha256, media_id=None)
        self.repo = SimpleNamespace(get=AsyncMock(return_value=self.saved))
        self.repo.transaction = MagicMock()
        self.db = AsyncMock()
        self.db.fetchval.return_value = self.source.spec.sha256
        self.repo.transaction.return_value.__aenter__.return_value = self.db
        self.load = AsyncMock(return_value=self.source)
        self.service = OwnerInstagram(self.repo, self.load, "123", AsyncMock(), AsyncMock(), AsyncMock())
        self.service.publisher.send = AsyncMock(return_value={**self.saved, "state":"published", "media_id":"456"})
        self.app = result_app(empty_lifespan)
        self.app.state.runtime = OwnerRuntime(SimpleNamespace(
            verify=AsyncMock(return_value=AuthenticatedUser(self.actor, 0))), AsyncMock())
        self.app.include_router(instagram_router(self.service))
        self.path = f"/owner/stores/{self.store}/ad-jobs/{self.job}/instagram"
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="https://owner.example.invalid"))
        self.auth = {"Authorization":"Bearer local-test-token"}

    async def test_requires_separate_approval_and_current_result(self):
        for delta in ({"state":"held"}, {"current_revision":2}, {"mode":"archive"},
                      {"publish_eligible":False}, {"assets":{}}, {"channels":[]}):
            with self.assertRaises(PublicationError):
                approved_input(*self.args, "123", {**self.view, **delta}, self.approval, SNAPSHOT)
        for delta in ({"approved_by":uuid4()}, {"revoked_at":datetime.now(timezone.utc)},
                      {"source_png_sha256":"0"*64}, {"input_snapshot_sha256":"1"*64},
                      {"revision":2}, {"account_id":"99"}, {"store_id":uuid4()}):
            with self.assertRaises(PublicationError):
                approved_input(*self.args, "123", self.view, {**self.approval, **delta}, SNAPSHOT)
        with self.assertRaises(PublicationError):
            approved_input(*self.args, "123", self.view, None, SNAPSHOT)

    async def test_status_is_private_and_never_publishes(self):
        self.assertEqual((await self.client.get(self.path)).status_code, 401)
        self.load.assert_not_called()
        response = await self.client.get(self.path, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["caption"], self.plan.caption)
        self.assertNotIn("account_id", response.text)
        self.assertNotIn("container_id", response.text)
        self.service.publisher.send.assert_not_called()

    async def test_approval_must_match_preview(self):
        for headers in (self.auth, {**self.auth, "If-Match": '"'+("0"*64)+'"'}):
            response = await self.client.post(self.path+"/approve", headers=headers)
            self.assertEqual(response.status_code, 409)
        self.service.publisher.send.assert_not_called()
        response = await self.client.post(self.path+"/approve", headers={
            **self.auth, "If-Match": '"'+self.plan.sha256+'"'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["media_id"], "456")
        self.service.publisher.send.assert_awaited_once_with(self.plan.request_id)

    async def test_uncertain_does_not_send(self):
        self.saved["state"] = "unknown"
        result = await self.service.approve(*self.args, self.plan.sha256)
        self.assertEqual(result["state"], "unknown")
        self.service.publisher.send.assert_not_called()

    async def test_modified_confirmation_cannot_reuse_preview(self):
        self.db.fetchval.return_value = "f"*64
        with self.assertRaises(PublicationError):
            await self.service.approve(*self.args, self.plan.sha256)
        self.service.publisher.send.assert_not_called()

    async def test_prepare_request_and_publish_are_separate(self):
        from test_sns_http import SNSHTTPTests
        urls = []
        spec = self.source.spec
        lease = PreparationLease(spec, 1, uuid4(), NOW+timedelta(minutes=16),
                                 NOW+timedelta(minutes=17), NOW+timedelta(minutes=20))
        def handle(request):
            urls.append(request.url.path)
            if request.url.path == "/instagram/limit":
                return httpx.Response(200, json=dict(used=0, total=1, remaining=1, window_seconds=86400))
            body = json.loads(request.content)
            if request.url.path == "/instagram/prepare":
                self.assertEqual(body["stores"], [self.source.store])
                self.assertEqual(body["images"], ["https://signed.invalid/approved.jpg?fixture=1"])
                return httpx.Response(200, json=dict(result="prepared", request_id=str(spec.request_id),
                    prepare_call_id=body["prepare_call_id"], account_id="123", container_id="987",
                    included_indexes=[0], excluded_images=[], single_image_fallback=False,
                    caption="Final caption", prepared_at=NOW.isoformat(), execution_finished_at=NOW.isoformat(),
                    expires_at=(NOW+timedelta(hours=24)).isoformat()))
            return httpx.Response(200, json={**body, "result":"published", "media_id":"456"})
        connection = SimpleNamespace(adapter=lambda **kw: SNSHTTPTests().adapter(handle, **kw))
        signer = AsyncMock(return_value=("https://signed.invalid/approved.jpg?fixture=1",
                                        NOW+timedelta(hours=1), "c"*64))
        service = OwnerInstagram(self.repo, self.load, "123", connection, signer, AsyncMock(return_value=True))
        service.preparations = SimpleNamespace(begin=AsyncMock(return_value=lease),
            reserve_call=AsyncMock(return_value=uuid4()), finish=AsyncMock(return_value=True),
            materialize=AsyncMock(), uncertain=AsyncMock())
        published = {**self.saved, "state":"published", "media_id":"456"}
        self.repo.get.side_effect = [PublicationError("PUBLICATION_NOT_FOUND"), self.saved, self.saved,
                                     published, published]
        self.repo.claim = AsyncMock(return_value=SendClaim(self.plan, uuid4()))
        self.repo.record_result = AsyncMock()
        preview = await service.prepare(*self.args)
        self.assertEqual(urls, ["/instagram/limit", "/instagram/prepare"])
        self.assertEqual(preview["caption"], "Final caption")
        service.preparations.materialize.assert_awaited_once_with(lease, self.plan)
        for _ in range(2):
            self.assertEqual((await service.approve(*self.args, preview["plan_hash"]))["state"], "published")
        self.assertEqual(urls.count("/instagram/publish"), 1)
        self.repo.record_result.assert_awaited_once()
