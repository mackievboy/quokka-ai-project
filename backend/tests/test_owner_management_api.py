"""Signed-JWT HTTP boundaries; real JPEG decoding, fake repositories/storage."""
from contextlib import asynccontextmanager
from datetime import datetime,timezone,timedelta
import hashlib
from uuid import UUID
import unittest

import httpx

from app.owner_management_dev import assemble_management
from app.security.jwt import JwtVerifier
from app.security.store_access import OwnerError
from app.services.owner_management import ManagementRuntime
from app.services.source_jpeg import SourceJPEGLimits,SourceJPEGDecoder
from app.schemas.owner_selection import OwnerMenu
from test_auth import SETTINGS,USER_ID,jwk,token
from test_source_jpeg import jpeg,AVAILABLE

STORE='00000000-0000-4000-8000-000000000001'
MENU='00000000-0000-4000-8000-000000000101'
ASSET='00000000-0000-4000-8000-000000000201'
NOW=datetime(2026,12,17,tzinfo=timezone.utc)


@asynccontextmanager
async def no_io(app): yield


class Repository:
    def __init__(self): self.calls=[]
    def allowed(self,actor,store):
        self.calls.append('authorize')
        if str(actor)!=USER_ID or str(store)!=STORE: raise OwnerError('STORE_NOT_FOUND')
    async def get_store(self,actor,store):
        self.allowed(actor,store)
        return dict(id=UUID(STORE),name='Store',description='Owner intro',category_code='food',base_region_code=None,
            thumbnail_asset_id=None,photo_asset_id=None,is_public=False,is_public_eligible=False,created_at=NOW,updated_at=NOW)
    def menu(self):
        return dict(id=UUID(MENU),store_id=UUID(STORE),name='Menu',price=0,currency='KRW',is_selling=True,is_sold_out=False,
            is_public=False,display_order=0,description='Owner menu description',is_featured=True,image_asset_id=None,created_at=NOW,updated_at=NOW)
    async def list_menus(self,actor,store,**kwargs):
        self.allowed(actor,store)
        return [OwnerMenu(id=MENU,name='Menu',price=0,currency='KRW',is_selling=True,is_sold_out=False,ad_selectable=True)],None
    async def list_managed(self,actor,store,kind,**kwargs):
        self.allowed(actor,store)
        return [self.menu()],None
    async def create_resource(self,actor,store,key,kind,values):
        self.allowed(actor,store);self.calls.append('create')
        return {**self.menu(),**values.model_dump()},False
    async def update(self,actor,store,changes,**kwargs):
        self.allowed(actor,store);self.calls.append('update')
        if kwargs.get('expected_updated_at') is not None: raise OwnerError('VERSION_CONFLICT')
        return {**self.menu(),**changes}
    async def delete(self,actor,store,**kwargs): self.allowed(actor,store);self.calls.append('delete')


class Upload:
    def __init__(self): self.calls=[]
    async def upload(self,actor,store,key,photo,**kwargs):
        self.calls.append(photo)
        return dict(id=UUID(ASSET),store_id=UUID(STORE),content_type='image/jpeg',byte_length=photo.byte_length,
            sha256=photo.sha256,width=photo.width,height=photo.height,state='completed',created_at=NOW,updated_at=NOW,
            object_key='private-key-must-not-be-exposed',created_by=actor),False


