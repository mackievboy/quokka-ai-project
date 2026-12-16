"""Private runtime boundaries with synthetic files, fake pools and no network."""
import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.services.ad_execution import ExecutionError, prepare_input
from app.services.image_candidate import image_json_sha256
from app.services.image_client import ImageAccess
from app.services.service_http import ServiceCredential
from app.services.v6z6_native_config import (NativeRuntime, audit_current_reader,
    create_runtime, project_business)
from test_v6z6_validation import intake_manifest, material


def save(root, name, value):
    file = root / name
    data = value if type(value) is bytes else json.dumps(value, ensure_ascii=False).encode()
    file.write_bytes(data)
    file.chmod(0o600)
    return str(file)


class NativeConfigTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.binding, self.source, _, _ = material()
        self.binding = self.binding.revision_binding()
        snapshot = deepcopy(self.source.record['input_snapshot'])
        prepared = prepare_input(snapshot)
        business = project_business(prepared)
        request = dict(binding=dict(store_id=str(self.binding.store_id), backend_job_id=str(self.binding.job_id),
            backend_revision=1, source_asset_id=str(self.binding.source_asset_id),
            source_sha256=self.binding.source_sha256, snapshot_sha256=self.binding.snapshot_sha256,
            image_job_id=str(self.binding.image_job_id), image_revision=1,
            engine_version=self.binding.engine.version,
            engine_package_sha256=self.binding.engine.package_sha256, scope='synthetic-store'),
            snapshot=snapshot, prepared=prepared,
            job=dict(product=prepared['today']['featured']['name'], facts='Synthetic', year=2026,
                     state='ready', business=business),
            photo_base64=base64.b64encode(self.source.photo_bytes).decode())
        manifest = intake_manifest()
        expiry = (datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
        binding = dict(store_id=str(self.binding.store_id), job_id=str(self.binding.job_id),
            revision=1, snapshot_sha256=self.binding.snapshot_sha256,
            source_asset_id=str(self.binding.source_asset_id),source_sha256=self.binding.source_sha256,
            image_job_id=str(self.binding.image_job_id),image_revision=1,
            engine_version=self.binding.engine.version,
            engine_package_sha256=self.binding.engine.package_sha256)
        approval = dict(store_id=str(self.binding.store_id),image_job_id=str(self.binding.image_job_id),
            scope='synthetic-store',runtime_sha256='c'*64,
            photo_sha256=self.binding.source_sha256,owner_sha256=image_json_sha256(request['job']),
            allow_purchased_credits=True,expires_at=expiry)
        service = dict(origin='https://example.invalid',ca_file=str(root/'ca.crt'),
            token_file=str(root/'token'),token_expires_at=expiry)
        save(root,'token',b'synthetic-token')
        profile = dict(actor_id=str(uuid4()),binding_file=save(root,'binding.json',binding),
            snapshot_file=save(root,'snapshot.json',snapshot),
            submission_file=save(root,'submission.json',request),
            photo_asset_file=save(root,'asset.json',self.source.photo_asset),
            approval_file=save(root,'approval.json',approval),
            executor_dsn_file=save(root,'executor-dsn',
                b'postgresql://quokka_ad_executor_login:example@localhost/example'),
            executor_ca_file=str(root/'ca.crt'),
            current_dsn_file=save(root,'current-dsn',
                b'postgresql://quokka_v6_current_reader_login:example@localhost/example'),
            current_ca_file=str(root/'ca.crt'),current_read_login='quokka_v6_current_reader_login',
            intake_manifest_file=save(root,'intake.json',manifest['image_intake_manifest']),
            intake_sha256=manifest['image_intake_sha256'],llm=service,
            image={**service,'scope':'synthetic-store','http_sha256':'c'*64,'worker_sha256':'d'*64},
            r2=dict(endpoint='https://'+'a'*32+'.r2.cloudflarestorage.com',
                bucket='synthetic-results',credentials_dir=str(root/'r2')),
            limits=dict(max_width=4096,max_height=4096,max_pixels=12_000_000),
            registration=None)
        self.root,self.profile,self.request = root,profile,request
        self.path = save(root,'profile.json',profile)

    async def test_private_factory_requires_env_and_exact_frozen_input(self):
        with patch.dict(os.environ, {'QUOKKA_V6Z6_NATIVE_PROFILE': self.path}):
            runtime = create_runtime()
        self.assertEqual(runtime.binding, self.binding)
        self.assertEqual(runtime.approval()['owner_sha256'], image_json_sha256(self.request['job']))
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ExecutionError):
            create_runtime()
        altered = deepcopy(self.profile)
        altered['submission_file'] = save(self.root,'bad-submission.json',
            {**self.request,'prepared': {'store': {}, 'today': {}}})
        with self.assertRaises(ExecutionError): NativeRuntime(save(self.root,'bad-profile.json',altered))

    async def test_business_values_are_derived_not_a_fixed_demo_fixture(self):
        prepared = prepare_input(self.request['snapshot'])
        prepared['today']['featured']['price'] = 7250
        prepared['today']['start_at'] = '2026-12-16T11:00:00+00:00'
        prepared['today']['end_at'] = '2026-12-16T14:59:00+00:00'
        expected = project_business(prepared)
        self.assertEqual(expected['price'], '7,250원')
        self.assertEqual(expected['mark'], prepared['store']['name'])
        self.assertEqual(expected['date'], '12월 16일(수)')
        self.assertEqual(expected['time'], '20:00\u201323:59')
        # Verify dynamic derivation across another date/time (no hardcoded date/time).
        prepared['today']['start_at'] = '2026-01-05T00:05:00+00:00'
        prepared['today']['end_at'] = '2026-01-05T03:30:00+00:00'
        other = project_business(prepared)
        self.assertEqual(other['date'], '1월 5일(월)')
        self.assertEqual(other['time'], '09:05\u201312:30')

    async def test_current_role_audit_requires_rls_columns_and_no_write(self):
        class Connection:
            rejected = None
            def transaction(self, *, readonly):
                self_test.assertTrue(readonly)
                return self
            async def __aenter__(self): return self
            async def __aexit__(self, *_): pass
            async def fetchrow(self, query, *args):
                if 'FROM pg_roles' in query:
                    return dict(login='quokka_v6_current_reader_login',
                        session_login='quokka_v6_current_reader_login', row_security='on',
                        rolsuper=False,rolbypassrls=False,rolcreaterole=False,rolcreatedb=False)
                self_test.assertIn('c.relkind::text', query)
                return dict(relkind='v' if self.rejected=='relkind' else 'r',
                            relrowsecurity=self.rejected!='rls',
                            relforcerowsecurity=True)
            async def fetchval(self, query, *args):
                if 'has_table_privilege' in query:
                    return self.rejected=='write'
                return self.rejected!='column'
        class Pool:
            def acquire(self, *, timeout):
                self_test.assertEqual(timeout,5)
                return connection
        self_test=self
        connection=Connection()
        pool=Pool()
        await audit_current_reader(pool,'quokka_v6_current_reader_login')
        for reason in ('relkind','rls','write','column'):
            connection.rejected=reason
            with self.subTest(reason=reason), self.assertRaises(ExecutionError) as error:
                await audit_current_reader(pool,'quokka_v6_current_reader_login')
            self.assertEqual(error.exception.code,'V6_CURRENT_READER_UNAVAILABLE')

    async def test_preflight_only_gets_closed_readyz(self):
        runtime = NativeRuntime(self.path)
        runtime.source = AsyncMock(return_value=self.source)
        runtime.current = AsyncMock(return_value=prepare_input(self.request['snapshot']))
        runtime.llm = object()
        reply = dict(status='ready',mode='personal-live',engine_version=self.binding.engine.version,
            runtime='x051-v6z6-http-rc1',runtime_sha256='c'*64,
            generation_ready=False,launcher_ready=True,simulated_transport=False,
            new_generation_admission=False)
        runtime.image = type('Image',(),{'request':AsyncMock(return_value=reply)})()
        credential = ServiceCredential('synthetic-token',datetime.now(timezone.utc)+timedelta(hours=1))
        runtime.image_credentials = AsyncMock(return_value=ImageAccess(self.binding.store_id,
            'synthetic-store',credential))
        with patch('app.services.v6z6_native_config.check_llm_contracts',new_callable=AsyncMock):
            self.assertEqual(await runtime.preflight(),'ready_closed')
        self.assertEqual(runtime.image.request.await_args.args[0],'GET')
        self.assertTrue(runtime.image.request.await_args.kwargs['require_no_store'])
        reply['new_generation_admission'] = True
        with patch('app.services.v6z6_native_config.check_llm_contracts',new_callable=AsyncMock), \
                self.assertRaises(ExecutionError):
            await runtime.preflight()

    async def test_register_is_gated_and_advance_is_one_step(self):
        runtime = NativeRuntime(self.path)
        runtime.worker = type('Worker',(),{'run_once':AsyncMock(return_value=True)})()
        runtime.repository = object()
        with self.assertRaises(ExecutionError): await runtime.operate('register')
        self.assertEqual(await runtime.operate('advance'),'advanced_one_step')
        runtime.worker.run_once.assert_awaited_once()
        runtime.profile['registration'] = dict(
            budgets=dict(total_seconds=900,generation_seconds=300,
                         storage_seconds=120,max_attempts=1),
            plan=dict(brief_seconds=90,image_submit_seconds=60,post_seconds=200),
            request_key=str(uuid4()))
        runtime.preflight = AsyncMock(return_value='ready_closed')
        runtime.repository = type('Repository',(),{
            'enqueue':AsyncMock(return_value=1),
            'workflow_status':AsyncMock(return_value={'synthetic':'row'})})()
        with patch('app.services.v6z6_native_config.revision_binding',return_value=runtime.binding):
            self.assertEqual(await runtime.operate('register',allow_register=True),'registered')
        runtime.preflight.assert_awaited_once()
        self.assertEqual(runtime.repository.enqueue.await_args.kwargs['image_job_id'],
                         runtime.binding.image_job_id)

    async def test_factory_wires_distinct_pools_and_releases_every_resource(self):
        class Pool:
            def acquire(self, *, timeout): return None
        class Resource:
            async def __aenter__(self): return self
            async def __aexit__(self, *_): pass
        executor, current = Pool(), Pool()
        runtime = NativeRuntime(self.path)
        with patch('app.services.v6z6_native_config.open_database',
                   new_callable=AsyncMock, side_effect=[executor,current]) as open_db, \
             patch('app.services.v6z6_native_config.close_database',
                   new_callable=AsyncMock) as close_db, \
             patch('app.services.v6z6_native_config.audit_current_reader',
                   new_callable=AsyncMock) as audit, \
             patch('app.services.v6z6_native_config._service',return_value=Resource()), \
             patch('app.services.v6z6_native_config.R2PrivateStore',return_value=Resource()), \
             patch('app.services.v6z6_native_config.assemble_native_worker',
                   new_callable=AsyncMock,return_value=object()) as assemble:
            async with runtime as active:
                self.assertIs(active.repository.pool, executor)
                self.assertIs(active.current.pool, current)
                self.assertIs(active.binding, runtime.binding)
                self.assertIsNotNone(active.worker)
            self.assertEqual(open_db.await_count, 2)
            audit.assert_awaited_once_with(current, self.profile['current_read_login'])
            self.assertEqual(close_db.await_count, 2)
            self.assertEqual(assemble.await_count, 1)
