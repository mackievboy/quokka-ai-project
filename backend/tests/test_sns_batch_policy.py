import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.services.sns_batch_policy import due_regions, publication_mode
from app.services.sns_auto_publish import AutoInstagram
from app.services.sns_publication import PublicationError


class BatchPolicyTests(unittest.TestCase):
    def test_individual_until_eighty_percent_then_wait_for_batch(self):
        self.assertEqual(publication_mode(79, 100, 1), ('single', 1))
        self.assertEqual(publication_mode(80, 100, 1), ('wait', 0))
        self.assertEqual(publication_mode(80, 100, 2), ('carousel', 2))
        self.assertEqual(publication_mode(80, 100, 12), ('carousel', 10))

    def test_uses_actual_account_total_not_hardcoded_one_hundred(self):
        self.assertEqual(publication_mode(39, 50, 3), ('single', 1))
        self.assertEqual(publication_mode(40, 50, 3), ('carousel', 3))

    def test_no_capacity_and_invalid_limit_fail_closed(self):
        self.assertEqual(publication_mode(100, 100, 5), ('wait', 0))
        for values in ((0, 0, 2), (-1, 100, 2), (1, 100, -1), (101, 100, 2)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                publication_mode(*values)

    def test_five_minute_window_separates_regions_and_caps_carousel_at_ten(self):
        now = datetime(2026, 12, 18, 9, 7, 25, tzinfo=timezone.utc)
        candidates = [('seoul', str(n)) for n in range(12)] + [('busan', 'b1')]
        window, groups = due_regions(now, candidates)
        self.assertEqual(window, datetime(2026, 12, 18, 9, 5, tzinfo=timezone.utc))
        self.assertEqual(groups, [('seoul', tuple(map(str, range(10)))), ('seoul', ('10', '11'))])

    def test_duplicate_approval_and_naive_clock_rejected(self):
        with self.assertRaises(ValueError):
            due_regions(datetime(2026, 12, 18), [('seoul', 'a')])
        with self.assertRaises(ValueError):
            due_regions(datetime.now(timezone.utc), [('seoul', 'a'), ('busan', 'a')])


class AutoPublishingCycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_stops_at_eighty_percent_until_carousel_is_activated(self):
        calls=[]
        async def verify(*_):return None
        class Adapter:
            async def limit(self):
                return {'used':79+len(calls),'total':100,'remaining':21-len(calls)}
        owner=SimpleNamespace(require_caption_consent=True,require_publish_asset_store=True,
                              _adapter=lambda:Adapter(),_verify_completed_asset=verify)
        publisher=AutoInstagram(owner)
        rows=[({'id':uuid4(),'store_id':uuid4(),'job_id':uuid4(),'approved_by':uuid4(),
                'carousel_allowed':True,'revision':1,'sns_attempt':1,'asset_id':uuid4(),
                'asset_sha256':'a'*64,'source_png_sha256':'b'*64,
                'input_snapshot_sha256':'c'*64},
               {'region_code':'11','region_name':'서울','short_post':'소개'}) for _ in range(3)]
        async def waiting():return rows.copy()
        async def post(selected,*,region,window):
            calls.append((len(selected),region))
            return {'state':'published'}
        publisher._waiting=waiting
        publisher._post=post
        await publisher.run_once(datetime(2026,12,18,9,7,tzinfo=timezone.utc))
        self.assertEqual(calls,[(1,None)])

    async def test_after_threshold_different_regions_do_not_post(self):
        async def verify(*_):return None
        class Adapter:
            async def limit(self):return {'used':80,'total':100,'remaining':20}
        owner=SimpleNamespace(require_caption_consent=True,require_publish_asset_store=True,
                              _adapter=lambda:Adapter(),_verify_completed_asset=verify)
        publisher=AutoInstagram(owner)
        async def waiting():
            return [({'id':uuid4(),'store_id':uuid4(),'job_id':uuid4(),'approved_by':uuid4(),
                      'carousel_allowed':True,'revision':1,'sns_attempt':1,'asset_id':uuid4(),
                      'asset_sha256':'a'*64,'source_png_sha256':'b'*64,
                      'input_snapshot_sha256':'c'*64},
                     {'region_code':code,'region_name':name,'short_post':'소개'})
                    for code,name in [('11','서울'),('26','부산')]]
        publisher._waiting=waiting
        self.assertEqual(await publisher.run_once(datetime.now(timezone.utc)),[])

    async def test_invalid_first_asset_does_not_block_next_approved_ad(self):
        first=uuid4()
        async def verify(actor,store,job,item):
            if item.approval_id==first:raise PublicationError('INPUT_CHANGED')
        class Adapter:
            async def limit(self):return {'used':0,'total':100,'remaining':100}
        owner=SimpleNamespace(require_caption_consent=True,require_publish_asset_store=True,
                              _adapter=lambda:Adapter(),_verify_completed_asset=verify)
        publisher=AutoInstagram(owner)
        rows=[({'id':approval,'store_id':uuid4(),'job_id':uuid4(),'approved_by':uuid4(),
                'carousel_allowed':True,'revision':1,'sns_attempt':1,'asset_id':uuid4(),
                'asset_sha256':'a'*64,'source_png_sha256':'b'*64,'input_snapshot_sha256':'c'*64},
               {'region_code':'11','region_name':'서울','short_post':'소개'}) for approval in (first,uuid4())]
        async def waiting():return rows
        sent=[]
        async def post(selected,*,region,window):
            sent.append(selected[0][0]['id'])
            return {'state':'published'}
        publisher._waiting=waiting
        publisher._post=post
        await publisher.run_once()
        self.assertEqual(sent,[rows[1][0]['id']])

    async def test_waiting_paginates_past_one_hundred_invalid_assets(self):
        from datetime import timedelta
        now=datetime.now(timezone.utc)
        rows=[{'id':uuid4(),'store_id':uuid4(),'job_id':uuid4(),'approved_by':uuid4(),
               'carousel_allowed':True,'revision':1,'sns_attempt':1,'asset_id':uuid4(),
               'asset_sha256':'a'*64,'source_png_sha256':'b'*64,
               'input_snapshot_sha256':'c'*64,'approved_at':now+timedelta(seconds=i),
               'source_data':{'region_code':'11','region_name':'서울','short_post':'소개'}}
              for i in range(101)]
        class DB:
            async def fetch(self,query,account,cursor_at,cursor_id):
                if cursor_at is None:return rows[:100]
                self_outer.assertEqual((cursor_at,cursor_id),(rows[99]['approved_at'],rows[99]['id']))
                return rows[100:]
        self_outer=self
        class Publications:
            @asynccontextmanager
            async def transaction(self):yield DB()
        async def verify(actor,store,job,item):
            if item.approval_id!=rows[-1]['id']:raise PublicationError('INPUT_CHANGED')
        owner=SimpleNamespace(require_caption_consent=True,require_publish_asset_store=True,
                              publications=Publications(),account='123',_verify_completed_asset=verify)
        publisher=AutoInstagram(owner)
        waiting=await publisher._waiting()
        self.assertEqual([row['id'] for row,_ in waiting],[rows[-1]['id']])
