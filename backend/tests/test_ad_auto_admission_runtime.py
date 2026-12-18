"""Scoped admission composition, startup cleanup and denial before registration."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.core.config import DatabaseSettings
from app.core.management_database import SourceReaderDatabase
from app.services.ad_auto_admission_runtime import (
    AdmissionRuntimeSettings, assemble_admission_coordinator, open_admission_runtime)
from app.services.ad_auto_sql import SQLAdmissionSourceProvider, SCOPED_ACCEPTED_JOBS_SQL
from app.services.ad_execution import ExecutionError
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.source_assets import JobSourceReader
from test_ad_auto_worker import BUDGETS, PLAN

MODULE = 'app.services.ad_auto_admission_runtime.'


def settings():
    def database(role):
        return DatabaseSettings('127.0.0.1', 5432, role, 'synthetic-only', 'postgres', Path('test-ca.pem'))
    return AdmissionRuntimeSettings(
        database('quokka_ad_executor_login'), database('quokka_owner_source_reader'),
        database('quokka_auto_cost_login'), uuid4(), uuid4(), BUDGETS, PLAN, job_id=uuid4())


class AdmissionRuntimeTests(IsolatedAsyncioTestCase):
    async def test_disabled_needs_no_configuration_and_opens_nothing(self):
        with patch(MODULE+'open_database', new_callable=AsyncMock) as opened:
            async with open_admission_runtime() as coordinator:
                self.assertIsNone(coordinator)
            opened.assert_not_awaited()

    async def test_invalid_enable_or_missing_settings_opens_nothing(self):
        with patch(MODULE+'open_database', new_callable=AsyncMock) as opened:
            for enabled in (1, 'true', None, True):
                with self.subTest(enabled=enabled), self.assertRaises(ExecutionError):
                    async with open_admission_runtime(enabled=enabled):
                        self.fail('Invalid configuration yielded a runtime')
            opened.assert_not_awaited()

    async def test_roles_ca_and_uuid_scope_rejected_before_io(self):
        s=settings()
        for field in ('executor', 'source_reader', 'cost'):
            with self.subTest(field=field):
                with self.assertRaises(ExecutionError):
                    replace(s, **{field: replace(getattr(s,field),user='postgres')})
                with self.assertRaises(ExecutionError):
                    replace(s, **{field: replace(getattr(s,field),ssl_root_cert=None)})
        for values in ({'store_id':'untrusted'}, {'job_id':'untrusted'},
                       {'policy_id':'untrusted'}, {'worker_id':'bad label'}):
            with self.subTest(values=values), self.assertRaises(ExecutionError):
                replace(s,**values)

    async def test_assembly_uses_three_pools_exact_scope_and_durable_cost(self):
        s=settings(); executor,source,cost=object(),object(),object()
        c=assemble_admission_coordinator(s,executor,source,cost)
        self.assertIs(c.enqueue_target.pool,executor)
        self.assertIs(c.source_provider.source_reader.database.pool,source)
        self.assertIs(c.policy_provider.pool,cost)
        self.assertEqual(c.source_provider.store_id,s.store_id)
        self.assertEqual(c.source_provider.job_id,s.job_id)
        self.assertEqual(c.policy_provider.policy_id,s.policy_id)
        self.assertIs(c.registration_inspector.executor_repository,c.enqueue_target)
        self.assertTrue(c.config.enabled)

    async def test_shared_pools_rejected(self):
        a,b=object(),object()
        for pools in ((a,a,b),(a,b,a),(b,a,a)):
            with self.subTest(pools=pools),self.assertRaises(ExecutionError):
                assemble_admission_coordinator(settings(),*pools)

    async def test_partial_pool_failure_closes_previous_pools(self):
        a,b=object(),object()
        with patch(MODULE+'open_database',AsyncMock(side_effect=[a,b,RuntimeError('startup')])):
            with patch(MODULE+'close_database',new_callable=AsyncMock) as closed:
                with self.assertRaises(RuntimeError):
                    async with open_admission_runtime(settings(),enabled=True):
                        self.fail('Startup should have failed')
                self.assertEqual([call.args[0] for call in closed.await_args_list],[b,a])

    async def test_cancellation_during_startup_closes_open_pool(self):
        a=object()
        with patch(MODULE+'open_database',AsyncMock(side_effect=[a,asyncio.CancelledError()])):
            with patch(MODULE+'close_database',new_callable=AsyncMock) as closed:
                with self.assertRaises(asyncio.CancelledError):
                    async with open_admission_runtime(settings(),enabled=True):
                        self.fail('Cancellation should propagate')
                self.assertEqual([call.args[0] for call in closed.await_args_list],[a])

    async def test_startup_audits_and_exit_close_without_registration(self):
        s=settings(); events=[]
        @asynccontextmanager
        async def context(*args,**kwargs):
            yield connection
        connection=SimpleNamespace(transaction=context,execute=AsyncMock())
        pools=[SimpleNamespace(acquire=context) for _ in range(3)]
        @asynccontextmanager
        async def executor_transaction(*args,**kwargs):
            events.append('executor')
            yield connection
        with patch(MODULE+'open_database',AsyncMock(side_effect=pools)):
            with patch(MODULE+'close_database',new_callable=AsyncMock) as closed:
                with patch(MODULE+'V6ExecutionRepository.transaction',executor_transaction):
                    with patch(MODULE+'audit_source_reader',new_callable=AsyncMock) as source_audit:
                        with patch(MODULE+'audit_cost_connection',new_callable=AsyncMock) as cost_audit:
                            async with open_admission_runtime(s,enabled=True) as c:
                                self.assertEqual(events,['executor'])
                                source_audit.assert_awaited_once_with(connection)
                                cost_audit.assert_awaited_once_with(connection)
                                self.assertIs(c.enqueue_target.pool,pools[0])
                            self.assertEqual([call.args[0] for call in closed.await_args_list],pools[::-1])

    async def test_cost_audit_failure_yields_nothing_and_closes_all_pools(self):
        @asynccontextmanager
        async def context(*args,**kwargs):yield connection
        connection=SimpleNamespace(transaction=context,execute=AsyncMock())
        pools=[SimpleNamespace(acquire=context) for _ in range(3)]
        with patch(MODULE+'open_database',AsyncMock(side_effect=pools)):
            with patch(MODULE+'close_database',new_callable=AsyncMock) as closed:
                with patch(MODULE+'V6ExecutionRepository.transaction',context):
                    with patch(MODULE+'audit_source_reader',new_callable=AsyncMock):
                        with patch(MODULE+'audit_cost_connection',AsyncMock(side_effect=ExecutionError('COST_STORE_NOT_APPROVED'))):
                            with self.assertRaises(ExecutionError):
                                async with open_admission_runtime(settings(),enabled=True):
                                    self.fail('Unaudited runtime yielded')
                            self.assertEqual([call.args[0] for call in closed.await_args_list],pools[::-1])


class ScopedAdmissionTests(IsolatedAsyncioTestCase):
    def provider(self, **scope):
        repo=V6ExecutionRepository(object())
        reader=JobSourceReader(SourceReaderDatabase(object()))
        return SQLAdmissionSourceProvider(repo,reader,**scope)

    async def test_scoped_query_binds_store_and_job_before_reading_source(self):
        store,job=uuid4(),uuid4();p=self.provider(store_id=store,job_id=job)
        fetch=AsyncMock(return_value=[])
        @asynccontextmanager
        async def transaction():yield SimpleNamespace(fetch=fetch)
        p.executor_repository.transaction=transaction
        p.source_reader.resolve_job_source=AsyncMock()
        self.assertEqual(await p.claim_accepted_batch('worker',1),())
        fetch.assert_awaited_once_with(SCOPED_ACCEPTED_JOBS_SQL,5,None,store,job)
        p.source_reader.resolve_job_source.assert_not_awaited()

    async def test_store_scope_allows_future_jobs_without_global_scan(self):
        store=uuid4();p=self.provider(store_id=store)
        fetch=AsyncMock(return_value=[])
        @asynccontextmanager
        async def transaction():yield SimpleNamespace(fetch=fetch)
        p.executor_repository.transaction=transaction
        self.assertEqual(await p.claim_accepted_batch('worker',1),())
        fetch.assert_awaited_once_with(SCOPED_ACCEPTED_JOBS_SQL,5,None,store,None)

    async def test_scope_rechecked_before_source_fetch_if_query_returns_foreign_row(self):
        store,job=uuid4(),uuid4()
        for row in ({'id':job,'store_id':uuid4()}, {'id':uuid4(),'store_id':store}):
            p=self.provider(store_id=store,job_id=job)
            @asynccontextmanager
            async def transaction():yield SimpleNamespace(fetch=AsyncMock(return_value=[row]))
            p.executor_repository.transaction=transaction
            p.source_reader.resolve_job_source=AsyncMock()
            with self.assertRaises(ExecutionError) as raised:
                await p.claim_accepted_batch('worker',1)
            self.assertEqual(raised.exception.code,'ADMISSION_SCOPE_MISMATCH')
            p.source_reader.resolve_job_source.assert_not_awaited()

    async def test_invalid_scope_is_not_an_unscoped_scan(self):
        for scope in ({'job_id':uuid4()}, {'store_id':'untrusted'},
                      {'store_id':uuid4(),'job_id':'untrusted'}):
            with self.subTest(scope=scope),self.assertRaises(ValueError):self.provider(**scope)

    async def test_scoped_scan_wraps_with_identical_bound_parameters(self):
        store,job=uuid4(),uuid4();p=self.provider(store_id=store,job_id=job)
        p._scan_after=job
        fetch=AsyncMock(return_value=[])
        @asynccontextmanager
        async def transaction():yield SimpleNamespace(fetch=fetch)
        p.executor_repository.transaction=transaction
        self.assertEqual(await p.claim_accepted_batch('worker',1),())
        self.assertEqual([call.args for call in fetch.await_args_list],[
            (SCOPED_ACCEPTED_JOBS_SQL,5,job,store,job),
            (SCOPED_ACCEPTED_JOBS_SQL,5,None,store,job)])
