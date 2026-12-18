"""Fresh localhost TLS only. Real scoped approval INSERT and publisher checks; no Meta/R2."""
import asyncio
from datetime import datetime,timedelta,timezone
from dataclasses import replace
import json
import ssl
from types import SimpleNamespace
from uuid import UUID,uuid4,uuid5,NAMESPACE_URL

import asyncpg

import test_sns_publish_asset_db_postgres as assets
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.sns_caption_consent import CaptionConsentRepository,CaptionConsents,caption_digest
from app.services.sns_publish_asset_db import ApproverPublishAssetDatabase
from app.services.sns_publication import (PreparedPublication,PublicationItem,PublicationError,
    PublicationService,PublishReceipt,fingerprint)
from app.services.sns_publication_sql import PublicationRepository,audit_publisher
from app.services.sns_preparation import PreparationRepository,PreparationSpec,PreparationReply
from app.services.sns_auto_publish import AutoInstagram
from app.services.sns_approvals import audit_approver

launcher=assets.trace_checks.lifecycle.foundation.previous.launcher
ACCOUNT='17840000000000001'


async def rejected(operation,code=None):
    try: await operation
    except PublicationError as error:
        assert code is None or error.code==code,(error.code,code)
    else: raise AssertionError('Expected rejection')


async def run(port,password,certificate):
    await assets.run(port,password,certificate)
    checks=assets.trace_checks.lifecycle.foundation.previous.owner_checks
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,
        ssl=ssl.create_default_context(cafile=str(certificate)))
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    try:
        for name in ('202612100001_ad_execution_candidate.sql','202612100002_ad_revision_workflow.sql',
                     '202612100003_ad_execution_hold_reasons.sql','202612100004_ad_owner_result_reader.sql',
                     '202612110001_ad_owner_result_assets.sql'):
            await admin.execute((launcher.ROOT/'supabase/migrations'/name).read_text(encoding='utf-8'))
        sql=(launcher.ROOT/'supabase/migrations/202612180002_sns_caption_consent_candidate.sql').read_text(encoding='utf-8')
        try: await admin.execute(sql.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError: await admin.execute('ROLLBACK')
        else: raise AssertionError('Expected atomic rollback')
        assert await admin.fetchval("SELECT to_regclass('sns_publish.caption_consents')") is None
        await admin.execute(sql)
        approvers=await asyncpg.create_pool(user='quokka_sns_approver_login',min_size=0,max_size=3,**options)
        publishers=await asyncpg.create_pool(user='quokka_sns_publisher_login',min_size=0,max_size=2,**options)
        owners=await asyncpg.create_pool(user='quokka_owner_api_login',min_size=0,max_size=1,**options)
        pools.extend((approvers,publishers,owners))
        database=ApproverPublishAssetDatabase(approvers,caption_consents=True)
        consents=CaptionConsentRepository(database,ACCOUNT)
        publications=PublicationRepository(publishers,caption_consents=True)
        now=datetime.now(timezone.utc)
        store,menu,session,dispatch,asset=uuid4(),uuid4(),uuid4(),uuid4(),uuid4()
        await admin.execute("INSERT INTO public.regions(code,name,level,is_active) "
            "VALUES('fixture-region','합성 지역','sido',true)")
        await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'합성 매장','fixture-food')",store)
        await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',store,checks.A)
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'합성 메뉴',5000,true)",menu,store)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name,region_code) "
            "VALUES($1,$2,$3,$4,'confirmed','합성 광장','fixture-region')",session,store,now-timedelta(minutes=1),now+timedelta(hours=2))
        owner=OwnerRepository(OwnerDatabase(owners))
        job,_=await owner.submit(checks.A,store,'consent-'+str(uuid4()),
            JobCreate(menu_ids=[str(menu)],featured_menu_id=str(menu),session_id=str(session)))
        job_id=UUID(job.id)
        # Synthetic completed engine records only. Bypass engine transition triggers
        # inside this admin fixture transaction; consent SQL runs later as real logins.
        async with admin.transaction():
            await admin.execute("SET LOCAL session_replication_role='replica'")
            await admin.execute('INSERT INTO ad_execution.heads VALUES($1,$2,1,1)',job_id,store)
            await admin.execute('INSERT INTO ad_execution.runs(job_id,revision,store_id,request_key,request_hash,'
                'snapshot_sha256,source_asset_id,source_sha256,total_seconds,generation_seconds,storage_seconds,max_attempts) '
                'VALUES($1,1,$2,$3,$4,$5,$6,$7,300,30,20,2)',job_id,store,uuid4(),'a'*64,
                fingerprint(job.input_snapshot.model_dump(mode='json')),uuid4(),'b'*64)
            key=f'stores/{store}/ad-jobs/{job_id}/revisions/1/sns/1/{uuid5(NAMESPACE_URL,"synthetic")}.png'
            artifact=dict(name='sns_final',content_type='image/png',byte_length=100,sha256='b'*64)
            receipt={**artifact,'object_key':key,'verified_at':now.isoformat()}
            await admin.execute('INSERT INTO ad_execution.attempts(job_id,revision,store_id,channel,attempt,dispatch_id,'
                'state,observation,storage_receipt) VALUES($1,1,$2,\'sns\',1,$3,\'stored\',$4::jsonb,$5::jsonb)',
                job_id,store,dispatch,json.dumps(dict(outcome='rendered',artifacts=[artifact])),json.dumps([receipt]))
            await admin.execute('INSERT INTO ad_execution.engines VALUES(\'synthetic\',$1,true)','a'*64)
            await admin.execute('INSERT INTO ad_execution.workflows(job_id,revision,store_id,image_job_id,image_revision,'
                'engine_version,engine_package_sha256,brief_seconds,image_submit_seconds,post_seconds,prepared_input,'
                'stage,state,operation_id,post_response,post_source_dispatch_id,post_image_sha256) '
                'VALUES($1,1,$2,$3,1,\'synthetic\',$4,15,10,20,\'{}\',\'post\',\'succeeded\',$5,$6::jsonb,$7,$8)',
                job_id,store,uuid4(),'a'*64,uuid4(),json.dumps(dict(post='한글 본문\n두 번째 줄',short_post='짧은 소개',hashtags=['#합성'])),dispatch,'b'*64)
            await admin.execute('INSERT INTO sns_publish.publish_assets(id,store_id,job_id,revision,sns_attempt,'
                'source_png_sha256,asset_sha256,content_type,byte_length,width,height,reservation_expires_at,stored_at,created_by,created_at) '
                'VALUES($1,$2,$3,1,1,$4,$5,\'image/jpeg\',100,80,100,clock_timestamp()+interval \'1 hour\',clock_timestamp(),$6,$7)',
                asset,store,job_id,'b'*64,'c'*64,checks.A,now)
        caption='한글 본문\n두 번째 줄\n\n🚚 합성 매장'
        async def preview(content):
            assert content['post']=='한글 본문\n두 번째 줄'
            return caption
        service=CaptionConsents(consents,preview)
        args=checks.A,store,job_id
        shown=await service.preview(*args)
        assert shown['caption_sha256']==caption_digest(caption)
        await rejected(service.consent(checks.B,store,job_id,shown['preview_hash']),'NOT_AUTHORIZED')
        await rejected(service.consent(*args,'0'*64),'INPUT_CHANGED')
        issued=await asyncio.gather(*(service.consent(*args,shown['preview_hash'],
            'single-and-regional-carousel') for _ in range(2)))
        assert issued[0]['approval_id']==issued[1]['approval_id']
        approval=UUID(issued[0]['approval_id'])
        row=await admin.fetchrow('SELECT a.*,c.caption,c.caption_sha256,c.content_hash,c.carousel_allowed,c.source_data FROM sns_publish.approvals a '
            'JOIN sns_publish.caption_consents c ON c.approval_id=a.id WHERE a.id=$1',approval)
        assert row['caption']==caption and row['caption_sha256']==caption_digest(caption)
        assert row['carousel_allowed'] is True
        consent_source=json.loads(row['source_data'])
        assert (consent_source['short_post'],consent_source['region_code'],consent_source['region_name'])==(
            '짧은 소개','fixture-region','합성 지역')
        assert row['input_snapshot_sha256']==fingerprint((await consents.source(*args))['input_snapshot'])
        item=PublicationItem(approval,store,job_id,1,1,asset,'c'*64,'b'*64,row['input_snapshot_sha256'])
        plan=PreparedPublication(uuid4(),ACCOUNT,'400',caption,(item,),(0,),(),row['valid_until'])
        for changed in (caption+' ',caption.replace('\n','\r\n'),caption+'\nUNAPPROVED'):
            await rejected(publications.save(replace(plan,caption=changed)),'INPUT_CHANGED')
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.requests WHERE id=$1',plan.request_id)==0
        preparations=PreparationRepository(publications)
        spec=PreparationSpec(uuid4(),ACCOUNT,(item,),row['content_hash'],row['valid_until'])
        lease=await preparations.begin(spec)
        await rejected(preparations.begin(PreparationSpec(uuid4(),ACCOUNT,(item,),row['content_hash'],
            row['valid_until'])),'PREPARATION_RESTART_FORBIDDEN')
        await preparations.reserve_call(lease)
        rejected_plan=replace(plan,request_id=spec.request_id,container_id='900',caption=caption+'UNAPPROVED')
        reply=PreparationReply(spec.request_id,lease.attempt,lease.token,'prepared',rejected_plan)
        await preparations.record_rejected_reply(lease,reply)
        failed=await admin.fetchrow('SELECT state,outcome FROM sns_publish.preparations WHERE request_id=$1',spec.request_id)
        assert (failed['state'],failed['outcome'])==('unknown','unknown')
        observed=json.loads(await admin.fetchval('SELECT payload FROM sns_publish.preparation_observations '
            'WHERE request_id=$1 ORDER BY id DESC LIMIT 1',spec.request_id))
        assert observed['rejected_reply']['plan']['container_id']=='900'
        await rejected(preparations.materialize(lease,rejected_plan),'PREPARATION_RESTART_FORBIDDEN')
        await publications.save(plan)
        assert (await publications.get(plan.request_id))['plan']['caption']==caption
        # A changed current revision after save must prevent a sending intent.
        async with admin.transaction():
            await admin.execute("SET LOCAL session_replication_role='replica'")
            await admin.execute('UPDATE ad_execution.heads SET current_revision=2 WHERE job_id=$1',job_id)
        assert await publications.claim(plan.request_id) is None
        assert (await publications.get(plan.request_id))['state']=='blocked'
        async def fresh_carousel_item(label):
            other_store,other_menu,other_session,other_dispatch,other_asset=(uuid4() for _ in range(5))
            await admin.execute('INSERT INTO public.stores(id,name,category_code) VALUES($1,$2,\'fixture-food\')',
                other_store,label)
            await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',
                other_store,checks.A)
            await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) "
                "VALUES($1,$2,'합성 메뉴',5000,true)",other_menu,other_store)
            await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name,region_code) "
                "VALUES($1,$2,$3,$4,'confirmed','합성 광장','fixture-region')",
                other_session,other_store,now-timedelta(minutes=1),now+timedelta(hours=2))
            other_job,_=await owner.submit(checks.A,other_store,'carousel-'+str(uuid4()),
                JobCreate(menu_ids=[str(other_menu)],featured_menu_id=str(other_menu),session_id=str(other_session)))
            other_job_id=UUID(other_job.id)
            key=f'stores/{other_store}/ad-jobs/{other_job_id}/revisions/1/sns/1/{uuid4()}.png'
            artifact=dict(name='sns_final',content_type='image/png',byte_length=100,sha256='b'*64)
            receipt={**artifact,'object_key':key,'verified_at':now.isoformat()}
            async with admin.transaction():
                await admin.execute("SET LOCAL session_replication_role='replica'")
                await admin.execute('INSERT INTO ad_execution.heads VALUES($1,$2,1,1)',other_job_id,other_store)
                await admin.execute('INSERT INTO ad_execution.runs(job_id,revision,store_id,request_key,request_hash,'
                    'snapshot_sha256,source_asset_id,source_sha256,total_seconds,generation_seconds,storage_seconds,max_attempts) '
                    'VALUES($1,1,$2,$3,$4,$5,$6,$7,300,30,20,2)',other_job_id,other_store,uuid4(),'a'*64,
                    fingerprint(other_job.input_snapshot.model_dump(mode='json')),uuid4(),'b'*64)
                await admin.execute('INSERT INTO ad_execution.attempts(job_id,revision,store_id,channel,attempt,dispatch_id,'
                    'state,observation,storage_receipt) VALUES($1,1,$2,\'sns\',1,$3,\'stored\',$4::jsonb,$5::jsonb)',
                    other_job_id,other_store,other_dispatch,json.dumps(dict(outcome='rendered',artifacts=[artifact])),
                    json.dumps([receipt]))
                await admin.execute('INSERT INTO ad_execution.workflows(job_id,revision,store_id,image_job_id,image_revision,'
                    'engine_version,engine_package_sha256,brief_seconds,image_submit_seconds,post_seconds,prepared_input,'
                    'stage,state,operation_id,post_response,post_source_dispatch_id,post_image_sha256) '
                    'VALUES($1,1,$2,$3,1,\'synthetic\',$4,15,10,20,\'{}\',\'post\',\'succeeded\',$5,$6::jsonb,$7,$8)',
                    other_job_id,other_store,uuid4(),'a'*64,uuid4(),
                    json.dumps(dict(post='합성 본문',short_post='짧은 소개',hashtags=['#합성'])),other_dispatch,'b'*64)
                await admin.execute('INSERT INTO sns_publish.publish_assets(id,store_id,job_id,revision,sns_attempt,'
                    'source_png_sha256,asset_sha256,content_type,byte_length,width,height,reservation_expires_at,stored_at,created_by,created_at) '
                    'VALUES($1,$2,$3,1,1,$4,$5,\'image/jpeg\',100,80,100,clock_timestamp()+interval \'1 hour\',clock_timestamp(),$6,$7)',
                    other_asset,other_store,other_job_id,'b'*64,'c'*64,checks.A,now)
            async def other_preview(_):return '합성 단건 캡션'
            other_consents=CaptionConsents(consents,other_preview)
            shown_other=await other_consents.preview(checks.A,other_store,other_job_id)
            issued_other=await other_consents.consent(checks.A,other_store,other_job_id,
                shown_other['preview_hash'],'single-and-regional-carousel')
            approval_other=UUID(issued_other['approval_id'])
            row_other=await admin.fetchrow('SELECT a.*,c.carousel_allowed FROM sns_publish.approvals a '
                'JOIN sns_publish.caption_consents c ON c.approval_id=a.id WHERE a.id=$1',approval_other)
            assert row_other['carousel_allowed'] is True
            return PublicationItem(approval_other,other_store,other_job_id,1,1,other_asset,'c'*64,'b'*64,
                row_other['input_snapshot_sha256']),row_other['valid_until']
        first,first_until=await fresh_carousel_item('묶음 매장 하나')
        second,second_until=await fresh_carousel_item('묶음 매장 둘')
        multi_caption='합성 지역 묶음 캡션'
        multi_spec=PreparationSpec(uuid4(),ACCOUNT,(first,second),fingerprint({'caption':multi_caption}),
            min(first_until,second_until),expected_caption=multi_caption)
        multi_lease=await preparations.begin(multi_spec)
        multi_plan=PreparedPublication(multi_spec.request_id,ACCOUNT,'951',multi_caption,
            (first,second),(0,1),(),multi_spec.valid_until)
        assert await preparations.finish(multi_lease,PreparationReply(multi_spec.request_id,
            multi_lease.attempt,multi_lease.token,'prepared',multi_plan)) is True
        await rejected(publications.save(replace(multi_plan,caption=multi_caption+' 변조')),'INPUT_CHANGED')
        await preparations.materialize(multi_lease,multi_plan)
        assert (await publications.get(multi_plan.request_id))['state']=='prepared'
        await rejected(preparations.begin(PreparationSpec(uuid4(),ACCOUNT,(first,second),
            multi_spec.content_hash,multi_spec.valid_until,expected_caption=multi_caption)),
            'PREPARATION_RESTART_FORBIDDEN')
        print('PASS: two-store carousel consent, exact preview caption, durable plan and duplicate preparation guard',
              flush=True)
        auto_first,_=await fresh_carousel_item('자동 매장 하나')
        auto_second,_=await fresh_carousel_item('자동 매장 둘')
        class FakeAdapter:
            def __init__(self,source=None,validate=None):self.source,self.validate=source,validate
            async def preview_many(self,stores,region):
                assert len(stores)==2 and region=='합성 지역'
                return '자동 묶음 캡션'
            async def limit(self):return {'used':80,'total':100,'window_seconds':86400,'remaining':20}
            async def prepare(self,lease,*,url_expires_at):
                body=await self.source(lease,url_expires_at=url_expires_at)
                body['prepare_call_id']=str(uuid4())
                assert await self.validate(lease,body)
                plan=PreparedPublication(lease.spec.request_id,ACCOUNT,'952',lease.spec.expected_caption,
                    lease.spec.items,(0,1),(),lease.spec.valid_until)
                return PreparationReply(lease.spec.request_id,lease.attempt,lease.token,'prepared',plan)
        class FakePublisher:
            async def publish(self,claim):
                return PublishReceipt('953',claim.plan.account_id,claim.plan.container_id,
                    claim.token,claim.plan.sha256)
        async def sign(item):return ('https://fixture.invalid/photo.jpg?sig=synthetic',
            datetime.now(timezone.utc)+timedelta(minutes=30),item.asset_sha256)
        async def verify(*_):return None
        auto_owner=SimpleNamespace(require_caption_consent=True,require_publish_asset_store=True,
            publications=publications,account=ACCOUNT,preparations=PreparationRepository(publications),
            sign_jpeg=sign,_verify_completed_asset=verify,
            _adapter=lambda source=None,validate=None:FakeAdapter(source,validate),
            publisher=PublicationService(publications,FakePublisher(),timeout_seconds=180,
                allowed_accounts=(ACCOUNT,)))
        automatic=AutoInstagram(auto_owner)
        waiting=await automatic._waiting()
        eligible={entry[0]['id'] for entry in waiting}
        assert {auto_first.approval_id,auto_second.approval_id}<=eligible
        selected=[entry for entry in waiting if entry[0]['id'] in
            {auto_first.approval_id,auto_second.approval_id}]
        result=await automatic._post(selected,region='합성 지역',window=datetime.now(timezone.utc))
        assert result['state']=='published' and result['media_id']=='953'
        assert len(await admin.fetch('SELECT * FROM sns_publish.items WHERE request_id=$1',result['id']))==2
        assert not {auto_first.approval_id,auto_second.approval_id}&{
            entry[0]['id'] for entry in await automatic._waiting()}
        print('PASS: automatic two-store prepare and single durable send with fake Meta, no external call',flush=True)
        print('PASS: real scoped consent INSERT, Unicode hash, concurrent idempotency, cross-owner rejection, '
              'caption mismatch blocks save, changed revision blocks claim; no Meta/publish',flush=True)
        async with database.transaction(checks.A,store) as c:
            await checks.denied(c,'SELECT * FROM sns_publish.caption_consents')
            await checks.denied(c,'INSERT INTO sns_publish.approvals(id) VALUES(gen_random_uuid())')
        async with publications.transaction() as c:
            await audit_publisher(c,caption_consents=True)
            await checks.denied(c,'UPDATE sns_publish.caption_consents SET caption=\'changed\'')
            await checks.denied(c,'SELECT sns_publish.issue_caption_consent(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)')
        for role in ('anon','authenticated','service_role','quokka_owner_api_login'):
            async with admin.transaction():
                await admin.execute('SET LOCAL ROLE '+role)
                await checks.denied(admin,'SELECT * FROM sns_publish.caption_consents')
        assert await admin.fetchval("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sns_publish' AND c.relkind='r'")
        await admin.execute('GRANT INSERT(approval_id) ON sns_publish.caption_consents TO quokka_sns_approver')
        await rejected(consents.source(*args),'APPROVAL_DATABASE_UNAVAILABLE')
        await admin.execute('REVOKE INSERT(approval_id) ON sns_publish.caption_consents FROM quokka_sns_approver')
        print('PASS: atomic migration, FORCE RLS, issuer/publisher separation, no owner/public reads or direct writes, '
              'unexpected grant fails audit',flush=True)
    except PublicationError as error:
        print('Caption consent verification error code:',error.code,flush=True)
        raise
    finally:
        for pool in pools: await pool.close()
        await admin.close()


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
