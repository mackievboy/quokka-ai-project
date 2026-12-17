"""Candidate management/source SQL in a new localhost TLS cluster only.

No .env, Supabase, shared DB, R2, model call, deployment or production cleanup.
"""
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
import ssl
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import asyncpg
import test_owner_ad_jobs_postgres as base

from app.security.store_access import audit_owner_connection
from app.security.public_read_db import audit_public_reader, audit_thumbnail_reader
from app.core.management_database import (ManagementDatabase, SourceReaderDatabase,
    audit_management_connection, audit_source_reader)
from app.services.source_assets import JobSourceReader, SourceAssetRepository, OriginalUpload
from app.services.source_jpeg import SourceJPEGLimits, inspect_source_jpeg
from app.services.ad_jobs_sql import OwnerRepository
from app.schemas.ad_jobs import JobCreate
from app.services.ad_execution import ExecutionError
from app.services.owner_management import ManagementRepository
from app.services.owner_management import ManagementRuntime
from app.services.source_jpeg import SourceJPEGDecoder
from app.services.storage import R2PrivateStore,WriteCredentials
from app.owner_management_dev import assemble_management
from app import owner_management_dev
import httpx
from app.services.owner_management_values import MenuValues, BusinessSessionValues


async def reject(connection, sql, *args, error=asyncpg.PostgresError):
    try:
        async with connection.transaction():
            await connection.execute(sql, *args)
    except error:
        return
    raise AssertionError('Expected SQL rejection did not occur')