@unittest.skipUnless(AVAILABLE,'Approved image decoding dependencies required.')
class ManagementHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.transport=httpx.AsyncClient(transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'keys':[jwk()]})))
        self.addAsyncCleanup(self.transport.aclose)
        self.decoder=SourceJPEGDecoder(SourceJPEGLimits(10485760,4096,4096,12000000),concurrency=1)
        self.addAsyncCleanup(self.decoder.aclose)
        self.repo,self.upload=Repository(),Upload()
        runtime=ManagementRuntime(JwtVerifier(SETTINGS,self.transport),self.repo,
            decoder=self.decoder,uploader=self.upload,reservation_seconds=60)
        self.runtime=runtime
        self.app=assemble_management(runtime,lifespan_handler=no_io)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='https://owner.invalid')
        self.addAsyncCleanup(self.client.aclose)
        self.headers={'authorization':'Bearer '+token(),'idempotency-key':'synthetic-http-upload-001'}
        self.root='/owner/stores/'+STORE

    async def test_no_jwt_or_forgery_reaches_neither_repository_nor_decoder(self):
        for headers in ({},{'authorization':'Bearer invalid'}):
            response=await self.client.post(self.root+'/source-assets',headers=headers,content=b'private-original')
            self.assertEqual(response.status_code,401)
            self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(self.repo.calls,[])
        self.assertEqual(self.upload.calls,[])

    async def test_raw_jpeg_preserves_original_and_hides_internal_fields(self):
        body=jpeg(exif=True)
        response=await self.client.post(self.root+'/source-assets',headers={**self.headers,'content-type':'image/jpeg'},content=body)
        self.assertEqual(response.status_code,201,response.text)
        item=response.json()['item']
        self.assertEqual(item['sha256'],hashlib.sha256(body).hexdigest())
        self.assertEqual(self.upload.calls[0].body,body)
        self.assertEqual(item['state'],'completed')
        self.assertTrue(item['created_at'].endswith('Z'))
        self.assertNotIn('object_key',item)
        self.assertNotIn('created_by',item)
        self.assertNotIn('private-original',response.text)
        self.assertEqual(response.headers['cache-control'],'no-store')

    async def test_wrong_media_corruption_size_and_body_length_fail_without_storage(self):
        for body,headers,status in ((jpeg(),{'content-type':'image/png'},415),
                (b'not-an-image',{'content-type':'image/jpeg'},422),
                (b'123',{'content-type':'image/jpeg','content-length':'1'},422),
                (b'x',{'content-type':'image/jpeg','content-length':'10485761'},413)):
            with self.subTest(status=status):
                response=await self.client.post(self.root+'/source-assets',headers={**self.headers,**headers},content=body)
                self.assertEqual(response.status_code,status,response.text)
        self.assertEqual(self.upload.calls,[])

    async def test_existing_selection_shape_and_explicit_management_view_are_distinct(self):
        response=await self.client.get(self.root+'/menus',headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        self.assertNotIn('description',response.json()['items'][0])
        response=await self.client.get(self.root+'/menus?view=management',headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['items'][0]['description'],'Owner menu description')
        for query in ('view=unknown','view=management&view=management','view=management&limit=0'):
            self.assertEqual((await self.client.get(self.root+'/menus?'+query,headers=self.headers)).status_code,400)

    async def test_create_bounds_and_duplicate_json_fail_before_mutation(self):
        for value in ({'name':'Menu','price':True},{'name':'Menu','display_order':9007199254740992},
                      {'name':'Menu','description':'a'*201},{'name':'Menu','created_by':USER_ID}):
            response=await self.client.post(self.root+'/menus',headers=self.headers,json=value)
            self.assertEqual(response.status_code,422,response.text)
        response=await self.client.post(self.root+'/menus',headers={**self.headers,'content-type':'application/json'},
            content=b'{"name":"First","name":"Second"}')
        self.assertEqual(response.status_code,422)
        self.assertNotIn('create',self.repo.calls)

    async def test_resource_success_cas_conflict_and_delete_are_private(self):
        response=await self.client.post(self.root+'/menus',headers=self.headers,json={'name':'New menu','price':0})
        self.assertEqual(response.status_code,201,response.text)
        self.assertEqual(response.json()['item']['price'],0)
        response=await self.client.patch(self.root+'/menus/'+MENU,headers=self.headers,json={'price':10,'expected_updated_at':NOW.isoformat()})
        self.assertEqual(response.status_code,409,response.text)
        self.assertEqual(response.json()['error']['code'],'VERSION_CONFLICT')
        response=await self.client.delete(self.root+'/menus/'+MENU,headers=self.headers)
        self.assertEqual(response.status_code,204)
        self.assertEqual(response.content,b'')
        self.assertEqual(response.headers['cache-control'],'no-store')

    async def test_foreign_store_and_unknown_methods_are_private(self):
        response=await self.client.get('/owner/stores/'+ASSET,headers=self.headers)
        self.assertEqual(response.status_code,404,response.text)
        self.assertEqual(response.json()['error']['code'],'STORE_NOT_FOUND')
        response=await self.client.put(self.root+'/source-assets',headers=self.headers)
        self.assertEqual(response.status_code,405)
        self.assertEqual(response.headers['cache-control'],'no-store')

    async def test_naive_session_timestamp_is_rejected_before_repository(self):
        response=await self.client.post(self.root+'/business-sessions',headers=self.headers,
            json={'start_at':'2026-12-18T20:00:00','end_at':'2026-12-19T01:00:00+09:00'})
        self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(response.json()['error']['fields'],['start_at'])
        self.assertNotIn('create',self.repo.calls)

    async def test_photo_capacity_rejects_before_body_decode_or_repository(self):
        await self.runtime.photo_slots.acquire()
        try:
            response=await self.client.post(self.root+'/source-assets',headers={**self.headers,'content-type':'image/jpeg'},content=jpeg())
            self.assertEqual(response.status_code,429,response.text)
            self.assertEqual(self.repo.calls,[])
            self.assertEqual(self.upload.calls,[])
        finally: self.runtime.photo_slots.release()

    async def test_openapi_describes_binary_upload_manual_json_and_uuid_paths(self):
        paths=self.app.openapi()['paths']
        upload=paths['/owner/stores/{store_id}/source-assets']['post']
        self.assertIn('image/jpeg',upload['requestBody']['content'])
        self.assertEqual({p['name'] for p in upload['parameters']},{'store_id','Idempotency-Key'})
        self.assertIn('201',upload['responses'])
        menu=paths['/owner/stores/{store_id}/menus']['post']
        schema=menu['requestBody']['content']['application/json']['schema']
        self.assertEqual(schema['required'],['name'])
        self.assertEqual(schema['properties']['display_order']['maximum'],9007199254740991)
        patch=paths['/owner/stores/{store_id}/menus/{menu_id}']['patch']
        self.assertIn('expected_updated_at',patch['requestBody']['content']['application/json']['schema']['properties'])
