"""Only synthetic data. No real DB, R2, Instagram or publish attempts."""
from datetime import datetime, timedelta, timezone
from dataclasses import replace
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
            publish_eligible=True,
            channels=[dict(channel="sns", state="stored", attempt=1)],
            confirmed_result=dict(revision=1, instagram_caption="Owner text", hashtags=["#food"]),
            assets=dict(sns_final=SimpleNamespace(sha256="d"*64, content_type="image/png")))
        self.args = self.actor, self.store, self.job
        self.source = replace(approved_input(*self.args, "123", self.view, self.approval, SNAPSHOT),
                              expected_caption="Final caption")
        self.plan = PreparedPublication(self.source.spec.request_id, "123", "987", "Final caption",
            self.source.spec.items, (0,), (), self.source.spec.valid_until)
        self.saved = dict(plan=self.plan.data(), state="prepared", plan_hash=self.plan.sha256, media_id=None)
        self.repo = SimpleNamespace(get=AsyncMock(return_value=self.saved),
            get_by_approval=AsyncMock(side_effect=PublicationError('PUBLICATION_NOT_FOUND')))
        self.repo.transaction = MagicMock()
        self.db = AsyncMock()
        self.db.fetchrow.return_value = dict(input_hash=self.source.spec.sha256, input_data={})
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
                      {"publish_eligible":False}, {"publish_eligible":None},
                      {"publish_eligible":0}, {"publish_eligible":"true"},
                      {"assets":{}}, {"channels":[]}):
            with self.assertRaises(PublicationError):
                approved_input(*self.args, "123", {**self.view, **delta}, self.approval, SNAPSHOT)
        view_without_eligible = {k: v for k, v in self.view.items() if k != "publish_eligible"}
        with self.assertRaises(PublicationError):
            approved_input(*self.args, "123", view_without_eligible, self.approval, SNAPSHOT)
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

    async def test_status_finds_automatic_carousel_by_approval(self):
        other = replace(self.source.spec.items[0], approval_id=uuid4(), store_id=uuid4(),job_id=uuid4())
        plan = PreparedPublication(uuid4(), '123', '987', 'Regional caption',
            (self.source.spec.items[0], other), (0, 1), (), self.source.spec.valid_until)
        self.repo.get.side_effect = PublicationError('PUBLICATION_NOT_FOUND')
        self.repo.get_by_approval = AsyncMock(return_value=dict(
            plan=plan.data(), state='published', plan_hash=plan.sha256, media_id='regional-123'))
        self.db.fetchrow.return_value = dict(input_hash='different',
            input_data={'expected_caption': plan.caption})
        response = await self.client.get(self.path, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['state'], 'published')
        self.assertEqual(response.json()['media_id'], 'regional-123')
        self.repo.get_by_approval.assert_awaited_once_with(self.source.spec.items[0].approval_id)

    async def test_status_finds_automatic_single_by_approval(self):
        plan = PreparedPublication(uuid4(), '123', '987', self.source.expected_caption,
            self.source.spec.items, (0,), (), self.source.spec.valid_until)
        self.repo.get.side_effect = PublicationError('PUBLICATION_NOT_FOUND')
        self.repo.get_by_approval = AsyncMock(return_value=dict(
            plan=plan.data(), state='published', plan_hash=plan.sha256, media_id='single-123'))
        self.db.fetchrow.return_value = dict(input_hash='different',
            input_data={'items': [self.source.spec.items[0].data()]})
        response = await self.client.get(self.path, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['state'], 'published')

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

    async def test_auto_mode_blocks_manual_prepare_and_approve_but_allows_status(self):
        self.app.state.sns_auto_publishing=True
        for path in (self.path+'/prepare',self.path+'/approve'):
            response=await self.client.post(path,headers={**self.auth,'If-Match':'"'+self.plan.sha256+'"'})
            self.assertEqual(response.status_code,409)
            self.assertEqual(response.json()['error']['code'],'PUBLICATION_AUTOMATED')
        self.assertEqual((await self.client.get(self.path,headers=self.auth)).status_code,200)
        self.service.publisher.send.assert_not_called()

    async def test_uncertain_does_not_send(self):
        self.saved["state"] = "unknown"
        result = await self.service.approve(*self.args, self.plan.sha256)
        self.assertEqual(result["state"], "unknown")
        self.service.publisher.send.assert_not_called()

    async def test_modified_confirmation_cannot_reuse_preview(self):
        self.db.fetchrow.return_value = dict(input_hash="f"*64, input_data={})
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

    async def test_prepare_blocks_uncompleted_or_mismatched_publish_asset(self):
        from test_sns_http import SNSHTTPTests
        spec = self.source.spec
        item = spec.items[0]
        signer = AsyncMock(return_value=("https://signed.invalid/approved.jpg?fixture=1",
                                        NOW+timedelta(hours=1), item.asset_sha256))
        connection = SimpleNamespace(adapter=lambda **kw: SNSHTTPTests().adapter(
            lambda _r: httpx.Response(200, json=dict(used=0, total=1, remaining=1, window_seconds=86400)), **kw))
        asset_store = SimpleNamespace(repository=SimpleNamespace(verify_completed=AsyncMock(return_value=None)))
        service = OwnerInstagram(self.repo, self.load, "123", connection, signer,
                                 AsyncMock(return_value=True), publish_asset_store=asset_store)
        self.repo.get.side_effect = [PublicationError("PUBLICATION_NOT_FOUND")]
        with self.assertRaises(PublicationError) as ctx:
            await service.prepare(*self.args)
        self.assertEqual(ctx.exception.code, "INPUT_CHANGED")
        signer.assert_not_called()

        mismatched = SimpleNamespace(
            store_id=self.store, job_id=self.job, revision=item.revision + 1,
            sns_attempt=item.sns_attempt, source_png_sha256=item.source_png_sha256,
            asset_sha256=item.asset_sha256,
        )
        asset_store.repository.verify_completed.return_value = mismatched
        self.repo.get.side_effect = [PublicationError("PUBLICATION_NOT_FOUND")]
        with self.assertRaises(PublicationError) as ctx2:
            await service.prepare(*self.args)
        self.assertEqual(ctx2.exception.code, "INPUT_CHANGED")
        signer.assert_not_called()

    async def test_attach_instagram_requires_publish_asset_store_fail_closed(self):
        from app.api.sns_owner import attach_instagram
        app = result_app(empty_lifespan)
        app.state.runtime = self.app.state.runtime
        before_routes = [getattr(r, "path", None) for r in app.routes]

        with self.assertRaises(PublicationError) as ctx:
            attach_instagram(
                app,
                publisher_pool=object(),
                account="123",
                connection=SimpleNamespace(adapter=lambda **kw: None),
                sign_jpeg=AsyncMock(),
                clock_policy=AsyncMock(return_value=True),
                publish_asset_store=None,
            )
        self.assertEqual(ctx.exception.code, "INVALID_PUBLICATION_CONFIGURATION")
        self.assertEqual([getattr(r, "path", None) for r in app.routes], before_routes)

        with self.assertRaises(PublicationError) as ctx_ctor:
            OwnerInstagram(
                self.repo, self.load, "123", SimpleNamespace(adapter=lambda **kw: None),
                AsyncMock(), AsyncMock(return_value=True),
                publish_asset_store=None,
                require_publish_asset_store=True,
            )
        self.assertEqual(ctx_ctor.exception.code, "INVALID_PUBLICATION_CONFIGURATION")

    async def test_prepare_toctou_revocation_after_verify_and_after_container_blocks_publish(self):
        from test_sns_http import SNSHTTPTests
        spec = self.source.spec
        item = spec.items[0]
        lease = PreparationLease(spec, 1, uuid4(), NOW + timedelta(minutes=16),
                                 NOW + timedelta(minutes=17), NOW + timedelta(minutes=20))
        valid_asset = SimpleNamespace(
            store_id=self.store, job_id=self.job, revision=item.revision,
            sns_attempt=item.sns_attempt, source_png_sha256=item.source_png_sha256,
            asset_sha256=item.asset_sha256,
        )
        signer = AsyncMock(return_value=("https://signed.invalid/approved.jpg?fixture=1",
                                        NOW + timedelta(hours=1), item.asset_sha256))
        prepare_calls = 0

        def handle(request):
            nonlocal prepare_calls
            if request.url.path == "/instagram/limit":
                return httpx.Response(200, json=dict(used=0, total=1, remaining=1, window_seconds=86400))
            body = json.loads(request.content)
            if request.url.path == "/instagram/prepare":
                prepare_calls += 1
                return httpx.Response(200, json=dict(
                    result="prepared", request_id=str(spec.request_id),
                    prepare_call_id=body["prepare_call_id"], account_id="123", container_id="987",
                    included_indexes=[0], excluded_images=[], single_image_fallback=False,
                    caption="Final caption", prepared_at=NOW.isoformat(), execution_finished_at=NOW.isoformat(),
                    expires_at=(NOW + timedelta(hours=24)).isoformat(),
                ))
            return httpx.Response(500)

        connection = SimpleNamespace(adapter=lambda **kw: SNSHTTPTests().adapter(handle, **kw))

        # Case A: asset revoked after initial verify_completed (before /instagram/prepare HTTP)
        verify_mock = AsyncMock(side_effect=[valid_asset, None])
        asset_store = SimpleNamespace(repository=SimpleNamespace(verify_completed=verify_mock))
        service = OwnerInstagram(self.repo, self.load, "123", connection, signer,
                                 AsyncMock(return_value=True), publish_asset_store=asset_store,
                                 require_publish_asset_store=True)
        service.preparations = SimpleNamespace(begin=AsyncMock(return_value=lease),
            reserve_call=AsyncMock(return_value=uuid4()), finish=AsyncMock(return_value=True),
            materialize=AsyncMock(), uncertain=AsyncMock())
        self.repo.get.side_effect = [PublicationError("PUBLICATION_NOT_FOUND")]
        with self.assertRaises(PublicationError) as ctx_a:
            await service.prepare(*self.args)
        self.assertEqual(ctx_a.exception.code, "PREPARATION_NOT_AUTHORIZED")
        self.assertEqual(prepare_calls, 0)
        service.preparations.materialize.assert_not_called()

        # Case B: revoked AFTER Meta container creation -> marked unknown, never materialized
        verify_mock_b = AsyncMock(side_effect=[valid_asset, valid_asset, valid_asset, valid_asset, None])
        asset_store_b = SimpleNamespace(repository=SimpleNamespace(verify_completed=verify_mock_b))
        service_b = OwnerInstagram(self.repo, self.load, "123", connection, signer,
                                   AsyncMock(return_value=True), publish_asset_store=asset_store_b,
                                   require_publish_asset_store=True)
        service_b.preparations = SimpleNamespace(begin=AsyncMock(return_value=lease),
            reserve_call=AsyncMock(return_value=uuid4()), finish=AsyncMock(return_value=True),
            materialize=AsyncMock(), uncertain=AsyncMock())
        self.repo.get.side_effect = [PublicationError("PUBLICATION_NOT_FOUND")]
        with self.assertRaises(PublicationError) as ctx_b:
            await service_b.prepare(*self.args)
        self.assertEqual(ctx_b.exception.code, "PREPARATION_RESULT_UNCONFIRMED")
        self.assertEqual(prepare_calls, 1)
        service_b.preparations.uncertain.assert_awaited_once_with(lease)
        service_b.preparations.materialize.assert_not_called()

    async def test_mount_instagram_if_enabled_disabled_fail_closed_and_wired(self):
        from contextlib import AsyncExitStack
        from pathlib import Path
        import subprocess
        import tempfile
        from app.core.config import ConfigurationError
        from app.owner_result_dev import mount_instagram_if_enabled
        from app.services.sns_http_runtime import SNSHTTPConnection
        from app.services.sns_publish_asset_store import (
            SNSPublishR2IssuerSettings,
            load_publish_jpeg_r2_settings,
        )
        from app.services.storage import WriteCredentials

        def _route_paths(target):
            paths = []
            for r in getattr(target, "routes", ()):
                path = getattr(r, "path", None)
                if path:
                    paths.append(path)
                original = getattr(r, "original_router", None)
                if original is not None:
                    paths.extend(_route_paths(original))
            return paths

        # 1. Disabled -> no routes mounted, zero regression
        app_off = result_app(empty_lifespan)
        app_off.state.runtime = self.app.state.runtime
        async with AsyncExitStack() as stack:
            res = await mount_instagram_if_enabled(app_off, stack, environ={})
        self.assertIsNone(res)
        self.assertIsNone(app_off.state.instagram_service)
        self.assertIsNone(app_off.state.publish_asset_store)
        self.assertFalse(any("/instagram" in p for p in _route_paths(app_off)))

        # Invalid flag value -> Fail-Closed ConfigurationError
        with self.assertRaises(ConfigurationError):
            async with AsyncExitStack() as stack:
                await mount_instagram_if_enabled(app_off, stack, environ={"SNS_INSTAGRAM_ENABLED": "maybe"})

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cert, key = tmp / "ca.crt", tmp / "ca.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(key),
                 "-out", str(cert), "-days", "1", "-nodes", "-subj", "/CN=localhost"],
                check=True,
                capture_output=True,
            )
            llm_tok = "llm-secret-token-value-1234567890"
            issuer_tok = "issuer-secret-bearer-1234567890"
            r2_secret = "r2-secret-access-key-1234567890"
            env = {
                "SNS_INSTAGRAM_ENABLED": "true",
                "SNS_INSTAGRAM_ACCOUNT_ID": "123456789",
                "SNS_LLM_ORIGIN": "https://llm.internal.example",
                "SNS_LLM_CA_FILE": str(cert),
                "LLM_PUBLISH_JPEG_ORIGIN": "https://llm.internal.example",
                "LLM_PUBLISH_JPEG_CONVERT_PATH": "/unconfirmed/configured/path",
                "LLM_SERVICE_TOKEN": llm_tok,
                "LLM_PUBLISH_JPEG_CA_FILE": str(cert),
                "SNS_PUBLISH_R2_ENDPOINT": "https://" + ("0" * 32) + ".r2.cloudflarestorage.com",
                "SNS_PUBLISH_R2_BUCKET": "quokka-dev-sns-publish-jpegs",
                "SNS_PUBLISH_R2_ISSUER_URL": "https://issuer.internal.example/internal/r2/creds",
                "SNS_PUBLISH_R2_ISSUER_CA_CERT": str(cert),
                "SNS_PUBLISH_R2_ISSUER_SERVICE_BEARER": issuer_tok,
            }

            # 2. Enabled with missing runtime deps -> Fail-Closed ConfigurationError, no routes mounted
            app_missing = result_app(empty_lifespan)
            app_missing.state.runtime = self.app.state.runtime
            with self.assertRaises(ConfigurationError):
                async with AsyncExitStack() as stack:
                    await mount_instagram_if_enabled(app_missing, stack, environ=env)
            self.assertFalse(any("/instagram" in p for p in _route_paths(app_missing)))

            # 3. Secrets never leak in repr()
            jpeg_settings = load_publish_jpeg_r2_settings(environ=env)
            issuer_settings = SNSPublishR2IssuerSettings(
                endpoint=env["SNS_PUBLISH_R2_ISSUER_URL"],
                ca_cert=cert,
                service_bearer=issuer_tok,
            )
            creds = WriteCredentials(
                object_key="stores/x/publish-jpegs/y/z.jpg",
                access_key_id="AKIA_FAKE_TEST_KEY",
                secret_access_key=r2_secret,
                session_token="SESSION_FAKE_TOKEN",
                expires_at=NOW + timedelta(seconds=60),
            )
            conn = SNSHTTPConnection(env["SNS_LLM_ORIGIN"], jpeg_settings.llm_jpeg_ssl_context, llm_tok)
            for obj, secret in (
                (jpeg_settings, llm_tok),
                (jpeg_settings, issuer_tok),
                (issuer_settings, issuer_tok),
                (creds, r2_secret),
                (conn, llm_tok),
            ):
                self.assertNotIn(secret, repr(obj))

            # 4. Fully wired -> exact same publish_asset_store instance passed to attach_instagram
            app_on = result_app(empty_lifespan)
            app_on.state.runtime = self.app.state.runtime
            fake_db = SimpleNamespace(transaction=MagicMock())
            async with AsyncExitStack() as stack:
                svc = await mount_instagram_if_enabled(
                    app_on,
                    stack,
                    environ=env,
                    publisher_pool=object(),
                    asset_db_session=fake_db,
                    sign_jpeg=AsyncMock(),
                    clock_policy=AsyncMock(return_value=True),
                    write_credentials_provider=AsyncMock(),
                )
            self.assertIsNotNone(svc)
            self.assertTrue(svc.require_publish_asset_store)
            self.assertIs(svc.publish_asset_store, app_on.state.publish_asset_store)
            self.assertIs(svc, app_on.state.instagram_service)
            self.assertTrue(any("/instagram" in p for p in _route_paths(app_on)))
