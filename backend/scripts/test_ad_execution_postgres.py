"""Localhost TLS only: revision-wide LLM/Image stages, Mock R2, real restricted SQL."""
import asyncio
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
import json
import ssl
from uuid import UUID,uuid4

import asyncpg
import httpx
from pydantic import ValidationError
import test_owner_ad_jobs_postgres as owner_checks

from app.core.owner_database import OwnerDatabase
from app.services.ad_jobs_sql import OwnerRepository
from app.services.ad_execution import (Artifact,Budgets,EnginePin,ExecutionError,Observation,
    StageResult,WorkflowPlan,prepare_input)
from app.services.ad_execution_sql import ExecutionRepository
from app.services.pipeline import ExecutionWorker
from app.services.storage import R2PrivateStore,WriteCredentials
from test_ad_execution import BRIEF_RESPONSE,POST_RESPONSE

launcher=owner_checks.launcher
BODY=b'synthetic-advertisement-asset'
SHA=hashlib.sha256(BODY).hexdigest()
BUDGET=Budgets(300,30,20,2)
PLAN=WorkflowPlan(EnginePin('X-024',SHA),15,10,20)


async def rejects(operation,code):
    try:
        await operation
    except ExecutionError as error:
        assert error.code==code,(error.code,code)
    else:
        raise AssertionError('Expected execution rejection did not occur: '+code)


