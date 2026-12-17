"""Owner selection HTTP security and unavailable-item presentation."""
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock
from uuid import UUID

import httpx

from app.main import create_app
from app.schemas.owner_selection import OwnerMenu, OwnerBusinessSession
from app.security.jwt import JwtVerifier
from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.ad_jobs import OwnerRuntime
from test_auth import SETTINGS, token, jwk, USER_ID, OTHER_KEY
from test_owner_ad_jobs import job


STORE='00000000-0000-4000-8000-000000000001'


class OwnerSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        auth=httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'keys':[jwk()]})))
        self.addAsyncCleanup(auth.aclose)
        self.repo=AsyncMock()
        self.repo.list_menus.return_value=([],None)
        self.repo.list_business_sessions.return_value=([],None)
        self.repo.list_jobs.return_value=([],None)
        self.app=create_app(owner_runtime=OwnerRuntime(JwtVerifier(SETTINGS,auth),self.repo))
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='https://owner.invalid')
        self.addAsyncCleanup(self.client.aclose)
        self.headers={'authorization':'Bearer '+token()}

    async def test_no_token_or_forgery_stops_before_repository(self):
        for kind in ('menus','business-sessions','ad-jobs'):
            for headers in ({},{'authorization':'Bearer '+token(OTHER_KEY)}):
                r=await self.client.get(f'/owner/stores/{STORE}/{kind}',headers=headers)
                self.assertEqual(r.status_code,401)
                self.assertEqual(r.headers['cache-control'],'no-store')
        self.repo.list_menus.assert_not_awaited()
        self.repo.list_business_sessions.assert_not_awaited()
        self.repo.list_jobs.assert_not_awaited()

    async def test_valid_empty_private_lists_and_canonical_pagination(self):
        after='00000000-0000-4000-8000-000000000002'
        for kind,method in (('menus',self.repo.list_menus),('business-sessions',self.repo.list_business_sessions),('ad-jobs',self.repo.list_jobs)):
            r=await self.client.get(f'/owner/stores/{STORE}/{kind}?limit=1&after={after}',headers=self.headers)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json(),{'items':[],'next_after':None})
            self.assertEqual(r.headers['cache-control'],'no-store')
            method.assert_awaited_once_with(UUID(USER_ID),UUID(STORE),limit=1,after=UUID(after))

    async def test_rejects_ambiguous_or_out_of_range_queries_without_sql(self):
        for kind in ('menus','business-sessions','ad-jobs'):
            for query in ('limit=0','limit=101','limit=-1','limit=1&limit=2','after=not-a-uuid','user_id='+USER_ID):
                r=await self.client.get(f'/owner/stores/{STORE}/{kind}?{query}',headers=self.headers)
                self.assertEqual(r.status_code,400,r.text)
        self.repo.list_menus.assert_not_awaited()
        self.repo.list_business_sessions.assert_not_awaited()

    async def test_permission_failure_and_unavailable_are_distinct_and_private(self):
        for kind,method in (('menus',self.repo.list_menus),('business-sessions',self.repo.list_business_sessions),('ad-jobs',self.repo.list_jobs)):
            for error,status in ((OwnerError('STORE_NOT_FOUND'),404),(OwnerUnavailable(),503)):
                method.side_effect=error
                r=await self.client.get(f'/owner/stores/{STORE}/{kind}',headers=self.headers)
                self.assertEqual(r.status_code,status,r.text)
                self.assertEqual(r.headers['cache-control'],'no-store')

    async def test_disabled_items_remain_visible_and_session_times_are_utc(self):
        menu=OwnerMenu(id=STORE,name='Unavailable',price=None,currency='KRW',is_selling=False,is_sold_out=True,ad_selectable=False)
        self.repo.list_menus.return_value=([menu],STORE)
        r=await self.client.get(f'/owner/stores/{STORE}/menus',headers=self.headers)
        self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(r.json()['items'][0]['ad_selectable'])
        self.assertIsNone(r.json()['items'][0]['price'])
        self.assertEqual(r.json()['next_after'],STORE)
        start=datetime(2026,12,17,20,tzinfo=timezone(timedelta(hours=9)))
        session=OwnerBusinessSession(id=STORE,start_at=start,end_at=start+timedelta(hours=1),early_end_at=None,
            place_name=None,status='draft',is_closed_all=False,ad_selectable=False)
        self.repo.list_business_sessions.return_value=([session],None)
        r=await self.client.get(f'/owner/stores/{STORE}/business-sessions',headers=self.headers)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['items'][0]['start_at'],'2026-12-17T11:00:00Z')
        self.assertFalse(r.json()['items'][0]['ad_selectable'])

    async def test_openapi_paths_keep_auth_and_default_app_has_no_owner_routes(self):
        spec=self.app.openapi()
        for kind in ('menus','business-sessions','ad-jobs'):
            path=f'/owner/stores/{{store_id}}/{kind}'
            operation=spec['paths'][path]['get']
            self.assertTrue(operation['security'])
            self.assertEqual({p['name'] for p in operation['parameters']},{'store_id','limit','after'})
            self.assertNotIn(path,create_app().openapi()['paths'])

    async def test_history_preserves_existing_job_dto_and_does_not_expose_creator_or_keys(self):
        item=job()
        self.repo.list_jobs.return_value=([item],item.id)
        r=await self.client.get(f'/owner/stores/{STORE}/ad-jobs',headers=self.headers)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['items'][0]['id'],item.id)
        self.assertEqual(r.json()['items'][0]['input_snapshot'],item.input_snapshot.model_dump(mode='json'))
        self.assertEqual(r.json()['next_after'],item.id)
        self.assertFalse({'created_by','idempotency_key','request_hash'} & r.json()['items'][0].keys())
