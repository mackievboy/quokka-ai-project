"""Owner result HTTP regression tests without a DB, R2 or JWT provider."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.owner_result_dev import RESULT_PATH, result_app
from app.security.jwt import AuthenticatedUser
from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.ad_jobs import OwnerRuntime


@asynccontextmanager
async def empty_lifespan(_app):
    yield


class OwnerResultApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor, self.store, self.job = (uuid4() for _ in range(3))
        self.path = RESULT_PATH.format(store_id=self.store, job_id=self.job)
        self.asset_path = self.path + '/assets/sns_final'
        self.headers = {'Authorization': 'Bearer local-test-token'}
        verifier = SimpleNamespace(verify=AsyncMock(return_value=AuthenticatedUser(self.actor, 0)))
        self.repository = SimpleNamespace(owner_status=AsyncMock(), owner_asset=AsyncMock())
        self.images = SimpleNamespace(get=AsyncMock())
        app = result_app(empty_lifespan)
        app.state.runtime = OwnerRuntime(verifier, self.repository)
        app.state.images = self.images
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='https://owner.example.invalid',
        ))
        self.repository.owner_status.return_value = {
            'state': None, 'stage': None, 'admission_state': 'accepted', 'admission_version': 0,
            'current_revision': None, 'confirmed_revision': None, 'channels': [], 'confirmed_result': None,
        }

    async def test_empty_result_keeps_the_admission_and_enforces_get_only(self):
        result = await self.client.get(self.path, headers=self.headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertEqual(result.json()['item']['admission_state'], 'accepted')
        self.assertIsNone(result.json()['item']['confirmed_result'])
        self.repository.owner_status.assert_awaited_once_with(
            self.actor, self.store, self.job, include_admission=True, include_assets=True,
        )
        self.assertEqual((await self.client.post(self.path, headers=self.headers)).status_code, 405)

    async def test_archive_has_same_origin_links_and_serves_a_private_image(self):
        metadata = SimpleNamespace(content_type='image/png', object_key='private/key.png')
        self.repository.owner_status.return_value.update(
            state='stored', mode='archive', publish_eligible=False, confirmed_revision=1,
            confirmed_result={'revision': 1}, assets={'sns_final': metadata},
        )
        self.repository.owner_asset.return_value = metadata
        self.images.get.return_value = b'png test double'

        result = await self.client.get(self.path, headers=self.headers)
        item = result.json()['item']
        self.assertFalse(item['publish_eligible'])
        self.assertEqual(item['confirmed_result']['assets'], {
            'sns_final': {'uri': self.asset_path, 'content_type': 'image/png'},
        })
        self.assertNotIn(metadata.object_key, result.text)
        image = await self.client.get(self.asset_path, headers=self.headers)
        self.assertEqual(image.content, b'png test double')
        self.assertEqual(image.headers['content-type'], 'image/png')
        self.assertEqual(image.headers['x-content-type-options'], 'nosniff')
        self.assertEqual(image.headers['cache-control'], 'no-store')

    async def test_unauthorized_and_cross_store_requests_never_reach_storage(self):
        self.repository.owner_asset.side_effect = OwnerError('JOB_NOT_FOUND')
        self.assertEqual((await self.client.get(self.asset_path)).status_code, 401)
        self.repository.owner_asset.assert_not_awaited()
        denied = await self.client.get(self.asset_path, headers=self.headers)
        self.assertEqual(denied.status_code, 404)
        self.images.get.assert_not_awaited()

        self.repository.owner_asset.side_effect = None
        self.repository.owner_asset.return_value = SimpleNamespace(content_type='image/png')
        self.images.get.side_effect = OwnerUnavailable()
        unavailable = await self.client.get(self.asset_path, headers=self.headers)
        self.assertEqual(unavailable.status_code, 503)
        self.assertEqual(unavailable.json()['error']['code'], 'SERVICE_UNAVAILABLE')
        self.assertEqual(unavailable.headers['cache-control'], 'no-store')
