"""Active public metadata only, no authentication or store page load."""
from dataclasses import replace
import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.public_read import create_public_read_router
from app.core.cursor import CursorCodec
from app.services.public_read_source import PublicReadRuntime
from app.services.public_read import Region,RegionCatalog
from test_public_read_api import snapshot,NOW
from test_public_read_page_api import PageSource


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.source=PageSource(snapshot())
        runtime=PublicReadRuntime(self.source,CursorCodec(b'synthetic-catalog-key'*2,'test','v1',lambda:NOW))
        app=FastAPI();app.include_router(create_public_read_router(runtime))
        self.client=TestClient(app);self.addCleanup(self.client.close)

    def test_public_category_keyset_pages_without_loading_stores(self):
        first=self.client.get('/categories?limit=1')
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json()['items'],[{'code':'dessert','name':'디저트'}])
        second=self.client.get('/categories?limit=1&after='+first.json()['next_after'])
        self.assertEqual(second.json()['items'],[{'code':'snack','name':'분식'}])
        self.assertIsNone(second.json()['next_after'])
        self.assertEqual(self.source.positions,[])
        self.assertEqual(self.source.closed,2)
        self.assertEqual(first.headers['cache-control'],'no-store')

    def test_regions_hide_inactive_parent_and_child_and_keep_hierarchy(self):
        catalog=RegionCatalog('synthetic-new',self.source.data.catalog.regions+(Region('hidden-child','sigungu','inactive'),))
        names={**self.source.data.region_names,'hidden-child':'Hidden'}
        self.source.data=replace(self.source.data,catalog=catalog,region_names=names)
        response=self.client.get('/regions')
        self.assertEqual(response.status_code,200,response.text)
        rows=response.json()['items']
        self.assertEqual({row['code'] for row in rows},{'sido-a','sido-b','district-a','district-b'})
        self.assertEqual(next(row for row in rows if row['code']=='district-a')['parent_code'],'sido-a')
        self.assertEqual(self.source.positions,[])

    def test_ambiguous_query_invalid_code_and_limit_are_rejected_before_source(self):
        for query in ('limit=0','limit=101','after=../private','after=snack&after=snack','unknown=x'):
            with self.subTest(query=query):
                response=self.client.get('/categories?'+query)
                self.assertEqual(response.status_code,400,response.text)
                self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(self.source.intents,[])
