"""Local TLS DB, independent processes, no shared DB or model/storage calls."""
import asyncio
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import json
import ssl
import sys
from pathlib import Path
from uuid import UUID, uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_ad_auto_worker_postgres as previous
from app.core.management_database import SourceReaderDatabase
from app.core.config import DatabaseSettings
from app.services.ad_auto_admission_runtime import AdmissionRuntimeSettings, open_admission_runtime
from app.schemas.ad_jobs import JobView, InputSnapshot
from app.services.ad_auto_coordinator import (AcceptedAdJobCandidate, AdmissionSourceAsset,
    AdmissionClaim, AdmissionCoordinator, CoordinatorConfig, registration_request_key)
from app.services.ad_auto_sql import SQLRegistrationInspector, SQLAdmissionSourceProvider
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.ad_auto_cost import SQLExecutionPolicyProvider
from app.services.ad_execution import Budgets, WorkflowPlan, EnginePin, ExecutionError
from app.services.source_assets import JobSourceReader
import asyncpg


async def run(port,password,certificate):
    await previous.run(port,password,certificate)
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,
        ssl=ssl.create_default_context(cafile=str(certificate)))
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    try:
        root=previous.owner_base.launcher.ROOT
        migration=(root/'supabase/migrations/202612170004_auto_worker_cost_reservations.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else: raise AssertionError('Expected rollback injection')
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_auto_cost_login')")
        await admin.execute(migration)
        await admin.execute("ALTER ROLE quokka_auto_cost_login PASSWORD '"+password+"'")
        async def pool(role):
            value=await asyncpg.create_pool(user=role,min_size=0,max_size=2,**options)
            pools.append(value)
            return value
        source_pool=await pool('quokka_owner_source_reader')
        cost_pool_a=await pool('quokka_auto_cost_login')
        cost_pool_b=await pool('quokka_auto_cost_login')
        row=await admin.fetchrow('SELECT j.* FROM public.ad_jobs j JOIN public.owner_ad_job_sources b ON b.job_id=j.id '
            'JOIN public.owner_source_assets a ON a.id=b.source_asset_id '
            'WHERE a.revoked_at IS NULL AND a.stored_at IS NOT NULL LIMIT 1')
        store,job=UUID(str(row['store_id'])),UUID(str(row['id']))
        reader=JobSourceReader(SourceReaderDatabase(source_pool))
        source=await reader.resolve_job_source(store,job)
        snapshot=InputSnapshot.model_validate_json(row['input_snapshot'])
        job_view=JobView(id=str(job),store_id=str(store),state='accepted',version=row['version'],
            input_snapshot=snapshot,created_at=row['created_at'],updated_at=row['updated_at'])

        async def candidate(ident=None):
            ident=ident or uuid4()
            await admin.execute('INSERT INTO public.ad_jobs(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) '
                'VALUES($1,$2,$3,$4,$5,$6::jsonb)',ident,store,row['created_by'],'synthetic-cost-'+str(ident),
                row['request_hash'],row['input_snapshot'])
            await admin.execute('INSERT INTO public.owner_ad_job_sources(job_id,store_id,source_asset_id,created_by,store_intro,featured_description) '
                'SELECT $1,store_id,source_asset_id,created_by,store_intro,featured_description FROM public.owner_ad_job_sources WHERE job_id=$2',ident,job)
            asset=AdmissionSourceAsset(source.source_asset_id,store,'ad_source','completed','image/jpeg',
                source.source_sha256,source.byte_length,stored_at=datetime.now(timezone.utc))
            return AcceptedAdJobCandidate(ident,store,'accepted',source_asset=asset,
                featured_description=source.featured_description,store_intro=source.store_intro,
                job_view=job_view.model_copy(update={'id':str(ident)}),completed_source=replace(source,job_id=ident))

        budgets=Budgets(900,300,120,1)
        plan=WorkflowPlan(EnginePin('synthetic-cost-engine','a'*64),90,60,200)
        async def policy(*,approved=True,max_executions=1,total=1000,each=100,foreign=False,expired=False):
            ident=uuid4()
            now=datetime.now(timezone.utc)
            other=await admin.fetchval('SELECT id FROM public.stores WHERE id<>$1 LIMIT 1',store)
            await admin.execute('INSERT INTO ad_auto_cost.policies(id,store_id,approved,valid_from,expires_at,max_executions,'
                'max_cost_minor,per_execution_cost_minor,currency,budgets,plan) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10::jsonb,$11::jsonb)',
                ident,other if foreign else store,approved,now-timedelta(hours=2),
                now-timedelta(hours=1) if expired else now+timedelta(hours=1),max_executions,total,each,'KRW',
                json.dumps(asdict(budgets)),json.dumps(asdict(plan)))
            return ident
        def provider(pool,ident):return SQLExecutionPolicyProvider(pool,ident,budgets=budgets,plan=plan)
        async def reserve(p,c):return await p.reserve_execution(c,1,reservation_key=registration_request_key(c.job_id,1),now=datetime.now(timezone.utc))

        for number in range(1001,1007):
            ident=UUID(int=number)
            await admin.execute('INSERT INTO public.ad_jobs(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) '
                'VALUES($1,$2,$3,$4,$5,$6::jsonb)',ident,store,row['created_by'],'synthetic-unbound-'+str(ident),
                row['request_hash'],row['input_snapshot'])
        behind_prefix=await candidate(UUID(int=1007))
        scanner=SQLAdmissionSourceProvider(V6ExecutionRepository(await pool('quokka_ad_executor_login')),reader)
        assert await scanner.claim_accepted_batch('fairness',1)==()
        following=await scanner.claim_accepted_batch('fairness',1)
        assert following[0].candidate.job_id==behind_prefix.job_id
        print('PASS: real SQL scan progresses beyond six earlier unbound jobs to a completed original',flush=True)

        # No context: zero rows. A scoped source transaction sees one exact job,
        # its store and creator only; context is cleared on pool reuse.
        async with source_pool.acquire() as connection:
            async with connection.transaction(readonly=True):
                assert not await connection.fetch('SELECT id FROM public.stores')
                assert not await connection.fetch('SELECT id FROM public.ad_jobs')
                assert not await connection.fetch('SELECT user_id FROM public.store_memberships')
                assert not await connection.fetch('SELECT id FROM public.owner_source_assets')
        async with reader.database.transaction(store_id=store,job_id=job) as connection:
            assert [r['id'] for r in await connection.fetch('SELECT id FROM public.ad_jobs')]==[job]
            assert [r['id'] for r in await connection.fetch('SELECT id FROM public.stores')]==[store]
            assert len(await connection.fetch('SELECT user_id FROM public.store_memberships'))==1
        async with source_pool.acquire() as connection:
            assert not await connection.fetch('SELECT id FROM public.ad_jobs')
        print('PASS: source-reader missing scope denial, single-job/store/creator scope and pool context cleanup',flush=True)

        for settings in ({'approved':False},{'expired':True},{'foreign':True}):
            ident=await policy(**settings)
            assert await reserve(provider(cost_pool_a,ident),await candidate()) is None
        print('PASS: unapproved, expired and foreign-store policies reserve nothing',flush=True)

        ident=await policy()
        c=await candidate()
        a,b=provider(cost_pool_a,ident),provider(cost_pool_b,ident)
        results=await asyncio.gather(reserve(a,c),reserve(b,c))
        assert all(results) and sum(not r.reservation_replayed for r in results)==1
        assert len({r.cost_reservation_ref for r in results})==1
        assert await admin.fetchval('SELECT count(*) FROM ad_auto_cost.reservations WHERE policy_id=$1',ident)==1
        # New adapter + new pool simulates lost application state, not a cache.
        restarted=provider(await pool('quokka_auto_cost_login'),ident)
        assert (await reserve(restarted,c)).reservation_replayed
        assert await reserve(a,await candidate()) is None
        altered=replace(c,completed_source=replace(c.completed_source,featured_description='Changed facts'))
        try:await reserve(restarted,altered)
        except ExecutionError as e:assert e.code=='COST_RESERVATION_UNAVAILABLE'
        else:raise AssertionError('Changed facts reused a reservation')
        print('PASS: independent pools/restarted adapter reuse one reservation; global count cap enforced',flush=True)

        # Real SQL coordinator -> durable cost reservation -> real executor INSERT.
        await admin.execute('INSERT INTO ad_execution.engines(version,package_sha256,approved) VALUES($1,$2,true)',plan.engine.version,plan.engine.package_sha256)
        execution=V6ExecutionRepository(await pool('quokka_ad_executor_login'))
        ident=await policy()
        current=await candidate()
        class FixedSource:
            async def claim_accepted_batch(self,worker_id,limit):return (AdmissionClaim(current),)
            async def release_claim(self,claim,*,outcome):pass
        def coordinator(cost_pool):return AdmissionCoordinator(execution,source_provider=FixedSource(),
            policy_provider=provider(cost_pool,ident),registration_inspector=SQLRegistrationInspector(execution),
            config=CoordinatorConfig(enabled=True))
        first,second=await asyncio.gather(coordinator(cost_pool_a).register_pending(),coordinator(cost_pool_b).register_pending())
        assert first.registered+second.registered+first.already_registered+second.already_registered==2
        assert await admin.fetchval('SELECT count(*) FROM ad_execution.runs WHERE job_id=$1',current.job_id)==1
        assert await admin.fetchval('SELECT count(*) FROM ad_auto_cost.reservations WHERE job_id=$1',current.job_id)==1
        print('PASS: concurrent coordinators with persistent SQL cost provider enqueue and debit once',flush=True)

        # Actual independent Python processes, sharing only PostgreSQL.
        child=r'''
import asyncio,json,ssl,sys,asyncpg
from uuid import UUID
async def main():
 d=json.load(sys.stdin)
 c=await asyncpg.connect(host='127.0.0.1',port=d['port'],user='quokka_auto_cost_login',database='postgres',password=d['password'],ssl=ssl.create_default_context(cafile=d['certificate']))
 try:
  async with c.transaction():
   await c.execute('SET TRANSACTION READ WRITE')
   raw=await c.fetchval('SELECT ad_auto_cost.reserve($1,$2,$3,1,$4,$5,$6::jsonb,$7::jsonb)',UUID(d['policy']),UUID(d['store']),UUID(d['job']),UUID(d['key']),'b'*64,json.dumps(d['budgets']),json.dumps(d['plan']))
   print(raw or 'null')
 finally:await c.close()
asyncio.run(main())
'''
        ident=await policy()
        c=await candidate()
        payload=dict(port=port,password=password,certificate=str(certificate),policy=str(ident),store=str(store),
            job=str(c.job_id),key=str(registration_request_key(c.job_id,1)),budgets=asdict(budgets),plan=asdict(plan))
        async def child_reserve():
            process=await asyncio.create_subprocess_exec(sys.executable,'-B','-c',child,
                stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            stdout,stderr=await asyncio.wait_for(process.communicate(json.dumps(payload).encode()),30)
            assert process.returncode==0,stderr.decode()
            return json.loads(stdout)
        outputs=await asyncio.gather(child_reserve(),child_reserve())
        assert sum(not r['replayed'] for r in outputs)==1
        assert len({r['reservation_ref'] for r in outputs})==1
        assert (await child_reserve())['replayed']
        print('PASS: two independent OS processes plus a restarted process reserve once in PostgreSQL',flush=True)

        ident=await policy(max_executions=5,total=150,each=100)
        one,two=await candidate(),await candidate()
        money_results=await asyncio.gather(reserve(provider(cost_pool_a,ident),one),reserve(provider(cost_pool_b,ident),two))
        assert sum(r is not None for r in money_results)==1
        assert await admin.fetchval('SELECT sum(cost_minor) FROM ad_auto_cost.reservations WHERE policy_id=$1',ident)==100
        winner=one if money_results[0] else two
        grant=next(r for r in money_results if r)
        await provider(cost_pool_a,ident).release_reservation(winner,1,grant.cost_reservation_ref,reason='QUEUE_FULL')
        assert await reserve(provider(cost_pool_b,ident),await candidate()) is None
        resumed=await reserve(provider(cost_pool_a,ident),winner)
        assert resumed.reservation_replayed and resumed.cost_reservation_ref==grant.cost_reservation_ref
        print('PASS: money cap serializes different jobs; release retains quota and same-job retry reuses its reservation',flush=True)

        # Function-only role cannot mutate approval, caps or ledger rows.
        async with cost_pool_a.acquire() as connection:
            assert not await connection.fetchval("SELECT has_table_privilege(current_user,'ad_auto_cost.policies','SELECT')")
            assert not await connection.fetchval("SELECT has_column_privilege(current_user,'ad_auto_cost.policies','approved','UPDATE')")
            assert not await connection.fetchval("SELECT has_table_privilege(current_user,'ad_auto_cost.reservations','INSERT')")
        await admin.execute('GRANT SELECT(id) ON ad_auto_cost.policies TO quokka_auto_cost_call')
        try:
            try:await reserve(provider(cost_pool_a,await policy()),await candidate())
            except ExecutionError as e:assert e.code=='COST_STORE_NOT_APPROVED'
            else:raise AssertionError('Excess grant was not rejected')
        finally:await admin.execute('REVOKE SELECT(id) ON ad_auto_cost.policies FROM quokka_auto_cost_call')
        print('PASS: function-only limited cost account, no policy approval/edit privileges, excess grant rejected',flush=True)

        # The real admission composition uses three fresh, audited TLS pools.
        # This only adjusts the disposable fixture's queue, never a shared DB.
        await admin.execute('UPDATE ad_execution.control SET max_pending=100 WHERE id')
        target,unselected=await candidate(),await candidate()
        approved_policy=await policy()
        def db_settings(role):
            return DatabaseSettings('127.0.0.1',port,role,password,'postgres',certificate,
                pool_max_size=1,connect_timeout=10,command_timeout=10)
        runtime_settings=AdmissionRuntimeSettings(
            db_settings('quokka_ad_executor_login'),db_settings('quokka_owner_source_reader'),
            db_settings('quokka_auto_cost_login'),store,approved_policy,budgets,plan,
            job_id=target.job_id)
        async with open_admission_runtime(runtime_settings,enabled=True) as coordinator:
            result=await coordinator.register_pending()
            assert result.registered==1,result
            assert (await coordinator.register_pending()).claimed==0
        async with open_admission_runtime(runtime_settings,enabled=True) as restarted:
            assert (await restarted.register_pending()).claimed==0
        assert await admin.fetchval('SELECT count(*) FROM ad_execution.runs WHERE job_id=$1',target.job_id)==1
        assert await admin.fetchval('SELECT count(*) FROM ad_auto_cost.reservations WHERE job_id=$1',target.job_id)==1
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM ad_execution.heads WHERE job_id=$1)',unselected.job_id)
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM ad_auto_cost.reservations WHERE job_id=$1)',unselected.job_id)
        assert await admin.fetchval('SELECT stage FROM ad_execution.workflows WHERE job_id=$1',target.job_id)=='brief'
        print('PASS: scoped admission runtime registers one bound job and cost reservation; restart and peer job produce no extra registration',flush=True)

        denied=await candidate()
        denied_settings=replace(runtime_settings,policy_id=await policy(approved=False),job_id=denied.job_id)
        async with open_admission_runtime(denied_settings,enabled=True) as coordinator:
            result=await coordinator.register_pending()
            assert result.registered==0 and result.skipped==1,result
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM ad_execution.heads WHERE job_id=$1)',denied.job_id)
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM ad_auto_cost.reservations WHERE job_id=$1)',denied.job_id)
        print('PASS: composed runtime with an unapproved cost policy creates neither execution nor reservation',flush=True)
    finally:
        for value in pools:await value.close()
        await admin.close()


if __name__=='__main__':
    previous.owner_base.launcher.run_database_checks=run
    raise SystemExit(previous.owner_base.launcher.main())
