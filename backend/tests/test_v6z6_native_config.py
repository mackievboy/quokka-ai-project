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
from app.services.r2_job_credentials import RESULTS_BUCKET, R2JobCredentials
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

    async def test_description_comes_from_approved_facts_and_reaches_registration(self):
        facts = self.request['job']['facts']
        self.request['prepared'] = prepare_input(self.request['snapshot'],
                                                featured_description=facts)
        save(self.root, 'submission.json', self.request)
        runtime = NativeRuntime(self.path)
        self.assertEqual(runtime.featured_description, facts)
        runtime.worker = object()
        runtime.profile['registration'] = dict(
            budgets=dict(total_seconds=900,generation_seconds=300,
                         storage_seconds=120,max_attempts=1),
            plan=dict(brief_seconds=90,image_submit_seconds=60,post_seconds=200),
            request_key=str(uuid4()))
        runtime.preflight_brief = AsyncMock(return_value='ready_brief')
        runtime.repository = type('Repository',(),{
            'enqueue':AsyncMock(return_value=1),
            'workflow_status':AsyncMock(return_value={'synthetic':'row'})})()
        with patch('app.services.v6z6_native_config.revision_binding',return_value=runtime.binding):
            self.assertEqual(await runtime.operate('register-brief',allow_register=True),
                             'registered_brief')
        self.assertEqual(runtime.repository.enqueue.await_args.kwargs['featured_description'],
                         facts)
        self.request['job']['facts'] = 'Changed after preparing the input'
        save(self.root, 'submission.json', self.request)
        with self.assertRaises(ExecutionError):
            NativeRuntime(self.path)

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

    async def test_factory_wires_auto_issuer_into_storage_without_issuing_at_startup(self):
        r2 = self.profile['r2']
        r2['bucket'] = RESULTS_BUCKET
        r2['issuer'] = dict(self.profile['llm'])
        with self.assertRaises(ExecutionError):
            NativeRuntime(save(self.root, 'ambiguous-r2.json', self.profile))
        del r2['credentials_dir']
        runtime = NativeRuntime(save(self.root, 'auto-r2.json', self.profile))
        with patch('app.services.v6z6_native_config.open_database', new_callable=AsyncMock), \
             patch('app.services.v6z6_native_config.close_database', new_callable=AsyncMock), \
             patch('app.services.v6z6_native_config.audit_current_reader', new_callable=AsyncMock), \
             patch('app.services.v6z6_native_config._service') as services, \
             patch('app.services.v6z6_native_config.assemble_native_worker', new_callable=AsyncMock) as assemble:
            async with runtime:
                provider = runtime.storage.credentials
                self.assertIsInstance(provider, R2JobCredentials)
                self.assertIs(provider.repository, runtime.repository)
                self.assertEqual(provider.binding, self.binding)
                self.assertEqual(services.call_args.args, (r2['issuer'],))
                self.assertIs(assemble.await_args.args[-1], runtime.storage)
                self.assertIsNone(provider.session)

    async def test_storage_recovery_cli_opens_executor_and_r2_without_image_credentials(self):
        from scripts.run_v6z6_native_once import run_operation

        expired=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()
        for service in ('image','llm'):
            self.profile[service]['token_expires_at']=expired
            self.profile[service]['token_file']=str(self.root/'missing-provider-token')
        for field in ('approval_file','photo_asset_file','submission_file','current_dsn_file'):
            self.profile[field]=str(self.root/'expired-run-private-file')
        path=save(self.root,'storage-recovery.json',self.profile)
        dispatch_id=uuid4()
        runtime='app.services.v6z6_native_config'
        with (patch.dict(os.environ,{'QUOKKA_V6Z6_NATIVE_PROFILE':path}),
              patch(runtime+'.open_database',new_callable=AsyncMock) as db,
              patch(runtime+'.close_database',new_callable=AsyncMock) as close,
              patch(runtime+'._service',side_effect=AssertionError('provider client opened')),
              patch(runtime+'.assemble_native_worker',side_effect=AssertionError('producer assembled')),
              patch(runtime+'.ExecutionWorker.reconcile',new_callable=AsyncMock,return_value=True) as recover):
            self.assertEqual(await run_operation(runtime+':create_runtime','reconcile-storage',
                dispatch_id=dispatch_id),'reconciled_storage')
            self.assertEqual(db.await_args.args[0].user,'quokka_ad_executor_login')
            db.assert_awaited_once()
            close.assert_awaited_once()
            recover.assert_awaited_once_with(dispatch_id,storage_only=True)

    async def test_storage_recovery_runtime_reports_noncompletion_and_rejects_generation(self):
        runtime=NativeRuntime(self.path,storage_recovery=True)
        runtime.repository=object()
        runtime.worker=AsyncMock()
        runtime.worker.reconcile.return_value=False
        with self.assertRaises(ExecutionError) as caught:
            await runtime.operate('reconcile-storage',dispatch_id=uuid4())
        self.assertEqual(caught.exception.code,'STORAGE_RECOVERY_NOT_COMPLETED')
        with self.assertRaises(ExecutionError):
            await runtime.operate('advance')
        runtime.worker.run_once.assert_not_called()

    async def test_brief_only_operations_isolate_image_readyz_and_preserve_approval_gates(self):
        # Set allow_purchased_credits=False to prove brief-only ops never require Image cost approval,
        # while Image-touching ops remain strictly fail-closed.
        no_credit_approval = json.loads(Path(self.profile['approval_file']).read_text(encoding='utf-8'))
        no_credit_approval['allow_purchased_credits'] = False
        save(self.root, 'approval.json', no_credit_approval)

        runtime = NativeRuntime(self.path)
        runtime.source = AsyncMock(return_value=self.source)
        runtime.current = AsyncMock(return_value=prepare_input(self.request['snapshot']))
        runtime.llm = object()
        runtime.llm_credentials = AsyncMock(return_value=ServiceCredential(
            'synthetic-llm-token', datetime.now(timezone.utc) + timedelta(hours=1)))
        runtime.image = type('Image', (), {'request': AsyncMock(side_effect=AssertionError('Image HTTP must not run'))})()
        runtime.worker = type('Worker', (), {
            'run_once': AsyncMock(side_effect=AssertionError('run_once must not run in advance-brief')),
            'run_brief_once': AsyncMock(side_effect=[True, False]),
        })()
        runtime.repository = type('Repository', (), {
            'enqueue': AsyncMock(return_value=1),
            'workflow_status': AsyncMock(return_value={'synthetic': 'row'}),
        })()

        with patch('app.services.v6z6_native_config.check_llm_contracts', new_callable=AsyncMock) as llm_chk:
            self.assertEqual(await runtime.operate('preflight-brief'), 'ready_brief')
            llm_chk.assert_awaited_once()
        runtime.llm_credentials.assert_awaited_once_with('brief', 10)
        runtime.image.request.assert_not_awaited()
        self.assertTrue(runtime._require_image_approval)

        # register-brief still requires explicit allow_register=True + registration config
        with self.assertRaises(ExecutionError):
            await runtime.operate('register-brief')
        runtime.profile['registration'] = dict(
            budgets=dict(total_seconds=900, generation_seconds=300, storage_seconds=120, max_attempts=1),
            plan=dict(brief_seconds=90, image_submit_seconds=60, post_seconds=200),
            request_key=str(uuid4()),
        )
        with patch('app.services.v6z6_native_config.check_llm_contracts', new_callable=AsyncMock), \
             patch('app.services.v6z6_native_config.revision_binding', return_value=runtime.binding):
            self.assertEqual(await runtime.operate('register-brief', allow_register=True), 'registered_brief')
        self.assertEqual(runtime.repository.enqueue.await_args.kwargs['image_job_id'],
                         runtime.binding.image_job_id)

        # advance-brief invokes ONLY run_brief_once and restores approval requirement afterward
        self.assertEqual(await runtime.operate('advance-brief'), 'advanced_brief')
        self.assertEqual(await runtime.operate('advance-brief'), 'idle')
        self.assertEqual(runtime.worker.run_brief_once.await_count, 2)
        runtime.worker.run_once.assert_not_awaited()
        self.assertTrue(runtime._require_image_approval)

        # Existing full-pipeline operations stay fail-closed without Image cost approval
        for blocked_op in ('preflight', 'advance', 'reconcile-image'):
            with self.subTest(op=blocked_op), self.assertRaises(ExecutionError) as err:
                await runtime.operate(blocked_op)
            self.assertEqual(err.exception.code, 'V6_IMAGE_APPROVAL_REQUIRED')

    async def test_run_brief_once_claims_brief_atomically_and_never_claims_dispatches(self):
        from app.services.llm_ad_execution_sql import V6ExecutionRepository
        from app.services.pipeline import ExecutionWorker

        captured_sql = []

        class FakeConn:
            def transaction(self, *, isolation='read_committed'): return self
            async def __aenter__(self): return self
            async def __aexit__(self, *_): pass
            async def fetchrow(self, query, *args):
                if 'ad_execution.control' in query:
                    return {'paused': False, 'max_active': 4}
                if 'FROM ad_execution.workflows w' in query:
                    captured_sql.append(query)
                    return None
                return None
            async def fetchval(self, query, *args):
                return 0
            async def execute(self, query, *args):
                return 'UPDATE 0'

        class FakePool:
            def acquire(self, *, timeout=None): return FakeConn()

        repo = V6ExecutionRepository(FakePool(), target_binding=self.binding)
        repo._sweep = AsyncMock()
        repo._control = AsyncMock(return_value={'paused': False, 'max_active': 4})
        repo._active = AsyncMock(return_value=0)
        repo.claim = AsyncMock(side_effect=AssertionError('channel dispatch claim must not run'))

        worker = ExecutionWorker(repo, object(), object())
        with patch('app.services.ad_execution_sql.audit_executor', new_callable=AsyncMock):
            self.assertFalse(await worker.run_brief_once())
        repo.claim.assert_not_awaited()
        self.assertEqual(len(captured_sql), 1)
        self.assertIn("AND w.stage IN ('brief')", captured_sql[0])
        self.assertIn('FOR UPDATE OF w SKIP LOCKED', captured_sql[0])

        # Reject invalid stage filter values fail-closed before DB access
        for bad in ((), ('unknown',), ('brief', 'drop')):
            with self.subTest(bad=bad), self.assertRaises(ExecutionError) as err:
                await repo.claim_stage(allowed_stages=bad)
            self.assertEqual(err.exception.code, 'INVALID_STAGE')

        # Defense-in-depth: refuse non-brief lease if a repository ever returned one
        bad_lease = type('Lease', (), {'stage': 'image'})()
        repo.claim_stage = AsyncMock(return_value=bad_lease)
        with self.assertRaises(ExecutionError) as err:
            await worker.run_brief_once()
        self.assertEqual(err.exception.code, 'INVALID_STAGE')

    def test_cli_runner_accepts_brief_operations_and_gates_allow_register(self):
        from scripts.run_v6z6_native_once import main as cli_main

        with patch('scripts.run_v6z6_native_once.run_operation',
                   new_callable=AsyncMock, return_value='ready_brief') as run_op:
            rc = cli_main(['--factory', 'app.services.v6z6_native_config:create_runtime', 'preflight-brief'])
            self.assertEqual(rc, 0)
            run_op.assert_awaited_once_with(
                'app.services.v6z6_native_config:create_runtime',
                'preflight-brief', dispatch_id=None, allow_register=False)

        with patch('scripts.run_v6z6_native_once.run_operation',
                   new_callable=AsyncMock, return_value='registered_brief') as run_op:
            rc = cli_main(['--factory', 'app.services.v6z6_native_config:create_runtime',
                           '--allow-register', 'register-brief'])
            self.assertEqual(rc, 0)
            run_op.assert_awaited_once_with(
                'app.services.v6z6_native_config:create_runtime',
                'register-brief', dispatch_id=None, allow_register=True)

        with self.assertRaises(SystemExit):
            cli_main(['--factory', 'app.services.v6z6_native_config:create_runtime',
                      '--allow-register', 'advance-brief'])

    def test_cli_storage_recovery_requires_one_dispatch_and_disallows_registration(self):
        from scripts.run_v6z6_native_once import main as cli_main

        factory='app.services.v6z6_native_config:create_runtime'
        dispatch_id=uuid4()
        with patch('scripts.run_v6z6_native_once.run_operation',
                   new_callable=AsyncMock,return_value='reconciled_storage') as run:
            self.assertEqual(cli_main(['--factory',factory,'reconcile-storage',str(dispatch_id)]),0)
            run.assert_awaited_once_with(factory,'reconcile-storage',dispatch_id=dispatch_id,allow_register=False)
        for args in (['reconcile-storage'], ['--allow-register','reconcile-storage',str(dispatch_id)]):
            with self.assertRaises(SystemExit):
                cli_main(['--factory',factory,*args])
