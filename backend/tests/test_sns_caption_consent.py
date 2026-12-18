"""Synthetic consent only; never calls Meta, R2, a model or a shared DB."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock,MagicMock,patch
from uuid import UUID,uuid4

import httpx

from app.api.sns_caption_consent import caption_consent_router
from app.owner_result_dev import result_app
from app.security.jwt import AuthenticatedUser
from app.services.ad_jobs import OwnerRuntime
from app.services.sns_caption_consent import CaptionConsents, caption_digest
from app.services.sns_publication import PublicationError
from test_owner_result_api import empty_lifespan
from test_service_adapters import SNAPSHOT
import test_sns_owner as owner_tests


class CaptionConsentTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor, self.store, self.job = uuid4(), uuid4(), uuid4()
        snapshot = deepcopy(SNAPSHOT)
        snapshot['store']['id'] = str(self.store)
        snapshot['session']['end_at'] = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        self.source = dict(store_id=str(self.store), job_id=str(self.job), revision=1, sns_attempt=1,
            asset_id=str(uuid4()), asset_sha256='a'*64, source_png_sha256='b'*64,
            input_snapshot=snapshot, post='한글 본문\n두 번째 줄', hashtags=['#합성'],
            valid_until=snapshot['session']['end_at'])
        self.repo = SimpleNamespace(account='123', source=AsyncMock(return_value=self.source),
            issue=AsyncMock(return_value={'approval_id':str(uuid4())}))
        self.caption = '한글 본문\n두 번째 줄\n\n🚚 합성 매장'
        self.preview = AsyncMock(return_value=self.caption)
        self.service = CaptionConsents(self.repo, self.preview)

    async def test_runtime_is_disabled_and_missing_dependencies_fail_closed(self):
        from app.core.config import ConfigurationError
        from app.services.sns_caption_consent import consent_enabled,mount_caption_consents_if_enabled
        app=result_app(empty_lifespan)
        self.assertFalse(consent_enabled({}))
        self.assertIsNone(mount_caption_consents_if_enabled(app,environ={}))
        with self.assertRaises(ConfigurationError): consent_enabled({'SNS_CAPTION_CONSENT_ENABLED':'maybe'})
        with self.assertRaises(ConfigurationError):
            mount_caption_consents_if_enabled(app,environ={'SNS_CAPTION_CONSENT_ENABLED':'true'})

    async def test_llm_preview_adapter_sends_only_preview_and_validates_caption(self):
        from test_sns_http import SNSHTTPTests
        for reply in ({'caption':self.caption},{'caption':None},{'caption':' '},
                      {'caption':self.caption,'unexpected':'value'}):
            paths=[]
            def handle(request):
                paths.append(request.url.path)
                self.assertEqual(json.loads(request.content),{'store':{'post':'server selected'}})
                return httpx.Response(200,json=reply)
            adapter=SNSHTTPTests().adapter(handle)
            if reply=={'caption':self.caption}:
                self.assertEqual(await adapter.preview({'post':'server selected'}),self.caption)
            else:
                with self.assertRaises(PublicationError): await adapter.preview({'post':'server selected'})
            self.assertEqual(paths,['/instagram/preview'])

    async def test_consent_requires_exact_preview_and_preserves_utf8(self):
        preview = await self.service.preview(self.actor, self.store, self.job)
        self.assertEqual(preview['caption'], self.caption)
        self.assertEqual(preview['caption_sha256'], caption_digest(self.caption))
        self.repo.issue.assert_not_awaited()
        result = await self.service.consent(self.actor, self.store, self.job, preview['preview_hash'],
                                            'single-and-regional-carousel')
        self.assertIn('approval_id', result)
        self.assertEqual(self.repo.issue.await_args.args[5], self.caption)
        self.assertIs(self.repo.issue.await_args.args[-1],True)

    async def test_changed_caption_source_or_actor_cannot_reuse_preview(self):
        preview = await self.service.preview(self.actor, self.store, self.job)
        for mutation in (self.caption+' ', self.caption.replace('\n','\r\n'), self.caption+'다른 내용'):
            self.preview.return_value = mutation
            with self.assertRaises(PublicationError):
                await self.service.consent(self.actor, self.store, self.job, preview['preview_hash'])
        self.preview.return_value = self.caption
        self.repo.source.return_value = {**self.source, 'revision':2}
        with self.assertRaises(PublicationError):
            await self.service.consent(self.actor, self.store, self.job, preview['preview_hash'])
        self.repo.source.return_value = self.source
        with self.assertRaises(PublicationError):
            await self.service.consent(uuid4(), self.store, self.job, preview['preview_hash'])
        self.repo.issue.assert_not_awaited()

    async def test_source_change_during_llm_preview_is_rejected(self):
        self.repo.source.side_effect = [self.source, {**self.source,'asset_sha256':'c'*64}]
        with self.assertRaises(PublicationError):
            await self.service.preview(self.actor, self.store, self.job)
        self.repo.issue.assert_not_awaited()

    async def test_private_http_accepts_only_empty_consent_and_if_match(self):
        app = result_app(empty_lifespan)
        app.state.runtime = OwnerRuntime(SimpleNamespace(
            verify=AsyncMock(return_value=AuthenticatedUser(self.actor,0))), AsyncMock())
        app.include_router(caption_consent_router(self.service))
        path=f'/owner/stores/{self.store}/ad-jobs/{self.job}/instagram'
        auth={'Authorization':'Bearer synthetic-token'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://owner.invalid') as client:
            self.assertEqual((await client.get(path+'/consent-preview')).status_code,401)
            response=await client.get(path+'/consent-preview',headers=auth)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['cache-control'],'no-store')
            headers={**auth,'If-Match':'"'+response.json()['preview_hash']+'"'}
            self.assertEqual((await client.post(path+'/consent',headers=auth)).status_code,409)
            self.assertEqual((await client.post(path+'/consent',headers=headers)).status_code,409)
            self.assertEqual((await client.post(path+'/consent',headers=headers,
                json={'caption':'client text'})).status_code,422)
            self.repo.issue.assert_not_awaited()
            headers['X-Instagram-Posting-Scope']='single-and-regional-carousel'
            self.assertEqual((await client.post(path+'/consent',headers=headers)).status_code,201)

    async def test_existing_plan_with_different_caption_cannot_be_approved(self):
        fixture=owner_tests.OwnerInstagramTests()
        fixture.enterAsyncContext=self.enterAsyncContext
        await fixture.asyncSetUp()
        source=replace(fixture.source,expected_caption='Approved caption')
        fixture.load.return_value=source
        fixture.service.require_caption_consent=True
        with self.assertRaises(PublicationError):
            await fixture.service.approve(*fixture.args,fixture.plan.sha256)
        fixture.service.publisher.send.assert_not_awaited()

    async def test_missing_caption_blocks_before_meta_or_jpeg_signing(self):
        fixture=owner_tests.OwnerInstagramTests()
        fixture.enterAsyncContext=self.enterAsyncContext
        await fixture.asyncSetUp()
        fixture.load.return_value=replace(fixture.source,expected_caption=None)
        fixture.service.require_caption_consent=True
        with self.assertRaises(PublicationError):
            await fixture.service.prepare(*fixture.args)
        fixture.service.sign_jpeg.assert_not_awaited()

    async def test_prepare_mismatch_preserves_container_without_materialization(self):
        from test_sns_http import SNSHTTPTests
        from app.services.sns_owner import OwnerInstagram
        from app.services.sns_preparation import PreparationLease
        fixture=owner_tests.OwnerInstagramTests()
        fixture.enterAsyncContext=self.enterAsyncContext
        await fixture.asyncSetUp()
        source=replace(fixture.source,expected_caption='Approved caption')
        fixture.load.return_value=source
        now=datetime.now(timezone.utc)
        lease=PreparationLease(source.spec,1,uuid4(),now+timedelta(minutes=16),
            now+timedelta(minutes=17),now+timedelta(minutes=20))
        def handle(request):
            if request.url.path=='/instagram/limit':
                return httpx.Response(200,json=dict(used=0,total=1,remaining=1,window_seconds=86400))
            self.assertEqual(request.url.path,'/instagram/prepare')
            payload=json.loads(request.content)
            return httpx.Response(200,json=dict(result='prepared',request_id=str(source.spec.request_id),
                prepare_call_id=payload['prepare_call_id'],account_id='123',container_id='987',
                included_indexes=[0],excluded_images=[],single_image_fallback=False,caption='Different caption',
                prepared_at=now.isoformat(),execution_finished_at=now.isoformat(),
                expires_at=(now+timedelta(hours=24)).isoformat()))
        service=OwnerInstagram(fixture.repo,fixture.load,'123',
            SimpleNamespace(adapter=lambda **kw:SNSHTTPTests().adapter(handle,**kw)),
            AsyncMock(return_value=('https://signed.invalid/a.jpg?fixture=1',now+timedelta(hours=1),'c'*64)),
            AsyncMock(return_value=True),require_caption_consent=True)
        service.preparations=SimpleNamespace(begin=AsyncMock(return_value=lease),
            reserve_call=AsyncMock(return_value=uuid4()),finish=AsyncMock(),materialize=AsyncMock(),
            uncertain=AsyncMock(),record_rejected_reply=AsyncMock())
        fixture.repo.get.side_effect=PublicationError('PUBLICATION_NOT_FOUND')
        with self.assertRaises(PublicationError): await service.prepare(*fixture.args)
        service.preparations.record_rejected_reply.assert_awaited_once()
        rejected_reply=service.preparations.record_rejected_reply.await_args.args[1]
        self.assertEqual(rejected_reply.plan.container_id,'987')
        self.assertEqual(rejected_reply.plan.caption,'Different caption')
        service.preparations.finish.assert_not_awaited()
        service.preparations.materialize.assert_not_awaited()

    async def test_llm_fixed_vectors_and_nine_changed_responses(self):
        from app.services import sns_preparation
        from app.services.sns_owner import ApprovedInput,OwnerInstagram
        from app.services.sns_preparation import PreparationSpec,PreparationLease
        from app.services.sns_publication import PublicationItem,fingerprint
        from test_sns_http import SNSHTTPTests
        start=datetime(2026,12,16,8,tzinfo=timezone.utc)
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls,tz=None): return start
        captured=json.loads((Path(__file__).parent/'fixtures/sns_caption_vectors.json').read_text(encoding='utf-8'))
        self.assertEqual(captured['producer_commit'],'f1238474fce98f74ee18d3a294c376411b58047c')
        self.assertEqual(len(captured['records']),3)
        for record in captured['records']:
            item=PublicationItem(uuid4(),uuid4(),uuid4(),1,1,uuid4(),'a'*64,'b'*64,'c'*64)
            spec=PreparationSpec(UUID(record['payload']['request_id']),'17840000000000001',(item,),
                fingerprint(record['payload']['stores'][0]),start+timedelta(hours=2))
            lease=PreparationLease(spec,1,uuid4(),start+timedelta(seconds=960),
                start+timedelta(seconds=1020),start+timedelta(seconds=1200))
            caption=record['preview_caption']
            self.assertEqual(caption_digest(caption),record['caption_sha256'])
            source=ApprovedInput(spec,record['payload']['stores'][0],caption)
            for name,text in (('original',caption),('space',caption+' '),
                    ('crlf',caption.replace('\n','\r\n')),('changed',caption+'\nUNAPPROVED')):
                with self.subTest(vector=record['name'],mutation=name):
                    saved={}
                    paths=[]
                    response={**record['response'],'caption':text}
                    def handle(request):
                        paths.append(request.url.path)
                        if request.url.path=='/instagram/limit':
                            return httpx.Response(200,json=dict(used=0,total=1,remaining=1,window_seconds=86400))
                        self.assertEqual(request.url.path,'/instagram/prepare')
                        self.assertEqual(json.loads(request.content),record['payload'])
                        return httpx.Response(200,json=response)
                    def adapter(**kw):
                        kw['decode_prepare_response'].clock=lambda:start+timedelta(seconds=20)
                        return SNSHTTPTests().adapter(handle,**kw)
                    async def get(_):
                        if not saved: raise PublicationError('PUBLICATION_NOT_FOUND')
                        return saved
                    async def materialize(_,plan):
                        saved.update(plan=plan.data(),state='prepared',plan_hash=plan.sha256,media_id=None)
                    transaction=MagicMock()
                    transaction.return_value.__aenter__.return_value=SimpleNamespace(
                        fetchrow=AsyncMock(return_value=dict(input_hash=spec.sha256,input_data={})))
                    repository=SimpleNamespace(get=get,transaction=transaction,
                        get_by_approval=AsyncMock(side_effect=PublicationError('PUBLICATION_NOT_FOUND')))
                    service=OwnerInstagram(repository,AsyncMock(return_value=source),spec.account_id,
                        SimpleNamespace(adapter=adapter),AsyncMock(return_value=(record['payload']['images'][0],
                        start+timedelta(minutes=30),item.asset_sha256)),AsyncMock(return_value=True))
                    service.preparations=SimpleNamespace(begin=AsyncMock(return_value=lease),
                        reserve_call=AsyncMock(return_value=UUID(record['payload']['prepare_call_id'])),
                        finish=AsyncMock(return_value=True),materialize=materialize,
                        uncertain=AsyncMock(),record_rejected_reply=AsyncMock())
                    with patch.object(sns_preparation,'datetime',FrozenDatetime):
                        if name=='original':
                            result=await service.prepare(uuid4(),item.store_id,item.job_id)
                            self.assertEqual(result['caption'],caption)
                            self.assertEqual(caption_digest(result['caption']),record['caption_sha256'])
                        else:
                            with self.assertRaises(PublicationError):
                                await service.prepare(uuid4(),item.store_id,item.job_id)
                            self.assertEqual(saved,{})
                            service.preparations.record_rejected_reply.assert_awaited_once()
                            retained=service.preparations.record_rejected_reply.await_args.args[1]
                            self.assertEqual(retained.plan.container_id,record['response']['container_id'])
                            self.assertEqual(retained.trace.meta_request_id,record['response']['meta_request_id'])
                            service.preparations.finish.assert_not_awaited()
                    self.assertEqual(paths,['/instagram/limit','/instagram/prepare'])
