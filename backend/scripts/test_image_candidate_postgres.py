"""Fresh localhost TLS only: durable candidate pins and saved Brief provenance.

Synthetic data/engine approvals, no real Image/LLM/R2 requests or shared DB.
"""
from contextlib import asynccontextmanager
from dataclasses import replace
import asyncio
import json
import ssl
from uuid import UUID,uuid4

import asyncpg
import test_ad_execution_postgres as execution
from app.core.owner_database import OwnerDatabase
from app.core.config import DatabaseSettings
from app.core.database import open_database
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.ad_execution import StageResult
from app.services.ad_execution_sql import ExecutionRepository
from app.services.image_candidate import ImageCandidate,ImageCandidatePins
from app.services.image_trial_runtime import DATABASE_COMMAND_SECONDS, DATABASE_TRANSACTION_SECONDS
from app.services.image_trial_db_diagnostics import TrialDBDiagnostics

launcher=execution.launcher
owner=execution.owner_checks


async def run(port,password,certificate):
    await execution.run(port,password,certificate)
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,
        ssl=ssl.create_default_context(cafile=str(certificate)))
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    try:
        migration=(launcher.ROOT/'supabase/migrations/202612110004_image_runtime_candidate.sql').read_text(encoding='utf-8')
        try:await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:await admin.execute('ROLLBACK')
        else:raise AssertionError('Candidate migration did not roll back')
        assert await admin.fetchval("SELECT to_regclass('ad_execution.image_runtime_pins')") is None
        await admin.execute(migration)
        async def pool(user):
            value=await asyncpg.create_pool(user=user,min_size=0,max_size=2,**options)
            pools.append(value);return value
        op=await pool('quokka_owner_api_login')
        ep=await pool('quokka_ad_executor_login')
        repo=ExecutionRepository(ep)
        # Retire unrelated synthetic work left by the preceding regression only.
        await admin.execute('UPDATE ad_execution.runs SET cancel_requested=true')
        store,menu,session=uuid4(),uuid4(),uuid4()
        category=await admin.fetchval('SELECT category_code FROM public.stores WHERE id=$1',owner.STORE)
        await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'Synthetic runtime truck',$2)",store,category)
        await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',store,owner.A)
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Synthetic meal',5000,true)",menu,store)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) VALUES($1,$2,'2026-12-12 08:00:00Z','2026-12-12 12:00:00Z','confirmed','Synthetic place')",session,store)
        record,_=await OwnerRepository(OwnerDatabase(op)).submit(owner.A,store,'runtime-'+str(uuid4()),
            JobCreate(menu_ids=[str(menu)],featured_menu_id=str(menu),session_id=str(session)))
        job=UUID(record.id)
        source_asset, request_key, fixed_image_job = uuid4(), uuid4(), uuid4()
        assert await repo.enqueue(
            store, job, source_asset, execution.SHA, execution.BUDGET, request_key,
            plan=execution.PLAN, image_job_id=fixed_image_job,
        ) == 1
        assert await repo.enqueue(
            store, job, source_asset, execution.SHA, execution.BUDGET, request_key,
            plan=execution.PLAN, image_job_id=fixed_image_job,
        ) == 1
        await execution.rejects(
            repo.enqueue(store, job, source_asset, execution.SHA, execution.BUDGET, request_key,
                         plan=execution.PLAN, image_job_id=uuid4()),
            'IDEMPOTENCY_CONFLICT',
        )
        assert await admin.fetchval(
            'SELECT image_job_id FROM ad_execution.workflows WHERE job_id=$1 AND revision=1', job,
        ) == fixed_image_job
        class SlowReleasePool:
            @asynccontextmanager
            async def acquire(self, **kwargs):
                async with ep.acquire(**kwargs) as connection:
                    yield connection
                # Model a delayed connection return after COMMIT has succeeded.
                await asyncio.sleep(6)

        await execution.rejects(
            ExecutionRepository(SlowReleasePool()).claim_stage(), 'EXECUTOR_UNAVAILABLE',
        )
        assert await admin.fetchval(
            "SELECT state='running' AND brief_response IS NULL FROM ad_execution.workflows WHERE job_id=$1 AND revision=1", job,
        )
        # No producer was called: the synthetic operator can release this lost claim.
        await admin.execute("UPDATE ad_execution.workflows SET state='queued',lease_token=NULL,lease_until=NULL "
                            'WHERE job_id=$1 AND revision=1', job)
        stage = await ExecutionRepository(SlowReleasePool(), db_timeout=DATABASE_TRANSACTION_SECONDS).claim_stage()
        assert stage is not None and stage.binding.job_id==job and stage.stage=='brief'
        assert stage.binding.image_job_id == fixed_image_job
        print('PASS: approved Image ID persists across registration replay and conflicting IDs are rejected', flush=True)
        approval=ImageCandidate(stage.binding,'https://candidate.example.invalid','synthetic',
            'synthetic-runtime-rc1','c'*64)
        registry=ImageCandidatePins(repo)
        await ImageCandidatePins(ExecutionRepository(SlowReleasePool(), db_timeout=DATABASE_TRANSACTION_SECONDS)).ensure(approval)
        print('PASS: post-commit connection return reproduces 5-second claim failure; recovered claim and pin verification finish under the RC2 10-second budget', flush=True)
        # JSONB roundtrip preserves nested metadata and actual stage binding.
        meta=dict(model='synthetic',elapsed_seconds=.25,input_tokens=7,output_tokens=11,
            provenance={'release':'synthetic','values':[1,'unchanged']})
        await repo.finish_stage(stage,StageResult(stage.binding,'brief',stage.operation_id,
            {**execution.BRIEF_RESPONSE,'meta':meta}))
        await ep.close()
        restarted=ExecutionRepository(await pool('quokka_ad_executor_login'))
        registry=ImageCandidatePins(restarted)
        assert json.loads((await restarted.workflow_status(job,1))['brief_response'])['meta']==meta
        await registry.ensure(approval)
        for change in ({'runtime_sha256':'d'*64},{'runtime_revision':'different'},
                       {'origin':'https://other.example.invalid'},{'scope':'different'}):
            await execution.rejects(registry.ensure(replace(approval,**change)),'IMAGE_CANDIDATE_PIN_CONFLICT')
        await execution.rejects(registry.ensure(replace(approval,binding=replace(stage.binding,source_sha256='b'*64))),
            'IMAGE_CANDIDATE_BINDING_REJECTED')
        assert await admin.fetchval('SELECT count(*) FROM ad_execution.image_runtime_pins WHERE job_id=$1',job)==1
        async with restarted.transaction() as c:
            await owner.denied(c,'UPDATE ad_execution.image_runtime_pins SET pin_hash=repeat(\'b\',64) WHERE job_id=$1',job)
            await owner.denied(c,'DELETE FROM ad_execution.image_runtime_pins WHERE job_id=$1',job)
        await owner.denied(admin,'DELETE FROM ad_execution.image_runtime_pins WHERE job_id=$1',job,error_type=asyncpg.RaiseError)
        for role in ('quokka_owner_api_login','quokka_ad_job_worker_login','anon','authenticated','service_role'):
            async with admin.transaction():
                await admin.execute('SET LOCAL ROLE '+role)
                await owner.denied(admin,'SELECT pin FROM ad_execution.image_runtime_pins')
        await admin.execute('GRANT UPDATE(pin) ON ad_execution.image_runtime_pins TO quokka_ad_executor')
        await execution.rejects(registry.ensure(approval),'EXECUTOR_UNAVAILABLE')
        await admin.execute('REVOKE UPDATE(pin) ON ad_execution.image_runtime_pins FROM quokka_ad_executor')
        await registry.ensure(approval)
        other, _ = await OwnerRepository(OwnerDatabase(op)).submit(owner.A, store, 'unrelated-' + str(uuid4()),
            JobCreate(menu_ids=[str(menu)], featured_menu_id=str(menu), session_id=str(session)))
        other_job = UUID(other.id)
        await restarted.enqueue(store, other_job, uuid4(), execution.SHA, execution.BUDGET, uuid4(), plan=execution.PLAN)
        await execution.rejects(
            restarted.claim_stage(trial_binding=replace(approval.binding, source_sha256='d' * 64)),
            'IMAGE_CANDIDATE_BINDING_REJECTED',
        )
        assert (await restarted.workflow_status(job, 1))['state'] == 'queued'
        trial_stage = await restarted.claim_stage(trial_binding=approval.binding)
        assert trial_stage.binding == approval.binding and trial_stage.stage == 'image'
        await restarted.finish_stage(trial_stage, StageResult(
            trial_stage.binding, 'image', trial_stage.operation_id, {'accepted': True},
        ))
        assert await restarted.claim_stage(trial_binding=approval.binding) is None
        channel = await restarted.claim(trial_binding=approval.binding)
        assert channel.binding.revision_binding() == approval.binding and channel.binding.attempt == 1
        await restarted.uncertain(channel)
        other_dispatch = await admin.fetchval(
            "SELECT dispatch_id FROM ad_execution.attempts WHERE job_id=$1 AND channel='sns'", other_job,
        )
        await execution.rejects(
            restarted.reconcile_claim(other_dispatch, trial_binding=approval.binding),
            'RECONCILIATION_CONFLICT',
        )
        recovered = await restarted.reconcile_claim(channel.binding.dispatch_id, trial_binding=approval.binding)
        assert recovered.binding == channel.binding
        assert (await restarted.workflow_status(other_job, 1))['state'] == 'queued'
        assert await admin.fetchval("SELECT count(*) FROM ad_execution.attempts WHERE job_id=$1 AND state='queued'",
                                    other_job) == 2
        print('PASS: scoped Image trial lease and recovery preserve the unrelated job', flush=True)
        # Whole-transaction budget alone does not change asyncpg's command limit.
        legacy_settings = DatabaseSettings('127.0.0.1', port, 'quokka_ad_executor_login', password,
                                           'postgres', certificate, pool_max_size=1, command_timeout=5)
        legacy_commands = await open_database(legacy_settings)
        pools.append(legacy_commands)
        records = []
        legacy_trace = TrialDBDiagnostics('execution', job, 1, command_timeout_seconds=5, sink=records.append)

        async def sleeping_query(repository):
            async with repository.transaction() as connection:
                await connection.execute('SELECT pg_sleep(6)')

        await execution.rejects(sleeping_query(ExecutionRepository(
            legacy_trace.wrap_pool(legacy_commands), db_timeout=DATABASE_TRANSACTION_SECONDS,
        )), 'EXECUTOR_UNAVAILABLE')
        await asyncio.sleep(0)
        assert any(r['event']=='query' and r.get('timeout_seconds')==5
                   and any(e['type']=='TimeoutError' for e in r.get('causes',())) for r in records)

        configured = await open_database(replace(legacy_settings, command_timeout=DATABASE_COMMAND_SECONDS))
        pools.append(configured)
        trace = TrialDBDiagnostics('execution', job, 1, command_timeout_seconds=DATABASE_COMMAND_SECONDS,
                                   sink=records.append)
        traced_repo = ExecutionRepository(trace.wrap_pool(configured), db_timeout=DATABASE_TRANSACTION_SECONDS)
        await sleeping_query(traced_repo)
        await asyncio.sleep(0)
        assert any(r['event']=='query' and r.get('timeout_seconds')==10
                   and r.get('elapsed_ms',0)>5000 and not r['causes'] for r in records)
        assert any(r['event']=='query' and r['phase']=='commit' for r in records)
        assert any(r['event']=='finish' and r['phase']=='release' for r in records)

        async def invalid_query():
            async with traced_repo.transaction() as connection:
                await connection.execute("SELECT 'SYNTHETIC_PRIVATE_SQL', no_such_trial_column")

        await execution.rejects(invalid_query(), 'EXECUTOR_UNAVAILABLE')
        await asyncio.sleep(0)
        assert any(any(e.get('sqlstate')=='42703' for e in r.get('causes',())) for r in records)
        rendered = json.dumps(records)
        assert 'SYNTHETIC_PRIVATE_SQL' not in rendered and password not in rendered and 'pg_sleep' not in rendered
        print('PASS: actual factory-style pools reproduce the single-command 5s timeout; 10s command+transaction budgets execute a 6s SQL and emit safe query/commit/release/SQLSTATE diagnostics', flush=True)
        print('PASS: candidate migration rollback, actual executor audit/RLS, original Brief meta persistence, restart pin equality/conflict, immutable history, owner/worker isolation and privilege drift',flush=True)
    finally:
        for value in pools:await value.close()
        await admin.close()


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
