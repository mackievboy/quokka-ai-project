"""Run the ordinary owner submission route with synthetic JWTs and handoff files."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx

from app.core.config import ConfigurationError
from app.owner_management_dev import assemble_management
from app.security.jwt import JwtVerifier
from app.security.store_access import OwnerError
from app.services.image_store_scopes import ImageStoreScopes
from app.services.mock_image_handoff import load_mock_image_handoff
from app.services.owner_management import ManagementRuntime
from test_auth import SETTINGS, USER_ID, jwk, token
from test_owner_ad_jobs import SID, VALUES, job
from test_owner_management_api import no_io


SECOND = "00000000-0000-4000-8000-000000000002"
UNMAPPED = "00000000-0000-4000-8000-000000000003"
OTHER_OWNER = "00000000-0000-4000-8000-000000000004"
ASSET = str(UUID(int=50))


class Repository:
    def __init__(self):
        self.jobs = {}

    async def submit(self, actor, store, key, values):
        if str(actor) != USER_ID or str(store) not in (SID, SECOND, UNMAPPED):
            raise OwnerError("STORE_NOT_FOUND")
        fingerprint = values.fingerprint()
        previous = self.jobs.get((store, key))
        if previous is not None:
            if previous[0] != fingerprint:
                raise OwnerError("IDEMPOTENCY_CONFLICT")
            return previous[1], True
        assert values.source_asset_id == ASSET
        value = job()
        snapshot = value.input_snapshot.model_copy(
            update={"store": value.input_snapshot.store.model_copy(update={"id": str(store)})})
        value = value.model_copy(update={"store_id": str(store), "input_snapshot": snapshot})
        self.jobs[(store, key)] = (fingerprint, value)
        return value, False


class MockHandoffAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.directory = root / "admissions"
        self.directory.mkdir(mode=0o700)
        self.routes = root / "scopes.json"
        self.routes.write_text(json.dumps({SID: "synthetic-first", SECOND: "synthetic-second"}))
        self.env = {
            "QUOKKA_IMAGE_MOCK_ADMISSIONS_DIR": str(self.directory),
            "QUOKKA_IMAGE_MOCK_ROUTES_FILE": str(self.routes),
            "QUOKKA_IMAGE_MOCK_UNTIL": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        }
        self.repo = Repository()
        self.handoff = load_mock_image_handoff(self.env)
        issuer = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [jwk()]})))
        self.addAsyncCleanup(issuer.aclose)
        self.runtime = ManagementRuntime(JwtVerifier(SETTINGS, issuer), self.repo,
            decoder=None, uploader=None, reservation_seconds=None, mock_image_handoff=self.handoff)
        app = assemble_management(self.runtime, lifespan_handler=no_io)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url="https://owner.invalid")
        self.addAsyncCleanup(self.client.aclose)
        self.path = f"/owner/stores/{SID}/ad-jobs"
        self.headers = {"authorization": "Bearer " + token(),
                        "idempotency-key": "synthetic-handoff-test-001"}
        self.body = {**VALUES, "source_asset_id": ASSET}

    async def test_accept_and_replay(self):
        first = await self.client.post(self.path, headers=self.headers, json=self.body)
        self.assertEqual(first.status_code, 202)
        job = first.json()["item"]["id"]
        path = self.directory / (job + ".json")
        before = path.read_bytes()
        self.assertEqual(json.loads(before)["backend_job_id"], job)
        self.assertIs(json.loads(before)["mock_only"], True)
        self.assertNotIn(ASSET.encode(), before)
        replay = await self.client.post(self.path, headers=self.headers, json=self.body)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["item"]["id"], job)
        self.assertEqual(path.read_bytes(), before)

    async def test_same_backend_selects_two_scopes_and_skips_unmapped_store(self):
        for store, scope in [(SID, "synthetic-first"), (SECOND, "synthetic-second"), (UNMAPPED, None)]:
            response = await self.client.post(
                f"/owner/stores/{store}/ad-jobs", headers=self.headers, json=self.body)
            self.assertEqual(response.status_code, 202)
            path = self.directory / (response.json()["item"]["id"] + ".json")
            if scope is None:
                self.assertFalse(path.exists())
            else:
                event = json.loads(path.read_bytes())
                self.assertEqual((event["store_id"], event["image_scope"]), (store, scope))
        self.assertEqual(len(list(self.directory.glob("*.json"))), 2)
        denied = await self.client.post(
            f"/owner/stores/{OTHER_OWNER}/ad-jobs", headers=self.headers, json=self.body)
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(len(list(self.directory.glob("*.json"))), 2)

    async def test_auth_rejection_and_post_commit_retry(self):
        first = await self.client.post(self.path, json=self.body)
        self.assertEqual(first.status_code, 401)
        self.assertFalse(self.repo.jobs)
        with patch.object(self.handoff, "publish", side_effect=OSError):
            failed = await self.client.post(self.path, headers=self.headers, json=self.body)
        self.assertEqual(failed.status_code, 503)
        _, job = next(iter(self.repo.jobs.values()))
        path = self.directory / (job.id + ".json")
        self.assertFalse(path.exists())
        replay = await self.client.post(self.path, headers=self.headers, json=self.body)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(len(self.repo.jobs), 1)
        self.assertEqual(json.loads(path.read_bytes())["backend_job_id"], job.id)
        path.unlink()

    async def test_no_request_parameter_can_choose_image_scope(self):
        invalid = await self.client.post(self.path, headers=self.headers,
                                        json={**self.body, "scope": "synthetic-second"})
        self.assertEqual(invalid.status_code, 422)
        self.assertFalse(self.repo.jobs)

    async def test_missing_settings_and_expiry_keep_handoff_closed(self):
        self.assertIsNone(load_mock_image_handoff({}))
        with self.assertRaises(ConfigurationError):
            load_mock_image_handoff({"QUOKKA_IMAGE_MOCK_ROUTES_FILE": str(self.routes)})
        self.runtime.mock_image_handoff = load_mock_image_handoff({
            **self.env, "QUOKKA_IMAGE_MOCK_UNTIL": "2000-01-01T00:00:00+00:00"})
        response = await self.client.post(self.path, headers=self.headers, json=self.body)
        self.assertEqual(response.status_code, 202)
        self.assertFalse(list(self.directory.glob("*.json")))

    def test_scope_configuration_rejects_duplicates_and_invalid_values(self):
        for data in ({SID: "same", SECOND: "same"}, {str(uuid4()): "../invalid"},
                     {SID: {"scope": "invalid-type"}}):
            with self.assertRaises(ValueError):
                ImageStoreScopes(data)
        self.routes.write_text(f'{{"{SID}":"synthetic-first","{SID}":"synthetic-second"}}')
        with self.assertRaises(ConfigurationError):
            load_mock_image_handoff(self.env)


if __name__ == "__main__":
    unittest.main()
