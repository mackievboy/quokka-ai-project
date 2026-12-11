"""Fresh localhost TLS: archive provenance, RLS, restart and revoked handoff.

No .env, shared DB, real image decoder, Image HTTP, models or R2 calls.
"""
import asyncio
import base64
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
import json
import ssl
from uuid import UUID,uuid4

import asyncpg
import httpx
import test_owner_ad_jobs_postgres as owner
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.archive_source import ApprovedFixture,ArchiveSources,FixtureFacts
from app.services.archive_dispatch import ArchiveDispatch
from app.services.ad_execution import Binding,EnginePin,ExecutionError
from app.services.execution_producer import ExecutionProducer,ImageValidation
from app.services.image_client import ImageClient,ImageRoute,ImageAccess
from app.services.llm_stages import LLMStages,LLMContracts
from app.services.service_http import ServiceHTTP,ServiceCredential
from test_service_adapters import FakeImageRules,settings,pins

launcher=owner.launcher
BODY=b'\xff\xd8\xffsynthetic-fixture-not-a-real-jpeg'
SHA=hashlib.sha256(BODY).hexdigest()


async def rejected(operation,code=None):
    try:await operation
    except ExecutionError as e:
        if code:assert e.code==code,(e.code,code)
    else:raise AssertionError('Expected archive rejection')


