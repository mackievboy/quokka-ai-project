"""Domain boundaries independent of unagreed HTTP schemas and production DB."""
from datetime import datetime, timedelta, timezone
import json
import unittest

from pydantic import ValidationError

from app.services.owner_management_values import (BusinessSessionValues, MenuValues,
    StoreValues, merge_management_values)


def menu():
    return MenuValues(name='Menu', price=5000, currency='KRW', is_selling=True,
                      is_sold_out=False, is_public=False, display_order=0)


def session():
    zone = timezone(timedelta(hours=9))
    return BusinessSessionValues(start_at=datetime(2026, 12, 18, 20, tzinfo=zone),
        end_at=datetime(2026, 12, 19, 1, tzinfo=zone), status='confirmed',
        is_closed_all=False, is_public=False, latitude=37.5, longitude=127.0)


class ManagementValuesTests(unittest.TestCase):
    def test_free_unknown_price_and_sold_out_are_distinct(self):
        value = menu()
        self.assertEqual(merge_management_values(value, {'price': 0}).price, 0)
        self.assertIsNone(merge_management_values(value, {'price': None}).price)
        self.assertTrue(merge_management_values(value, {'is_sold_out': True}).is_sold_out)
        self.assertEqual(value.price, 5000)
        for price in (True, '5000', 5.5, -1, 100000001):
            with self.subTest(price=price), self.assertRaises(ValidationError):
                merge_management_values(value, {'price': price})

    def test_protected_fields_are_not_silently_saved(self):
        for field in ('store_id', 'created_by', 'deleted_at', 'is_public_eligible',
                      'featured'):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                merge_management_values(menu(), {field: 'synthetic'})
        for changes in ({}, [], None):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                merge_management_values(menu(), changes)

    def test_menu_description_featured_and_photo_are_validated_without_inventing_ownership(self):
        photo='00000000-0000-4000-8000-000000000101'
        value=merge_management_values(menu(),{'description':'Owner supplied facts','is_featured':True,'image_asset_id':photo})
        self.assertTrue(value.is_featured)
        self.assertEqual(value.image_asset_id,photo)
        self.assertEqual(value.description,'Owner supplied facts')
        for change in ({'description':'a'*201},{'image_asset_id':'../private.jpg'},{'is_featured':'true'}):
            with self.subTest(change=change),self.assertRaises(ValidationError):
                merge_management_values(menu(),change)

    def test_text_normalization_never_truncates_or_accepts_control_characters(self):
        self.assertEqual(merge_management_values(menu(), {'name': '  e\u0301  '}).name, '\u00e9')
        for name in (' ', 'a'*101, 'private\x00name', 'a\nb', 'a\x7fb', 'a\ud800b'):
            with self.subTest(length=len(name)), self.assertRaises(ValidationError):
                merge_management_values(menu(), {'name': name})

    def test_overnight_instants_normalize_to_utc_without_inventing_dates(self):
        value = session()
        self.assertEqual(value.start_at, datetime(2026, 12, 18, 11, tzinfo=timezone.utc))
        self.assertEqual(value.end_at, datetime(2026, 12, 18, 16, tzinfo=timezone.utc))
        self.assertEqual(value.end_at-value.start_at, timedelta(hours=5))
        self.assertEqual(value.start_at.utcoffset(), timedelta(0))
        for change in ({'end_at': value.start_at}, {'end_at': value.start_at-timedelta(seconds=1)},
                       {'start_at': datetime(2026, 12, 18, 20)}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                merge_management_values(value, change)

    def test_patch_rechecks_interval_against_unchanged_fields(self):
        value = session()
        ended = merge_management_values(value, {'early_end_at': value.start_at+timedelta(hours=1)})
        with self.assertRaises(ValidationError):
            merge_management_values(ended, {'start_at': ended.early_end_at})
        self.assertEqual(merge_management_values(ended, {'early_end_at': value.end_at}).early_end_at, value.end_at)
        self.assertIsNone(merge_management_values(ended, {'early_end_at': None}).early_end_at)
        self.assertIsNone(value.early_end_at)

    def test_coordinate_patch_validates_merged_pair_and_finite_ranges(self):
        value = session()
        self.assertEqual(merge_management_values(value, {'latitude': 0}).latitude, 0.0)
        self.assertIsNone(merge_management_values(value, {'latitude': None, 'longitude': None}).latitude)
        for change in ({'latitude': None}, {'longitude': None}, {'latitude': float('nan')},
                       {'longitude': float('inf')}, {'latitude': True}, {'latitude': 91},
                       {'longitude': -181}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                merge_management_values(value, change)

    def test_store_description_clear_does_not_change_omitted_region_or_visibility(self):
        value = StoreValues(name='Store', description='First\nSecond', category_code='food',
                            base_region_code='synthetic-region', is_public=False)
        changed = merge_management_values(value, {'description': '  '})
        self.assertIsNone(changed.description)
        self.assertEqual(changed.base_region_code, 'synthetic-region')
        self.assertFalse(changed.is_public)
        self.assertEqual(value.description, 'First\nSecond')
        for change in ({'is_public_eligible': True}, {'category_code': 'Food Label'},
                       {'photo_asset_id': '00000000-0000-4000-8000-00000000000A'}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                merge_management_values(value, change)

    def test_json_instants_require_offsets_and_ui_status_labels_do_not_become_db_statuses(self):
        value = session().model_dump(mode='json')
        self.assertEqual(BusinessSessionValues.model_validate_json(json.dumps(value)), session())
        for change in ({'start_at': '2026-12-18T11:00:00'}, {'status': 'open'},
                       {'status': 'ended'}, {'is_closed_all': 'true'}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                BusinessSessionValues.model_validate_json(json.dumps({**value, **change}))

    def test_management_limits_keep_llm_eligibility_separate_and_bound_js_integer_input(self):
        value = menu()
        changed = merge_management_values(value, {'name': 'a'*100, 'price': 100000000,
                                                 'display_order': 9007199254740991})
        self.assertEqual(len(changed.name), 100)
        self.assertEqual(changed.display_order, 2**53-1)
        with self.assertRaises(ValidationError):
            merge_management_values(value,{'display_order':9007199254740992})
        self.assertEqual(merge_management_values(session(), {'status': 'draft'}).status, 'draft')
