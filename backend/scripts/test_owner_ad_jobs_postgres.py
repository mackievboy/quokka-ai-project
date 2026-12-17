"""Fresh localhost TLS only: owner RLS, atomic admission, history and cleanup.

Reuses the existing temporary PostgreSQL launcher. Never loads .env, contacts
Supabase/R2, calls AI, applies a shared migration or registers shared fixtures.
"""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime,timezone,timedelta
import json
import ssl
import sys
from unittest.mock import patch
from uuid import UUID,uuid4

import asyncpg
import httpx
import test_public_read_postgres as launcher
import test_thumbnail_postgres as thumbnail_checks

sys.path.insert(0,str(launcher.ROOT/'backend/tests'))
from test_auth import SETTINGS,USER_ID,token,jwk
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.security.jwt import JwtVerifier
from app.security.store_access import OwnerError,audit_owner_connection
from app.security.public_read_db import audit_public_reader,audit_thumbnail_reader
from app.services.ad_jobs import OwnerRuntime
from app.services.ad_jobs_sql import OwnerRepository,JobWorkerRepository
from app.main import create_app
from check_public_read_runtime import process_environment

A=UUID(USER_ID)
B=UUID('22222222-2222-4222-8222-222222222222')
C=UUID('33333333-3333-4333-8333-333333333333')
STORE=UUID('00000000-0000-4000-8000-000000000001')
OTHER=UUID('00000000-0000-4000-8000-000000000002')
MENU='00000000-0000-4000-8000-000000000101'
MENU2='00000000-0000-4000-8000-000000000102'
SESSION='00000000-0000-4000-8000-000000000201'
VALUES=JobCreate(menu_ids=[MENU,MENU2],featured_menu_id=MENU,session_id=SESSION)
BASE_CHECKS=thumbnail_checks.run


async def denied(connection,sql,*args,error_type=asyncpg.InsufficientPrivilegeError):
    try:
        async with connection.transaction():
            await connection.execute(sql,*args)
    except error_type:
        return
    raise AssertionError('Forbidden operation succeeded')


async def missing(call,code):
    try:
        await call
    except OwnerError as error:
        assert error.code==code,(error.code,code)
        return
    raise AssertionError('Expected owner rejection did not occur')


