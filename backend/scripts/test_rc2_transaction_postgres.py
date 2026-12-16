"""Patch review: real localhost TLS/asyncpg, no shared DB or Image requests."""
import asyncio
import json
import ssl
from uuid import UUID,uuid4

import asyncpg
import test_ad_execution_postgres as execution
from app.core.owner_database import OwnerDatabase
from app.services.ad_jobs_sql import OwnerRepository
from app.services.ad_execution import StageResult
from app.services.ad_execution_sql import ExecutionRepository
from app.services.image_trial_repository import TrialExecutionRepository
from app.services.image_trial_db_diagnostics import TrialDBDiagnostics,trial_transaction

launcher=execution.launcher
owner=execution.owner_checks


async def run(port,password,certificate):
    await execution.run(port,password,certificate)
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,
        ssl=ssl.create_default_context(cafile=str(certificate)),command_timeout=10,
        statement_cache_size=0)
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    loop=asyncio.get_running_loop();background_errors=[]
    previous_handler=loop.get_exception_handler()
    loop.set_exception_handler(lambda loop,context:background_errors.append(context))
    try:
        await admin.execute((launcher.ROOT/'supabase/migrations/202612110004_image_runtime_candidate.sql').read_text(encoding='utf-8'))
        # This is a newly created localhost cluster containing only this regression's rows.
        await admin.execute("UPDATE ad_execution.workflows SET state='held',lease_token=NULL,lease_until=NULL")
        await admin.execute("UPDATE ad_execution.attempts SET state='held',retry_safe=false,lease_token=NULL,lease_until=NULL WHERE state<>'stored'")
        await admin.execute('UPDATE ad_execution.control SET max_active=2,max_pending=100')
        await admin.execute('UPDATE ad_execution.engines SET approved=true WHERE version=$1',execution.PLAN.engine.version)
        async def pool(user,reset=None):
            result=await asyncpg.create_pool(user=user,min_size=0,max_size=1,
                server_settings={'application_name':'quokka-backend','default_transaction_read_only':'on'},
                reset=reset,**options)
            pools.append(result)
            return result
        op=await pool('quokka_owner_api_login')
        ep=await pool('quokka_ad_executor_login')
        owner_repo=OwnerRepository(OwnerDatabase(op))
        registration=ExecutionRepository(ep)
        async def job(label):
            item,_=await owner_repo.submit(owner.A,owner.STORE,'rc2-patch-'+label+'-'+str(uuid4()),owner.VALUES)
            identity=UUID(item.id)
            await registration.enqueue(owner.STORE,identity,uuid4(),execution.SHA,execution.BUDGET,uuid4(),
                plan=execution.PLAN,image_job_id=uuid4())
            return identity

        mode={'kind':None};reset_started=asyncio.Event();reset_allowed=asyncio.Event()
        pids=[]
        async def reset(connection):
            await connection.reset()
            kind=mode['kind'];mode['kind']=None
            if kind is not None:pids.append(connection.get_server_pid())
            if kind=='error':raise RuntimeError('SYNTHETIC_PRIVATE_RESET_FAILURE')
            if kind=='timeout':await asyncio.sleep(3)
            if kind=='cancel':
                reset_started.set()
                await reset_allowed.wait()
        fault_pool=await pool('quokka_ad_executor_login',reset)
        for kind in ('error','timeout'):
            identity=await job(kind)
            records=[]
            trace=TrialDBDiagnostics('execution',identity,1,sink=records.append,command_timeout_seconds=10)
            repo=TrialExecutionRepository(fault_pool,trace,db_timeout=1)
            mode['kind']=kind
            value=await repo.claim_stage()
            assert value is not None and value.binding.job_id==identity
            row=await admin.fetchrow('SELECT state,lease_token,image_submitted FROM ad_execution.workflows WHERE job_id=$1',identity)
            assert row['state']=='running' and row['lease_token']==value.token and not row['image_submitted']
            assert any(r.get('phase')=='release_after_transaction' and r.get('commit_acknowledged') is True for r in records)
            # asyncpg must discard the connection whose real reset failed/timed out.
            async with fault_pool.acquire(timeout=3) as connection:
                assert connection.get_server_pid()!=pids[-1]
                assert await connection.fetchval('SELECT 1')==1
            assert await repo.authorize_stage(value)
            await repo.finish_stage(value,StageResult(value.binding,'brief',value.operation_id,execution.BRIEF_RESPONSE))
            row=await repo.workflow_status(identity,1)
            assert row['stage']=='image' and row['state']=='queued' and row['brief_response'] is not None
            assert not row['image_submitted']
            assert password not in json.dumps(records) and 'SYNTHETIC_PRIVATE_RESET_FAILURE' not in json.dumps(records)
            await admin.execute("UPDATE ad_execution.workflows SET state='held' WHERE job_id=$1",identity)
            await admin.execute("UPDATE ad_execution.attempts SET state='held' WHERE job_id=$1",identity)
            print('PASS: acknowledged COMMIT retains actual claim/lease after real asyncpg reset '+kind+', discards bad connection and safely stores Brief; Image POST=0',flush=True)

        # Deferred FK fails at actual COMMIT, not during the INSERT.
        await admin.execute('CREATE TABLE public.rc2_patch_parent(id integer PRIMARY KEY)')
        await admin.execute('CREATE TABLE public.rc2_patch_child(id integer REFERENCES public.rc2_patch_parent(id) DEFERRABLE INITIALLY DEFERRED)')
        ap=await pool('postgres',reset)
        records=[]
        trace=TrialDBDiagnostics('execution',UUID(int=1),1,sink=records.append,command_timeout_seconds=10)
        async def admin_audit(connection):
            # This negative driver-only fixture deliberately uses the local admin;
            # the claim tests above use the real unchanged executor audit.
            assert await connection.fetchval('SELECT current_user')=='postgres'
            assert await connection.fetchval("SELECT current_setting('transaction_read_only')")=='off'
        try:
            mode['kind']='error'
            async with trial_transaction(trace.wrap_pool(ap),trace,timeout=2,isolation='read_committed',audit=admin_audit) as connection:
                await connection.execute('INSERT INTO public.rc2_patch_child VALUES(9)')
        except asyncpg.ForeignKeyViolationError as error:
            assert error.sqlstate=='23503'
        else:raise AssertionError('Deferred COMMIT rejection became success')
        assert await admin.fetchval('SELECT count(*) FROM public.rc2_patch_child')==0
        assert any(r.get('phase')=='release_after_transaction' and r.get('commit_acknowledged') is False for r in records)
        print('PASS: actual PostgreSQL COMMIT rejection SQLSTATE 23503 remains failure despite reset failure; INSERT rolls back',flush=True)

        # Caller cancellation while SQL is running must roll back and propagate.
        records.clear();sql_started=asyncio.Event()
        async def cancellable_sql():
            async with trial_transaction(trace.wrap_pool(ap),trace,timeout=2,isolation='read_committed',audit=admin_audit) as connection:
                await connection.execute('INSERT INTO public.rc2_patch_parent VALUES(1)')
                sql_started.set()
                await connection.execute('SELECT pg_sleep(5)')
        task=asyncio.create_task(cancellable_sql())
        await sql_started.wait();await asyncio.sleep(.05);task.cancel()
        try:await task
        except asyncio.CancelledError:pass
        else:raise AssertionError('External SQL cancellation became success')
        assert await admin.fetchval('SELECT count(*) FROM public.rc2_patch_parent')==0
        print('PASS: external cancellation during real SQL propagates and rolls back',flush=True)

        # Even an acknowledged COMMIT does not make external cancellation a success.
        records.clear();mode['kind']='cancel'
        async def cancellable_release():
            async with trial_transaction(trace.wrap_pool(ap),trace,timeout=2,isolation='read_committed',audit=admin_audit) as connection:
                await connection.execute('INSERT INTO public.rc2_patch_parent VALUES(2)')
        task=asyncio.create_task(cancellable_release())
        await reset_started.wait();task.cancel()
        try:
            await task
        except asyncio.CancelledError:pass
        else:raise AssertionError('External post-COMMIT cancellation became success')
        finally:reset_allowed.set()
        assert await admin.fetchval('SELECT count(*) FROM public.rc2_patch_parent WHERE id=2')==1
        async with ap.acquire(timeout=3) as connection:
            assert await connection.fetchval('SELECT 1')==1
        print('PASS: external cancellation after actual COMMIT still propagates; committed data remains for reconciliation',flush=True)
    finally:
        for p in pools:await p.close()
        await admin.close()
        await asyncio.sleep(.05)
        loop.set_exception_handler(previous_handler)
    assert not background_errors,'A background cleanup exception was not observed'
    print('PASS: all background reset tasks observed; no raw asyncio exception report',flush=True)


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
