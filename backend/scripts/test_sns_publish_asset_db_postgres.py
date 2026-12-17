"""Fresh localhost TLS; #120/#122 regressions then #123 restricted asset SQL."""
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime,timedelta,timezone
from io import BytesIO
import json
import ssl
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID,uuid4

import asyncpg
import httpx
from PIL import Image

import test_sns_prepare_trace_postgres as trace_checks
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.sns_approvals import audit_approver
from app.services.sns_publish_asset_db import ApproverPublishAssetDatabase
from app.services.sns_publish_asset_store import PublishAssetRepository,PublishAssetStoreService
from app.services.sns_publish_jpeg import ConvertedPublishJPEG,PublishJPEGProcessor,LocalPillowPublishJPEGClient
from app.services.sns_publish_asset_runtime import mount_publish_assets_if_enabled
from app.services.storage import R2PrivateStore,WriteCredentials
from app.services.sns_publication import PublicationError
from app.services.sns_publication_sql import audit_publisher

MIGRATION='202612180001_sns_publish_assets_candidate.sql'


async def denied(awaitable,code='APPROVAL_DATABASE_UNAVAILABLE'):
    try: await awaitable
    except PublicationError as error:
        assert error.code==code,(error.code,code)
    else: raise AssertionError('Expected fail-closed rejection')


