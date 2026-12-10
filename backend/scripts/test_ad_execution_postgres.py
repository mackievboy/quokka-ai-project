"""Fresh localhost TLS DB only, synthetic producers and MockTransport R2 only."""
import asyncio
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
import json
import ssl
from uuid import UUID,uuid4

import asyncpg
import httpx
import test_owner_ad_jobs_postgres as owner_checks

from app.core.owner_database import OwnerDatabase
from app.services.ad_jobs_sql import OwnerRepository
from app.services.ad_execution import Artifact,Budgets,ExecutionError,Observation
from app.services.ad_execution_sql import ExecutionRepository,audit_executor
from app.services.pipeline import ExecutionWorker
from app.services.storage import R2PrivateStore,WriteCredentials

launcher=owner_checks.launcher
BODY=b'synthetic-advertisement-asset'
SHA=hashlib.sha256(BODY).hexdigest()
BUDGET=Budgets(120,30,20,2)


async def rejects(operation,code):
    try: await operation
    except ExecutionError as error:
        assert error.code==code,(error.code,code)
    else: raise AssertionError('Expected execution rejection did not occur')


class Producer:
    def __init__(self):
        self.rendered=[]; self.lookups=[]; self.outcomes={}; self.fail_after_render=False
    def result(self,binding):
        outcome=self.outcomes.get((binding.revision,binding.channel,binding.attempt),'rendered')
        return Observation(binding,outcome,UUID(int=7),
            (Artifact('primary','image/jpeg',len(BODY),SHA),) if outcome=='rendered' else (), outcome=='failed')
    async def render(self,binding,remaining):
        self.rendered.append(binding)
        if self.fail_after_render: raise TimeoutError('synthetic lost provider reply')
        return self.result(binding)
    async def lookup(self,binding,remaining):
        self.lookups.append(binding)
        return self.result(binding)
    async def fetch(self,binding,artifact,remaining):
        return BODY,'image/jpeg'


