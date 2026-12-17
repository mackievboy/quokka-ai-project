"""Fresh localhost TLS DB, real restricted accounts; all AI/Image/R2 are mocks."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
import json
import ssl
from uuid import UUID,uuid4

import asyncpg
import httpx
import test_ad_execution_postgres as execution

from app.core.owner_database import OwnerDatabase
from app.core.owner_result_database import OwnerResultDatabase
from app.services.ad_jobs_sql import OwnerRepository
from app.services.ad_execution import Artifact,Budgets,ExecutionError,Observation,StageResult,WorkflowPlan
from app.services.ad_execution_sql import ExecutionRepository,revision_binding
from app.services.ad_result_read_sql import OwnerResultRepository
from app.services.execution_producer import PreparedExecution
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_producer import V6ImageBridge,assemble_worker
from app.services.llm_ad_stages import LLMAdStages,SNSPostImage
from app.services.v6z6_validation import CurrentInputChanged,SNSReceiptRejected
from app.services.v6z6_current_input import SQLCurrentInputReader
from app.services.storage import R2PrivateStore,WriteCredentials
from app.services.service_http import ServiceHTTP
from test_llm_ad_stages import BRIEF,POST,FakeRules
from test_service_adapters import PHOTO,FINAL,settings,credential

launcher=execution.launcher
owner=execution.owner_checks


async def run(port,password,certificate):
    # Prove the complete existing legacy execution suite before upgrading.
    await execution.run(port,password,certificate)
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,
                 ssl=ssl.create_default_context(cafile=str(certificate)))
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    try:
        assert port!=5432
        # All rows in this newly created local cluster are synthetic regression data.
        await admin.execute("UPDATE ad_execution.workflows SET state='held',lease_token=NULL,lease_until=NULL")
        await admin.execute("UPDATE ad_execution.attempts SET state='held',retry_safe=false,lease_token=NULL,lease_until=NULL WHERE state<>'stored'")
        await admin.execute('UPDATE ad_execution.control SET max_active=2,max_pending=100')
        await admin.execute('UPDATE ad_execution.engines SET approved=true WHERE version=$1',execution.PLAN.engine.version)
        async def pool(user):
            result=await asyncpg.create_pool(user=user,min_size=0,max_size=3,command_timeout=10,**options)
            pools.append(result)
            return result
        ep=await pool('quokka_ad_executor_login'); op=await pool('quokka_owner_api_login')
        repo=V6ExecutionRepository(ep,db_timeout=10); legacy=ExecutionRepository(ep,db_timeout=10)
        owner_repo=OwnerRepository(OwnerDatabase(op))
        async def job(label):
            item,_=await owner_repo.submit(owner.A,owner.STORE,'v6-'+label+'-'+str(uuid4()),owner.VALUES)
            return UUID(item.id)
        budgets=Budgets(900,300,120,1)
        plan=WorkflowPlan(execution.PLAN.engine,90,60,200)
        photo_sha=hashlib.sha256(PHOTO).hexdigest()
        async def enqueue(identity,repository=repo,key=None):
            return await repository.enqueue(owner.STORE,identity,uuid4(),photo_sha,budgets,key or uuid4(),
                                            plan=plan,image_job_id=uuid4())
        pending=await job('missing-migration')
        # Match the current RC2 catalog before applying the new append-only store.
        await admin.execute((launcher.ROOT/'supabase/migrations/202612110004_image_runtime_candidate.sql').read_text(encoding='utf-8'))
        await execution.rejects(enqueue(pending),'V6_RESULT_STORE_REQUIRED')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM ad_execution.runs WHERE job_id=$1)',pending)
        migration=(launcher.ROOT/'supabase/migrations/202612160001_v6z6_llm_stage_results_candidate.sql').read_text(encoding='utf-8')
        try:await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:await admin.execute('ROLLBACK')
        else:raise AssertionError('Migration rollback not exercised')
        assert await admin.fetchval("SELECT to_regclass('ad_execution.llm_stage_results')") is None
        await admin.execute(migration)
        await admin.execute((launcher.ROOT/'supabase/migrations/202612100004_ad_owner_result_reader.sql').read_text(encoding='utf-8'))
        await admin.execute("ALTER ROLE quokka_ad_result_reader_login PASSWORD '"+password+"'")
        rp=await pool('quokka_ad_result_reader_login')
        reader=OwnerResultRepository(OwnerResultDatabase(rp))

        old_job=await job('legacy-isolation'); identity=await job('full'); other=await job('different-v6-target')
        await enqueue(old_job,legacy);await enqueue(other);await enqueue(identity)
        old_claim=await legacy.claim_stage()
        scoped=V6ExecutionRepository(ep,db_timeout=10,target_binding=revision_binding(await repo.workflow_status(identity,1)))
        dispatches = await admin.fetch(
            'SELECT channel,dispatch_id FROM ad_execution.attempts WHERE job_id=$1 AND revision=1 AND attempt=1',
            identity)
        assert await scoped.initial_storage_dispatches() == {row['channel']: row['dispatch_id'] for row in dispatches}
        stale_scope = replace(scoped.target_binding, snapshot_sha256='0'*64)
        await execution.rejects(V6ExecutionRepository(ep, target_binding=stale_scope).initial_storage_dispatches(),
                                'R2_JOB_SCOPE_UNAVAILABLE')
        value=await scoped.claim_stage()
        assert old_claim.binding.job_id==old_job and value.binding.job_id==identity
        assert (await repo.workflow_status(other,1))['state']=='queued'
        assert await scoped.claim_stage() is None  # the other v6 job is not an alternate candidate
        await admin.execute("UPDATE ad_execution.workflows SET state='held' WHERE job_id=$1",other)
        await admin.execute("UPDATE ad_execution.attempts SET state='held' WHERE job_id=$1",other)
        assert value.prepared_input.keys()=={'store','today'}
        await legacy.hold_stage(old_claim,None)
        assert await legacy.claim_stage() is None and await legacy.claim() is None
        print('PASS: existing RC2 pin catalog upgrade, migration rollback/missing-store gate, legacy/v6 isolation and exact one-job claim',flush=True)

        requests=[]; image_calls=[]; token_calls=[]; replies={'brief':deepcopy(BRIEF),'post':deepcopy(POST)}
        replies['post']['issues']=[dict(field='post',code='LENGTH',message='synthetic style warning')]
        replies['brief']['meta']['future']['large']=1e20
        replies['post']['meta'][0]['future']['large']=1e20
        loss={'stage':None}
        rules=FakeRules(); objects={}; r2_calls=[]
        async def llm_transport(request):
            requests.append((request.url.path,json.loads(request.content)))
            if loss['stage']==request.url.path[1:]:
                raise httpx.ReadTimeout('synthetic response loss',request=request)
            return httpx.Response(200,json=replies[request.url.path[1:]])
        async def token(stage,remaining):
            token_calls.append(stage)
            return credential()
        async def resolve(binding,*,purpose,remaining):
            raw=await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1',binding.job_id)
            return PreparedExecution(dict(id=str(binding.job_id),store_id=str(binding.store_id),input_snapshot=json.loads(raw)),
                dict(id=str(binding.source_asset_id),store_id=str(binding.store_id),sha256=photo_sha,byte_length=len(PHOTO)),PHOTO,True)
        async def submit(lease,brief,remaining):
            assert brief.response==replies['brief']
            image_calls.append(lease.binding.image_job_id)
            return StageResult(lease.binding,'image',lease.operation_id,{'accepted':True})
        async def channel(binding,remaining):
            artifact=Artifact('sns_final' if binding.channel=='sns' else 'landing_image','image/png',len(FINAL),hashlib.sha256(FINAL).hexdigest())
            return Observation(binding,'rendered',uuid4(),(artifact,))
        async def fetch(binding,artifact,remaining):return FINAL,'image/png'
        async def sns_image(binding,artifact,body,remaining):
            return SNSPostImage(binding,artifact,body,dict(sns_copy='actual synthetic engine copy',sns_concept='actual synthetic engine concept'))
        bridge=V6ImageBridge(submit,submit,channel,channel,fetch,sns_image,generation_ready=True)
        async def credentials(key,remaining):
            return WriteCredentials(key,'SYNTHETIC_ACCESS','SYNTHETIC_SECRET','SYNTHETIC_SESSION',datetime.now(timezone.utc)+timedelta(minutes=20))
        async def r2(request):
            r2_calls.append(request.method)
            if request.method=='PUT':
                assert request.headers['if-none-match']=='*'
                if request.url.path in objects:return httpx.Response(412)
                objects[request.url.path]=(request.content,request.headers['content-type'])
                return httpx.Response(200)
            content=objects.get(request.url.path)
            return httpx.Response(404) if content is None else httpx.Response(200,content=content[0],headers={'content-type':content[1]})
        async with ServiceHTTP(settings('https://llm.example.invalid',timeout_seconds=240),transport=httpx.MockTransport(llm_transport)) as http, R2PrivateStore(
                'https://'+'a'*32+'.r2.cloudflarestorage.com','private-test',credentials,max_bytes=1024,transport=httpx.MockTransport(r2)) as storage:
            adapter=LLMAdStages(http,rules.contracts(),credentials=token)
            worker=assemble_worker(repo,adapter,resolve,bridge,storage)
            # A workflow-write failure must roll back the provenance INSERT too.
            await admin.execute("CREATE FUNCTION public.fail_v6_test() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'synthetic failure'; END $$")
            await admin.execute('CREATE TRIGGER fail_v6_test BEFORE UPDATE ON ad_execution.workflows FOR EACH ROW EXECUTE FUNCTION public.fail_v6_test()')
            commit=await worker.producer.brief(value,10)
            await execution.rejects(repo.finish_stage(value,commit),'EXECUTOR_UNAVAILABLE')
            assert await admin.fetchval('SELECT count(*) FROM ad_execution.llm_stage_results WHERE job_id=$1',identity)==0
            assert await admin.fetchval('SELECT brief_response IS NULL FROM ad_execution.workflows WHERE job_id=$1',identity)
            await admin.execute('DROP TRIGGER fail_v6_test ON ad_execution.workflows')
            await admin.execute('DROP FUNCTION public.fail_v6_test()')
            await repo.finish_stage(value,commit)
            await execution.rejects(repo.finish_stage(value,commit),'STALE_STAGE_LEASE')
            # Rebuild repository/producer to prove saved Brief survives coordinator recreation.
            restarted=V6ExecutionRepository(ep,db_timeout=10,target_binding=value.binding)
            worker=assemble_worker(restarted,adapter,resolve,bridge,storage)
            assert await worker.run_once()  # new producer rehydrates saved Brief for Image bridge
            assert len(image_calls)==1
            assert await legacy.claim() is None  # legacy channel worker cannot claim v6 assets
            for _ in range(5):
                if not await worker.run_once():break
            else:raise AssertionError('Unbounded worker')
            head,rows=await repo.status(identity)
            assert head['confirmed_revision']==1 and {r['state'] for r in rows}=={'stored'}
            saved=await repo.workflow_status(identity,1)
            assert json.loads(saved['brief_response'])==replies['brief'] and json.loads(saved['post_response'])==replies['post']
            records=await admin.fetch('SELECT stage,record,response_body FROM ad_execution.llm_stage_results WHERE job_id=$1 ORDER BY stage',identity)
            assert len(records)==2 and all(json.loads(r['record'])['contracts_version']=='0.1.0' for r in records)
            assert json.loads(next(r['record'] for r in records if r['stage']=='post'))['decision']['warnings']==[['post','LENGTH']]
            assert all(hashlib.sha256(bytes(r['response_body'])).hexdigest()==json.loads(r['record'])['response_sha256'] for r in records)
            assert [r[0] for r in requests]==['/brief','/post']
            assert requests[1][1]['brief']==replies['brief']['brief'] and r2_calls.count('PUT')==2
            view=await reader.owner_status(owner.A,owner.STORE,identity)
            result=view['confirmed_result']
            assert result['instagram_caption']==POST['post'] and result['short_post']==POST['short_post']
            assert result['landing_intro']==POST['landing_intro'] and result['hashtags']==POST['hashtags']
            assert all(key not in json.dumps(view) for key in ('prepared_sha256','request_sha256','meta','brief_response','record'))
            await owner.missing(reader.owner_status(owner.B,owner.STORE,identity),'JOB_NOT_FOUND')
            print('PASS: atomic full Brief/Post + meta/decision/provenance, rehydration, two stored channels, confirmation and actual owner reader DTO/RLS',flush=True)

            worker=assemble_worker(repo,adapter,resolve,bridge,storage)

            # Held Brief is saved, and never reaches Image or Post.
            held=await job('held');await enqueue(held)
            replies['brief']={**deepcopy(BRIEF),'issues':[dict(field='product',code='FACT_UNCHECKED',message='synthetic') ]}
            previous_calls=len(image_calls)
            assert await worker.run_once()
            saved=await repo.workflow_status(held,1)
            assert saved['state']=='held' and json.loads(saved['brief_response'])==replies['brief']
            assert not await worker.run_once() and len(image_calls)==previous_calls
            assert await admin.fetchval('SELECT count(*) FROM ad_execution.llm_stage_results WHERE job_id=$1',held)==1
            assert (await reader.owner_status(owner.A,owner.STORE,held))['confirmed_result'] is None
            print('PASS: held Brief retains raw issues and blocks Image/Post without fabricated confirmation',flush=True)

            # A hard failure can have no model issues: save that decision and keep stored bytes.
            replies['brief']=deepcopy(BRIEF);replies['post']=deepcopy(POST);rules.limits_pass=False
            hard=await job('hard-failure');await enqueue(hard)
            for _ in range(6):
                if not await worker.run_once():break
            saved=await repo.workflow_status(hard,1)
            assert saved['state']=='held' and json.loads(saved['post_response'])==POST
            record=json.loads(await admin.fetchval("SELECT record FROM ad_execution.llm_stage_results WHERE job_id=$1 AND stage='post'",hard))
            assert record['decision']['required_checks_passed'] is False and record['decision']['holds']==[]
            _,channels=await repo.status(hard)
            assert any(row['channel']=='sns' and row['state']=='stored' for row in channels)
            assert (await reader.owner_status(owner.A,owner.STORE,hard))['confirmed_result'] is None
            print('PASS: hard Post failure with empty issues is durably held; stored SNS bytes remain and result is unconfirmed',flush=True)

            rules.limits_pass=True
            await admin.execute('UPDATE ad_execution.control SET max_active=1')
            rejected=await job('local-input-rejected');await enqueue(rejected)
            next_job=await job('after-local-rejection');await enqueue(next_job)
            previous_requests,previous_tokens,previous_images=len(requests),len(token_calls),len(image_calls)
            original_contracts=adapter.contracts
            adapter.contracts=replace(original_contracts,validate_request=lambda *args:False)
            assert await worker.run_once()
            saved=await repo.workflow_status(rejected,1)
            assert saved['state']=='held' and saved['stage']=='brief' and saved['lease_token'] is None
            assert saved['brief_response'] is None and not saved['image_submitted']
            assert (len(requests),len(token_calls),len(image_calls))==(previous_requests,previous_tokens,previous_images)
            async with repo.transaction() as c:assert await repo._active(c)==0
            assert await admin.fetchval('SELECT count(*) FROM ad_execution.llm_stage_results WHERE job_id=$1',rejected)==0
            adapter.contracts=original_contracts
            assert await worker.run_once()
            assert (await repo.workflow_status(next_job,1))['stage']=='image'
            assert len(requests)==previous_requests+1
            next_image=await repo.claim_stage()
            assert next_image.binding.job_id==next_job
            await repo.hold_stage(next_image,None)
            print('PASS: known pre-send Brief rejection is held without auth/HTTP/Image, releases max_active=1 and admits the next valid job',flush=True)

            # Current input is read from this synthetic local fixture only; no
            # new production source grants or shared DB policy are introduced.
            price_job=await job('current-price-changed');await enqueue(price_job)
            snapshot=json.loads(await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1',price_job))
            menu=next(m for m in snapshot['menus'] if m['id']==snapshot['featured_menu_id'])
            menu_id=UUID(menu['id'])
            original_price=await admin.fetchval('SELECT price FROM public.menus WHERE id=$1',menu_id)
            await admin.execute('UPDATE public.menus SET price=$2 WHERE id=$1',menu_id,(original_price or 0)+1)
            # An isolated admin pool exercises the real SQL shape. Production
            # still requires a separately approved, restricted read login.
            local_read_pool=await pool('postgres')
            current_reader=SQLCurrentInputReader(local_read_pool,
                revision_binding(await repo.workflow_status(price_job,1)),snapshot)
            observed=await current_reader(current_reader.binding,purpose='generate',remaining=3)
            assert observed['today']['featured']['price']!=(menu['price'])
            async def current_source(binding,*,purpose,remaining):
                source=await resolve(binding,purpose=purpose,remaining=remaining)
                actual=await admin.fetchval('SELECT price FROM public.menus WHERE id=$1 AND store_id=$2',menu_id,binding.store_id)
                if purpose=='generate' and actual!=menu['price']:raise CurrentInputChanged()
                return source
            price_worker=assemble_worker(repo,adapter,current_source,bridge,storage)
            previous_requests,previous_tokens,previous_images=len(requests),len(token_calls),len(image_calls)
            try:assert await price_worker.run_once()
            finally:await admin.execute('UPDATE public.menus SET price=$2 WHERE id=$1',menu_id,original_price)
            saved=await repo.workflow_status(price_job,1)
            assert saved['state']=='held' and saved['lease_token'] is None and not saved['image_submitted']
            assert (len(requests),len(token_calls),len(image_calls))==(previous_requests,previous_tokens,previous_images)
            async with repo.transaction() as c:assert await repo._active(c)==0
            print('PASS: completed current-price read rejects before generation, holds the same revision and releases only its local workflow slot',flush=True)

            facts_job=await job('approved-facts-description')
            facts_text='Round food on a griddle. Visible surface and edges.'
            facts_source,facts_image,facts_key=uuid4(),uuid4(),uuid4()
            facts_kwargs=dict(plan=plan,image_job_id=facts_image,featured_description=facts_text)
            assert await repo.enqueue(owner.STORE,facts_job,facts_source,photo_sha,
                                      budgets,facts_key,**facts_kwargs)==1
            assert await repo.enqueue(owner.STORE,facts_job,facts_source,photo_sha,
                                      budgets,facts_key,**facts_kwargs)==1
            await execution.rejects(repo.enqueue(owner.STORE,facts_job,facts_source,photo_sha,
                budgets,facts_key,**(facts_kwargs|dict(featured_description='Changed facts'))),
                'IDEMPOTENCY_CONFLICT')
            row=await repo.workflow_status(facts_job,1)
            facts_binding=revision_binding(row)
            facts_lease=await repo.claim_stage(trial_binding=facts_binding)
            assert facts_lease.prepared_input['today']['featured']['description']==facts_text
            async def facts_resolve(binding,*,purpose,remaining):
                source=await resolve(binding,purpose=purpose,remaining=remaining)
                return replace(source,submission=dict(
                    prepared=facts_lease.prepared_input,job=dict(facts=facts_text)))
            facts_worker=assemble_worker(repo,adapter,facts_resolve,bridge,storage)
            commit=await facts_worker.producer.brief(facts_lease,10)
            assert requests[-1][1]['today']['featured']['description']==facts_text
            await repo.finish_stage(facts_lease,commit)
            image_lease=await repo.claim_stage(trial_binding=facts_binding)
            saved=await repo.saved_result(image_lease,'brief')
            assert saved.prepared_sha256==commit.result.prepared_sha256
            assert saved.request_sha256==commit.result.request_sha256
            assert saved.body==commit.result.body
            await repo.hold_stage(image_lease,None)
            await admin.execute("UPDATE ad_execution.attempts SET state='held' WHERE job_id=$1",facts_job)
            print('PASS: approved facts persist in prepared input, registration idempotency, actual mock Brief payload and saved-body provenance',flush=True)

            receipt_job=await job('receipt-rejected');await enqueue(receipt_job)
            assert await worker.run_once()  # Brief
            assert await worker.run_once()  # Image
            assert await worker.run_once()  # SNS storage; Post claimable
            before_objects=deepcopy(objects)
            before_requests,before_tokens=len(requests),len(token_calls)
            async def reject_receipt(*args):raise SNSReceiptRejected()
            receipt_worker=assemble_worker(repo,adapter,resolve,
                replace(bridge,sns_image=reject_receipt),storage,require_receipt=True)
            assert await receipt_worker.run_once()
            saved=await repo.workflow_status(receipt_job,1)
            assert saved['state']=='held' and saved['stage']=='post' and saved['lease_token'] is None
            assert saved['post_response'] is None and json.loads(saved['brief_response'])==BRIEF
            assert objects==before_objects and (len(requests),len(token_calls))==(before_requests,before_tokens)
            async with repo.transaction() as c:assert await repo._active(c)==0
            assert await admin.fetchval('SELECT count(*) FROM ad_execution.llm_stage_results WHERE job_id=$1',receipt_job)==1
            _,stored=await repo.status(receipt_job)
            assert any(r['channel']=='sns' and r['state']=='stored' for r in stored)
            assert (await reader.owner_status(owner.A,owner.STORE,receipt_job))['confirmed_result'] is None
            next_after_receipt=await job('after-receipt-rejection');await enqueue(next_after_receipt)
            assert await worker.run_once()
            assert (await repo.workflow_status(next_after_receipt,1))['stage']=='image'
            next_image=await repo.claim_stage()
            assert next_image.binding.job_id==next_after_receipt
            await repo.hold_stage(next_image,None)
            print('PASS: typed SNS receipt rejection holds Post without HTTP, preserves Brief/SNS/R2, releases slot and admits next job',flush=True)

            lost=await job('lost-post');await enqueue(lost)
            assert await worker.run_once()  # Brief
            assert await worker.run_once()  # Image
            assert await worker.run_once()  # SNS stored; Post is now claimable
            loss['stage']='post'
            previous_posts=sum(path=='/post' for path,_ in requests)
            await execution.rejects(worker.run_once(),'EXECUTION_NEEDS_RECONCILIATION')
            saved=await repo.workflow_status(lost,1)
            assert saved['stage']=='post' and saved['state']=='unknown' and saved['post_response'] is None
            assert json.loads(saved['brief_response'])==BRIEF
            blocked=await job('queued-after-unknown');await enqueue(blocked)
            assert await repo.claim_stage() is None
            assert (await repo.workflow_status(blocked,1))['stage']=='brief'
            assert (await repo.workflow_status(blocked,1))['state']=='queued'
            async with repo.transaction() as c:assert await repo._active(c)==1
            assert sum(path=='/post' for path,_ in requests)==previous_posts+1
            assert await admin.fetchval('SELECT count(*) FROM ad_execution.llm_stage_results WHERE job_id=$1',lost)==1
            assert (await reader.owner_status(owner.A,owner.STORE,lost))['confirmed_result'] is None
            print('PASS: real DB Post response loss stays unknown, retains max_active=1 slot, blocks the next queued job and never re-calls Post',flush=True)

        async with repo.transaction() as c:
            await owner.denied(c,'UPDATE ad_execution.llm_stage_results SET record=record WHERE job_id=$1',identity)
            await owner.denied(c,'DELETE FROM ad_execution.llm_stage_results WHERE job_id=$1',identity)
        await owner.denied(admin,'DELETE FROM ad_execution.llm_stage_results WHERE job_id=$1',identity,error_type=asyncpg.RaiseError)
        async with rp.acquire() as c:
            await owner.denied(c,'SELECT record FROM ad_execution.llm_stage_results')
            await owner.denied(c,'SELECT response_body FROM ad_execution.llm_stage_results')
        print('PASS: append-only result provenance and no owner-reader access to raw LLM records',flush=True)
    finally:
        for p in pools:await p.close()
        await admin.close()


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
