import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.services.ad_execution import Artifact, Binding, EnginePin, ExecutionError, RevisionBinding
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.r2_job_credentials import ISSUE_PATH, RESULTS_BUCKET, R2JobCredentials
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPSettings
from app.services.storage import R2PrivateStore


class JobCredentialsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = datetime.now(timezone.utc)
        self.revision = RevisionBinding(uuid4(), uuid4(), 1, 'a'*64, uuid4(), 'b'*64,
                                        uuid4(), 1, EnginePin('test-engine', 'c'*64))
        self.dispatches = {'sns': uuid4(), 'landing': uuid4()}
        self.repository = AsyncMock()
        self.repository.initial_storage_dispatches.return_value = self.dispatches
        self.bearer = AsyncMock(return_value=ServiceCredential('mock-worker', self.now + timedelta(hours=1)))
        self.endpoint = 'https://' + '0'*32 + '.r2.cloudflarestorage.com'
        self.events = []
        self.stored = {}
        self.override = {}
        self.body = b'example'
        self.artifacts = []
        for channel, name, mime in (
            ('sns', 'sns_final', 'image/png'), ('sns', 'sns_base_art', 'image/png'),
            ('sns', 'sns_artwork', 'image/svg+xml'), ('sns', 'sns_information', 'image/svg+xml'),
            ('sns', 'sns_information_fields', 'application/json'), ('sns', 'app_thumbnail', 'image/jpeg'),
            ('landing', 'landing_image', 'image/png'), ('landing', 'landing_result', 'application/json'),
        ):
            scope = self.revision
            binding = Binding(scope.store_id, scope.job_id, scope.revision, channel, 1, self.dispatches[channel],
                scope.snapshot_sha256, scope.source_asset_id, scope.source_sha256, scope.image_job_id,
                scope.image_revision, scope.engine)
            artifact = Artifact(name, mime, len(self.body), hashlib.sha256(self.body).hexdigest())
            self.artifacts.append((binding, artifact))
        self.keys = [artifact.object_key(binding) for binding, artifact in self.artifacts]

    async def issuer(self, request):
        self.events.append('issue')
        self.assertEqual(request.method, 'POST')
        self.assertEqual(request.url.path, ISSUE_PATH)
        self.assertEqual(request.headers['Authorization'], 'Bearer mock-worker')
        payload = json.loads(request.content)
        self.assertEqual(payload, {'store_id': str(self.revision.store_id), 'job_id': str(self.revision.job_id),
            'revision': self.revision.revision, 'dispatch_ids': {k: str(v) for k, v in self.dispatches.items()},
            'object_keys': self.keys})
        return httpx.Response(200, json={'bucket': RESULTS_BUCKET, 'r2_endpoint': self.endpoint,
            'object_keys': self.keys, 'expires_at': (self.now + timedelta(seconds=120)).isoformat(),
            'access_key_id': 'mock-access-key', 'secret_access_key': 'a'*64,
            'session_token': 'mockSession', **self.override}, headers={'Cache-Control': 'no-store'})

    def r2(self, request):
        self.events.append(request.method)
        self.assertEqual(request.headers['x-amz-security-token'], 'mockSession')
        key = request.url.path.removeprefix(f'/{RESULTS_BUCKET}/')
        self.assertIn(key, self.keys)
        if request.method == 'PUT':
            self.assertEqual(request.headers['if-none-match'], '*')
            self.stored[key] = (request.headers['content-type'], request.content)
            return httpx.Response(200)
        if key not in self.stored:
            return httpx.Response(404)
        mime, content = self.stored[key]
        return httpx.Response(200, content=content, headers={'Content-Type': mime})

    def service(self):
        return ServiceHTTP(ServiceHTTPSettings('https://issuer.test', 5, 2, 4096, 16384, 2),
                           transport=httpx.MockTransport(self.issuer), clock=lambda: self.now)

    def provider(self, http):
        return R2JobCredentials(http, self.bearer, self.repository, self.revision, self.endpoint,
                                RESULTS_BUCKET, clock=lambda: self.now)

    async def test_issue_precedes_first_signed_get_and_all_eight_keys_use_one_session(self):
        async with self.service() as issuer, R2PrivateStore(
            self.endpoint, RESULTS_BUCKET, self.provider(issuer), max_bytes=1024,
            transport=httpx.MockTransport(self.r2),
        ) as storage:
            self.assertEqual(self.events, [])
            for binding, artifact in self.artifacts:
                result = await storage.ensure(binding, artifact, self.body, 5,
                    write_deadline=self.now + timedelta(minutes=1))
                self.assertEqual(result['object_key'], artifact.object_key(binding))
        self.assertEqual(self.events, ['issue'] + ['GET', 'PUT', 'GET'] * 8)
        self.repository.initial_storage_dispatches.assert_awaited_once()

    async def test_wrong_key_or_misbound_issuer_response_stops_before_r2(self):
        binding, artifact = self.artifacts[0]
        async with self.service() as issuer, R2PrivateStore(
            self.endpoint, RESULTS_BUCKET, self.provider(issuer), max_bytes=1024,
            transport=httpx.MockTransport(self.r2),
        ) as storage:
            with self.assertRaises(ExecutionError) as unlisted:
                await storage.credentials(self.keys[0].replace('/sns/1/', '/sns/2/'), 5)
            self.assertEqual(unlisted.exception.code, 'INVALID_STORAGE_CREDENTIALS')
            self.assertEqual(self.events, [])
            self.override['object_keys'] = self.keys[:-1] + [self.keys[0]]
            with self.assertRaises(ExecutionError) as misbound:
                await storage.ensure(binding, artifact, self.body, 5,
                    write_deadline=self.now + timedelta(minutes=1))
            self.assertEqual(misbound.exception.code, 'INVALID_STORAGE_CREDENTIALS')
            self.assertEqual(self.events, ['issue'])

    async def test_expiring_session_refreshes_once_for_concurrent_storage_requests(self):
        async with self.service() as issuer:
            provider = self.provider(issuer)
            await provider(self.keys[0], 5)
            self.now += timedelta(seconds=116)
            grants = await asyncio.gather(*(provider(key, 5) for key in self.keys))
            self.assertEqual([grant.object_key for grant in grants], self.keys)
            self.assertTrue(all(grant.expires_at > self.now + timedelta(seconds=100) for grant in grants))
        self.assertEqual(self.events, ['issue', 'issue'])
        self.assertEqual(self.repository.initial_storage_dispatches.await_count, 2)

    async def test_repository_binds_both_persisted_dispatches_to_the_same_revision(self):
        connection = AsyncMock()
        rows = []
        for binding, _ in (self.artifacts[0], self.artifacts[-1]):
            row = asdict(binding)
            row.update(engine_version=binding.engine.version, engine_package_sha256=binding.engine.package_sha256)
            rows.append(row)
        connection.fetch.return_value = rows

        @asynccontextmanager
        async def transaction():
            yield connection

        repository = V6ExecutionRepository(None, target_binding=self.revision)
        repository.transaction = transaction
        self.assertEqual(await repository.initial_storage_dispatches(), self.dispatches)
        self.assertEqual(connection.fetch.await_args.args[1:],
                         (self.revision.store_id, self.revision.job_id, self.revision.revision))
        for rejected_rows in (rows[:1], [rows[0], {**rows[1], 'revision': 2}]):
            connection.fetch.return_value = rejected_rows
            with self.assertRaises(ExecutionError) as rejected:
                await repository.initial_storage_dispatches()
            self.assertEqual(rejected.exception.code, 'R2_JOB_SCOPE_UNAVAILABLE')