async def run(port,password,certificate):
    await owner.run(port,password,certificate)
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,
                 ssl=ssl.create_default_context(cafile=str(certificate)))
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    async def pool(role):
        p=await asyncpg.create_pool(user=role,min_size=0,max_size=2,**options)
        pools.append(p);return p
    try:
        migration=(launcher.ROOT/'supabase/migrations/202612110000_archive_sources.sql').read_text(encoding='utf-8')
        try:await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:await admin.execute('ROLLBACK')
        else:raise AssertionError('Migration failure was not atomic')
        assert await admin.fetchval("SELECT to_regclass('archive_source.assets')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_archive_reader')")
        await admin.execute(migration)
        dispatch_migration=(launcher.ROOT/'supabase/migrations/202612110003_archive_dispatch.sql').read_text(encoding='utf-8')
        try:await admin.execute(dispatch_migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:await admin.execute('ROLLBACK')
        else:raise AssertionError('Dispatch migration failure was not atomic')
        assert await admin.fetchval("SELECT to_regnamespace('archive_dispatch')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_archive_dispatcher')")
        await admin.execute(dispatch_migration)
        for role in ('quokka_archive_reader_login','quokka_archive_registrar_login'):
            await admin.execute('ALTER ROLE '+role+" PASSWORD '"+password+"'")
        op=await pool('quokka_owner_api_login')
        repo=OwnerRepository(OwnerDatabase(op))
        menu_id,session_id=uuid4(),uuid4()
        await admin.execute('INSERT INTO public.menus(id,store_id,name,price,is_public,is_selling,is_sold_out) '
                            "VALUES($1,$2,'Archive meal',5000,false,true,false)",menu_id,owner.STORE)
        await admin.execute('INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,is_public,is_closed_all,place_name) '
            "VALUES($1,$2,'2026-12-12 08:00:00+00','2026-12-12 12:00:00+00','confirmed',false,false,'Archive place')",session_id,owner.STORE)
        values=JobCreate(menu_ids=[str(menu_id)],featured_menu_id=str(menu_id),session_id=str(session_id))
        record,_=await repo.submit(owner.A,owner.STORE,'archive-private-fixture-001',values)
        snap=record.input_snapshot.model_dump(mode='json');menu=snap['menus'][0];session=snap['session']
        start=datetime.fromisoformat(session['start_at']).astimezone(timezone(timedelta(hours=9)))
        end=datetime.fromisoformat(session['end_at']).astimezone(timezone(timedelta(hours=9)))
        release_job=dict(product=menu['name'],year=start.year,business=dict(place=session['place_name'],
            price=f'{menu["price"]:,}원',date=f'{start.month}월 {start.day}일({"월화수목금토일"[start.weekday()]})',
            time=f'{start:%H:%M}–{end:%H:%M}'),design_brief={'keep':['shape'],'visual':['color'],
            'appeal':'Synthetic','experience':{'when':['lunch'],'who':['friends'],'feeling':['hungry']},
            'mood':'none'})
        request=json.dumps(dict(job=release_job,photo_base64=base64.b64encode(BODY).decode(),photo_sha256=SHA)).encode()
        fixture=ApprovedFixture(uuid4(),request,hashlib.sha256(request).hexdigest(),SHA,
            FixtureFacts(menu['name'],menu['price'],datetime.fromisoformat(session['start_at']),
                         datetime.fromisoformat(session['end_at']),session['place_name']))
        asset_id,blob_id,image_id=uuid4(),uuid4(),uuid4()
        engine=EnginePin('X-024-archive-test','a'*64)
        approvals={owner.STORE:engine}
        reads=[]
        async def read_blob(key,*,remaining):
            assert key==blob_id;reads.append(key);return BODY
        # Synthetic decoder deliberately proves wiring only. Real package is required outside this harness.
        def decoder(meta,body,**kw):
            assert meta['width']==2 and meta['height']==2 and body==BODY
            return True
        rp=await pool('quokka_archive_registrar_login');qp=await pool('quokka_archive_reader_login')
        registrar=ArchiveSources(rp,read_blob=read_blob,verify_bytes=decoder,approved_engines=approvals,registrar=True)
        reader=ArchiveSources(qp,read_blob=read_blob,verify_bytes=decoder,approved_engines=approvals)
        args=dict(job_id=UUID(record.id),asset_id=asset_id,blob_id=blob_id,image_job_id=image_id,
                  handler_id=owner.A,engine=engine,fixture=fixture,byte_length=len(BODY),width=2,height=2,remaining=5)
        bad_pin=EnginePin(engine.version,'f'*64)
        await rejected(registrar.register(owner.A,**{**args,'engine':bad_pin}),'ARCHIVE_ENGINE_NOT_APPROVED')
        assert reads==[] and await admin.fetchval('SELECT count(*) FROM archive_source.assets')==0
        # Approval changes after initial read must be checked in the write transaction.
        from types import MappingProxyType
        original_reader=registrar.read_blob
        async def withdraw_engine(key,*,remaining):
            registrar.approved_engines=MappingProxyType({owner.STORE:bad_pin})
            return await read_blob(key,remaining=remaining)
        registrar.read_blob=withdraw_engine
        await rejected(registrar.register(owner.A,**args),'ARCHIVE_ENGINE_NOT_APPROVED')
        assert await admin.fetchval('SELECT count(*) FROM archive_source.assets')==0
        assert await admin.fetchval('SELECT count(*) FROM archive_source.bindings')==0
        registrar.approved_engines=MappingProxyType(dict(approvals));registrar.read_blob=original_reader
        try:
            pair=await asyncio.gather(*(registrar.register(owner.A,**args) for _ in range(2)))
            assert pair[0]==pair[1]
            result=pair[0]
        except ExecutionError as error:
            # Class/code only: never print private SQL parameters or raw DB errors.
            cause=error.__context__
            print('Archive registration diagnostic:',type(cause).__name__,getattr(cause,'sqlstate',None),
                  getattr(cause,'constraint_name',None),flush=True)
            raise
        assert await registrar.register(owner.A,**args)==result
        await rejected(registrar.register(owner.A,**{**args,'image_job_id':uuid4()}),'ARCHIVE_REGISTRATION_CONFLICT')
        await rejected(registrar.register(owner.B,**args),'ARCHIVE_SOURCE_REJECTED')
        await rejected(registrar.register(owner.C,**args),'ARCHIVE_SOURCE_REJECTED') # co-manager is not originator
        binding=Binding(owner.STORE,UUID(record.id),1,'sns',1,uuid4(),result['snapshot_sha256'],
                        asset_id,SHA,image_id,1,engine)
        resolve=reader.resolver(owner.A)
        prepared=await resolve(binding,purpose='read',remaining=5)
        revision=binding.revision_binding()
        assert (await resolve(revision,purpose='read',remaining=5)).submission==prepared.submission
        await rejected(resolve(replace(binding,attempt=2),purpose='read',remaining=5),'ARCHIVE_SOURCE_REJECTED')
        # Direct production Producer -> SQL resolver composition, not an AsyncMock source.
        route=ImageRoute(owner.STORE,'synthetic-archive',engine,'archive',1024)
        rules=FakeImageRules();requests=[]
        def image_handler(request):
            requests.append(request)
            assert request.method=='GET' and request.url.path=='/readyz'
            response=httpx.Response(200,json={'status':'ready','mode':'archive',
                'engine_version':engine.version,'package_sha256':engine.package_sha256})
            response.headers.update(pins(route));return response
        async def credentials(value,purpose,remaining):
            return ImageAccess(value.store_id,route.scope,ServiceCredential('SYNTHETIC_ARCHIVE',datetime.now(timezone.utc)+timedelta(minutes=1)))
        def no_llm(*args):raise AssertionError('No LLM calls in archive preflight')
        async with ServiceHTTP(settings('https://image.example.invalid'),transport=httpx.MockTransport(image_handler)) as http:
            image=ImageClient(http,route,credentials,rules.ready)
            producer=ExecutionProducer(LLMStages(http,LLMContracts(no_llm,no_llm)),image,resolve,
                ImageValidation(rules.bind,rules.receipt,rules.verify,True))
            assert (await producer.preflight(revision,5))['source_verified']
        assert len(requests)==1 and requests[0].method=='GET'
        handoff=await reader.preflight(owner.A,binding,remaining=5)
        assert handoff['record']['id']==record.id and handoff['handler_id']==str(owner.A)
        assert handoff['mode']=='archive' and handoff['generation_calls']==0
        assert 'submission' not in handoff
        async def denied_approval(*args,**kwargs):return False
        async def accepted_approval(*args,**kwargs):return True
        await rejected(reader.authorized_submission(owner.A,revision,handler_id=owner.A,
            authorize=denied_approval,remaining=5),'ARCHIVE_SUBMISSION_NOT_AUTHORIZED')
        await rejected(reader.authorized_submission(owner.A,revision,handler_id=owner.B,
            authorize=accepted_approval,remaining=5),'ARCHIVE_SUBMISSION_NOT_AUTHORIZED')
        permitted=await reader.authorized_submission(owner.A,revision,handler_id=owner.A,
            authorize=accepted_approval,remaining=5)
        assert permitted['submission']==prepared.submission
        assert permitted['image_job_id']==str(image_id)
        assert permitted['submission_sha256']==result['submission_sha256']
        assert prepared.photo_bytes==BODY and not prepared.can_generate
        assert prepared.validated_brief['content']==fixture.job()['design_brief']
        assert prepared.submission_sha256==result['submission_sha256']
        # Separate system pools; no actual Image POST, status request or R2 write.
        for role in ('quokka_archive_approver_login','quokka_archive_dispatcher_login'):
            await admin.execute('ALTER ROLE '+role+" PASSWORD '"+password+"'")
        approver_pool=await pool('quokka_archive_approver_login')
        dispatch_pool=await pool('quokka_archive_dispatcher_login')
        approver=ArchiveDispatch(approver_pool,reader,approver=True)
        dispatch=ArchiveDispatch(dispatch_pool,reader)
        async def grant(value,expiry=None):
            return await approver.approve(owner.A,value,handler_id=owner.A,
                expires_at=expiry or datetime.now(timezone.utc)+timedelta(minutes=1),
                authorize=accepted_approval,remaining=10)
        async def claim(value):
            return await dispatch.claim(owner.A,value,handler_id=owner.A,remaining=10)
        await rejected(claim(revision),'ARCHIVE_DISPATCH_UNCONFIRMED')
        assert await admin.fetchval('SELECT count(*) FROM archive_dispatch.consumptions')==0
        expiry=datetime.now(timezone.utc)+timedelta(minutes=1)
        await grant(revision,expiry);await grant(revision,expiry)
        await rejected(grant(revision,expiry+timedelta(seconds=1)),'ARCHIVE_DISPATCH_UNCONFIRMED')
        pair=await asyncio.gather(claim(revision),claim(revision))
        assert sorted(v['action'] for v in pair)==['lookup_only','submit']
        assert sum('submission' in v for v in pair)==1
        assert await admin.fetchval('SELECT count(*) FROM archive_dispatch.consumptions')==1
        # Simulate process loss after consumption: restart never releases payload again.
        dispatch=ArchiveDispatch(await pool('quokka_archive_dispatcher_login'),reader)
        again=await claim(revision)
        assert again['action']=='lookup_only' and 'submission' not in again
        assert again['image_job_id']==str(image_id)
        # A dispatcher cannot mint approval; approver cannot consume; no table access.
        for capability,sql in ((dispatch,'SELECT archive_dispatch.approve($1,$2,$3,$4,$5,$6)'),
                               (approver,'SELECT archive_dispatch.consume($1,$2,$3,$4,$5)')):
            async with capability.transaction() as c:
                parameters=(owner.A,UUID(record.id),owner.A,image_id,result['submission_sha256'])
                if capability is dispatch:parameters+= (expiry,)
                await owner.denied(c,sql,*parameters)
                await owner.denied(c,'SELECT image_job_id FROM archive_dispatch.approvals')
        async def another():
            new_record,_=await repo.submit(owner.A,owner.STORE,'dispatch-'+str(uuid4()),values)
            new_image=uuid4()
            registered=await registrar.register(owner.A,**{**args,'job_id':UUID(new_record.id),'image_job_id':new_image})
            return replace(revision,job_id=UUID(new_record.id),image_job_id=new_image,
                snapshot_sha256=registered['snapshot_sha256'])
        # An unconsumed ticket becomes unusable on committed membership revocation.
        second=await another();new_image=second.image_job_id
        await grant(second)
        await admin.execute('UPDATE public.store_memberships SET revoked_at=clock_timestamp() WHERE store_id=$1 AND user_id=$2',owner.STORE,owner.A)
        await rejected(claim(second))
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM archive_dispatch.consumptions WHERE image_job_id=$1)',new_image)
        await admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1 AND user_id=$2',owner.STORE,owner.A)
        # A failure before COMMIT rolls back consumption, allowing the first real
        # claimant after recovery; no caller received submit permission.
        original_transaction=dispatch.transaction
        @asynccontextmanager
        async def fail_before_commit():
            async with original_transaction() as c:
                yield c
                raise ExecutionError('SYNTHETIC_ROLLBACK')
        dispatch.transaction=fail_before_commit
        await rejected(claim(second),'SYNTHETIC_ROLLBACK')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM archive_dispatch.consumptions WHERE image_job_id=$1)',new_image)
        dispatch.transaction=original_transaction
        # COMMIT actually succeeds, then its reply is lost. A new process must
        # observe the consumed ID, not recover permission to POST it.
        @asynccontextmanager
        async def lose_commit_reply():
            async with original_transaction() as c:yield c
            raise ExecutionError('ARCHIVE_DISPATCH_UNCONFIRMED')
        dispatch.transaction=lose_commit_reply
        await rejected(claim(second),'ARCHIVE_DISPATCH_UNCONFIRMED')
        dispatch=ArchiveDispatch(await pool('quokka_archive_dispatcher_login'),reader)
        assert (await claim(second))['action']=='lookup_only'
        await owner.denied(admin,'DELETE FROM archive_dispatch.consumptions WHERE image_job_id=$1',new_image,error_type=asyncpg.RaiseError)
        expiring=await another()
        await grant(expiring,datetime.now(timezone.utc)+timedelta(seconds=2))
        await asyncio.sleep(2.1)
        await rejected(claim(expiring),'ARCHIVE_DISPATCH_UNCONFIRMED')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM archive_dispatch.consumptions WHERE image_job_id=$1)',expiring.image_job_id)
        # Concurrent revocation must serialize with the SQL consumption check.
        racing=await another();await grant(racing)
        observer=await asyncpg.connect(user='postgres',**options)
        pending=None
        try:
            async with admin.transaction():
                await admin.execute('UPDATE public.store_memberships SET revoked_at=clock_timestamp() WHERE store_id=$1 AND user_id=$2',owner.STORE,owner.A)
                pending=asyncio.create_task(claim(racing))
                async with asyncio.timeout(5):
                    while not await observer.fetchval("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE usename='quokka_archive_dispatcher_login' AND wait_event_type='Lock')"):
                        await asyncio.sleep(.01)
                assert not pending.done()
            await rejected(pending,'ARCHIVE_DISPATCH_UNCONFIRMED')
            assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM archive_dispatch.consumptions WHERE image_job_id=$1)',racing.image_job_id)
        finally:
            if pending is not None and not pending.done():
                pending.cancel();await asyncio.gather(pending,return_exceptions=True)
            await observer.close()
            await admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1 AND user_id=$2',owner.STORE,owner.A)
        await admin.execute('GRANT SELECT(id) ON public.stores TO quokka_archive_dispatcher')
        await rejected(claim(revision),'ARCHIVE_DISPATCH_UNAVAILABLE')
        await admin.execute('REVOKE SELECT(id) ON public.stores FROM quokka_archive_dispatcher')
        print('PASS: atomic one-shot claim, rollback/lost COMMIT reply, expiry, concurrent revocation, restart lookup-only, immutable ticket, separate roles and drift denial; no Image/R2 calls',flush=True)
        await rejected(reader.resolver(owner.B)(binding,purpose='read',remaining=5))
        await rejected(reader.resolver(owner.C)(binding,purpose='read',remaining=5))
        await rejected(resolve(replace(binding,source_sha256='b'*64),purpose='read',remaining=5))
        await rejected(resolve(binding,purpose='generate',remaining=5),'ARCHIVE_EXECUTION_DISABLED')
        # A new pool/resolver reads committed input, independent of registration memory.
        restart=ArchiveSources(await pool('quokka_archive_reader_login'),read_blob=read_blob,verify_bytes=decoder,approved_engines=approvals)
        assert (await restart.resolver(owner.A)(binding,purpose='read',remaining=5)).submission==prepared.submission
        disallowed=ArchiveSources(qp,read_blob=read_blob,verify_bytes=decoder,approved_engines={owner.STORE:bad_pin})
        await rejected(disallowed.resolver(owner.A)(revision,purpose='read',remaining=5),'ARCHIVE_ENGINE_NOT_APPROVED')
        async with reader.transaction(owner.A) as c:
            for sql in ('SELECT * FROM auth.users','INSERT INTO archive_source.assets(id) VALUES(gen_random_uuid())',
                        'UPDATE archive_source.assets SET revoked_at=CURRENT_TIMESTAMP','DELETE FROM archive_source.bindings'):
                await owner.denied(c,sql,error_type=(asyncpg.InsufficientPrivilegeError,asyncpg.ReadOnlySQLTransactionError))
        async with registrar.transaction(owner.A,write=True) as c:
            await owner.denied(c,"UPDATE archive_source.assets SET sha256=repeat('a',64)")
        await owner.denied(admin,'DELETE FROM archive_source.bindings',error_type=asyncpg.RaiseError)
        # Revocation while blob bytes are read must prevent delivery.
        async def revoke_during_read(key,*,remaining):
            await registrar.revoke(owner.A,asset_id);return BODY
        revoked=ArchiveSources(qp,read_blob=revoke_during_read,verify_bytes=decoder,approved_engines=approvals)
        await rejected(revoked.resolver(owner.A)(binding,purpose='read',remaining=5))
        await rejected(registrar.register(owner.A,**args),'ARCHIVE_REGISTRATION_CONFLICT')
        # Membership revocation is visible on every read; restored only in this synthetic local fixture.
        await admin.execute('UPDATE public.store_memberships SET revoked_at=CURRENT_TIMESTAMP WHERE store_id=$1 AND user_id=$2',owner.STORE,owner.A)
        await rejected(resolve(binding,purpose='read',remaining=5))
        await admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1 AND user_id=$2',owner.STORE,owner.A)
        for role in ('quokka_owner_api_login','quokka_ad_job_worker_login','quokka_public_reader','quokka_public_image_reader','anon','authenticated','service_role'):
            async with admin.transaction():
                # Supabase anon/authenticated/service_role are NOLOGIN groups.
                await admin.execute('SET LOCAL ROLE '+role)
                await owner.denied(admin,'SELECT id FROM archive_source.assets')
        # Existing owner privilege audit must still pass after the new schema.
        await repo.list_stores(owner.A)
        # Unexpected grant causes fail-closed before private byte access.
        await admin.execute('GRANT SELECT(name) ON public.stores TO quokka_archive_reader')
        await rejected(resolve(binding,purpose='read',remaining=5),'ARCHIVE_SOURCE_UNAVAILABLE')
        await admin.execute('REVOKE SELECT(name) ON public.stores FROM quokka_archive_reader')
        print('PASS: archive atomic registration, immutable inputs, originator/store RLS, restart, revocation, privilege audit; no Image/R2 calls',flush=True)
    finally:
        for p in pools:await p.close()
        await admin.close()


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
