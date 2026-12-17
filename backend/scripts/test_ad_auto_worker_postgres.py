"""Isolated localhost TLS PostgreSQL regression for PR #115 + auto-worker SQL providers.

Uses real restricted DB accounts (quokka_owner_management_login, quokka_owner_source_reader,
quokka_ad_executor_login) with zero privilege expansion, no shared DB, and no real LLM/Image/R2 calls.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import ssl
import sys
from pathlib import Path
from uuid import UUID, uuid4

import asyncpg

SCRIPTS_DIR = str(Path(__file__).resolve().parent)
TESTS_DIR = str(Path(__file__).resolve().parents[1] / 'tests')
for path in (SCRIPTS_DIR, TESTS_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import test_owner_ad_jobs_postgres as owner_base  # noqa: E402
from test_source_jpeg import jpeg  # noqa: E402

from app.core.management_database import (  # noqa: E402
    ManagementDatabase,
    SourceReaderDatabase,
    audit_management_connection,
    audit_source_reader,
)
from app.schemas.ad_jobs import InputSnapshot, JobCreate, JobView  # noqa: E402
from app.security.store_access import OwnerError  # noqa: E402
from app.services.ad_auto_coordinator import (  # noqa: E402
    AcceptedAdJobCandidate,
    AdmissionCoordinator,
    AdmissionSourceAsset,
    CoordinatorConfig,
    ExecutionPolicyGrant,
    registration_fingerprint,
    registration_request_key,
)
from app.services.ad_auto_sql import SQLAdmissionSourceProvider, SQLRegistrationInspector  # noqa: E402
from app.services.ad_auto_worker import BoundWorkerSupervisor  # noqa: E402
from app.services.ad_execution import Budgets, EnginePin, ExecutionError, WorkflowPlan  # noqa: E402
from app.services.ad_execution_sql import audit_executor  # noqa: E402
from app.services.ad_jobs_sql import OwnerRepository  # noqa: E402
from app.services.llm_ad_execution_sql import V6ExecutionRepository  # noqa: E402
from app.services.source_assets import (  # noqa: E402
    JobSourceReader,
    SourceAssetRepository,
    original_key,
    prepare_job_input,
)
from app.services.source_jpeg import SourceJPEGLimits, inspect_source_jpeg  # noqa: E402


class InMemoryAtomicPolicyProvider:
    """Atomic, idempotent per-(job_id, revision) reservation provider for isolated PG regression."""

    def __init__(self, *, budgets: Budgets, plan: WorkflowPlan, max_executions: int = 1):
        self.budgets = budgets
        self.plan = plan
        self.max_executions = max_executions
        self.used_executions = 0
        self.new_reservations = 0
        self.replayed_reservations = 0
        self._lock = asyncio.Lock()
        self._reservations: dict[tuple[UUID, int], tuple[UUID, str]] = {}

    async def reserve_execution(self, candidate, target_revision, *, reservation_key, now):
        await asyncio.sleep(0.01)
        async with self._lock:
            key = (candidate.job_id, target_revision)
            existing = self._reservations.get(key)
            if existing is not None:
                if existing[0] != reservation_key:
                    return None
                self.replayed_reservations += 1
                return ExecutionPolicyGrant(
                    approved=True,
                    cost_reservation_ref=existing[1],
                    valid_from=now - timedelta(minutes=5),
                    expires_at=now + timedelta(hours=1),
                    max_executions=self.max_executions,
                    used_executions=self.used_executions,
                    budgets=self.budgets,
                    plan=self.plan,
                    job_id=candidate.job_id,
                    revision=target_revision,
                    reservation_replayed=True,
                )
            if self.used_executions >= self.max_executions:
                return None
            self.used_executions += 1
            self.new_reservations += 1
            ref = f'pg-cost-resv-{self.new_reservations:04d}'
            self._reservations[key] = (reservation_key, ref)
            return ExecutionPolicyGrant(
                approved=True,
                cost_reservation_ref=ref,
                valid_from=now - timedelta(minutes=5),
                expires_at=now + timedelta(hours=1),
                max_executions=self.max_executions,
                used_executions=self.used_executions,
                budgets=self.budgets,
                plan=self.plan,
                job_id=candidate.job_id,
                revision=target_revision,
                reservation_replayed=False,
            )

    async def release_reservation(self, candidate, target_revision, cost_reservation_ref, *, reason):
        async with self._lock:
            key = (candidate.job_id, target_revision)
            existing = self._reservations.get(key)
            if existing is not None and existing[1] == cost_reservation_ref:
                del self._reservations[key]
                self.used_executions = max(0, self.used_executions - 1)


async def run(port, password, certificate):
    # Apply base migrations (public_read, thumbnail, owner_ad_jobs, owner_selection)
    await owner_base.run(port, password, certificate)
    options = dict(
        host='127.0.0.1',
        port=port,
        database='postgres',
        password=password,
        ssl=ssl.create_default_context(cafile=str(certificate)),
    )
    admin = await asyncpg.connect(user='postgres', **options)
    pools = []
    try:
        assert port != 5432
        root = owner_base.launcher.ROOT
        for name in (
            'supabase/migrations/202612100001_ad_execution_candidate.sql',
            'supabase/migrations/202612100002_ad_revision_workflow.sql',
            'supabase/migrations/202612100003_ad_execution_hold_reasons.sql',
            'supabase/migrations/202612110004_image_runtime_candidate.sql',
            'supabase/migrations/202612160001_v6z6_llm_stage_results_candidate.sql',
            'supabase/migrations/202612170002_owner_management_sources_candidate.sql',
            'supabase/migrations/202612170003_source_reader_job_scope.sql',
        ):
            await admin.execute((root / name).read_text(encoding='utf-8'))

        for role in (
            'quokka_owner_management_login',
            'quokka_owner_source_reader',
            'quokka_ad_executor_login',
        ):
            await admin.execute(f"ALTER ROLE {role} PASSWORD '{password}'")

        engine = EnginePin('x051-v6z6-http-rc1', hashlib.sha256(b'pg-synthetic-engine-pin').hexdigest())
        await admin.execute(
            'INSERT INTO ad_execution.control(id,max_active,max_pending) VALUES(true,4,20) '
            'ON CONFLICT(id) DO UPDATE SET max_active=4,max_pending=20'
        )
        await admin.execute(
            'INSERT INTO ad_execution.engines(version,package_sha256,approved) VALUES($1,$2,true)',
            engine.version,
            engine.package_sha256,
        )

        async def make_pool(user):
            pool = await asyncpg.create_pool(user=user, min_size=0, max_size=4, command_timeout=10, **options)
            pools.append(pool)
            return pool

        mgmt_pool = await make_pool('quokka_owner_management_login')
        source_pool = await make_pool('quokka_owner_source_reader')
        exec_pool = await make_pool('quokka_ad_executor_login')

        # 1. Verify strict privilege audits on all 3 separate restricted roles
        async with mgmt_pool.acquire() as c:
            async with c.transaction(readonly=True):
                await audit_management_connection(c)
        async with source_pool.acquire() as c:
            async with c.transaction(readonly=True):
                await audit_source_reader(c)
                # Source reader MUST NOT have write privilege or ad_execution access
                assert not await c.fetchval(
                    "SELECT has_column_privilege(current_user,'public.owner_source_assets','revoked_at','UPDATE')"
                )
        async with exec_pool.acquire() as c:
            async with c.transaction():
                await c.execute('SET TRANSACTION READ WRITE')
                await audit_executor(c)
                # Executor MUST NOT have privilege on owner_source_assets / owner_ad_job_sources
                assert not await c.fetchval(
                    "SELECT has_table_privilege(current_user,'public.owner_source_assets','SELECT')"
                )
                assert not await c.fetchval(
                    "SELECT has_table_privilege(current_user,'public.owner_ad_job_sources','SELECT')"
                )
        print('PASS: restricted management, source-reader, and executor role audits & privilege isolation', flush=True)

        # 2. Seed synthetic store, foreign store, menu with description, session with place_name
        store_a, store_b = uuid4(), uuid4()
        menu_a, session_a = uuid4(), uuid4()
        store_intro_text = '겨울 야식 전문 수제 트럭'
        menu_desc_text = '겉은 바삭하고 속은 촉촉한 팥 붕어빵'
        await admin.executemany(
            "INSERT INTO public.stores(id,name,description,category_code) VALUES($1,$2,$3,'fixture-food')",
            [(store_a, '예시 빈대떡 트럭', store_intro_text), (store_b, '타 매장 트럭', '다른 매장 소개')],
        )
        await admin.executemany(
            'INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',
            [(store_a, owner_base.A), (store_b, owner_base.B)],
        )
        await admin.execute(
            "INSERT INTO public.menus(id,store_id,name,price,currency,is_selling,is_sold_out,description) "
            "VALUES($1,$2,'예시 붕어빵',3000,'KRW',true,false,$3)",
            menu_a,
            store_a,
            menu_desc_text,
        )
        await admin.execute(
            "INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,is_closed_all,place_name,latitude,longitude) "
            "VALUES($1,$2,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP+interval '4 hours','confirmed',false,'예시 공원 입구',37.5443,127.0374)",
            session_a,
            store_a,
        )

        # Keep prior ad_jobs from owner_base.run intact to also verify legacy unbound rows are never registered.

        mgmt_db = ManagementDatabase(mgmt_pool)
        source_repo = SourceAssetRepository(mgmt_db)
        owner_repo = OwnerRepository(mgmt_db, source_assets=source_repo)
        source_reader = JobSourceReader(SourceReaderDatabase(source_pool))
        exec_repo = V6ExecutionRepository(exec_pool, db_timeout=10)

        limits = SourceJPEGLimits(10_485_760, 4096, 4096, 12_000_000)
        photo = inspect_source_jpeg(jpeg(), content_type='image/jpeg', limits=limits)
        expiry = datetime.now(timezone.utc) + timedelta(hours=1)

        # Helper to create completed asset via real SourceAssetRepository
        async def create_completed_asset(actor, target_store, key):
            reserved, _ = await source_repo.reserve(actor, target_store, key, photo, expires_at=expiry)
            proof = {
                'object_key': original_key(target_store, reserved['id']),
                'content_type': 'image/jpeg',
                'byte_length': photo.byte_length,
                'sha256': photo.sha256,
            }
            return await source_repo.complete(actor, target_store, reserved['id'], proof)

        # 3. Create unready/invalid cases that MUST produce 0 registrations:
        # (a) Pending asset (never completed)
        pending_asset, _ = await source_repo.reserve(owner_base.A, store_a, 'pg-pending-asset-0001', photo, expires_at=expiry)
        assert pending_asset['state'] == 'pending'

        # (b) Accepted job WITHOUT source binding (legacy / unbound)
        job_unbound, _ = await owner_repo.submit(
            owner_base.A,
            store_a,
            'pg-ad-unbound-0001',
            JobCreate(menu_ids=[str(menu_a)], featured_menu_id=str(menu_a), session_id=str(session_a), mood='따뜻한 겨울', promotion=None),
        )

        # (c) Accepted job bound to a completed asset that is subsequently REVOKED
        revoked_asset = await create_completed_asset(owner_base.A, store_a, 'pg-revoked-asset-0001')
        job_revoked, _ = await owner_repo.submit(
            owner_base.A,
            store_a,
            'pg-ad-revoked-0001',
            JobCreate(
                menu_ids=[str(menu_a)],
                featured_menu_id=str(menu_a),
                session_id=str(session_a),
                source_asset_id=str(revoked_asset['id']),
                mood='따뜻한 겨울',
                promotion=None,
            ),
        )
        # Revoke asset before worker runs
        async with mgmt_db.transaction(owner_base.A, write=True) as conn:
            await conn.execute(
                'UPDATE public.owner_source_assets SET revoked_at=CURRENT_TIMESTAMP WHERE id=$1',
                revoked_asset['id'],
            )

        # (d) Foreign-store completed asset: store_a cannot bind store_b's asset, and source_reader blocks cross-store lookup
        foreign_asset = await create_completed_asset(owner_base.B, store_b, 'pg-foreign-asset-0001')
        try:
            await owner_repo.submit(
                owner_base.A,
                store_a,
                'pg-ad-foreign-0001',
                JobCreate(
                    menu_ids=[str(menu_a)],
                    featured_menu_id=str(menu_a),
                    session_id=str(session_a),
                    source_asset_id=str(foreign_asset['id']),
                    mood='따뜻한 겨울',
                    promotion=None,
                ),
            )
            raise AssertionError('Foreign-store asset binding should have been rejected')
        except OwnerError as err:
            assert err.code == 'INVALID_SELECTION'

        # Run SQLAdmissionSourceProvider + AdmissionCoordinator on unready/revoked/unbound jobs -> 0 registrations!
        budgets = Budgets(total_seconds=900, generation_seconds=300, storage_seconds=120, max_attempts=1)
        plan = WorkflowPlan(engine=engine, brief_seconds=90, image_submit_seconds=60, post_seconds=200)
        sql_source = SQLAdmissionSourceProvider(exec_repo, source_reader)
        sql_inspector = SQLRegistrationInspector(exec_repo)
        policy_zero = InMemoryAtomicPolicyProvider(budgets=budgets, plan=plan, max_executions=5)
        coord_zero = AdmissionCoordinator(
            exec_repo,
            source_provider=sql_source,
            policy_provider=policy_zero,
            registration_inspector=sql_inspector,
            config=CoordinatorConfig(enabled=True, max_register_per_tick=10),
        )
        zero_res = await coord_zero.register_pending()
        assert zero_res.claimed == 0 and zero_res.registered == 0
        assert policy_zero.new_reservations == 0
        assert await admin.fetchval('SELECT count(*) FROM ad_execution.runs') == 0
        print('PASS: pending, revoked, unbound, and foreign-store assets yield 0 registrations and 0 cost reservations', flush=True)

        # 4. Create valid completed same-store JPEG + accepted job -> run 2 concurrent coordinators over real PostgreSQL!
        good_asset = await create_completed_asset(owner_base.A, store_a, 'pg-good-asset-0001')
        job_good, _ = await owner_repo.submit(
            owner_base.A,
            store_a,
            'pg-ad-good-00001',
            JobCreate(
                menu_ids=[str(menu_a)],
                featured_menu_id=str(menu_a),
                session_id=str(session_a),
                source_asset_id=str(good_asset['id']),
                mood='따뜻한 겨울',
                promotion='방문 시 차 증정',
            ),
        )
        good_job_id = UUID(job_good.id)

        # Verify source_reader rejects cross-store lookup for job_good, succeeds for store_a
        try:
            await source_reader.resolve_job_source(store_b, good_job_id)
            raise AssertionError('Cross-store source resolution should fail')
        except OwnerError as err:
            assert err.code == 'JOB_SOURCE_NOT_READY'
        resolved_good = await source_reader.resolve_job_source(store_a, good_job_id)
        assert resolved_good.source_asset_id == good_asset['id']
        assert resolved_good.source_sha256 == photo.sha256
        assert resolved_good.store_intro == store_intro_text
        assert resolved_good.featured_description == menu_desc_text

        shared_policy = InMemoryAtomicPolicyProvider(budgets=budgets, plan=plan, max_executions=1)
        coord_a = AdmissionCoordinator(
            exec_repo,
            source_provider=sql_source,
            policy_provider=shared_policy,
            registration_inspector=sql_inspector,
            config=CoordinatorConfig(enabled=True, max_register_per_tick=5, worker_id='pg-worker-a'),
        )
        coord_b = AdmissionCoordinator(
            exec_repo,
            source_provider=sql_source,
            policy_provider=shared_policy,
            registration_inspector=sql_inspector,
            config=CoordinatorConfig(enabled=True, max_register_per_tick=5, worker_id='pg-worker-b'),
        )
        res_a, res_b = await asyncio.gather(coord_a.register_pending(), coord_b.register_pending())
        assert (res_a.registered + res_b.registered) >= 1
        assert res_a.conflicts == 0 and res_b.conflicts == 0
        # Real PostgreSQL proves exactly 1 run + 1 workflow + 1 cost reservation!
        assert await admin.fetchval('SELECT count(*) FROM ad_execution.runs WHERE job_id=$1', good_job_id) == 1
        assert await admin.fetchval('SELECT count(*) FROM ad_execution.workflows WHERE job_id=$1', good_job_id) == 1
        assert shared_policy.new_reservations == 1
        assert shared_policy.used_executions == 1
        print('PASS: two concurrent coordinators on real PostgreSQL produce exactly 1 enqueue and 1 cost reservation', flush=True)

        # 5. Verify persisted workflows.prepared_input['request'] == PR #115 prepare_job_input(job, source)!
        expected_prepared = prepare_job_input(job_good, resolved_good)
        wf_row = await exec_repo.workflow_status(good_job_id, 1)
        assert wf_row is not None
        stored_prepared = json.loads(wf_row['prepared_input'])
        assert stored_prepared['_backend_llm_format'] == 'v6z6'
        assert stored_prepared['request'] == expected_prepared
        assert stored_prepared['request']['store']['intro'] == store_intro_text
        assert stored_prepared['request']['today']['featured']['description'] == menu_desc_text
        print('PASS: persisted workflows.prepared_input matches PR #115 prepare_job_input(job, source) losslessly', flush=True)

        # 6. Verify SQLRegistrationInspector against real PostgreSQL (exact replay vs real conflict)
        inspected = await sql_inspector.get_registration(good_job_id, 1)
        assert inspected is not None
        expected_key = registration_request_key(good_job_id, 1)
        expected_hash = registration_fingerprint(
            good_asset['id'],
            photo.sha256,
            budgets,
            plan,
            expected_revision=0,
            llm_format='v6z6',
            featured_description=menu_desc_text,
            store_intro=store_intro_text,
        )
        assert inspected.matches_registration(
            job_id=good_job_id,
            store_id=store_a,
            revision=1,
            source_asset_id=good_asset['id'],
            source_sha256=photo.sha256,
            budgets=budgets,
            plan=plan,
            request_key=expected_key,
            request_hash=expected_hash,
            featured_description=menu_desc_text,
            store_intro=store_intro_text,
        )
        # Altered store_intro or budgets MUST NOT match (preserved as conflict, never replay!)
        assert not inspected.matches_registration(
            job_id=good_job_id,
            store_id=store_a,
            revision=1,
            source_asset_id=good_asset['id'],
            source_sha256=photo.sha256,
            budgets=budgets,
            plan=plan,
            request_key=expected_key,
            request_hash=expected_hash,
            featured_description=menu_desc_text,
            store_intro='변경된 매장 소개',
        )

        # Force REVISION_CONFLICT on real DB with a mismatched source/budgets coordinator -> conflict!
        class MismatchedConflictSource:
            async def claim_accepted_batch(self, worker_id, limit):
                from app.services.ad_auto_coordinator import AdmissionClaim
                wrong_asset = AdmissionSourceAsset(
                    asset_id=uuid4(),
                    store_id=store_a,
                    purpose='ad_source',
                    upload_status='completed',
                    content_type='image/jpeg',
                    source_sha256='f' * 64,
                    byte_length=photo.byte_length,
                    stored_at=datetime.now(timezone.utc),
                )
                return (
                    AdmissionClaim(
                        candidate=AcceptedAdJobCandidate(
                            job_id=good_job_id,
                            store_id=store_a,
                            state='accepted',
                            expected_revision=0,
                            source_asset=wrong_asset,
                        ),
                        claimed_by=worker_id,
                        claim_mode='idempotent_contention',
                    ),
                )

            async def release_claim(self, claim, *, outcome):
                return None

        conflict_policy = InMemoryAtomicPolicyProvider(budgets=budgets, plan=plan, max_executions=2)
        coord_conflict = AdmissionCoordinator(
            exec_repo,
            source_provider=MismatchedConflictSource(),
            policy_provider=conflict_policy,
            registration_inspector=sql_inspector,
            config=CoordinatorConfig(enabled=True, worker_id='pg-conflict-check'),
        )
        conflict_res = await coord_conflict.register_pending()
        assert conflict_res.conflicts == 1 and conflict_res.already_registered == 0 and conflict_res.registered == 0
        assert conflict_policy.used_executions == 0
        print('PASS: SQLRegistrationInspector distinguishes exact replay from mismatched conflict on real PostgreSQL', flush=True)

        # 7. Default disabled BoundWorkerSupervisor makes 0 stage claims and 0 external calls
        supervisor = BoundWorkerSupervisor()
        assert await supervisor.run_once() is False
        wf_after = await exec_repo.workflow_status(good_job_id, 1)
        assert wf_after['stage'] == 'brief' and wf_after['state'] == 'queued'
        print('PASS: default disabled BoundWorkerSupervisor makes 0 DB stage claims and 0 external calls', flush=True)
    finally:
        for pool in pools:
            await pool.close()
        await admin.close()


if __name__ == '__main__':
    owner_base.launcher.run_database_checks = run
    raise SystemExit(owner_base.launcher.main())