class Producer:
    def __init__(self):
        self.calls=[]; self.outcomes={}; self.loss=None; self.post_issues=False
    def stage_result(self,value,response):
        return StageResult(value.binding,value.stage,value.operation_id,response)
    async def brief(self,value,remaining):
        self.calls.append(('brief',value.binding.job_id,value.binding.revision))
        if self.loss=='brief': raise TimeoutError('synthetic lost Brief')
        if self.loss=='authentication': raise ExecutionError('LLM_AUTH_REJECTED')
        return self.stage_result(value,BRIEF_RESPONSE)
    async def submit_image(self,value,remaining):
        assert value.brief_response==BRIEF_RESPONSE
        self.calls.append(('image',value.binding.job_id,value.binding.image_job_id))
        if self.loss=='image': raise TimeoutError('synthetic lost Image acceptance')
        return self.stage_result(value,{'accepted':True})
    async def lookup_image(self,value,remaining):
        self.calls.append(('image_lookup',value.binding.job_id,value.binding.image_job_id))
        return self.stage_result(value,{'accepted':True})
    async def post(self,value,body,remaining):
        assert body==BODY and value.brief_response==BRIEF_RESPONSE
        self.calls.append(('post',value.binding.job_id,value.binding.revision))
        if self.loss=='post': raise TimeoutError('synthetic lost Post')
        response=json.loads(json.dumps(POST_RESPONSE))
        if self.post_issues:
            response['issues']=[{'field':'image_read.lettering','code':'IMAGE_UNSUPPORTED_CLAIM'}]
        return self.stage_result(value,response)
    def result(self,binding):
        outcome=self.outcomes.get((binding.job_id,binding.revision,binding.channel,binding.attempt),'rendered')
        name='sns_final' if binding.channel=='sns' else 'landing_image'
        return Observation(binding,outcome,UUID(int=7),
            (Artifact(name,'image/jpeg',len(BODY),SHA),) if outcome=='rendered' else (),
            outcome=='failed',datetime.now(timezone.utc))
    async def lookup_channel(self,binding,remaining):
        self.calls.append(('channel_lookup',binding.job_id,binding.dispatch_id))
        return self.result(binding)
    async def retry_channel(self,binding,remaining):
        assert binding.attempt>1
        self.calls.append(('channel_retry',binding.job_id,binding.dispatch_id))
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
        for name,absent in (
            ('202612100001_ad_execution_candidate.sql','ad_execution.heads'),
            ('202612100002_ad_revision_workflow.sql','ad_execution.workflows')):
            migration=(launcher.ROOT/'supabase/migrations'/name).read_text(encoding='utf-8')
            try:
                await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
            except asyncpg.DivisionByZeroError:
                await admin.execute('ROLLBACK')
            else:
                raise AssertionError('Injected migration failure did not roll back')
            assert await admin.fetchval('SELECT to_regclass($1)',absent) is None
            await admin.execute(migration)
        migration=(launcher.ROOT/'supabase/migrations/202612100003_ad_execution_hold_reasons.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Hold reason migration failure did not roll back')
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_schema='ad_execution' AND column_name='hold_reason')")
        await admin.execute(migration)
        await admin.execute("ALTER ROLE quokka_ad_executor_login PASSWORD '"+password+"'")
        async def make_pool(user):
            pool=await asyncpg.create_pool(user=user,min_size=0,max_size=4,**options)
            pools.append(pool)
            return pool
        owner_pool=await make_pool('quokka_owner_api_login')
        executor_pool=await make_pool('quokka_ad_executor_login')
        repo=ExecutionRepository(executor_pool)
        await rejects(repo.claim_stage(),'EXECUTOR_NOT_CONFIGURED')
        await admin.execute('INSERT INTO ad_execution.control(id,max_active,max_pending) VALUES(true,2,100)')
        await admin.execute('INSERT INTO ad_execution.engines(version,package_sha256,approved) VALUES($1,$2,true)',PLAN.engine.version,SHA)
        # Only this new temporary DB's synthetic source fixtures are prepared.
        await admin.execute("UPDATE public.menus SET name='Synthetic menu',is_sold_out=false WHERE store_id=$1",owner_checks.STORE)
        await admin.execute("UPDATE public.business_sessions SET place_name='Synthetic square' WHERE id=$1",UUID(owner_checks.SESSION))
        owner=OwnerRepository(OwnerDatabase(owner_pool),ad_input_preflight=prepare_input)
        source=uuid4()
        async def job(label):
            item,_=await owner.submit(owner_checks.A,owner_checks.STORE,'revision-test-'+label,owner_checks.VALUES)
            return UUID(item.id)
        async def enqueue(identity,revision=0,request=None,plan=PLAN):
            return await repo.enqueue(owner_checks.STORE,identity,source,SHA,BUDGET,request or uuid4(),
                                      plan=plan,expected_revision=revision)
        async def drain(worker):
            for _ in range(16):
                if not await worker.run_once(): return
            raise AssertionError('Unexpected unbounded worker activity')
        async def isolate(identity):
            # Test-only separation of fault scenarios. No production reset command exists.
            await admin.execute("UPDATE ad_execution.workflows SET state='held',lease_token=NULL WHERE job_id=$1",identity)
            await admin.execute("UPDATE ad_execution.attempts SET state='held',retry_safe=false,lease_token=NULL WHERE job_id=$1 AND state<>'stored'",identity)

        producer=Producer(); objects={}; requests=[]
        async def credentials(key,remaining):
            return WriteCredentials(key,'SYNTHETIC_ACCESS','SYNTHETIC_SECRET','SYNTHETIC_SESSION',
                                    datetime.now(timezone.utc)+timedelta(minutes=5))
        async def r2(request):
            requests.append(request.method)
            if request.method=='PUT':
                assert request.headers['if-none-match']=='*'
                if request.url.path in objects: return httpx.Response(412)
                objects[request.url.path]=(request.content,request.headers['content-type'])
                raise httpx.ReadError('synthetic lost PUT reply',request=request)
            content=objects.get(request.url.path)
            return httpx.Response(404) if content is None else httpx.Response(200,content=content[0],headers={'content-type':content[1]})
        async with R2PrivateStore('https://'+'a'*32+'.r2.cloudflarestorage.com','private-test',credentials,
                max_bytes=1024,transport=httpx.MockTransport(r2)) as storage:
            worker=ExecutionWorker(repo,producer,storage)
            identity=await job('initial')
            key=uuid4()
            assert await enqueue(identity,request=key)==1
            assert await enqueue(identity,request=key)==1
            await rejects(repo.enqueue(owner_checks.STORE,identity,source,'a'*64,BUDGET,key,plan=PLAN),'IDEMPOTENCY_CONFLICT')
            bad=WorkflowPlan(EnginePin('unapproved','b'*64),15,10,20)
            await rejects(enqueue(await job('unapproved'),plan=bad),'ENGINE_NOT_APPROVED')
            assert await repo.claim() is None  # no channel work before Brief + one Image submission
            pair=await asyncio.gather(repo.claim_stage(),repo.claim_stage())
            first=next(v for v in pair if v)
            assert sum(v is not None for v in pair)==1 and first.stage=='brief'
            await worker._stage(first)
            saved=await repo.workflow_status(identity,1)
            assert json.loads(saved['brief_response'])==BRIEF_RESPONSE
            assert await worker.run_once()  # exactly one common Image POST
            pair=await asyncio.gather(repo.claim(),repo.claim())
            assert all(pair) and {v.binding.channel for v in pair}=={'sns','landing'}
            assert pair[0].binding.image_job_id==pair[1].binding.image_job_id
            await asyncio.gather(*(worker._execute(v,reconcile=False) for v in pair))
            head,_=await repo.status(identity)
            assert head['confirmed_revision'] is None  # two stored images are insufficient
            assert await worker.run_once()  # one Post
            head,rows=await repo.status(identity)
            assert head['confirmed_revision']==1 and {r['state'] for r in rows}=={'stored'}
            assert [x[0] for x in producer.calls].count('brief')==1
            assert [x[0] for x in producer.calls].count('image')==1
            assert [x[0] for x in producer.calls].count('post')==1
            assert requests.count('PUT')==2 and requests.count('GET')==4
            print('PASS: migrations rollback, approved pin, one concurrent Brief/Image, shared Image ID, text required for confirmation, authenticated GET receipts',flush=True)

            # Landing retry shares saved Brief/Post and the same Image job.
            await enqueue(identity,1)
            producer.outcomes[(identity,2,'landing',1)]='failed'
            await drain(worker)
            head,rows=await repo.status(identity)
            assert head['confirmed_revision']==1
            wf=await repo.workflow_status(identity,2)
            saved_post=wf['post_response']; saved_image=wf['image_job_id']
            assert saved_post is not None
            post_count=len([x for x in producer.calls if x[0]=='post'])
            retry_key=uuid4()
            assert await repo.retry(identity,2,'landing',1,retry_key)==2
            assert await repo.retry(identity,2,'landing',1,retry_key)==2
            await drain(worker)
            head,rows=await repo.status(identity)
            assert head['confirmed_revision']==2
            wf=await repo.workflow_status(identity,2)
            assert wf['post_response']==saved_post and wf['image_job_id']==saved_image
            assert len([x for x in producer.calls if x[0]=='post'])==post_count
            assert len([x for x in producer.calls if x[0]=='channel_retry'])==1
            view=await repo.owner_status(owner_checks.C,owner_checks.STORE,identity)
            assert view['admission_state']=='accepted' and view['admission_version']==0
            assert view['state']=='stored' and view['confirmed_result']['revision']==2
            assert all(key not in json.dumps(view) for key in ('dispatch_id','lease_token','object_key','image_read','brief_response'))
            await rejects(repo.owner_status(owner_checks.B,owner_checks.STORE,identity),'JOB_NOT_AUTHORIZED')
            print('PASS: failed-channel-only retry has stable idempotency, preserves saved copy and successful SNS without another Image job',flush=True)

            recoverable=await job('existing-r2-recovery')
            await enqueue(recoverable)
            await worker.run_once(); await worker.run_once()
            active=await repo.claim()
            terminal=producer.result(active.binding)
            extra_name='sns_base_art' if active.binding.channel=='sns' else 'landing_result'
            extra=Artifact(extra_name,'image/jpeg',len(BODY),SHA)
            terminal=replace(terminal,artifacts=(*terminal.artifacts,extra))
            await repo.observe(active,terminal)
            await repo.uncertain(active)
            await admin.execute('UPDATE ad_execution.runs SET deadline=clock_timestamp() WHERE job_id=$1',recoverable)
            storage_worker=ExecutionWorker(repo,None,storage)
            keys=['/private-test/'+a.object_key(active.binding) for a in terminal.artifacts]
            objects[keys[0]]=(BODY,'image/jpeg')
            start=len(requests)
            await rejects(storage_worker.reconcile(active.binding.dispatch_id,storage_only=True),'STORAGE_NOT_OBSERVED')
            head,rows=await repo.status(recoverable)
            incomplete=next(r for r in rows if r['dispatch_id']==active.binding.dispatch_id)
            assert head['confirmed_revision'] is None and incomplete['state']=='unknown'
            assert incomplete['storage_receipt'] is None and requests[start:]==['GET','GET']
            objects[keys[1]]=(BODY,'image/jpeg')
            assert await storage_worker.reconcile(active.binding.dispatch_id,storage_only=True)
            head,rows=await repo.status(recoverable)
            recovered=next(r for r in rows if r['dispatch_id']==active.binding.dispatch_id)
            assert head['confirmed_revision'] is None and recovered['state']=='stored'
            assert [r['sha256'] for r in json.loads(recovered['storage_receipt'])]==[SHA,SHA]
            assert requests[start:]==['GET','GET','GET','GET']
            await isolate(recoverable)
            print('PASS: persisted manifest recovers an expired dispatch via R2 GET only; a missing object leaves no receipt',flush=True)

            # A confirmed generation with corrupt stored bytes must not occupy the
            # only global slot forever. Another store still gets execution rights.
            await admin.execute('UPDATE ad_execution.control SET max_active=1')
            corrupt=await job('corrupt-object'); await enqueue(corrupt)
            await worker.run_once(); await worker.run_once()
            active=await repo.claim()
            terminal=producer.result(active.binding)
            await repo.observe(active,terminal)
            await repo.uncertain(active)  # restart after the terminal manifest committed
            artifact=terminal.artifacts[0]
            path='/private-test/'+artifact.object_key(active.binding)
            objects[path]=(b'X'*len(BODY),'image/jpeg')
            puts=requests.count('PUT')
            calls=len(producer.calls)
            await storage_worker.reconcile(active.binding.dispatch_id,storage_only=True)
            row=next(r for r in (await repo.status(corrupt))[1] if r['dispatch_id']==active.binding.dispatch_id)
            assert row['state']=='held' and row['hold_reason']=='ARTIFACT_INTEGRITY_MISMATCH'
            assert row['lease_token'] is None and row['lease_until'] is None
            assert json.loads(row['observation'])['outcome']=='rendered' and row['storage_receipt'] is None
            assert requests.count('PUT')==puts and objects[path]==(b'X'*len(BODY),'image/jpeg')
            assert len(producer.calls)==calls  # saved manifest: no lookup or regeneration
            view=await repo.owner_status(owner_checks.A,owner_checks.STORE,corrupt)
            assert view['state']=='held'
            assert next(c for c in view['channels'] if c['channel']==active.binding.channel)['reason_code']=='ARTIFACT_INTEGRITY_MISMATCH'
            await rejects(repo.retry(corrupt,1,active.binding.channel,1,uuid4()),'RETRY_NOT_CONFIRMED_SAFE')

            # Synthetic private source belonging to B, created only in this local DB.
            menu_b,session_b=uuid4(),uuid4()
            await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Other menu',1000,true)",menu_b,owner_checks.OTHER)
            await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) "
                "SELECT $1,$2,start_at,end_at,'confirmed','Other square' FROM public.business_sessions WHERE id=$3",
                session_b,owner_checks.OTHER,UUID(owner_checks.SESSION))
            values_b=owner_checks.JobCreate(menu_ids=[str(menu_b)],featured_menu_id=str(menu_b),session_id=str(session_b))
            item,_=await owner.submit(owner_checks.B,owner_checks.OTHER,'other-store-after-integrity',values_b)
            other=UUID(item.id)
            await repo.enqueue(owner_checks.OTHER,other,uuid4(),SHA,BUDGET,uuid4(),plan=PLAN)
            next_stage=await repo.claim_stage()
            assert next_stage.binding.store_id==owner_checks.OTHER and next_stage.binding.job_id==other
            await worker._stage(next_stage)
            await isolate(other); await isolate(corrupt)

            # Conversely, no terminal generation evidence: unknown retains capacity.
            uncertain=await job('unknown-slot'); await enqueue(uncertain)
            await worker.run_once(); await worker.run_once()
            active=await repo.claim()
            await rejects(repo.hold(active,reason='ARTIFACT_INTEGRITY_MISMATCH'),'TERMINAL_RESULT_REQUIRED')
            await repo.uncertain(active)
            waiting=await job('waiting-after-unknown'); await enqueue(waiting)
            assert await repo.claim_stage() is None and await repo.claim() is None
            await isolate(uncertain); await isolate(waiting)

            # Known Post input rejection releases its lease without another paid call.
            ineligible=await job('post-ineligible'); await enqueue(ineligible)
            await worker.run_once(); await worker.run_once()
            await worker.run_once()  # SNS stored; shared Post can now be claimed
            stage=await repo.claim_stage()
            assert stage.stage=='post' and stage.binding.job_id==ineligible
            original_binding,original_artifact=stage.post_image
            # Boundary fixture: no large bytes or forged completion are submitted.
            stage=replace(stage,post_image=(original_binding,replace(original_artifact,byte_length=5*1024*1024+1)))
            calls=len(producer.calls)
            await worker._stage(stage)
            wf=await repo.workflow_status(ineligible,1)
            assert wf['state']=='held' and wf['hold_reason']=='POST_IMAGE_NOT_ELIGIBLE'
            assert wf['lease_token'] is None and wf['lease_until'] is None and wf['post_response'] is None
            assert len(producer.calls)==calls
            assert (await repo.owner_status(owner_checks.A,owner_checks.STORE,ineligible))['reason_code']=='POST_IMAGE_NOT_ELIGIBLE'
            await isolate(ineligible)
            await admin.execute('UPDATE ad_execution.control SET max_active=2')
            print('PASS: corrupt R2 object held without overwrite/re-render, max_active=1 admits another store, unknown retains slot, ineligible Post holds without model call; reason migration rollback and owner projection',flush=True)

            # Default registry change does not change an existing pinned engine.
            await admin.execute('INSERT INTO ad_execution.engines(version,package_sha256,approved) VALUES($1,$2,true)','X-025','b'*64)
            await rejects(enqueue(identity,2,plan=WorkflowPlan(EnginePin('X-025','b'*64),15,10,20)),'PINNED_ENGINE_CONFLICT')
            await enqueue(identity,2)
            producer.post_issues=True
            await drain(worker)
            assert (await repo.status(identity))[0]['confirmed_revision']==2
            wf=await repo.workflow_status(identity,3)
            assert wf['state']=='held' and json.loads(wf['post_response'])['issues']
            view=await repo.owner_status(owner_checks.A,owner_checks.STORE,identity)
            assert view['state']=='held' and view['confirmed_result']['revision']==2
            producer.post_issues=False
            print('PASS: engine package remains pinned; held Post and image facts never replace previous confirmed revision',flush=True)

            lost_image=await job('image-loss'); await enqueue(lost_image)
            await worker.run_once()
            producer.loss='image'
            await rejects(worker.run_once(),'EXECUTION_NEEDS_RECONCILIATION')
            submitted=(await repo.workflow_status(lost_image,1))['image_job_id']
            producer.loss=None
            # A new repository/pool simulates process restart.
            await executor_pool.close()
            executor_pool=await make_pool('quokka_ad_executor_login')
            repo=ExecutionRepository(executor_pool); worker=ExecutionWorker(repo,producer,storage)
            await worker.reconcile_image(lost_image,1)
            assert (await repo.workflow_status(lost_image,1))['image_job_id']==submitted
            await drain(worker)
            assert len([x for x in producer.calls if x[0]=='image' and x[1]==lost_image])==1
            assert len([x for x in producer.calls if x[0]=='image_lookup' and x[1]==lost_image])==1
            assert (await repo.status(lost_image))[0]['confirmed_revision']==1
            print('PASS: lost Image submission reply and restart use the same remote ID lookup, never another POST or Brief',flush=True)

            for phase in ('brief','post'):
                lost=await job('llm-loss-'+phase); await enqueue(lost)
                if phase=='post':
                    await worker.run_once(); await worker.run_once()
                    sns=await repo.claim()
                    assert sns.binding.channel=='sns'
                    await worker._execute(sns,reconcile=False)
                producer.loss=phase
                await rejects(worker.run_once(),'EXECUTION_NEEDS_RECONCILIATION')
                producer.loss=None
                wf=await repo.workflow_status(lost,1)
                assert wf['stage']==phase and wf['state']=='unknown'
                view=await repo.owner_status(owner_checks.A,owner_checks.STORE,lost)
                assert view['state']=='unknown' and view['reason_code']=='RESULT_CONFIRMATION_PENDING'
                await rejects(repo.reconcile_image_stage(lost,1),'STAGE_NOT_RECONCILABLE')
                assert await repo.claim_stage() is None
                assert len([x for x in producer.calls if x[0]==phase and x[1]==lost])==1
                assert (await repo.status(lost))[0]['confirmed_revision'] is None
                await isolate(lost)
            print('PASS: synchronous Brief/Post loss remains unknown with durable prior outputs and no fictitious lookup/automatic re-call',flush=True)

            stale=await job('stale'); await enqueue(stale)
            await worker.run_once(); await worker.run_once()
            previous=await repo.claim()
            await enqueue(stale,1)
            await worker._execute(previous,reconcile=False)
            head,rows=await repo.status(stale)
            assert head['current_revision']==2 and head['confirmed_revision'] is None
            assert next(r for r in rows if r['dispatch_id']==previous.binding.dispatch_id)['state']=='held'
            await isolate(stale)

            cancelled=await job('cancel'); await enqueue(cancelled)
            await worker.run_once(); await worker.run_once()
            active=await repo.claim()
            await repo.cancel(cancelled,1)
            await repo.uncertain(active)
            wrong=replace(active.binding,image_revision=active.binding.image_revision+1)
            check=await repo.reconcile_claim(active.binding.dispatch_id)
            await rejects(repo.observe(check,Observation(wrong,'cancelled',uuid4(),observed_at=datetime.now(timezone.utc))),'MISBOUND_OBSERVATION')
            await repo.uncertain(check)
            producer.outcomes[(cancelled,1,active.binding.channel,1)]='cancelled'
            await worker.reconcile(active.binding.dispatch_id)
            assert (await repo.status(cancelled))[0]['confirmed_revision'] is None
            assert next(r for r in (await repo.status(cancelled))[1] if r['dispatch_id']==active.binding.dispatch_id)['state']=='cancelled'
            await isolate(cancelled)
            print('PASS: late revision cannot promote; cancellation terminal evidence binds Image/revision/channel/attempt/dispatch and time',flush=True)

            unauthorized = await job('llm-auth-rejected')
            await enqueue(unauthorized)
            producer.loss = 'authentication'
            try:
                await rejects(worker.run_once(), 'LLM_AUTH_REJECTED')
            finally:
                producer.loss = None
            workflow = await repo.workflow_status(unauthorized, 1)
            assert workflow['state'] == 'held' and workflow['hold_reason'] is None
            assert workflow['lease_token'] is None and workflow['lease_until'] is None
            assert not await worker.run_once()
            assert sum(call[1] == unauthorized for call in producer.calls) == 1
            await isolate(unauthorized)
            print('PASS: LLM authentication rejection holds the revision without consuming a retry', flush=True)

            expired=await job('lease'); await enqueue(expired)
            stage=await repo.claim_stage()
            await admin.execute("UPDATE ad_execution.workflows SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=$1",expired)
            assert await repo.claim_stage() is None
            await rejects(repo.finish_stage(stage,producer.stage_result(stage,BRIEF_RESPONSE)),'STALE_STAGE_LEASE')
            assert (await repo.workflow_status(expired,1))['state']=='unknown'
            await isolate(expired)

            deadline_job=await job('post-reserve'); await enqueue(deadline_job)
            await worker.run_once(); await worker.run_once()
            await admin.execute("UPDATE ad_execution.runs SET deadline=clock_timestamp()+interval '10 seconds' WHERE job_id=$1",deadline_job)
            # Post's 20s reservation prevents Image/channel work consuming the final budget.
            assert await repo.claim() is None
            await isolate(deadline_job)
            print('PASS: stage expiry never requeues a model call; channel budgets reserve time for revision-wide Post',flush=True)

            blocked=await job('pin-withdrawn-after-claim'); await enqueue(blocked)
            claimed=await repo.claim_stage()
            calls=len(producer.calls)
            await admin.execute('UPDATE ad_execution.engines SET approved=false WHERE version=$1',PLAN.engine.version)
            await worker._stage(claimed)
            assert len(producer.calls)==calls and (await repo.workflow_status(blocked,1))['state']=='held'
            await admin.execute('UPDATE ad_execution.engines SET approved=true WHERE version=$1',PLAN.engine.version)
            await isolate(blocked)

            # Oversized text is now rejected by the API schema, before the
            # repository can run. Keep both schema boundaries explicit.
            boundary_values=owner_checks.JobCreate(**{
                **owner_checks.VALUES.model_dump(),'mood':'x'*20,'promotion':'x'*100})
            assert len(boundary_values.mood)==20 and len(boundary_values.promotion)==100
            for field,maximum in (('mood',20),('promotion',100)):
                try:
                    owner_checks.JobCreate(**{
                        **owner_checks.VALUES.model_dump(),field:'x'*(maximum+1)})
                except ValidationError as error:
                    assert [(e['loc'],e['type']) for e in error.errors()]==[
                        ((field,),'string_too_long')]
                else:
                    raise AssertionError('Oversized advertisement text was accepted')

            # Independently exercise the real preflight hook before INSERT/202:
            # this synthetic price is valid in the DB but exceeds the LLM limit.
            menu_id=UUID(owner_checks.MENU)
            old_price=await admin.fetchval('SELECT price FROM public.menus WHERE id=$1',menu_id)
            try:
                await admin.execute('UPDATE public.menus SET price=1000001 WHERE id=$1',menu_id)
                await owner_checks.missing(owner.submit(owner_checks.A,owner_checks.STORE,
                    'revision-preflight-invalid',boundary_values),'INVALID_SELECTION')
                assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM public.ad_jobs WHERE idempotency_key='revision-preflight-invalid')")
            finally:
                await admin.execute('UPDATE public.menus SET price=$2 WHERE id=$1',menu_id,old_price)
            print('PASS: mood/promotion schema boundaries and DB-valid/LLM-invalid price rejected before admission INSERT',flush=True)

            revoked=await job('revoked'); await enqueue(revoked)
            await admin.execute('UPDATE public.store_memberships SET revoked_at=now() WHERE store_id=$1 AND user_id=$2',owner_checks.STORE,owner_checks.A)
            assert await repo.claim_stage() is None and await repo.claim() is None
            await rejects(enqueue(identity,request=key),'JOB_NOT_AUTHORIZED')
            await rejects(repo.owner_status(owner_checks.A,owner_checks.STORE,identity),'JOB_NOT_AUTHORIZED')
            await admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1 AND user_id=$2',owner_checks.STORE,owner_checks.A)
            await isolate(revoked)

        async with repo.transaction() as c:
            for sql in ("UPDATE public.ad_jobs SET state='failed'","DELETE FROM ad_execution.events",
                        "DELETE FROM ad_execution.workflow_events","UPDATE ad_execution.engines SET approved=true",
                        "UPDATE ad_execution.workflows SET engine_version='X-025'","SELECT * FROM auth.users"):
                await owner_checks.denied(c,sql)
        await owner_checks.denied(admin,'DELETE FROM ad_execution.workflow_events',error_type=asyncpg.RaiseError)
        await owner_checks.denied(admin,"UPDATE ad_execution.workflows SET brief_response='{}' WHERE brief_response IS NOT NULL",error_type=asyncpg.RaiseError)
        for role,is_worker in (('quokka_owner_api_login',False),('quokka_ad_job_worker_login',True)):
            pool=await make_pool(role)
            async with OwnerDatabase(pool,worker=is_worker).transaction(None if is_worker else owner_checks.A) as c:
                await owner_checks.denied(c,'SELECT job_id FROM ad_execution.workflows')
        await admin.execute('GRANT USAGE ON SCHEMA auth TO quokka_ad_executor; GRANT SELECT ON auth.users TO quokka_ad_executor')
        await rejects(repo.claim_stage(),'EXECUTOR_UNAVAILABLE')
        await admin.execute('REVOKE SELECT ON auth.users FROM quokka_ad_executor; REVOKE USAGE ON SCHEMA auth FROM quokka_ad_executor')
        await repo.status(identity)
        print('PASS: preflight before INSERT, post-claim engine withdrawal, safe owner DTO/isolation, membership revocation, immutable LLM/engine/history and privilege drift',flush=True)
    finally:
        for pool in pools:
            await pool.close()
        await admin.close()


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