async def run(port,password,certificate):
    await trace_checks.run(port,password,certificate)
    previous=trace_checks.lifecycle.foundation.previous
    checks=previous.owner_checks
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,
                 ssl=ssl.create_default_context(cafile=str(certificate)))
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    try:
        await admin.execute((previous.launcher.ROOT/'supabase/migrations'/MIGRATION).read_text(encoding='utf-8'))
        approvers=await asyncpg.create_pool(user='quokka_sns_approver_login',min_size=0,max_size=2,**options)
        owners=await asyncpg.create_pool(user='quokka_owner_api_login',min_size=0,max_size=1,**options)
        publishers=await asyncpg.create_pool(user='quokka_sns_publisher_login',min_size=0,max_size=1,**options)
        pools.extend((approvers,owners,publishers))
        async with publishers.acquire() as c:
            async with c.transaction():
                await c.execute('SET TRANSACTION READ WRITE')
                await audit_publisher(c)
            await checks.denied(c,'SELECT * FROM sns_publish.publish_assets')
        async with approvers.acquire() as c:
            async with c.transaction(readonly=True): await denied(audit_approver(c,write=False))
        db=ApproverPublishAssetDatabase(approvers)
        repository=PublishAssetRepository(db)
        owner=OwnerRepository(OwnerDatabase(owners))
        now=datetime.now(timezone.utc)
        store,other_store,menu,session=uuid4(),uuid4(),uuid4(),uuid4()
        await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'Synthetic asset','fixture-food'),($2,'Other asset','fixture-food')",store,other_store)
        await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',store,checks.A)
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Synthetic meal',5000,true)",menu,store)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) VALUES($1,$2,$3,$4,'confirmed','Synthetic square')",session,store,now-timedelta(minutes=1),now+timedelta(hours=2))
        job,_=await owner.submit(checks.A,store,'asset-db-'+str(uuid4()),JobCreate(menu_ids=[str(menu)],featured_menu_id=str(menu),session_id=str(session)))
        job_id=UUID(job.id)
        converted=ConvertedPublishJPEG(b'\xff\xd8\xff\xd9','a'*64,4,80,100)
        async def reserve(actor=checks.A,scope=store,png='b'*64):
            return await repository.reserve(actor,scope,job_id,revision=1,sns_attempt=1,
                source_png_sha256=png,converted=converted)
        first,replayed=await reserve()
        assert first.stored_at is None and not replayed
        again,replayed=await reserve()
        assert again.id==first.id and not replayed
        # Both coordinators converge on one reservation.
        concurrent=await asyncio.gather(reserve(),reserve())
        assert {row.id for row,_ in concurrent}=={first.id}
        completed,replayed=await repository.complete(checks.A,store,first.id,expected_sha256='a'*64)
        assert completed.id==first.id and completed.stored_at is not None and not replayed
        again,replayed=await reserve()
        assert replayed and again.id==first.id
        assert await repository.get_current(checks.B,store,job_id,revision=1,sns_attempt=1,source_png_sha256='b'*64) is None
        assert await repository.verify_completed(checks.A,other_store,first.id,expected_sha256='a'*64) is None
        await denied(reserve(checks.B))
        await denied(reserve(scope=other_store))
        async with db.transaction(checks.A,store,readonly=True) as c:
            assert await c.fetchval('SELECT count(*) FROM sns_publish.publish_assets')==1
            await checks.denied(c,'SELECT * FROM public.ad_jobs')
            await checks.denied(c,'SELECT * FROM sns_publish.approvals')
        async with approvers.acquire() as c:
            assert not await c.fetchval("SELECT nullif(current_setting('quokka.user_id',true),'') IS NOT NULL OR nullif(current_setting('quokka.publish_asset_store_id',true),'') IS NOT NULL")
            assert await c.fetchval('SELECT count(*) FROM sns_publish.publish_assets')==0
        async def mutate(sql,*args):
            async with db.transaction(checks.A,store) as c: await c.execute(sql,*args)
        await denied(mutate('UPDATE sns_publish.publish_assets SET asset_sha256=$2 WHERE id=$1',first.id,'c'*64))
        await denied(mutate('UPDATE sns_publish.publish_assets SET revoked_at=clock_timestamp() WHERE id=$1',first.id))
        await denied(mutate('DELETE FROM sns_publish.publish_assets WHERE id=$1',first.id))
        # Uncommitted completion rolls back with cancellation; context clears.
        pending,_=await reserve(png='d'*64)
        try:
            async with db.transaction(checks.A,store) as c:
                await c.execute('UPDATE sns_publish.publish_assets SET stored_at=clock_timestamp() WHERE id=$1',pending.id)
                raise asyncio.CancelledError()
        except asyncio.CancelledError:pass
        assert await admin.fetchval('SELECT stored_at IS NULL FROM sns_publish.publish_assets WHERE id=$1',pending.id)
        # An expired pending row remains pending; it cannot be finalized.
        expired_id=uuid4()
        await admin.execute('INSERT INTO sns_publish.publish_assets(id,store_id,job_id,revision,sns_attempt,source_png_sha256,asset_sha256,content_type,byte_length,width,height,reservation_expires_at,created_by,created_at) VALUES($1,$2,$3,1,1,$4,$5,\'image/jpeg\',4,80,100,$6,$7,$8)',expired_id,store,job_id,'e'*64,'a'*64,now-timedelta(minutes=1),checks.A,now-timedelta(minutes=2))
        await denied(repository.complete(checks.A,store,expired_id,expected_sha256='a'*64))
        # Actual factory/router -> real restricted SQL -> conditional R2 mock ->
        # completed metadata -> private GET. Auth/source/LLM are synthetic.
        from app.owner_result_dev import result_app
        from app.security.jwt import AuthenticatedUser
        from app.services.ad_jobs import OwnerRuntime
        from app.services.owner_result_images import OwnerResultAsset
        from test_owner_result_api import empty_lifespan
        import hashlib
        pixels=BytesIO()
        with Image.new('RGB',(80,100),'orange') as image:image.save(pixels,format='PNG')
        png=pixels.getvalue();png_sha=hashlib.sha256(png).hexdigest()
        asset=OwnerResultAsset('sns_final',f'stores/{store}/ad-jobs/{job_id}/revisions/1/sns/1/{uuid4()}.png',
                               'image/png',len(png),png_sha)
        view=dict(state='stored',current_revision=1,confirmed_revision=1,publish_eligible=True,
            confirmed_result=dict(revision=1,instagram_caption='Synthetic confirmed body',hashtags=[]),
            channels=[dict(channel='sns',state='stored',attempt=1)],assets={'sns_final':asset})
        results=SimpleNamespace(owner_status=AsyncMock(return_value=view))
        app=result_app(empty_lifespan)
        app.state.runtime=OwnerRuntime(SimpleNamespace(verify=AsyncMock(return_value=AuthenticatedUser(checks.A,0))),results)
        app.state.images=SimpleNamespace(get=AsyncMock(return_value=png))
        objects,methods={},[]
        def r2(request):
            methods.append(request.method)
            key=request.url.path
            if request.method=='PUT':
                assert request.headers['if-none-match']=='*'
                if key in objects:return httpx.Response(412)
                objects[key]=request.content;return httpx.Response(201)
            assert request.method=='GET'
            return httpx.Response(200,content=objects[key],headers={'content-type':'image/jpeg'}) if key in objects else httpx.Response(404)
        async def credentials(key,remaining):
            return WriteCredentials(key,'synthetic-access','x'*64,'synthetic-token',datetime.now(timezone.utc)+timedelta(seconds=120))
        async with AsyncExitStack() as stack:
            storage=await stack.enter_async_context(R2PrivateStore('https://'+'a'*32+'.r2.cloudflarestorage.com',
                'quokka-dev-sns-publish-jpegs',credentials,max_bytes=8000000,transport=httpx.MockTransport(r2)))
            processor=PublishJPEGProcessor(LocalPillowPublishJPEGClient(),concurrency=1)
            stack.push_async_callback(processor.aclose)
            def bind(database):return PublishAssetStoreService(repository=PublishAssetRepository(database),publish_storage=storage,processor=processor)
            await mount_publish_assets_if_enabled(app,stack,environ={'SNS_PUBLISH_ASSETS_ENABLED':'true'},
                approver_pool=approvers,components=SimpleNamespace(bind_store_service=bind))
            path=f'/owner/stores/{store}/ad-jobs/{job_id}/instagram/publish-asset'
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://synthetic.invalid') as client:
                assert (await client.post(path)).status_code==401
                headers={'Authorization':'Bearer synthetic-local-fixture'}
                class ChangeDuringConversion:
                    async def convert(self,*args,**kwargs):
                        value=await processor.convert(*args,**kwargs)
                        view['current_revision']=2
                        return value
                app.state.publish_asset_store.processor=ChangeDuringConversion()
                try:
                    stale=await client.post(path,headers=headers)
                    assert stale.status_code==409 and stale.json()['error']['code']=='INPUT_CHANGED'
                    assert methods==[], 'Stale conversion reached R2'
                    assert await admin.fetchval('SELECT count(*) FROM sns_publish.publish_assets WHERE store_id=$1 AND job_id=$2 AND source_png_sha256=$3',store,job_id,png_sha)==0
                finally:
                    view['current_revision']=1
                    app.state.publish_asset_store.processor=processor
                created=await client.post(path,headers=headers)
                assert created.status_code==201,created.text
                api=created.json()['item']
                replay=await client.post(path,headers=headers)
                assert replay.status_code==200 and replay.json()['item']['id']==api['id']
                download=await client.get(path+'/content',headers=headers)
                assert download.status_code==200 and download.headers['cache-control']=='no-store'
                assert hashlib.sha256(download.content).hexdigest()==api['asset_sha256']
                assert api['source_png_sha256']==png_sha and 'object_key' not in api and methods.count('PUT')==1
        print('PASS: stale conversion creates no SQL reservation or R2 request; current opt-in runtime completes one JPEG, replays same asset and serves hash-verified private preview; no approval/Meta/publish',flush=True)
        # Revoked membership hides even a previously completed immutable asset.
        await admin.execute('UPDATE public.store_memberships SET revoked_at=clock_timestamp() WHERE store_id=$1 AND user_id=$2',store,checks.A)
        assert await repository.verify_completed(checks.A,store,first.id,expected_sha256='a'*64) is None
        # Unexpected permissions fail auditing rather than becoming invisible.
        await admin.execute('GRANT SELECT ON sns_publish.approvals TO quokka_sns_approver')
        await denied(repository.verify_completed(checks.A,store,first.id,expected_sha256='a'*64))
        await admin.execute('REVOKE SELECT ON sns_publish.approvals FROM quokka_sns_approver')
        print('PASS: #123 asset schema, exact approver audit, unchanged publisher, store/job RLS, idempotent/concurrent reservation, immutable completion and rollback/context cleanup',flush=True)
    finally:
        for pool in pools:await pool.close()
        await admin.close()


if __name__=='__main__':
    trace_checks.lifecycle.foundation.previous.launcher.run_database_checks=run
    raise SystemExit(trace_checks.lifecycle.foundation.previous.launcher.main())
