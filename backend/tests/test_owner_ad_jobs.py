"""Candidate owner API/auth/schema tests. Generated JWTs and fake services only."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime,timezone
import json
import hashlib
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,patch
from uuid import UUID,uuid4

import httpx
from pydantic import ValidationError

from app.main import create_app
from app.core.config import ConfigurationError
from app.core.owner_database import load_owner_database
from app.schemas.ad_jobs import JobCreate,JobView,JobEvent,StoreView,idempotency_key
from app.security.jwt import JwtVerifier
from app.security.store_access import OwnerError,OwnerUnavailable,audit_owner_connection,OWNER_COLUMNS,OWNER_INSERT
from app.services.ad_jobs import OwnerRuntime
from test_auth import SETTINGS,token,jwk,OTHER_KEY,USER_ID

SID='00000000-0000-4000-8000-000000000001'
MENU='00000000-0000-4000-8000-000000000101'
SESSION='00000000-0000-4000-8000-000000000201'
VALUES=dict(menu_ids=[MENU],featured_menu_id=MENU,session_id=SESSION)
NOW=datetime(2026,12,8,tzinfo=timezone.utc)
SNAPSHOT=dict(schema_version=1,store=dict(id=SID,name='Synthetic',category_code='food',category_name='Food'),
    menus=[dict(id=MENU,name='Menu',price=0,currency='KRW',is_sold_out=False)],
    session=dict(id=SESSION,start_at='2026-12-08T00:00:00Z',end_at='2026-12-08T01:00:00Z',
                 region_code=None,place_name=None,latitude=None,longitude=None),
    featured_menu_id=MENU,mood=None,promotion=None)


def job():
    return JobView.model_validate_json(json.dumps(dict(id=str(uuid4()),store_id=SID,state='accepted',
        version=0,input_snapshot=SNAPSHOT,created_at=NOW.isoformat(),updated_at=NOW.isoformat())))


class FakeRepository:
    def __init__(self):
        self.calls=[]
        self.jobs={}
    def allowed(self,actor,store):
        if str(actor)!=USER_ID or str(store)!=SID:
            raise OwnerError('STORE_NOT_FOUND')
    async def list_stores(self,actor,**kwargs):
        self.calls.append(('list',actor,kwargs))
        return [StoreView(id=SID,name='Synthetic',category_code='food')],None
    async def submit(self,actor,store,key,values):
        self.allowed(actor,store)
        self.calls.append(('submit',actor,store))
        fingerprint=values.fingerprint()
        if key in self.jobs:
            previous,value=self.jobs[key]
            if previous!=fingerprint:
                raise OwnerError('IDEMPOTENCY_CONFLICT')
            return value,True
        value=job()
        self.jobs[key]=(fingerprint,value)
        return value,False
    async def get_job(self,actor,store,identity):
        self.allowed(actor,store)
        for _,value in self.jobs.values():
            if value.id==str(identity): return value
        raise OwnerError('JOB_NOT_FOUND')
    async def events(self,actor,store,identity,**kwargs):
        await self.get_job(actor,store,identity)
        return [JobEvent(version=0,previous_state=None,state='accepted',happened_at=NOW)],None


class OwnerAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'keys':[jwk()]})))
        self.addAsyncCleanup(self.http.aclose)
        self.repo=FakeRepository()
        self.runtime=OwnerRuntime(JwtVerifier(SETTINGS,self.http),self.repo)
        self.app=create_app(owner_runtime=self.runtime)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='https://owner.invalid')
        self.addAsyncCleanup(self.client.aclose)
        self.headers={'authorization':'Bearer '+token(),'idempotency-key':'synthetic-request-001'}
        self.path=f'/owner/stores/{SID}/ad-jobs'

    def response(self,result,status,code=None):
        self.assertEqual(result.status_code,status,result.text)
        self.assertEqual(result.headers['cache-control'],'no-store')
        if code: self.assertEqual(result.json()['error']['code'],code)

    async def test_real_jwt_admission_replay_conflict_and_private_view(self):
        first=await self.client.post(self.path,headers=self.headers,json=VALUES)
        self.response(first,202)
        identity=first.json()['item']['id']
        second=await self.client.post(self.path,headers=self.headers,json=VALUES)
        self.response(second,200)
        self.assertTrue(second.json()['replayed'])
        self.assertEqual(second.json()['item']['id'],identity)
        self.response(await self.client.post(self.path,headers=self.headers,json={**VALUES,'promotion':'Changed'}),409,'IDEMPOTENCY_CONFLICT')
        detail=await self.client.get(self.path+'/'+identity,headers=self.headers)
        self.response(detail,200)
        for name in ('created_by','request_hash','idempotency_key','business_number'):
            self.assertNotIn(name,detail.json()['item'])
        self.assertEqual(self.repo.calls[0][1],UUID(USER_ID))
        events=await self.client.get(self.path+'/'+identity+'/events',headers=self.headers)
        self.response(events,200)
        self.assertEqual(events.json()['items'][0]['state'],'accepted')

    async def test_auth_fails_before_repository_for_missing_forged_or_duplicate_header(self):
        for headers in ({}, {'authorization':'Bearer '+token(OTHER_KEY)},
                        [('authorization','Bearer '+token()),('authorization','Bearer '+token())]):
            result=await self.client.post(self.path,headers=headers,json=VALUES)
            self.response(result,401,'AUTHENTICATION_REQUIRED')
        self.assertEqual(self.repo.calls,[])

    async def test_other_actor_and_parent_or_job_mismatch_are_404(self):
        first=(await self.client.post(self.path,headers=self.headers,json=VALUES)).json()['item']['id']
        other={'authorization':'Bearer '+token(claims={'sub':str(UUID(int=2))})}
        self.response(await self.client.get(self.path+'/'+first,headers=other),404,'STORE_NOT_FOUND')
        self.response(await self.client.get(self.path+'/'+str(uuid4()),headers=self.headers),404,'JOB_NOT_FOUND')

    async def test_client_cannot_supply_user_state_or_server_snapshot(self):
        for key in ('user_id','created_by','state','input_snapshot','request_hash'):
            result=await self.client.post(self.path,headers=self.headers,json={**VALUES,key:'private-input'})
            self.response(result,422,'VALIDATION_ERROR')
            self.assertNotIn('private-input',result.text)
        self.assertEqual(self.repo.calls,[])

    async def test_raw_body_limits_and_duplicate_json_are_checked(self):
        headers={**self.headers,'content-type':'application/json','content-length':'1'}
        self.response(await self.client.post(self.path,headers=headers,content=b' '*16385),413,'REQUEST_TOO_LARGE')
        self.response(await self.client.post(self.path,headers=headers,content=b'{"menu_ids":[],"menu_ids":[]}'),422,'VALIDATION_ERROR')
        self.response(await self.client.post(self.path,headers=headers,content=b'{"mood":NaN}'),422,'VALIDATION_ERROR')
        surrogate=json.dumps({**VALUES,'promotion':'\ud800'}).encode('ascii')
        self.response(await self.client.post(self.path,headers=headers,content=surrogate),422,'VALIDATION_ERROR')
        self.assertEqual(self.repo.calls,[])

    async def test_queries_keys_methods_and_unknown_owner_paths_are_bounded_private(self):
        for suffix in ('?unexpected=1','?limit=1&limit=2','?limit=0','?limit=101','?after=bad'):
            self.response(await self.client.get('/owner/stores'+suffix,headers=self.headers),400,'INVALID_QUERY')
        self.response(await self.client.post(self.path,headers={'authorization':self.headers['authorization']},json=VALUES),422)
        self.response(await self.client.patch(self.path+'/'+str(uuid4()),headers=self.headers,json={'state':'processing'}),405)
        self.response(await self.client.get('/owner/unknown',headers=self.headers),404)

    async def test_body_reception_is_inside_overall_deadline(self):
        class Stalled(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'{'
                await asyncio.Event().wait()
        self.runtime.deadline_seconds=.01
        self.response(await self.client.post(self.path,headers={**self.headers,'content-type':'application/json'},content=Stalled()),503)
        self.assertEqual(self.repo.calls,[])

    async def test_no_default_activation_and_openapi_describes_manual_body_and_key(self):
        self.assertFalse(any(path.startswith('/owner/') for path in create_app().openapi()['paths']))
        operation=self.app.openapi()['paths'][self.path.replace(SID,'{store_id}')]['post']
        self.assertIn('requestBody',operation)
        self.assertTrue(any(p['name']=='Idempotency-Key' and p['required'] for p in operation['parameters']))
        for path,methods in self.app.openapi()['paths'].items():
            if not path.startswith('/owner/'): continue
            for operation in methods.values():
                names={p['name'] for p in operation.get('parameters',[]) if p['in']=='path'}
                self.assertEqual(names,{name for name in ('store_id','job_id') if '{'+name+'}' in path})


class AdmissionSchemaTests(unittest.TestCase):
    def test_source_extension_preserves_legacy_hash_and_binds_different_photos(self):
        legacy={**VALUES,'mood':None,'promotion':None}
        expected=hashlib.sha256(json.dumps(legacy,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        self.assertEqual(JobCreate(**VALUES).fingerprint(),expected)
        self.assertEqual(JobCreate(**VALUES,source_asset_id=None).fingerprint(),expected)
        first=JobCreate(**VALUES,source_asset_id=str(uuid4()))
        second=JobCreate(**VALUES,source_asset_id=str(uuid4()))
        self.assertNotEqual(first.fingerprint(),expected)
        self.assertNotEqual(first.fingerprint(),second.fingerprint())
        for value in ('../photo',True,'00000000-0000-4000-8000-00000000000A'):
            with self.subTest(value=value),self.assertRaises(ValidationError):
                JobCreate(**VALUES,source_asset_id=value)

    def test_agreed_mood_and_promotion_bounds_reject_without_truncation(self):
        self.assertEqual(JobCreate(**VALUES,mood='a'*20,promotion='b'*100).promotion,'b'*100)
        for change in ({'mood':'a'*21},{'promotion':'b'*101}):
            with self.subTest(change=change),self.assertRaises(ValidationError):
                JobCreate(**VALUES,**change)

    def test_normalization_is_idempotent_without_truncating(self):
        first=JobCreate(**VALUES,promotion=' e\u0301 ')
        second=JobCreate(**VALUES,promotion='é')
        self.assertEqual(first.fingerprint(),second.fingerprint())
        self.assertEqual(JobCreate(**VALUES,mood=' ').fingerprint(),JobCreate(**VALUES).fingerprint())
        self.assertNotIn(MENU,repr(first))
        self.assertNotIn('é',repr(first))
    def test_bad_ids_duplicates_featured_and_resource_bounds_reject(self):
        for values in ({**VALUES,'menu_ids':[MENU,MENU]}, {**VALUES,'menu_ids':[MENU]*11},
                       {**VALUES,'menu_ids':[True]}, {**VALUES,'featured_menu_id':str(uuid4())},
                       {**VALUES,'session_id':'../secret'}, {**VALUES,'promotion':'x'*1001},
                       {**VALUES,'mood':'a\nb'}):
            with self.assertRaises(ValidationError): JobCreate(**values)
        for key in ('short','x'*129,'x'*16+'\n'):
            with self.assertRaises(ValueError): idempotency_key(key)


class OwnerConfigurationTests(unittest.TestCase):
    def test_requires_separate_owner_url_and_never_falls_back_to_admin(self):
        private='synthetic-private-password'
        admin='postgresql://postgres:'+private+'@database.invalid/postgres'
        for values in ({'DATABASE_URL':admin},{'OWNER_DATABASE_URL':admin}):
            with self.assertRaises(ConfigurationError) as failure:
                load_owner_database(values)
            self.assertNotIn(private,str(failure.exception))

    def test_limited_url_keeps_verified_tls_and_reads_no_env_file(self):
        private='synthetic-private-password'
        uri='postgresql://quokka_owner_api_login.project:'+private+'@database.invalid/postgres'
        with patch('app.core.config.Path.is_file',side_effect=AssertionError('No file loading')):
            settings=load_owner_database({'OWNER_DATABASE_URL':uri})
        self.assertEqual(settings.user,'quokka_owner_api_login.project')
        self.assertNotIn(private,repr(settings))
        with self.assertRaises(ConfigurationError):
            load_owner_database({'OWNER_DATABASE_URL':uri+'?sslmode=disable'})


class AuditConnection:
    def __init__(self):
        self.calls=[]
        self.context=dict(current_role='quokka_owner_api_login',session_role='quokka_owner_api_login',
            row_security=True,read_only=True,roles=json.dumps([dict(rolname=n,rolsuper=False,rolbypassrls=False,
            rolcreaterole=False,rolcreatedb=False,rolreplication=False,rolcanlogin=n.endswith('_login'))
            for n in ('quokka_owner_api','quokka_owner_api_login')]))
        self.columns=[dict(schema_name='public',table_name=t,column_name=n,can_select=True,
            can_insert=t=='ad_jobs' and n in OWNER_INSERT,can_update=False,can_reference=False)
            for t,columns in OWNER_COLUMNS.items() for n in columns]
        self.tables=[dict(schema_name='public',table_name=t,relkind='r',relrowsecurity=True,
                         relforcerowsecurity=True,table_select=False,can_write=False) for t in OWNER_COLUMNS]
    async def fetchrow(self,sql):
        self.calls.append(sql)
        if len(self.calls)==1: return self.context
        return dict(schema_create=False,owns_objects=False,columns=json.dumps(self.columns),tables=json.dumps(self.tables))


class OwnerAuditTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_limited_capabilities_pass_and_admin_rejects_before_metadata(self):
        await audit_owner_connection(AuditConnection())
        connection=AuditConnection()
        connection.context.update(current_role='postgres',session_role='postgres')
        with self.assertRaises(OwnerUnavailable): await audit_owner_connection(connection)
        self.assertEqual(len(connection.calls),1)
    async def test_extra_write_and_disabled_force_rls_reject(self):
        connection=AuditConnection()
        connection.columns[0]['can_update']=True
        with self.assertRaises(OwnerUnavailable): await audit_owner_connection(connection)
        connection=AuditConnection()
        connection.tables[0]['relforcerowsecurity']=False
        with self.assertRaises(OwnerUnavailable): await audit_owner_connection(connection)


@asynccontextmanager
async def resource(value):
    yield value


class OwnerFactoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_constructs_without_io_and_closes_pool_on_startup_audit_failure(self):
        from app import owner_dev
        class Pool:
            def acquire(self,**kwargs): return resource(self)
            def transaction(self,**kwargs): return resource(self)
        pool=Pool()
        with (patch.object(owner_dev,'load_owner_database',return_value=SimpleNamespace(connect_timeout=1)) as load,
              patch.object(owner_dev,'matches_development_project',return_value=True),
              patch.object(owner_dev,'open_database',AsyncMock(return_value=pool)) as opened,
              patch.object(owner_dev,'close_database',AsyncMock()) as closed,
              patch.object(owner_dev,'audit_owner_connection',AsyncMock(side_effect=OwnerUnavailable()))):
            application=owner_dev.create_app()
            load.assert_not_called()
            opened.assert_not_called()
            with self.assertRaises(OwnerUnavailable):
                async with application.router.lifespan_context(application): pass
            self.assertIsNone(application.state.owner_runtime)
            closed.assert_awaited_once_with(pool,1)