async def run(port,password,certificate):
    await owner_checks.run(port,password,certificate)
    context=ssl.create_default_context(cafile=str(certificate))
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,ssl=context)
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    try:
        migration=(launcher.ROOT/'supabase/migrations/202612100001_ad_execution_candidate.sql').read_text(encoding='utf-8')
        try: await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError: await admin.execute('ROLLBACK')
        else: raise AssertionError('Injected migration failure did not roll back')
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='ad_execution')")
        await admin.execute(migration)
        await admin.execute("ALTER ROLE quokka_ad_executor_login PASSWORD '"+password+"'")
        async def make_pool(user):
            pool=await asyncpg.create_pool(user=user,min_size=0,max_size=3,**options)
            pools.append(pool); return pool
        owner_pool=await make_pool('quokka_owner_api_login')
        executor_pool=await make_pool('quokka_ad_executor_login')
        owner=OwnerRepository(OwnerDatabase(owner_pool))
        repo=ExecutionRepository(executor_pool)
        await rejects(repo.claim(),'EXECUTOR_NOT_CONFIGURED')
        await admin.execute('INSERT INTO ad_execution.control(id,max_active,max_pending) VALUES(true,1,30)')
        async def new_job(label):
            job,_=await owner.submit(owner_checks.A,owner_checks.STORE,'execution-test-'+label,owner_checks.VALUES)
            return UUID(job.id)
        job=await new_job('initial')
        source=uuid4(); key=uuid4()
        assert await repo.enqueue(owner_checks.STORE,job,source,SHA,BUDGET,key)==1
        assert await repo.enqueue(owner_checks.STORE,job,source,SHA,BUDGET,key)==1
        await rejects(repo.enqueue(owner_checks.STORE,job,source,'a'*64,BUDGET,key),'IDEMPOTENCY_CONFLICT')
        await rejects(repo.enqueue(owner_checks.OTHER,job,source,SHA,BUDGET,uuid4()),'JOB_NOT_AUTHORIZED')
        pair=await asyncio.gather(repo.claim(),repo.claim())
        claimed=next(v for v in pair if v)
        assert sum(v is not None for v in pair)==1
        await admin.execute("UPDATE ad_execution.attempts SET lease_until=clock_timestamp()-interval '1 second' WHERE dispatch_id=$1",claimed.binding.dispatch_id)
        assert await repo.claim() is None  # unknown still uses active budget
        await rejects(repo.observe(claimed,Observation(claimed.binding,'failed',uuid4(),retry_safe=True)),'STALE_LEASE')
        assert (await repo.status(job))[1][0]['state'] in ('queued','unknown')
        print('PASS: rollback, opt-in limits, immutable snapshot, enqueue replay/conflict, concurrent single claim, expired lease not requeued',flush=True)

        producer=Producer(); objects={}; requests=[]
        async def credentials(object_key,remaining):
            return WriteCredentials(object_key,'SYNTHETIC_ACCESS','SYNTHETIC_SECRET','SYNTHETIC_SESSION',datetime.now(timezone.utc)+timedelta(minutes=5))
        async def r2(request):
            requests.append(request.method)
            if request.method=='PUT':
                assert request.headers['if-none-match']=='*'
                if request.url.path in objects: return httpx.Response(412)
                objects[request.url.path]=request.content
                # Every PUT response is deliberately lost; verification must use GET.
                raise httpx.ReadError('synthetic lost PUT reply',request=request)
            content=objects.get(request.url.path)
            return httpx.Response(404) if content is None else httpx.Response(200,content=content,headers={'content-type':'image/jpeg'})
        async with R2PrivateStore('https://'+'a'*32+'.r2.cloudflarestorage.com','private-test',credentials,
                max_bytes=1024,transport=httpx.MockTransport(r2)) as storage:
            # New pool/repository represents restart. No model call during reconciliation.
            await executor_pool.close()
            executor_pool=await make_pool('quokka_ad_executor_login')
            repo=ExecutionRepository(executor_pool)
            worker=ExecutionWorker(repo,producer,storage)
            await worker.reconcile(claimed.binding.dispatch_id)
            assert len(producer.lookups)==1 and not producer.rendered
            assert await worker.run_once()
            head,rows=await repo.status(job)
            assert head['confirmed_revision']==1 and {r['state'] for r in rows}=={'stored'}
            assert requests.count('PUT')==2 and requests.count('GET')==4
            assert all(json.loads(r['storage_receipt'])[0]['sha256']==SHA for r in rows)
            print('PASS: restart uses same dispatch lookup, lost PUT resolved by GET, both channels verified before reference commit',flush=True)

            # Revision 2 keeps the confirmed revision 1 until BOTH new channels succeed.
            await repo.enqueue(owner_checks.STORE,job,source,SHA,BUDGET,uuid4(),expected_revision=1)
            producer.outcomes[(2,'sns',1)]='failed'
            await worker.run_once(); await worker.run_once()
            head,rows=await repo.status(job)
            assert head['confirmed_revision']==1
            sns=next(r for r in rows if r['revision']==2 and r['channel']=='sns')
            landing=next(r for r in rows if r['revision']==2 and r['channel']=='landing')
            assert sns['retry_safe'] and landing['state']=='stored'
            retry_key=uuid4()
            assert await repo.retry(job,2,'sns',1,retry_key)==2
            assert await repo.retry(job,2,'sns',1,retry_key)==2
            await rejects(repo.retry(job,2,'sns',1,uuid4()),'RETRY_NOT_CONFIRMED_SAFE')
            before=len([b for b in producer.rendered if b.channel=='landing'])
            await worker.run_once()
            assert (await repo.status(job))[0]['confirmed_revision']==2
            assert len([b for b in producer.rendered if b.channel=='landing'])==before
            print('PASS: partial success retains confirmed revision, channel-only bounded retry, repeated retry key creates one attempt',flush=True)

            # A late result cannot replace a newer requested revision.
            await repo.enqueue(owner_checks.STORE,job,source,SHA,BUDGET,uuid4(),expected_revision=2)
            old=await repo.claim()
            await repo.enqueue(owner_checks.STORE,job,source,SHA,BUDGET,uuid4(),expected_revision=3)
            await worker._execute(old,reconcile=False)
            head,rows=await repo.status(job)
            assert head['current_revision']==4 and head['confirmed_revision']==2
            old_row=next(r for r in rows if r['dispatch_id']==old.binding.dispatch_id)
            assert old_row['state']=='held' and old_row['observation']
            # Cancellation request is distinct from a terminal provider acknowledgement.
            current=await repo.claim()
            await repo.cancel(job,4)
            await repo.uncertain(current)
            producer.outcomes[(4,current.binding.channel,1)]='cancelled'
            await worker.reconcile(current.binding.dispatch_id)
            head,rows=await repo.status(job)
            assert head['confirmed_revision']==2
            assert all(r['state']=='cancelled' for r in rows if r['revision']==4)
            print('PASS: superseded late output is retained without promotion, cancellation intent and terminal evidence separated',flush=True)

            await admin.execute('UPDATE ad_execution.control SET max_active=2')
            concurrent_job=await new_job('parallel-completion')
            await repo.enqueue(owner_checks.STORE,concurrent_job,source,SHA,BUDGET,uuid4())
            parallel=await asyncio.gather(worker.run_once(),worker.run_once())
            assert parallel==[True,True]
            assert (await repo.status(concurrent_job))[0]['confirmed_revision']==1
            assert await admin.fetchval('SELECT count(*) FROM ad_execution.events e JOIN ad_execution.attempts a '
                'USING(dispatch_id) WHERE a.job_id=$1',concurrent_job)>=6
            await owner_checks.denied(admin,'DELETE FROM ad_execution.events',error_type=asyncpg.RaiseError)
            await admin.execute('UPDATE ad_execution.control SET max_active=1')
            print('PASS: simultaneous channel completion commits one consistent reference and retains immutable events',flush=True)

            # Expired generation deadline is NOT extended by a retry or reconciliation.
            deadline_job=await new_job('deadline')
            await repo.enqueue(owner_checks.STORE,deadline_job,source,SHA,BUDGET,uuid4())
            lost=await repo.claim()
            await repo.uncertain(lost)
            await admin.execute("UPDATE ad_execution.runs SET deadline=clock_timestamp()-interval '1 second' WHERE job_id=$1",deadline_job)
            puts=requests.count('PUT')
            await rejects(worker.reconcile(lost.binding.dispatch_id),'EXECUTION_NEEDS_RECONCILIATION')
            assert requests.count('PUT')==puts
            assert (await repo.status(deadline_job))[0]['confirmed_revision'] is None
            # An administrator/test-only state change isolates the remaining test scenario.
            # Production never releases unknown slots without evidence; no public reset command exists.
            await admin.execute("UPDATE ad_execution.attempts SET state='held' WHERE job_id=$1",deadline_job)

            revoked=await new_job('revoked')
            await repo.enqueue(owner_checks.STORE,revoked,source,SHA,BUDGET,uuid4())
            await admin.execute('UPDATE public.store_memberships SET revoked_at=now() WHERE store_id=$1 AND user_id=$2',owner_checks.STORE,owner_checks.A)
            assert await repo.claim() is None
            await rejects(repo.enqueue(owner_checks.STORE,job,source,SHA,BUDGET,key),'JOB_NOT_AUTHORIZED')
            await admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1 AND user_id=$2',owner_checks.STORE,owner_checks.A)
            print('PASS: expired total budget permits no PUT or generation replay, revoked submitter blocks enqueue/start',flush=True)

        # New executor cannot mutate source/admission/membership or delete histories.
        async with repo.transaction() as connection:
            for sql in ('UPDATE public.ad_jobs SET state=\'failed\'', 'DELETE FROM ad_execution.events',
                        'UPDATE public.store_memberships SET revoked_at=NULL', 'SELECT * FROM auth.users',
                        "UPDATE ad_execution.runs SET source_sha256='"+'a'*64+"'", 'DELETE FROM ad_execution.attempts'):
                await owner_checks.denied(connection,sql)
        # Existing #66 owner/worker audits still pass; these accounts cannot read executor data.
        for role,old_worker in (('quokka_owner_api_login',False),('quokka_ad_job_worker_login',True)):
            pool=await make_pool(role)
            async with OwnerDatabase(pool,worker=old_worker).transaction(None if old_worker else owner_checks.A) as c:
                await owner_checks.denied(c,'SELECT job_id FROM ad_execution.heads')
        await admin.execute('GRANT USAGE ON SCHEMA auth TO quokka_ad_executor; GRANT SELECT ON auth.users TO quokka_ad_executor')
        await rejects(repo.claim(),'EXECUTOR_UNAVAILABLE')
        await admin.execute('REVOKE SELECT ON auth.users FROM quokka_ad_executor; REVOKE USAGE ON SCHEMA auth FROM quokka_ad_executor')
        await repo.status(job)
        print('PASS: executor least privilege and drift fail closed, owner/old worker grants unchanged, pool reuse and cleanup',flush=True)
    finally:
        for pool in pools: await pool.close()
        await admin.close()


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
