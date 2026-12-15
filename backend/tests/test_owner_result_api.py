"""Owner result HTTP regression tests without a DB, R2 or JWT provider."""

from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, call
from uuid import uuid4

import httpx

from app.owner_result_dev import RESULT_PATH, result_app
from app.security.jwt import AuthenticatedUser
from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.ad_jobs import OwnerRuntime
from app.services.ad_result_read_sql import OwnerResultRepository
from app.services.owner_result_images import OwnerResultAsset


@asynccontextmanager
async def empty_lifespan(_app):
    yield


class OwnerResultApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor, self.store, self.job = (uuid4() for _ in range(3))
        self.path = RESULT_PATH.format(store_id=self.store, job_id=self.job)
        self.asset_path = self.path + '/assets/sns_final'
        self.headers = {'Authorization': 'Bearer local-test-token'}
        self.verifier = SimpleNamespace(verify=AsyncMock(return_value=AuthenticatedUser(self.actor, 0)))
        self.repository = SimpleNamespace(owner_status=AsyncMock(), owner_asset=AsyncMock())
        self.images = SimpleNamespace(get=AsyncMock())
        self.app = result_app(empty_lifespan)
        self.app.state.runtime = OwnerRuntime(self.verifier, self.repository)
        self.app.state.images = self.images
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url='https://owner.example.invalid',
        ))
        self.repository.owner_status.return_value = {
            'state': None, 'stage': None, 'admission_state': 'accepted', 'admission_version': 0,
            'current_revision': None, 'confirmed_revision': None, 'channels': [], 'confirmed_result': None,
        }
        self.image_body = b'png test double'
        self.metadata = OwnerResultAsset('sns_final', 'private/key.png', 'image/png', len(self.image_body), '1' * 64)
        self.repository.owner_asset.return_value = self.metadata
        self.images.get.return_value = self.image_body

    def use_result_reader(self, connection):
        @asynccontextmanager
        async def transaction(actor):
            self.assertEqual(actor, self.actor)
            yield connection

        repository = OwnerResultRepository(SimpleNamespace(transaction=transaction))
        self.app.state.runtime = OwnerRuntime(self.verifier, repository)
        self.app.state.images = None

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
        self.repository.owner_status.return_value.update(
            state='stored', mode='archive', publish_eligible=False, confirmed_revision=1,
            confirmed_result={'revision': 1}, assets={'sns_final': self.metadata},
        )
        lookup = call(self.actor, self.store, self.job, 'sns_final')
        self.repository.owner_asset.side_effect = [self.metadata, replace(self.metadata)]

        async def read_image(metadata):
            self.assertEqual(metadata, self.metadata)
            self.assertEqual(self.repository.owner_asset.await_args_list, [lookup])
            return self.image_body

        self.images.get.side_effect = read_image

        result = await self.client.get(self.path, headers=self.headers)
        item = result.json()['item']
        self.assertFalse(item['publish_eligible'])
        self.assertEqual(item['confirmed_result']['assets'], {
            'sns_final': {'uri': self.asset_path, 'content_type': 'image/png'},
        })
        self.assertNotIn(self.metadata.object_key, result.text)
        image = await self.client.get(self.asset_path, headers=self.headers)
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.content, self.image_body)
        self.assertEqual(image.headers['content-type'], 'image/png')
        self.assertEqual(image.headers['x-content-type-options'], 'nosniff')
        self.assertEqual(image.headers['cache-control'], 'no-store')
        self.assertEqual(self.repository.owner_asset.await_args_list, [lookup, lookup])

    async def test_result_includes_short_post_from_the_confirmed_revision(self):
        connection = AsyncMock()
        connection.fetchrow.side_effect = [
            {'state': 'accepted', 'version': 0},
            {'current_revision': 2, 'confirmed_revision': 1},
            {'stage': 'post', 'state': 'running', 'hold_reason': None, 'cancel_requested': False,
             'max_attempts': 1, 'in_time': True},
            {'instagram_caption': 'Confirmed long post', 'short_post': 'Confirmed short post',
             'landing_intro': 'Confirmed introduction', 'hashtags': '["#confirmed"]'},
        ]
        connection.fetch.return_value = []
        self.use_result_reader(connection)

        response = await self.client.get(self.path, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        item = response.json()['item']
        self.assertEqual(item['current_revision'], 2)
        self.assertEqual(item['confirmed_result'], {
            'revision': 1, 'instagram_caption': 'Confirmed long post', 'short_post': 'Confirmed short post',
            'landing_intro': 'Confirmed introduction', 'hashtags': ['#confirmed'], 'assets': {},
        })
        self.assertEqual(connection.fetchrow.await_args.args[1:], (self.job, self.store, 1))

    async def test_archive_result_includes_null_short_post(self):
        connection = AsyncMock()
        connection.fetchval.return_value = True
        connection.fetchrow.side_effect = [
            {'state': 'accepted', 'version': 0},
            None,
            {'fixture_id': 'synthetic', 'publish_eligible': False, 'brief_applied': False,
             'instagram_caption': 'Archived long post', 'landing_intro': 'Archived introduction',
             'hashtags': '["#archive"]'},
        ]
        self.use_result_reader(connection)

        response = await self.client.get(self.path, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        item = response.json()['item']
        self.assertEqual(item['mode'], 'archive')
        self.assertEqual(item['confirmed_result'], {
            'revision': 1, 'instagram_caption': 'Archived long post', 'short_post': None,
            'landing_intro': 'Archived introduction', 'hashtags': ['#archive'], 'assets': {},
        })

    async def test_revoked_access_on_image_recheck_returns_not_found(self):
        self.repository.owner_asset.side_effect = [self.metadata, OwnerError('JOB_NOT_FOUND')]

        result = await self.client.get(self.asset_path, headers=self.headers)

        self.images.get.assert_awaited_once_with(self.metadata)
        self.assertEqual(result.status_code, 404)
        self.assertEqual(result.json()['error']['code'], 'JOB_NOT_FOUND')
        self.assertNotIn(self.image_body, result.content)

    async def test_changed_image_metadata_on_recheck_discards_download(self):
        self.repository.owner_asset.side_effect = [self.metadata, replace(self.metadata, sha256='2' * 64)]

        result = await self.client.get(self.asset_path, headers=self.headers)

        self.images.get.assert_awaited_once_with(self.metadata)
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json()['error']['code'], 'SERVICE_UNAVAILABLE')
        self.assertNotIn(self.image_body, result.content)

    async def test_unauthorized_and_cross_store_requests_never_reach_storage(self):
        self.repository.owner_asset.side_effect = OwnerError('JOB_NOT_FOUND')
        self.assertEqual((await self.client.get(self.asset_path)).status_code, 401)
        self.repository.owner_asset.assert_not_awaited()
        denied = await self.client.get(self.asset_path, headers=self.headers)
        self.assertEqual(denied.status_code, 404)
        self.images.get.assert_not_awaited()

        self.repository.owner_asset.side_effect = None
        self.images.get.side_effect = OwnerUnavailable()
        unavailable = await self.client.get(self.asset_path, headers=self.headers)
        self.assertEqual(unavailable.status_code, 503)
        self.assertEqual(unavailable.json()['error']['code'], 'SERVICE_UNAVAILABLE')
        self.assertEqual(unavailable.headers['cache-control'], 'no-store')