async def run(port, password, certificate):
    await base.run(port, password, certificate)
    options = dict(host='127.0.0.1', port=port, database='postgres', password=password,
                   ssl=ssl.create_default_context(cafile=str(certificate)))
    admin = await asyncpg.connect(user='postgres', **options)
    connections = []
    pools = []
    try:
        migration = (base.launcher.ROOT/'supabase/migrations/202612170002_owner_management_sources_candidate.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(migration.replace('COMMIT;', 'SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Migration failure injection did not fail')
        assert await admin.fetchval("SELECT to_regclass('public.owner_source_assets')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_owner_management')")
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_name='menus' AND column_name='description')")
        await admin.execute(migration)
        await admin.execute((base.launcher.ROOT/'supabase/migrations/202612170003_source_reader_job_scope.sql').read_text(encoding='utf-8'))
        await admin.execute("ALTER ROLE quokka_owner_management_login PASSWORD '"+password+"'")
        await admin.execute("ALTER ROLE quokka_owner_source_reader PASSWORD '"+password+"'")
        manager = await asyncpg.connect(user='quokka_owner_management_login', **options)
        connections.append(manager)
        async with manager.transaction(readonly=True):
            await audit_management_connection(manager)
        await admin.execute('GRANT UPDATE(is_public_eligible) ON public.stores TO quokka_owner_management')
        try:
            async with manager.transaction(readonly=True):
                await base.missing(audit_management_connection(manager),'SERVICE_UNAVAILABLE')
        finally:
            await admin.execute('REVOKE UPDATE(is_public_eligible) ON public.stores FROM quokka_owner_management')
        management_pool=await asyncpg.create_pool(user='quokka_owner_management_login',min_size=0,max_size=1,**options)
        source_pool=await asyncpg.create_pool(user='quokka_owner_source_reader',min_size=0,max_size=1,**options)
        pools.extend((management_pool,source_pool))
        database=ManagementDatabase(management_pool)
        source_repository=SourceAssetRepository(database)
        reader=JobSourceReader(SourceReaderDatabase(source_pool))
        async with source_pool.acquire() as connection:
            async with connection.transaction(readonly=True):
                await audit_source_reader(connection)
                assert not await connection.fetchval("SELECT has_column_privilege(current_user,'public.owner_source_assets','revoked_at','UPDATE')")
                await reject(connection,'UPDATE public.owner_source_assets SET revoked_at=CURRENT_TIMESTAMP',error=asyncpg.ReadOnlySQLTransactionError)

        @asynccontextmanager
        async def actor(value):
            async with manager.transaction():
                await manager.execute('SET TRANSACTION READ WRITE')
                await manager.fetchval("SELECT set_config('quokka.user_id',$1,true)", str(value))
                yield manager

        store, foreign = uuid4(), uuid4()
        await admin.executemany("INSERT INTO public.stores(id,name,category_code) VALUES($1,'Synthetic management store','fixture-food')", [(store,), (foreign,)])
        await admin.executemany('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',
                                [(store,base.A),(store,base.C),(foreign,base.B)])
        menu, other_menu, session, asset, other_asset, job = (uuid4() for _ in range(6))
        expiry = datetime.now(timezone.utc)+timedelta(hours=1)
        async with actor(base.A) as connection:
            assert await connection.fetchval('SELECT id FROM public.stores WHERE id=$1', foreign) is None
            await connection.execute("INSERT INTO public.menus(id,store_id,name,price,description,is_selling) VALUES($1,$2,'Menu',0,'Owner menu facts',true)", menu,store)
            await connection.execute("INSERT INTO public.menus(id,store_id,name) VALUES($1,$2,'Second menu')", other_menu,store)
            await reject(connection,"INSERT INTO public.menus(id,store_id,name) VALUES($1,$2,'Foreign')",uuid4(),foreign,error=asyncpg.InsufficientPrivilegeError)
            await reject(connection,'UPDATE public.stores SET is_public_eligible=true WHERE id=$1',store,error=asyncpg.InsufficientPrivilegeError)
            await reject(connection,"INSERT INTO public.stores(id,name,category_code) VALUES($1,'Self granted','fixture-food')",uuid4(),error=asyncpg.InsufficientPrivilegeError)
            await reject(connection,'INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)',foreign,base.A,error=asyncpg.InsufficientPrivilegeError)
            await connection.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status) VALUES($1,$2,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP+interval '1 hour','confirmed')",session,store)
            await reject(connection,'UPDATE public.business_sessions SET latitude=37 WHERE id=$1',session,error=asyncpg.CheckViolationError)
            await connection.execute('UPDATE public.business_sessions SET latitude=37,longitude=127 WHERE id=$1',session)
            await connection.execute("INSERT INTO public.owner_source_assets(id,store_id,created_by,idempotency_key,content_type,byte_length,sha256,width,height,reservation_expires_at) VALUES($1,$2,$3,'synthetic-upload-001','image/jpeg',100,repeat('a',64),4,3,$4)",asset,store,base.A,expiry)
            assert await connection.fetchval('SELECT state FROM public.owner_source_assets WHERE id=$1',asset)=='pending'
            await reject(connection,'UPDATE public.menus SET image_asset_id=$1 WHERE id=$2',asset,menu,error=asyncpg.RaiseError)
            await connection.execute("INSERT INTO public.ad_jobs(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) VALUES($1,$2,$3,'synthetic-ad-source-001',repeat('b',64),'{\"schema_version\":1}'::jsonb)",job,store,base.A)
            await reject(connection,'INSERT INTO public.owner_ad_job_sources(job_id,store_id,source_asset_id,created_by) VALUES($1,$2,$3,$4)',job,store,asset,base.A,error=asyncpg.InsufficientPrivilegeError)
            await connection.execute('UPDATE public.owner_source_assets SET stored_at=CURRENT_TIMESTAMP WHERE id=$1',asset)
            await connection.execute('UPDATE public.menus SET image_asset_id=$1,is_featured=true WHERE id=$2',asset,menu)
            await connection.execute('UPDATE public.stores SET photo_asset_id=$1,description=$2 WHERE id=$3',asset,'Owner store introduction',store)
            await reject(connection,'UPDATE public.menus SET is_featured=true WHERE id=$1',other_menu,error=asyncpg.UniqueViolationError)
            await connection.execute('INSERT INTO public.owner_ad_job_sources(job_id,store_id,source_asset_id,created_by) VALUES($1,$2,$3,$4)',job,store,asset,base.A)
            await reject(connection,'UPDATE public.owner_ad_job_sources SET source_asset_id=$1 WHERE job_id=$2',asset,job,error=asyncpg.InsufficientPrivilegeError)
            await reject(connection,"UPDATE public.owner_source_assets SET sha256=repeat('b',64) WHERE id=$1",asset,error=asyncpg.InsufficientPrivilegeError)
            await reject(connection,'UPDATE public.owner_source_assets SET stored_at=NULL WHERE id=$1',asset,error=asyncpg.RaiseError)
            await connection.execute("INSERT INTO public.owner_management_requests(store_id,created_by,operation,idempotency_key,request_sha256,menu_id) VALUES($1,$2,'create_menu','synthetic-menu-key-001',repeat('c',64),$3)",store,base.A,menu)
            rolled_back = uuid4()
            try:
                async with connection.transaction():
                    await connection.execute("INSERT INTO public.menus(id,store_id,name) VALUES($1,$2,'Must rollback')",rolled_back,store)
                    await connection.execute("INSERT INTO public.owner_management_requests(store_id,created_by,operation,idempotency_key,request_sha256,menu_id) VALUES($1,$2,'create_menu','synthetic-menu-key-001',repeat('c',64),$3)",store,base.A,rolled_back)
            except asyncpg.UniqueViolationError:
                pass
            else:
                raise AssertionError('Duplicate receipt accepted')
            assert await connection.fetchval('SELECT id FROM public.menus WHERE id=$1',rolled_back) is None
        print('PASS: candidate rollback, real management LOGIN, private store writes, immutable pending/completed source, atomic request receipt rollback',flush=True)
        resolved=await reader.resolve_job_source(store,job)
        assert resolved.source_asset_id==asset and resolved.source_sha256=='a'*64
        await base.missing(reader.resolve_job_source(foreign,job),'JOB_SOURCE_NOT_READY')
        async with source_pool.acquire() as connection:
            async with connection.transaction(readonly=True):
                for table,column in (('stores','id'),('ad_jobs','id'),('store_memberships','user_id'),
                                     ('owner_source_assets','id'),('owner_ad_job_sources','job_id')):
                    assert not await connection.fetch(f'SELECT {column} FROM public.{table}')
                for column in ('created_by','created_at'):
                    assert not await connection.fetchval("SELECT has_column_privilege(current_user,'public.owner_ad_job_sources',$1,'SELECT')",column)
        async with reader.database.transaction(store_id=store,job_id=job) as connection:
            assert [r['id'] for r in await connection.fetch('SELECT id FROM public.stores')]==[store]
            assert [r['id'] for r in await connection.fetch('SELECT id FROM public.ad_jobs')]==[job]
            assert [r['user_id'] for r in await connection.fetch('SELECT user_id FROM public.store_memberships')]==[base.A]
        async with source_pool.acquire() as connection:
            assert not await connection.fetch('SELECT id FROM public.ad_jobs')
        print('PASS: source-reader single store/job/creator scope, missing scope denial, unused columns revoked and pooled context reset',flush=True)

        from test_source_jpeg import jpeg
        limits=SourceJPEGLimits(10485760,4096,4096,12000000)
        photo=inspect_source_jpeg(jpeg(),content_type='image/jpeg',limits=limits)
        class FailingStore:
            async def ensure(self,binding,artifact,body,remaining,**kwargs):
                # max_size=1 proves the committed reservation released its DB lease.
                async with database.transaction(base.A) as connection:
                    assert await connection.fetchval('SELECT state FROM public.owner_source_assets WHERE id=$1',binding[1])=='pending'
                raise ExecutionError('STORAGE_READ_UNCERTAIN')
        await base.missing(OriginalUpload(source_repository,FailingStore()).upload(base.A,store,
            'synthetic-service-upload-001',photo,expires_at=expiry,remaining=2),'SERVICE_UNAVAILABLE')
        pending,replayed=await source_repository.reserve(base.A,store,'synthetic-service-upload-001',photo,expires_at=expiry)
        assert replayed and pending['stored_at'] is None
        class VerifiedStore:
            def __init__(self): self.calls=0;self.objects={}
            async def ensure(self,binding,artifact,body,remaining,**kwargs):
                self.calls+=1
                artifact.verify(body,'image/jpeg')
                self.objects[artifact.object_key(binding)]=body
                return dict(object_key=artifact.object_key(binding),content_type='image/jpeg',
                    byte_length=len(body),sha256=artifact.sha256)
            async def fetch(self,binding,artifact,remaining):
                return self.objects[artifact.object_key(binding)]
        storage=VerifiedStore()
        upload=OriginalUpload(source_repository,storage)
        completed,replayed=await upload.upload(base.A,store,'synthetic-service-upload-001',photo,expires_at=expiry,remaining=2)
        assert replayed and completed['state']=='completed' and completed['id']==pending['id']
        assert (await upload.upload(base.A,store,'synthetic-service-upload-001',photo,expires_at=expiry,remaining=2))[1]
        assert storage.calls==1
        changed_photo=inspect_source_jpeg(jpeg(exif=True),content_type='image/jpeg',limits=limits)
        await base.missing(upload.upload(base.A,store,'synthetic-service-upload-001',changed_photo,
            expires_at=expiry,remaining=2),'IDEMPOTENCY_CONFLICT')
        repository=OwnerRepository(database,source_assets=source_repository)
        values=JobCreate(menu_ids=[str(menu)],featured_menu_id=str(menu),session_id=str(session),source_asset_id=str(completed['id']))
        admitted,replayed=await repository.submit(base.A,store,'synthetic-admission-source-001',values)
        assert not replayed
        assert (await repository.submit(base.A,store,'synthetic-admission-source-001',values))[1]
        service_job=UUID(admitted.id)
        service_source=await reader.resolve_job_source(store,service_job)
        assert service_source.source_asset_id==completed['id'] and service_source.source_sha256==photo.sha256
        assert service_source.store_intro=='Owner store introduction' and service_source.featured_description=='Owner menu facts'
        await admin.execute("UPDATE public.stores SET description='Changed after admission' WHERE id=$1",store)
        assert (await reader.resolve_job_source(store,service_job)).store_intro=='Owner store introduction'
        pending_only,_=await source_repository.reserve(base.A,store,'synthetic-pending-only-001',photo,expires_at=expiry)
        invalid=values.model_copy(update={'source_asset_id':str(pending_only['id'])})
        await base.missing(repository.submit(base.A,store,'synthetic-invalid-source-001',invalid),'INVALID_SELECTION')
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM public.ad_jobs WHERE store_id=$1 AND idempotency_key='synthetic-invalid-source-001')",store)
        print('PASS: exact management/source-reader audits, extra privilege denial, pending preserved on storage failure, same-key recovery, atomic ad/source binding and frozen owner facts',flush=True)

        management=ManagementRepository(database)
        menu_values=MenuValues(name='Managed menu',price=1000,currency='KRW',is_selling=True,
            is_sold_out=False,is_public=False,display_order=1,description='Menu owner facts',
            is_featured=True,image_asset_id=str(completed['id']))
        created,replayed=await management.create_resource(base.A,store,'synthetic-managed-menu-001','menu',menu_values)
        assert not replayed and created['is_featured'] and created['image_asset_id']==completed['id']
        assert (await management.create_resource(base.A,store,'synthetic-managed-menu-001','menu',menu_values))[1]
        managed_menu=created['id']
        updated=await management.update(base.A,store,{'price':0,'is_sold_out':True},kind='menu',identity=managed_menu,expected_updated_at=created['updated_at'])
        assert updated['price']==0 and updated['is_sold_out']
        await base.missing(management.update(base.A,store,{'name':'Stale'},kind='menu',identity=managed_menu,expected_updated_at=created['updated_at']),'VERSION_CONFLICT')
        await base.missing(management.update(base.A,store,{'is_public_eligible':True}),'VALIDATION_ERROR')
        await base.missing(management.update(base.A,store,{'category_code':'missing-catalog'}),'VALIDATION_ERROR')
        await base.missing(management.get_store(base.B,store),'STORE_NOT_FOUND')
        await management.delete(base.A,store,kind='menu',identity=managed_menu)
        await base.missing(management.get_resource(base.A,store,managed_menu,'menu'),'MENU_NOT_FOUND')
        await base.missing(management.create_resource(base.A,store,'synthetic-managed-menu-001','menu',menu_values),'MENU_NOT_FOUND')
        sessions=BusinessSessionValues(start_at=expiry+timedelta(days=1),end_at=expiry+timedelta(days=1,hours=2),status='confirmed',is_closed_all=False,is_public=False)
        created,_=await management.create_resource(base.A,store,'synthetic-managed-session-001','session',sessions)
        await base.missing(management.create_resource(base.A,store,'synthetic-managed-session-002','session',sessions),'SESSION_OVERLAP')
        updated=await management.update(base.A,store,{'is_closed_all':True},kind='session',identity=created['id'])
        assert updated['is_closed_all']
        await management.delete(base.A,store,kind='session',identity=created['id'])
        rows,_=await management.list_managed(base.A,store,'menu')
        assert managed_menu not in {row['id'] for row in rows}
        print('PASS: management repository create/replay, atomic featured switch, update/CAS, protected fields, active catalog, tombstone replay and serialized session overlap',flush=True)

        # Real JWT -> real limited SQL -> actual JPEG decoder -> mock R2 -> SQL.
        @asynccontextmanager
        async def no_io(application): yield
        decoder=SourceJPEGDecoder(limits,concurrency=1)
        jwks=httpx.AsyncClient(transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'keys':[base.jwk()]})))
        try:
            verifier=base.JwtVerifier(base.SETTINGS,jwks)
            runtime=ManagementRuntime(verifier,management,decoder=decoder,
                uploader=OriginalUpload(management.sources,storage),reservation_seconds=300)
            application=assemble_management(runtime,lifespan_handler=no_io)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='https://localhost.invalid') as client:
                headers={'authorization':'Bearer '+base.token(),'idempotency-key':'synthetic-http-source-001','content-type':'image/jpeg'}
                response=await client.post(f'/owner/stores/{store}/source-assets',headers=headers,content=photo.body)
                assert response.status_code==201,response.text
                http_asset=response.json()['item']['id']
                assert 'object_key' not in response.json()['item'] and response.json()['item']['state']=='completed'
                response=await client.get(f'/owner/stores/{store}/source-assets/{http_asset}/content',headers=headers)
                assert response.status_code==200 and response.content==photo.body
                assert response.headers['cache-control']=='no-store'
                response=await client.get(f'/owner/stores/{store}/menus?view=management',headers=headers)
                assert response.status_code==200 and 'description' in response.json()['items'][0]
                response=await client.post(f'/owner/stores/{store}/menus',headers={**headers,'idempotency-key':'synthetic-http-menu-001','content-type':'application/json'},
                    json={'name':'HTTP menu','price':5000,'description':'Owner HTTP facts','image_asset_id':http_asset})
                assert response.status_code==201,response.text
                response=await client.patch(f'/owner/stores/{store}',headers={**headers,'content-type':'application/json'},json={'photo_asset_id':http_asset})
                assert response.status_code==200 and response.json()['item']['photo_asset_id']==http_asset
                response=await client.get(f'/owner/stores/{store}',headers={'authorization':'Bearer '+base.token(claims={'sub':str(base.B)})})
                assert response.status_code==404
        finally:
            await decoder.aclose();await jwks.aclose()
        # Existing public LOGIN serves active catalogs, with no owner write pool.
        public_pool=await asyncpg.create_pool(user='quokka_public_reader',min_size=0,max_size=1,**options)
        pools.append(public_pool)
        from app.services.public_read_source import PublicReadRuntime
        from app.services.public_read_sql import SQLPublicReadSource
        from app.core.cursor import CursorCodec
        public=base.create_app(public_read_runtime=PublicReadRuntime(SQLPublicReadSource(public_pool,thumbnails=True),
            CursorCodec(b'synthetic-management-catalog'*2,'test','v1',lambda:datetime.now(timezone.utc))),lifespan_handler=no_io)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=public),base_url='https://localhost.invalid') as client:
            for endpoint in ('categories','regions'):
                response=await client.get('/'+endpoint)
                assert response.status_code==200 and response.json()['items'],response.text
        # Actual environment factory opens/closes its own audited pool. Storage is
        # deliberately unconfigured: management works, raw uploads fail closed.
        from check_public_read_runtime import process_environment
        environment={'MANAGEMENT_DATABASE_URL':f'postgresql://quokka_owner_management_login:{password}@127.0.0.1:{port}/postgres',
            'DATABASE_SSL_ROOT_CERT':str(certificate),'DATABASE_POOL_MAX_SIZE':'1',
            'SUPABASE_URL':base.SETTINGS.project_url,'SUPABASE_JWT_AUDIENCE':base.SETTINGS.audience,
            'SUPABASE_JWT_ALGORITHMS':'ES256,RS256','LOG_LEVEL':'WARNING'}
        @asynccontextmanager
        async def injected_verifier(settings):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'keys':[base.jwk()]}))) as transport:
                yield base.JwtVerifier(base.SETTINGS,transport)
        coordinates=lambda settings:settings.host=='127.0.0.1' and settings.port==port and settings.user=='quokka_owner_management_login'
        with process_environment(environment),patch.object(owner_management_dev,'matches_development_project',coordinates),patch.object(owner_management_dev,'jwt_verifier',injected_verifier):
            actual=owner_management_dev.create_app()
            async with actual.router.lifespan_context(actual):
                actual_pool=actual.state.owner_runtime.repository.database.pool
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=actual),base_url='https://localhost.invalid') as client:
                    headers={'authorization':'Bearer '+base.token(),'idempotency-key':'synthetic-disabled-storage-001','content-type':'image/jpeg'}
                    assert (await client.get(f'/owner/stores/{store}',headers=headers)).status_code==200
                    assert (await client.post(f'/owner/stores/{store}/source-assets',headers=headers,content=photo.body)).status_code==503
            assert actual.state.owner_runtime is None and actual_pool._closed
        # Exercise the configured provider path with the real signed R2 adapter.
        objects={};r2_methods=[]
        async def temporary_credentials(object_key,remaining):
            assert object_key.startswith('stores/'+str(store)+'/sources/')
            return WriteCredentials(object_key,'synthetic-id','synthetic-secret','synthetic-session',
                datetime.now(timezone.utc)+timedelta(minutes=1))
        def mock_r2(request):
            r2_methods.append(request.method)
            path=request.url.path
            if request.method=='PUT':
                assert request.headers['if-none-match']=='*'
                if path in objects: return httpx.Response(412)
                objects[path]=request.content
                return httpx.Response(200)
            assert request.method=='GET'
            if path not in objects: return httpx.Response(404)
            return httpx.Response(200,content=objects[path],headers={'content-type':'image/jpeg'})
        def storage_factory():
            return R2PrivateStore('https://'+'a'*32+'.r2.cloudflarestorage.com','synthetic-originals',
                temporary_credentials,max_bytes=10485760,transport=httpx.MockTransport(mock_r2))
        configured={**environment,'OWNER_SOURCE_STORAGE_FACTORY':'synthetic_storage:create',
                    'OWNER_SOURCE_RESERVATION_SECONDS':'300'}
        with (process_environment(configured),patch.object(owner_management_dev,'matches_development_project',coordinates),
              patch.object(owner_management_dev,'jwt_verifier',injected_verifier),
              patch.object(owner_management_dev,'import_module',return_value=SimpleNamespace(create=storage_factory))):
            actual=owner_management_dev.create_app()
            async with actual.router.lifespan_context(actual):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=actual),base_url='https://localhost.invalid') as client:
                    headers={'authorization':'Bearer '+base.token(),'idempotency-key':'synthetic-configured-source-001','content-type':'image/jpeg'}
                    response=await client.post(f'/owner/stores/{store}/source-assets',headers=headers,content=photo.body)
                    assert response.status_code==201,response.text
                    uploaded=response.json()['item']['id']
                    response=await client.get(f'/owner/stores/{store}/source-assets/{uploaded}/content',headers=headers)
                    assert response.status_code==200 and response.content==photo.body
            assert actual.state.owner_runtime is None
        assert r2_methods==['GET','PUT','GET','GET'],r2_methods
        print('PASS: signed-JWT management/raw JPEG HTTP with actual limited SQL, private original bytes, public catalogs, real factory TLS/cleanup and unconfigured storage 503',flush=True)
        print('PASS: configured storage factory, actual R2 signing/immutable PUT and authenticated GET via MockTransport, original bytes unchanged',flush=True)

        async with actor(base.B) as connection:
            assert not await connection.fetch('SELECT id FROM public.owner_source_assets WHERE store_id=$1',store)
            await connection.execute("INSERT INTO public.owner_source_assets(id,store_id,created_by,idempotency_key,content_type,byte_length,sha256,width,height,reservation_expires_at) VALUES($1,$2,$3,'synthetic-upload-002','image/jpeg',100,repeat('d',64),4,3,$4)",other_asset,foreign,base.B,expiry)
            await connection.execute('UPDATE public.owner_source_assets SET stored_at=CURRENT_TIMESTAMP WHERE id=$1',other_asset)
            assert await connection.execute('UPDATE public.menus SET price=999 WHERE id=$1',menu)=='UPDATE 0'
        async with actor(base.A) as connection:
            await reject(connection,'UPDATE public.menus SET image_asset_id=$1 WHERE id=$2',other_asset,menu,error=asyncpg.RaiseError)
            await connection.execute('UPDATE public.owner_source_assets SET revoked_at=CURRENT_TIMESTAMP WHERE id=$1',asset)
            await reject(connection,'UPDATE public.owner_source_assets SET revoked_at=NULL WHERE id=$1',asset,error=asyncpg.RaiseError)
            await connection.execute('UPDATE public.menus SET price=6000 WHERE id=$1',menu)
            await connection.execute('UPDATE public.menus SET deleted_at=CURRENT_TIMESTAMP WHERE id=$1',menu)
            await connection.execute('UPDATE public.menus SET is_featured=true WHERE id=$1',other_menu)
            assert await connection.execute('UPDATE public.menus SET deleted_at=NULL WHERE id=$1',menu)=='UPDATE 0'
        # Privileged maintenance still cannot replace bytes or rewrite a binding.
        await reject(admin,"UPDATE public.owner_source_assets SET sha256=repeat('e',64) WHERE id=$1",asset,error=asyncpg.RaiseError)
        await reject(admin,'DELETE FROM public.owner_ad_job_sources WHERE job_id=$1',job,error=asyncpg.RaiseError)
        # Current JWT actor loses SQL access as soon as membership is revoked.
        await admin.execute('UPDATE public.store_memberships SET revoked_at=CURRENT_TIMESTAMP WHERE store_id=$1 AND user_id=$2',store,base.A)
        await base.missing(reader.resolve_job_source(store,service_job),'JOB_SOURCE_NOT_READY')
        async with actor(base.A) as connection:
            assert not await connection.fetch('SELECT id FROM public.owner_source_assets WHERE store_id=$1',store)
            assert await connection.execute('UPDATE public.menus SET price=7000 WHERE id=$1',other_menu)=='UPDATE 0'
        async with actor(base.C) as connection:
            assert await connection.fetchval('SELECT id FROM public.owner_source_assets WHERE id=$1',asset)==asset
        # Empty actor context never inherits the previous pooled request.
        assert not await manager.fetch('SELECT id FROM public.owner_source_assets')
        print('PASS: source cross-store denial, revocation, co-manager, retained tombstones, one active featured menu, actor context cleanup',flush=True)

        for role,image in (('quokka_owner_api_login',None),('quokka_ad_job_worker_login','worker'),
                           ('quokka_public_reader',False),('quokka_public_image_reader',True)):
            connection = await asyncpg.connect(user=role,**options)
            connections.append(connection)
            async with connection.transaction(readonly=True):
                if image is None or image=='worker':
                    await audit_owner_connection(connection,worker=image=='worker')
                else:
                    result = await audit_thumbnail_reader(connection) if image else await audit_public_reader(connection,thumbnails=True)
                    assert result.passed
                await reject(connection,'SELECT id FROM public.owner_source_assets',error=asyncpg.InsufficientPrivilegeError)
        print('PASS: old owner/worker/public/image exact grants and RLS audits unchanged; source access unavailable to old roles',flush=True)
    finally:
        for pool in pools:
            await pool.close()
        for connection in connections:
            await connection.close()
        await admin.close()


if __name__=='__main__':
    base.launcher.run_database_checks=run
    raise SystemExit(base.launcher.main())
