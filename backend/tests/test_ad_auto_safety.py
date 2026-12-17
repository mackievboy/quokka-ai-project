"""Fair admission scans and persistent cost adapter validation; no external I/O."""
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from uuid import UUID, uuid4
import json

from app.core.management_database import SourceReaderDatabase
from app.schemas.ad_jobs import InputSnapshot, JobView
from app.security.store_access import OwnerError
from app.services.ad_auto_coordinator import AcceptedAdJobCandidate, registration_request_key
from app.services.ad_auto_cost import SQLExecutionPolicyProvider
from app.services.ad_auto_sql import SQLAdmissionSourceProvider
from app.services.ad_execution import ExecutionError
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.source_assets import CompletedJobSource, JobSourceReader, original_key
from test_ad_auto_worker import make_snapshot, BUDGETS, PLAN


class AutoSafetyTests(IsolatedAsyncioTestCase):
    def provider(self):
        store = uuid4()
        self.rows = [dict(id=UUID(int=i),store_id=store,state='accepted',version=1,
            input_snapshot=json.dumps(make_snapshot(store))) for i in range(1,8)]
        self.ready = {6,7}
        self.scopes = []
        self.fetches = []
        source = CompletedJobSource(store,UUID(int=6),uuid4(),'a'*64,'image/jpeg',100,4,3,
            'placeholder','Store intro','Menu facts')
        async def fetch(query,limit,after):
            self.fetches.append(after)
            return [r for r in self.rows if after is None or r['id']>after][:limit]
        @asynccontextmanager
        async def executor_transaction():
            yield SimpleNamespace(fetch=fetch)
        repository = V6ExecutionRepository(object())
        repository.transaction = executor_transaction
        async def resolve(store_id,job_id):
            if job_id.int not in self.ready:
                raise OwnerError('JOB_SOURCE_NOT_READY')
            return replace(source,job_id=job_id,object_key=original_key(store_id,source.source_asset_id))
        async def fetchrow(query,store_id,job_id,asset_id):
            return dict(id=asset_id,store_id=store_id,sha256=source.source_sha256,
                byte_length=100,content_type='image/jpeg',object_key=original_key(store_id,asset_id),
                state='completed',stored_at=datetime.now(timezone.utc),revoked_at=None)
        @asynccontextmanager
        async def source_transaction(*,store_id,job_id):
            self.scopes.append((store_id,job_id))
            yield SimpleNamespace(fetchrow=fetchrow)
        database = SourceReaderDatabase(object())
        database.transaction = source_transaction
        reader = JobSourceReader(database)
        reader.resolve_job_source = resolve
        return SQLAdmissionSourceProvider(repository,reader)

    async def test_unready_prefix_and_policy_denied_job_do_not_starve_later_jobs(self):
        provider = self.provider()
        self.assertEqual(await provider.claim_accepted_batch('worker',1),())
        sixth = await provider.claim_accepted_batch('worker',1)
        seventh = await provider.claim_accepted_batch('worker',1)
        self.assertEqual(sixth[0].candidate.job_id,UUID(int=6))
        # No enqueue/state change: denied sixth candidate remains accepted.
        self.assertEqual(seventh[0].candidate.job_id,UUID(int=7))
        self.assertEqual([s[1] for s in self.scopes],[UUID(int=6),UUID(int=7)])

    async def test_cursor_wrap_reconsiders_new_low_id_and_newly_ready_assets(self):
        provider = self.provider()
        await provider.claim_accepted_batch('worker',1)
        await provider.claim_accepted_batch('worker',1)
        await provider.claim_accepted_batch('worker',1)
        self.ready.add(1)
        wrapped = await provider.claim_accepted_batch('worker',1)
        self.assertEqual(wrapped[0].candidate.job_id,UUID(int=1))

    async def test_empty_scan_is_bounded_and_resets(self):
        provider = self.provider()
        self.rows.clear()
        self.assertEqual(await provider.claim_accepted_batch('worker',1),())
        self.assertEqual(self.fetches,[None])

    async def test_source_scope_is_required(self):
        database = SourceReaderDatabase(object())
        with self.assertRaises(TypeError):
            async with database.transaction():
                self.fail('Unscoped source transaction must not open.')

    async def test_cost_provider_rejects_missing_source_and_wrong_key_without_db_calls(self):
        candidate = AcceptedAdJobCandidate(uuid4(),uuid4(),'accepted')
        provider = SQLExecutionPolicyProvider(object(),uuid4(),budgets=BUDGETS,plan=PLAN)
        provider._call = AsyncMock()
        key = registration_request_key(candidate.job_id,1)
        self.assertIsNone(await provider.reserve_execution(candidate,1,reservation_key=key,now=datetime.now(timezone.utc)))
        with self.assertRaises(ExecutionError):
            await provider.reserve_execution(candidate,1,reservation_key=uuid4(),now=datetime.now(timezone.utc))
        provider._call.assert_not_awaited()

    async def test_cost_release_requests_reconciliation_without_reopening_quota(self):
        candidate = AcceptedAdJobCandidate(uuid4(),uuid4(),'accepted')
        provider = SQLExecutionPolicyProvider(object(),uuid4(),budgets=BUDGETS,plan=PLAN)
        provider._call = AsyncMock()
        reference = registration_request_key(candidate.job_id,1)
        await provider.release_reservation(candidate,1,'cost:'+str(reference),reason='QUEUE_FULL')
        args = provider._call.await_args.args
        self.assertIn('request_release',args[0])
        self.assertEqual(args[1:],(provider.policy_id,candidate.job_id,1,reference))