async def run(port,password,certificate):
    await BASE_CHECKS(port,password,certificate)
    context=ssl.create_default_context(cafile=str(certificate))
    options=dict(host='127.0.0.1',port=port,database='postgres',password=password,ssl=context)
    admin=await asyncpg.connect(user='postgres',**options)
    pools=[]
    try:
        # Supabase auth fixture exists only in this newly created localhost DB.
        assert await admin.fetchval("SELECT to_regclass('auth.users')") is None
        await admin.execute('CREATE SCHEMA auth; CREATE TABLE auth.users(id uuid PRIMARY KEY)')
        await admin.executemany('INSERT INTO auth.users(id) VALUES($1)',[(A,),(B,),(C,)])
        migration=(launcher.ROOT/'supabase/migrations/202612080001_owner_ad_jobs.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Migration failure injection did not fail')
        assert await admin.fetchval("SELECT to_regclass('public.ad_jobs')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_owner_api_login')")
        await admin.execute(migration)
        for role in ('quokka_owner_api_login','quokka_ad_job_worker_login'):
            await admin.execute('ALTER ROLE '+role+" PASSWORD '"+password+"'")
        await admin.executemany('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',
                               [(STORE,A),(STORE,C),(OTHER,B)])
        for role in ('quokka_owner_api_login','quokka_ad_job_worker_login'):
            pools.append(await asyncpg.create_pool(user=role,min_size=0,max_size=2,**options))
        owner_pool,worker_pool=pools
        repo=OwnerRepository(OwnerDatabase(owner_pool))
        worker=JobWorkerRepository(OwnerDatabase(worker_pool,worker=True))
        async with owner_pool.acquire() as connection:
            async with connection.transaction(readonly=True):
                await audit_owner_connection(connection)
                assert not await connection.fetch('SELECT id FROM public.stores')
                assert not await connection.fetch('SELECT id FROM public.ad_jobs')
        async with worker_pool.acquire() as connection:
            async with connection.transaction(readonly=True):
                await audit_owner_connection(connection,worker=True)
        stores,_=await repo.list_stores(A)
        assert [s.id for s in stores]==[str(STORE)]
        stores,_=await repo.list_stores(B)
        assert [s.id for s in stores]==[str(OTHER)]  # owner can read a private store
        # Menu lists work with existing grants, including unpriced/unsold rows.
        menus,next_after=await repo.list_menus(A,STORE,limit=1)
        assert [m.id for m in menus]==[MENU] and menus[0].ad_selectable and next_after==MENU
        menus,next_after=await repo.list_menus(A,STORE,limit=1,after=UUID(next_after))
        assert [m.id for m in menus]==[MENU2] and menus[0].price is None and not menus[0].ad_selectable
        seen=[MENU,MENU2]
        while next_after is not None:
            page,next_after=await repo.list_menus(A,STORE,limit=1,after=UUID(next_after))
            seen.extend(m.id for m in page)
        assert len(seen)==len(set(seen)) and seen==sorted(seen)
        for column in ('is_sold_out','is_selling'):
            value=column=='is_sold_out'
            await admin.execute('UPDATE public.menus SET '+column+'=$1 WHERE id=$2',value,UUID(MENU))
            assert not (await repo.list_menus(A,STORE))[0][0].ad_selectable
            await admin.execute('UPDATE public.menus SET '+column+'=$1 WHERE id=$2',not value,UUID(MENU))
        await admin.execute('UPDATE public.menus SET deleted_at=now() WHERE id=$1',UUID(MENU2))
        visible=[m.id for m in (await repo.list_menus(A,STORE))[0]]
        assert MENU in visible and MENU2 not in visible
        await admin.execute('UPDATE public.menus SET deleted_at=NULL WHERE id=$1',UUID(MENU2))
        await missing(repo.list_menus(B,STORE),'STORE_NOT_FOUND')
        assert await repo.list_jobs(A,STORE)==([],None)
        await missing(repo.list_jobs(B,STORE),'STORE_NOT_FOUND')
        # New code accepts old grants, but the new session route fails closed
        # until its one-column read grant has been applied.
        await missing(repo.list_business_sessions(A,STORE),'SERVICE_UNAVAILABLE')
        migration=(launcher.ROOT/'supabase/migrations/202612170001_owner_selection_early_end.sql').read_text(encoding='utf-8')
        try:await admin.execute(migration.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:await admin.execute('ROLLBACK')
        else:raise AssertionError('Owner selection grant rollback not exercised')
        await admin.execute(migration)
        future=datetime.now(timezone.utc)+timedelta(days=1)
        await admin.execute('UPDATE public.business_sessions SET start_at=$1,end_at=$2 WHERE id=$3',future,future+timedelta(hours=2),UUID(SESSION))
        sessions,next_after=await repo.list_business_sessions(A,STORE,limit=1)
        assert [s.id for s in sessions]==[SESSION] and sessions[0].ad_selectable and next_after==SESSION
        remaining,_=await repo.list_business_sessions(A,STORE,after=UUID(next_after))
        assert remaining and all(not s.ad_selectable for s in remaining)
        for column,value in (('early_end_at',future+timedelta(hours=1)),('end_at',datetime.now(timezone.utc)-timedelta(seconds=1))):
            # End time may not precede its start: use an earlier valid interval.
            if column=='end_at':await admin.execute('UPDATE public.business_sessions SET start_at=$1 WHERE id=$2',value-timedelta(hours=1),UUID(SESSION))
            await admin.execute('UPDATE public.business_sessions SET '+column+'=$1 WHERE id=$2',value,UUID(SESSION))
            assert not (await repo.list_business_sessions(A,STORE))[0][0].ad_selectable
            await admin.execute('UPDATE public.business_sessions SET early_end_at=NULL,start_at=$1,end_at=$2 WHERE id=$3',future,future+timedelta(hours=2),UUID(SESSION))
        await missing(repo.list_business_sessions(B,STORE),'STORE_NOT_FOUND')
        assert (await repo.list_business_sessions(C,STORE))[0][0].id==SESSION
        print('PASS: owner menu/session pages, private visibility, unavailable items, UTC, early-end grant rollback/upgrade and cross-store RLS',flush=True)
        await missing(repo.submit(A,OTHER,'cross-store-request',VALUES),'STORE_NOT_FOUND')
        foreign=JobCreate(menu_ids=['00000000-0000-4000-8000-000000000103'],
            featured_menu_id='00000000-0000-4000-8000-000000000103',session_id=SESSION)
        await missing(repo.submit(A,STORE,'cross-menu-request1',foreign),'INVALID_SELECTION')
        assert await admin.fetchval('SELECT count(*) FROM public.ad_jobs')==0
        foreign_session=JobCreate(**{**VALUES.model_dump(),'session_id':'00000000-0000-4000-8000-000000000204'})
        await missing(repo.submit(A,STORE,'cross-session-key1',foreign_session),'INVALID_SELECTION')
        for suffix in ('202','203','205'):  # cancelled, fully closed, draft
            unusable=JobCreate(**{**VALUES.model_dump(),'session_id':'00000000-0000-4000-8000-000000000'+suffix})
            await missing(repo.submit(A,STORE,'unusable-session-'+suffix,unusable),'INVALID_SELECTION')

        created,replayed=await repo.submit(A,STORE,'initial-ad-request',VALUES)
        assert not replayed and created.state=='accepted' and created.version==0
        assert [m.price for m in created.input_snapshot.menus]==[0,None]
        old_name=created.input_snapshot.menus[0].name
        await admin.execute('UPDATE public.menus SET name=$1 WHERE id=$2','Changed after snapshot',UUID(MENU))
        again,replayed=await repo.submit(A,STORE,'initial-ad-request',VALUES)
        assert replayed and again.id==created.id and again.input_snapshot.menus[0].name==old_name
        await missing(repo.submit(A,STORE,'initial-ad-request',JobCreate(**{**VALUES.model_dump(),'promotion':'Different'})),
                      'IDEMPOTENCY_CONFLICT')
        assert await admin.fetchval('SELECT count(*) FROM public.ad_job_events WHERE job_id=$1',UUID(created.id))==1
        assert (await repo.get_job(C,STORE,UUID(created.id))).id==created.id  # same-store co-manager
        await missing(repo.get_job(B,OTHER,UUID(created.id)),'JOB_NOT_FOUND')
        pair=await asyncio.gather(*(repo.submit(A,STORE,'concurrent-request1',VALUES) for _ in range(2)))
        assert pair[0][0].id==pair[1][0].id and sorted(p[1] for p in pair)==[False,True]
        recent,cursor=await repo.list_jobs(A,STORE,limit=1)
        assert recent[0].id==pair[0][0].id and cursor==recent[0].id
        older,cursor=await repo.list_jobs(A,STORE,limit=1,after=UUID(cursor))
        assert older[0].id==created.id and cursor is None
        assert (await repo.list_jobs(C,STORE))[0][0].id==recent[0].id
        await missing(repo.list_jobs(A,STORE,after=uuid4()),'INVALID_QUERY')
        assert await admin.fetchval('SELECT count(*) FROM public.ad_job_events WHERE job_id=$1',UUID(pair[0][0].id))==1
        print('PASS: JWT actor RLS, private owner store, cross-store/menu denial, frozen snapshot, concurrent idempotency',flush=True)

        async with repo.database.transaction(A,write=True) as connection:
            await denied(connection,"UPDATE public.ad_jobs SET state='processing',version=1 WHERE id=$1",UUID(created.id))
            await denied(connection,'INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',OTHER,A)
            await denied(connection,'SET ROLE quokka_ad_job_worker_login')
            await denied(connection,'INSERT INTO public.ad_job_events(job_id,store_id,version,state) VALUES($1,$2,99,\'accepted\')',UUID(created.id),STORE)
            # RLS rejects forged creator even though the connection can INSERT job inputs.
            await denied(connection,'INSERT INTO public.ad_jobs(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) '
                "SELECT $1,store_id,$2,'forged-creator-key',request_hash,input_snapshot FROM public.ad_jobs WHERE id=$3",
                uuid4(),B,UUID(created.id))
        processing=await worker.advance(UUID(created.id),0,'processing')
        assert processing.version==1
        await missing(worker.advance(UUID(created.id),0,'failed'),'VERSION_CONFLICT')
        await missing(worker.advance(UUID(created.id),1,'processing'),'TRANSITION_REJECTED')
        uncertain=await worker.advance(UUID(created.id),1,'needs_reconciliation')
        assert uncertain.version==2
        await missing(worker.advance(UUID(created.id),2,'processing'),'TRANSITION_REJECTED')
        failed=await worker.advance(UUID(created.id),2,'failed')
        assert failed.version==3
        await missing(worker.advance(UUID(created.id),3,'processing'),'TRANSITION_REJECTED')
        events,next_after=await repo.events(A,STORE,UUID(created.id),limit=2)
        assert [e.version for e in events]==[0,1] and next_after==1
        events,next_after=await repo.events(A,STORE,UUID(created.id),limit=2,after_version=next_after)
        assert [e.state for e in events]==['needs_reconciliation','failed'] and next_after is None
        await denied(admin,'UPDATE public.ad_jobs SET input_snapshot=$1::jsonb WHERE id=$2','{}',UUID(created.id),error_type=asyncpg.RaiseError)
        await denied(admin,'DELETE FROM public.ad_job_events WHERE job_id=$1',UUID(created.id),error_type=asyncpg.RaiseError)
        print('PASS: no owner self-grant/state/history writes, worker-only CAS, append-only events, no uncertain retry',flush=True)

        await admin.execute('UPDATE public.store_memberships SET revoked_at=now() WHERE store_id=$1 AND user_id=$2',STORE,A)
        await missing(repo.get_job(A,STORE,UUID(created.id)),'STORE_NOT_FOUND')
        await missing(repo.list_menus(A,STORE),'STORE_NOT_FOUND')
        await missing(repo.list_business_sessions(A,STORE),'STORE_NOT_FOUND')
        await missing(repo.list_jobs(A,STORE),'STORE_NOT_FOUND')
        await missing(repo.submit(A,STORE,'initial-ad-request',VALUES),'STORE_NOT_FOUND')
        await missing(worker.advance(UUID(pair[0][0].id),0,'processing'),'TRANSITION_REJECTED')
        await admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1 AND user_id=$2',STORE,A)

        pending_id=uuid4()
        entered=asyncio.Event()
        async def cancelled_insert():
            async with repo.database.transaction(A,write=True) as connection:
                await connection.execute('INSERT INTO public.ad_jobs(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) '
                    "SELECT $1,store_id,created_by,'cancelled-insert-01',request_hash,input_snapshot FROM public.ad_jobs WHERE id=$2",pending_id,UUID(created.id))
                entered.set()
                await connection.execute('SELECT pg_sleep(10)')
        task=asyncio.create_task(cancelled_insert())
        await asyncio.wait_for(entered.wait(),5)
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass
        else: raise AssertionError('Cancellation did not propagate')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM public.ad_jobs WHERE id=$1)',pending_id)
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM public.ad_job_events WHERE job_id=$1)',pending_id)
        timed_id=uuid4()
        async def timed_insert():
            async with OwnerDatabase(owner_pool,timeout=.5).transaction(A,write=True) as connection:
                await connection.execute('INSERT INTO public.ad_jobs(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) '
                    "SELECT $1,store_id,created_by,'timed-out-insert-01',request_hash,input_snapshot FROM public.ad_jobs WHERE id=$2",timed_id,UUID(created.id))
                await connection.execute('SELECT pg_sleep(10)')
        await missing(timed_insert(),'SERVICE_UNAVAILABLE')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM public.ad_jobs WHERE id=$1)',timed_id)
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM public.ad_job_events WHERE job_id=$1)',timed_id)
        async with owner_pool.acquire() as connection:
            assert await connection.fetchval("SELECT current_setting('quokka.user_id',true)") in (None,'')
            assert not await connection.fetch('SELECT id FROM public.stores')
        assert [s.id for s in (await repo.list_stores(B))[0]]==[str(OTHER)]
        print('PASS: revocation blocks replay/start, timeout/cancellation roll back job+event and actor context, pool reuse',flush=True)

        # A new repository/pool sees committed jobs after application restart.
        await worker.advance(UUID(pair[0][0].id),0,'processing')
        await owner_pool.close()
        owner_pool=await asyncpg.create_pool(user='quokka_owner_api_login',min_size=0,max_size=1,**options)
        pools.append(owner_pool)
        repo=OwnerRepository(OwnerDatabase(owner_pool))
        assert (await repo.get_job(A,STORE,UUID(created.id))).state=='failed'
        assert (await repo.get_job(A,STORE,UUID(pair[0][0].id))).state=='processing'
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'keys':[jwk()]}))) as auth_http:
            verifier=JwtVerifier(SETTINGS,auth_http)
            application=create_app(owner_runtime=OwnerRuntime(verifier,repo))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='https://in-process.invalid') as client:
                headers={'authorization':'Bearer '+token(),'idempotency-key':'http-admission-001'}
                for endpoint in ('menus','business-sessions'):
                    response=await client.get(f'/owner/stores/{STORE}/{endpoint}?limit=1',headers=headers)
                    assert response.status_code==200,response.text
                    assert response.headers['cache-control']=='no-store' and response.json()['next_after']
                    other={'authorization':'Bearer '+token(claims={'sub':str(B)})}
                    assert (await client.get(f'/owner/stores/{STORE}/{endpoint}',headers=other)).status_code==404
                response=await client.post(f'/owner/stores/{STORE}/ad-jobs',headers=headers,json=VALUES.model_dump())
                assert response.status_code==202,response.text
                assert response.headers['cache-control']=='no-store'
                identity=response.json()['item']['id']
                history=await client.get(f'/owner/stores/{STORE}/ad-jobs?limit=1',headers=headers)
                assert history.status_code==200 and history.json()['items'][0]['id']==identity
                assert history.headers['cache-control']=='no-store'
                response=await client.get(f'/owner/stores/{STORE}/ad-jobs/{identity}',headers=headers)
                assert response.status_code==200 and response.json()['item']['state']=='accepted'
                other={'authorization':'Bearer '+token(claims={'sub':str(B)})}
                assert (await client.get(f'/owner/stores/{STORE}/ad-jobs/{identity}',headers=other)).status_code==404
            from app import owner_dev
            @asynccontextmanager
            async def test_verifier(settings):
                yield verifier
            environment={
                'OWNER_DATABASE_URL':f'postgresql://quokka_owner_api_login:{password}@127.0.0.1:{port}/postgres',
                'DATABASE_SSL_ROOT_CERT':str(certificate),'DATABASE_POOL_MAX_SIZE':'1',
                'SUPABASE_URL':SETTINGS.project_url,'SUPABASE_JWT_AUDIENCE':SETTINGS.audience,
                'SUPABASE_JWT_ALGORITHMS':'ES256,RS256','LOG_LEVEL':'WARNING'}
            def local_coordinates(settings):
                return settings.host=='127.0.0.1' and settings.port==port and settings.user=='quokka_owner_api_login'
            with (process_environment(environment),patch.object(owner_dev,'matches_development_project',local_coordinates),
                  patch.object(owner_dev,'jwt_verifier',test_verifier)):
                application=owner_dev.create_app()
                async with application.router.lifespan_context(application):
                    actual_pool=application.state.owner_runtime.repository.database.pool
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='https://factory.invalid') as client:
                        response=await client.get('/owner/stores',headers={'authorization':'Bearer '+token()})
                        assert response.status_code==200 and [r['id'] for r in response.json()['items']]==[str(STORE)]
                assert application.state.owner_runtime is None and actual_pool._closed
        # Existing public/image audit contracts remain compatible with new tables.
        for role,image in (('quokka_public_reader',False),('quokka_public_image_reader',True)):
            connection=await asyncpg.connect(user=role,**options)
            try:
                async with connection.transaction(readonly=True):
                    result=await audit_thumbnail_reader(connection) if image else await audit_public_reader(connection,thumbnails=True)
                    assert result.passed
                    await denied(connection,'SELECT id FROM public.ad_jobs')
                    await denied(connection,'SELECT user_id FROM public.store_memberships')
            finally: await connection.close()
        print('PASS: restart preserves processing without requeue, actual signed-JWT HTTP and factory TLS/cleanup, public/image roles isolated',flush=True)
    finally:
        for pool in pools:
            await pool.close()
        await admin.close()


if __name__=='__main__':
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
