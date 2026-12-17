"""Run the ordinary owner submission route with synthetic JWTs and handoff files."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from app.main import create_app
from app.security.jwt import JwtVerifier
from app.services.ad_jobs import OwnerRuntime
from app.services.mock_image_handoff import MockImageHandoff
from test_auth import SETTINGS, jwk, token
from test_owner_ad_jobs import FakeRepository, SID, VALUES


class MockHandoffAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        scratch = os.environ.get("QUOKKA_TEST_MOCK_QUEUE")
        if scratch:
            self.directory = Path(scratch)
        else:
            tmp = TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            self.directory = Path(tmp.name).resolve()
        self.repo = FakeRepository()
        self.handoff = MockImageHandoff(self.directory, SID)
        issuer = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [jwk()]})))
        self.addAsyncCleanup(issuer.aclose)
        self.runtime = OwnerRuntime(JwtVerifier(SETTINGS, issuer), self.repo,
                                    mock_image_handoff=self.handoff)
        app = create_app(owner_runtime=self.runtime)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url="https://owner.invalid")
        self.addAsyncCleanup(self.client.aclose)
        self.path = f"/owner/stores/{SID}/ad-jobs"
        self.headers = {"authorization": "Bearer " + token(),
                        "idempotency-key": "synthetic-handoff-test-001"}

    async def test_accept_and_replay(self):
        first = await self.client.post(self.path, headers=self.headers, json=VALUES)
        self.assertEqual(first.status_code, 202)
        job = first.json()["item"]["id"]
        path = self.directory / (job + ".json")
        before = path.read_bytes()
        self.assertEqual(json.loads(before)["backend_job_id"], job)
        self.assertIs(json.loads(before)["mock_only"], True)
        replay = await self.client.post(self.path, headers=self.headers, json=VALUES)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["item"]["id"], job)
        self.assertEqual(path.read_bytes(), before)
        print("synthetic admission", before.decode().strip())

    async def test_auth_rejection_and_post_commit_retry(self):
        first = await self.client.post(self.path, json=VALUES)
        self.assertEqual(first.status_code, 401)
        self.assertFalse(self.repo.jobs)
        with patch.object(self.handoff, "publish", side_effect=OSError):
            failed = await self.client.post(self.path, headers=self.headers, json=VALUES)
        self.assertEqual(failed.status_code, 503)
        _, job = next(iter(self.repo.jobs.values()))
        path = self.directory / (job.id + ".json")
        self.assertFalse(path.exists())
        replay = await self.client.post(self.path, headers=self.headers, json=VALUES)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(len(self.repo.jobs), 1)
        self.assertEqual(json.loads(path.read_bytes())["backend_job_id"], job.id)
        path.unlink()


if __name__ == "__main__":
    unittest.main()
