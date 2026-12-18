"""Thumbnail factory HTTP boundaries and locked repository reuse checks; no live I/O."""
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import os
import ssl
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from app.core.management_database import ManagementDatabase, SourceReaderDatabase
from app.owner_source_storage import OwnerSourceCredentials
from app.services.ad_execution import ExecutionError
from app.services.owner_management import ManagementRepository
from app.security.store_access import OwnerError
from app.services.service_http import ServiceHTTP
from app.services.storage import R2PrivateStore
from app.services.store_thumbnails import PublicThumbnailArtifact
from app.store_thumbnail_storage import StoreThumbnailCredentials, create_thumbnail_storage

ENDPOINT = 'https://' + '0' * 32 + '.r2.cloudflarestorage.com'
BUCKET = 'quokka-dev-store-thumbnails'
BEARER = 'synthetic-thumbnail-bearer-' + 'x' * 32


def credential_response(key, bucket=BUCKET):
    return dict(bucket=bucket, r2_endpoint=ENDPOINT, object_key=key,
                access_key_id='synthetic-thumbnail-key', secret_access_key='1' * 64,
                session_token='syntheticSessionToken',
                expires_at=(datetime.now(timezone.utc) + timedelta(seconds=90)).strftime('%Y-%m-%dT%H:%M:%SZ'))


class ThumbnailStorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_factory_recovers_lost_put_response_using_scoped_get(self):
        store_id, asset_id = uuid4(), uuid4()
        key = f'stores/{store_id}/thumbnails/{asset_id}.jpg'
        body = b'\xff\xd8synthetic-thumbnail\xff\xd9'
        artifact = PublicThumbnailArtifact(store_id, asset_id, 'image/jpeg', len(body),
                                          hashlib.sha256(body).hexdigest(), 1, 1)
        objects, methods, issuer_requests = {}, [], []

        async def issue(request):
            import json
            issuer_requests.append(request)
            self.assertEqual(request.url.path, StoreThumbnailCredentials.upload_path)
            self.assertEqual(request.headers['authorization'], 'Bearer ' + BEARER)
            self.assertEqual(json.loads(await request.aread()),
                             {'store_id': str(store_id), 'asset_id': str(asset_id)})
            return httpx.Response(200, json=credential_response(key), headers={'cache-control': 'no-store'})

        async def r2(request):
            methods.append(request.method)
            self.assertEqual(request.url.path, '/' + BUCKET + '/' + key)
            if request.method == 'PUT':
                self.assertEqual(request.headers['if-none-match'], '*')
                objects[key] = await request.aread()
                raise httpx.ReadError('Synthetic lost response', request=request)
            if key not in objects:
                return httpx.Response(404)
            return httpx.Response(200, content=objects[key], headers={'content-type': 'image/jpeg'})

        context = ssl.create_default_context()
        env = dict(OWNER_THUMBNAIL_R2_ENDPOINT=ENDPOINT,
                   OWNER_THUMBNAIL_ISSUER_ORIGIN='https://issuer.invalid',
                   OWNER_THUMBNAIL_ISSUER_CA_CERT='synthetic-ca.pem',
                   OWNER_THUMBNAIL_ISSUER_UPLOAD_BEARER=BEARER,
                   OWNER_SOURCE_ISSUER_UPLOAD_BEARER='different-source-bearer')

        def storage(*args, **kwargs):
            return R2PrivateStore(*args, **kwargs, transport=httpx.MockTransport(r2))

        with patch.dict(os.environ, env, clear=True), \
                patch('app.owner_source_storage.ssl.create_default_context', return_value=context), \
                patch('app.owner_source_storage.ServiceHTTP',
                      side_effect=lambda settings: ServiceHTTP(settings, transport=httpx.MockTransport(issue))), \
                patch('app.store_thumbnail_storage.R2PrivateStore', side_effect=storage):
            async with create_thumbnail_storage() as target:
                proof = await target.ensure((store_id, asset_id), artifact, body, 5,
                                            write_deadline=datetime.now(timezone.utc) + timedelta(seconds=90))
            self.assertIsNone(target.client)
        self.assertEqual(methods, ['GET', 'PUT', 'GET'])
        self.assertEqual(len(issuer_requests), 3)
        self.assertEqual(proof['sha256'], hashlib.sha256(body).hexdigest())
        self.assertEqual(objects[key], body)

    async def test_credential_response_rejects_foreign_scope_expiration_and_invalid_secret(self):
        key = f'stores/{uuid4()}/thumbnails/{uuid4()}.jpg'
        mutations = [dict(bucket='quokka-dev-owner-sources'), dict(object_key=key + '.wrong'),
                     dict(r2_endpoint='https://untrusted.invalid'), dict(expires_at='2000-01-01T00:00:00Z'),
                     dict(secret_access_key='invalid'), dict(session_token='unsafe\nvalue')]
        for mutation in mutations:
            with self.subTest(mutation=next(iter(mutation))):
                http = SimpleNamespace(request=AsyncMock(return_value={**credential_response(key), **mutation}))
                issuer = StoreThumbnailCredentials(http, BEARER, ENDPOINT)
                with self.assertRaises(ExecutionError):
                    await issuer.issue(key, 5)

    async def test_thumbnail_credentials_reject_source_keys_before_http(self):
        http = SimpleNamespace(request=AsyncMock())
        issuer = StoreThumbnailCredentials(http, BEARER, ENDPOINT)
        with self.assertRaises(ExecutionError):
            await issuer.issue(f'stores/{uuid4()}/sources/{uuid4()}.jpg', 5)
        http.request.assert_not_awaited()

    async def test_original_source_adapter_preserves_its_scope_and_read_route(self):
        key = f'stores/{uuid4()}/sources/{uuid4()}.jpg'
        http = SimpleNamespace(request=AsyncMock(return_value=credential_response(key, 'quokka-dev-owner-sources')))
        issuer = OwnerSourceCredentials(http, 'source-bearer', ENDPOINT)
        credentials = await issuer.issue(key, 5, upload=False)
        self.assertEqual(credentials.object_key, key)
        self.assertEqual(http.request.call_args.args, ('POST', '/internal/r2/owner-source-read-credentials'))

    async def test_factory_requires_explicit_config_and_bounded_bytes(self):
        for env in ({}, {'THUMBNAIL_MAX_BYTES': '0'}, {'THUMBNAIL_MAX_BYTES': '16777217'}):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                with self.assertRaises(ExecutionError):
                    async with create_thumbnail_storage():
                        self.fail('Invalid config activated the factory')


class LockedThumbnailReuseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store_id, self.photo_id, self.thumb_id, self.actor = (uuid4() for _ in range(4))
        now = datetime.now(timezone.utc)
        self.row = dict(id=self.store_id, name='Synthetic store', description=None, category_code='food',
                        base_region_code=None, thumbnail_asset_id=self.thumb_id, photo_asset_id=self.photo_id,
                        is_public=True, is_public_eligible=True, created_at=now, updated_at=now)
        self.events = []
        self.active = self.thumb_id

        async def fetchval(sql, *args):
            if 'FROM public.image_assets' in sql:
                self.assertIn('FOR UPDATE', sql)
                self.events.append('asset_lock')
                return self.active
            return self.store_id

        async def execute(sql, *args):
            self.events.append('store_lock')

        async def fetchrow(sql, *args):
            if sql.startswith('SELECT'):
                self.events.append('row_lock')
                return dict(self.row)
            self.events.append('write')
            return dict(self.row)

        connection = SimpleNamespace(fetchval=AsyncMock(side_effect=fetchval),
                                     execute=AsyncMock(side_effect=execute), fetchrow=AsyncMock(side_effect=fetchrow))

        @asynccontextmanager
        async def transaction(actor, *, write=False):
            self.assertEqual(actor, self.actor)
            self.assertTrue(write)
            yield connection

        db = ManagementDatabase(None, thumbnails=True)
        db.transaction = transaction
        self.repo = ManagementRepository(db)
        self.repo._catalogs = AsyncMock()
        self.repo._photo = AsyncMock()

    async def test_valid_reuse_locks_store_row_and_asset_before_write(self):
        await self.repo.update(self.actor, self.store_id, {'photo_asset_id': str(self.photo_id)},
                               reused_thumbnail_id=self.thumb_id)
        self.assertEqual(self.events, ['store_lock', 'row_lock', 'asset_lock', 'write'])

    async def test_changed_photo_cannot_reuse_previous_thumbnail(self):
        self.row['photo_asset_id'] = uuid4()
        with self.assertRaises(OwnerError) as error:
            await self.repo.update(self.actor, self.store_id, {'photo_asset_id': str(self.photo_id)},
                                   reused_thumbnail_id=self.thumb_id)
        self.assertEqual(error.exception.code, 'VERSION_CONFLICT')
        self.assertNotIn('write', self.events)

    async def test_revoked_thumbnail_cannot_be_reused(self):
        self.active = None
        with self.assertRaises(OwnerError):
            await self.repo.update(self.actor, self.store_id, {'photo_asset_id': str(self.photo_id)},
                                   reused_thumbnail_id=self.thumb_id)
        self.assertNotIn('write', self.events)

    async def test_permission_audit_preserves_thumbnail_mode_for_every_transaction(self):
        @asynccontextmanager
        async def transaction(**kwargs):
            yield

        connection = SimpleNamespace(transaction=transaction, execute=AsyncMock(), fetchval=AsyncMock())

        @asynccontextmanager
        async def acquire(**kwargs):
            yield connection

        with patch('app.core.management_database.audit_management_connection', new_callable=AsyncMock) as audit:
            for enabled in (False, True):
                db = ManagementDatabase(SimpleNamespace(acquire=acquire), thumbnails=enabled)
                for write in (False, True):
                    async with db.transaction(self.actor, write=write):
                        audit.assert_awaited_with(connection, readonly=not write, thumbnails=enabled)
        with patch('app.core.management_database._audit', new_callable=AsyncMock) as source_audit:
            await SourceReaderDatabase(None).audit('connection', readonly=True)
            self.assertEqual(source_audit.call_args.kwargs['login'], 'quokka_owner_source_reader')
