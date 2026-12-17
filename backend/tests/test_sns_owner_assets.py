"""No network/DB/Meta: owner scope and frozen source across JPEG/R2 awaits."""
from copy import deepcopy
import asyncio
from dataclasses import replace
from datetime import datetime,timezone
import hashlib
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.api.sns_publish_assets import publish_assets_router
from app.owner_result_dev import result_app
from app.security.jwt import AuthenticatedUser
from app.security.store_access import OwnerError
from app.services.ad_jobs import OwnerRuntime
from app.services.owner_result_images import OwnerResultAsset
from app.services.sns_owner_assets import OwnerPublishAssets
from app.services.sns_publication import PublicationError
from app.services.sns_publish_asset_store import PublishAssetRecord,PublishAssetStoreService
from app.services.sns_publish_jpeg import ConvertedPublishJPEG
from test_owner_result_api import empty_lifespan


class OwnerPublishAssetsTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor,self.store_id,self.job=uuid4(),uuid4(),uuid4()
        self.png=b'\x89PNG\r\n\x1a\nsynthetic-authorization-test'
        png_sha=hashlib.sha256(self.png).hexdigest()
        self.asset=OwnerResultAsset('sns_final',
            f'stores/{self.store_id}/ad-jobs/{self.job}/revisions/1/sns/1/{uuid4()}.png',
            'image/png',len(self.png),png_sha)
        self.view=dict(state='stored',current_revision=1,confirmed_revision=1,publish_eligible=True,
            confirmed_result=dict(revision=1,instagram_caption='Confirmed body',hashtags=['#sample']),
            channels=[dict(channel='sns',state='stored',attempt=1)],assets={'sns_final':self.asset})
        self.results=SimpleNamespace(owner_status=AsyncMock(return_value=self.view))
        self.images=SimpleNamespace(get=AsyncMock(return_value=self.png))
        self.record=PublishAssetRecord(uuid4(),self.store_id,self.job,1,1,png_sha,'b'*64,
            'private-key','image/jpeg',4,80,100,datetime.now(timezone.utc))
        self.storage=SimpleNamespace(ensure_publish_asset=AsyncMock(return_value=(self.record,False)),
            read_verified_jpeg=AsyncMock(return_value=b'\xff\xd8\xff\xd9'))
        self.service=OwnerPublishAssets(self.results,self.images,self.storage)
        self.app=result_app(empty_lifespan)
        self.app.state.runtime=OwnerRuntime(SimpleNamespace(
            verify=AsyncMock(return_value=AuthenticatedUser(self.actor,0))),self.results)
        self.app.include_router(publish_assets_router(self.service))
        self.client=await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),base_url='https://owner.invalid'))
        self.path=f'/owner/stores/{self.store_id}/ad-jobs/{self.job}/instagram/publish-asset'
        self.auth={'Authorization':'Bearer synthetic-unit-token'}

    async def test_unauthenticated_never_resolves_or_writes(self):
        self.assertEqual((await self.client.post(self.path)).status_code,401)
        self.assertEqual((await self.client.get(self.path+'/content')).status_code,401)
        self.results.owner_status.assert_not_awaited()
        self.storage.ensure_publish_asset.assert_not_awaited()

    async def test_register_uses_only_server_source_and_returns_private_item(self):
        response=await self.client.post(self.path,headers=self.auth)
        self.assertEqual(response.status_code,201)
        self.assertEqual(response.json()['item']['id'],str(self.record.id))
        self.assertEqual(response.json()['item']['source_png_sha256'],self.asset.sha256)
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertNotIn('private-key',response.text)
        self.assertNotIn('caption_sha256',response.text)
        call=self.storage.ensure_publish_asset.await_args.kwargs
        self.assertEqual((call['actor'],call['store_id'],call['job_id']),
                         (self.actor,self.store_id,self.job))
        self.assertEqual(call['png_bytes'],self.png)
        self.assertTrue(await call['recheck_access']())
        self.storage.read_verified_jpeg.assert_not_awaited()

    async def test_completed_replay_is_200_and_read_does_not_register(self):
        self.storage.ensure_publish_asset.return_value=(self.record,True)
        self.assertEqual((await self.client.post(self.path,headers=self.auth)).status_code,200)
        self.storage.ensure_publish_asset.reset_mock()
        response=await self.client.get(self.path+'/content',headers=self.auth)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['content-type'],'image/jpeg')
        self.assertEqual(response.headers['x-content-type-options'],'nosniff')
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.storage.ensure_publish_asset.assert_not_awaited()
        self.images.get.assert_awaited_once()  # only from the prior POST

    async def test_arbitrary_client_inputs_and_queries_are_rejected(self):
        response=await self.client.post(self.path,headers=self.auth,json={'asset_id':str(uuid4())})
        self.assertEqual(response.status_code,409)
        self.assertEqual((await self.client.post(self.path+'?revision=2',headers=self.auth)).status_code,400)
        self.storage.ensure_publish_asset.assert_not_awaited()

    async def test_nonconfirmed_archive_and_wrong_source_are_blocked_before_download(self):
        for delta in ({'state':'held'},{'mode':'archive'},{'publish_eligible':False},
                      {'current_revision':2},{'channels':[]},
                      {'assets':{'sns_final':replace(self.asset,object_key='other/source.png')}}):
            self.results.owner_status.return_value={**self.view,**delta}
            with self.subTest(delta=tuple(delta)),self.assertRaises(PublicationError):
                await self.service.register(self.actor,self.store_id,self.job)
        self.images.get.assert_not_awaited()
        self.storage.ensure_publish_asset.assert_not_awaited()

    async def test_png_hash_mismatch_blocks_conversion(self):
        self.images.get.return_value=self.png+b'changed'
        response=await self.client.post(self.path,headers=self.auth)
        self.assertEqual(response.status_code,409)
        self.storage.ensure_publish_asset.assert_not_awaited()

    async def test_facts_changed_during_png_download_are_rejected(self):
        changed=deepcopy(self.view)
        changed['confirmed_result']['instagram_caption']='Changed body'
        self.results.owner_status.side_effect=[self.view,changed]
        with self.assertRaises(PublicationError):
            await self.service.register(self.actor,self.store_id,self.job)
        self.storage.ensure_publish_asset.assert_not_awaited()

    async def test_facts_changed_during_registration_or_read_discard_result(self):
        changed={**self.view,'current_revision':2}
        self.results.owner_status.side_effect=[self.view,self.view,changed]
        self.assertEqual((await self.client.post(self.path,headers=self.auth)).status_code,409)
        self.results.owner_status.side_effect=[self.view,changed]
        self.assertEqual((await self.client.get(self.path+'/content',headers=self.auth)).status_code,409)

    async def test_wrong_completed_asset_identity_never_becomes_preview(self):
        for field,value in (('job_id',uuid4()),('sns_attempt',2),('source_png_sha256','c'*64),
                            ('stored_at',None),('revoked_at',datetime.now(timezone.utc))):
            self.storage.ensure_publish_asset.return_value=(replace(self.record,**{field:value}),False)
            self.assertEqual((await self.client.post(self.path,headers=self.auth)).status_code,409)

    async def test_membership_loss_returns_not_found_without_private_bytes(self):
        self.results.owner_status.side_effect=OwnerError('JOB_NOT_FOUND')
        response=await self.client.get(self.path+'/content',headers=self.auth)
        self.assertEqual(response.status_code,404)
        self.storage.read_verified_jpeg.assert_not_awaited()

    def real_store_with_mock_boundaries(self,convert):
        pending=replace(self.record,stored_at=None)
        repository=SimpleNamespace(get_current=AsyncMock(return_value=None),
            reserve=AsyncMock(return_value=(pending,False)),complete=AsyncMock(return_value=(self.record,False)))
        storage=SimpleNamespace(ensure=AsyncMock())
        self.service.store=PublishAssetStoreService(repository=repository,publish_storage=storage,
            processor=SimpleNamespace(convert=convert))
        return repository,storage

    async def test_source_changes_during_conversion_never_reserve_write_or_complete(self):
        for changed in ({**self.view,'current_revision':2},
                        {**self.view,'channels':[dict(channel='sns',state='stored',attempt=2)],
                         'assets':{'sns_final':replace(self.asset,object_key=self.asset.object_key.replace('/sns/1/','/sns/2/'))}},
                        {**self.view,'assets':{'sns_final':replace(self.asset,sha256='c'*64)}}):
            self.results.owner_status.return_value=self.view
            started,finish=asyncio.Event(),asyncio.Event()
            async def convert(*args,**kwargs):
                started.set()
                await finish.wait()
                return ConvertedPublishJPEG(b'\xff\xd8\xff\xd9','b'*64,4,80,100)
            repository,storage=self.real_store_with_mock_boundaries(convert)
            task=asyncio.create_task(self.client.post(self.path,headers=self.auth))
            try:
                await asyncio.wait_for(started.wait(),timeout=2)
                self.results.owner_status.return_value=changed
            finally:finish.set()
            response=await asyncio.wait_for(task,timeout=2)
            self.assertEqual(response.status_code,409)
            self.assertEqual(response.json()['error']['code'],'INPUT_CHANGED')
            repository.reserve.assert_not_awaited()
            storage.ensure.assert_not_awaited()
            repository.complete.assert_not_awaited()

    async def test_change_during_reservation_blocks_storage_and_completion(self):
        converted=ConvertedPublishJPEG(b'\xff\xd8\xff\xd9','b'*64,4,80,100)
        repository,storage=self.real_store_with_mock_boundaries(AsyncMock(return_value=converted))
        async def reserve(*args,**kwargs):
            self.results.owner_status.return_value={**self.view,'current_revision':2}
            return replace(self.record,stored_at=None),False
        repository.reserve.side_effect=reserve
        response=await self.client.post(self.path,headers=self.auth)
        self.assertEqual(response.status_code,409)
        repository.reserve.assert_awaited_once()
        storage.ensure.assert_not_awaited()
        repository.complete.assert_not_awaited()

    async def test_change_during_storage_keeps_pending_without_db_completion(self):
        converted=ConvertedPublishJPEG(b'\xff\xd8\xff\xd9','b'*64,4,80,100)
        repository,storage=self.real_store_with_mock_boundaries(AsyncMock(return_value=converted))
        async def ensure(*args,**kwargs):
            self.results.owner_status.return_value={**self.view,'current_revision':2}
        storage.ensure.side_effect=ensure
        response=await self.client.post(self.path,headers=self.auth)
        self.assertEqual(response.status_code,409)
        storage.ensure.assert_awaited_once()
        repository.complete.assert_not_awaited()
