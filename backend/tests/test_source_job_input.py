"""Frozen source facts are passed losslessly, without changing v1 snapshots."""
from copy import deepcopy
from dataclasses import replace
import unittest
from uuid import UUID,uuid4

from app.services.source_assets import CompletedJobSource,prepare_job_input
from app.services.ad_execution import ExecutionError,prepare_input
from app.core.management_database import SourceReaderDatabase
from test_owner_ad_jobs import job


class SourceJobInputTests(unittest.TestCase):
    def values(self):
        value=job()
        # The existing synthetic test snapshot has a null place, which is valid
        # admission data but cannot enter an LLM request. Supply explicit facts.
        snapshot=deepcopy(value.input_snapshot)
        snapshot.session.place_name='Owner place'
        value=value.model_copy(update={'input_snapshot':snapshot})
        return value,CompletedJobSource(UUID(value.store_id),UUID(value.id),uuid4(),'a'*64,
            'image/jpeg',100,4,3,'private-key','Owner supplied store intro','Owner supplied menu facts')

    def test_saved_intro_and_menu_facts_reach_brief_input_without_snapshot_changes(self):
        value,source=self.values();before=value.input_snapshot.model_dump_json()
        prepared=prepare_job_input(value,source)
        self.assertEqual(prepared['store']['intro'],source.store_intro)
        self.assertEqual(prepared['today']['featured']['description'],source.featured_description)
        self.assertEqual(value.input_snapshot.model_dump_json(),before)

    def test_missing_optional_facts_keep_legacy_prepared_input_exact(self):
        value,source=self.values()
        prepared=prepare_job_input(value,replace(source,store_intro=None,featured_description=None))
        self.assertEqual(prepared,prepare_input(value.input_snapshot.model_dump(mode='json')))
        self.assertNotIn('intro',prepared['store'])

    def test_foreign_job_and_overlong_owner_facts_are_rejected_not_truncated(self):
        value,source=self.values()
        for change in ({'job_id':uuid4()},{'store_id':uuid4()},{'store_intro':'a'*51},{'featured_description':'b'*101}):
            with self.subTest(change=change),self.assertRaises(ExecutionError):
                prepare_job_input(value,replace(source,**change))


class SourceReaderScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_scope_is_required(self):
        database=SourceReaderDatabase(object())
        with self.assertRaises(TypeError):
            async with database.transaction():
                self.fail('An unscoped source transaction must not open.')
