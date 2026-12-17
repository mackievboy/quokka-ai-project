"""Approved description transport/provenance; synthetic input and no live APIs."""
from copy import deepcopy
from dataclasses import replace
import unittest
from unittest.mock import AsyncMock

from app.services.ad_execution import ExecutionError, prepare_input
from app.services.v6z6_validation import (
    V6SourceResolver, approved_featured_description, prepare_v6_input,
)
from test_service_adapters import SNAPSHOT
from test_v6z6_validation import AVAILABLE, LIMITS, material


FACTS = 'Round food on a griddle. Visible surface and edges.'


def submission():
    return dict(
        prepared=prepare_input(SNAPSHOT, featured_description=FACTS),
        job=dict(facts=FACTS))


class FactsProjectionTests(unittest.TestCase):
    def test_description_is_exact_opt_in_without_changing_public_snapshot(self):
        original = deepcopy(SNAPSHOT)
        plain = prepare_input(SNAPSHOT)
        enriched = prepare_input(SNAPSHOT, featured_description=FACTS)
        self.assertNotIn('description', plain['today']['featured'])
        self.assertEqual(enriched['today']['featured']['description'], FACTS)
        self.assertEqual(SNAPSHOT, original)
        self.assertEqual(prepare_input(SNAPSHOT, featured_description=None), plain)

    def test_invalid_or_overlong_description_is_rejected_without_truncation(self):
        for value in ('', '   ', 'x'*101, True, 1, {}, ['facts']):
            with self.subTest(value=type(value).__name__), self.assertRaises(ExecutionError):
                prepare_input(SNAPSHOT, featured_description=value)
        self.assertEqual(prepare_input(SNAPSHOT, featured_description='x'*100)
                         ['today']['featured']['description'], 'x'*100)

    def test_description_must_match_facts_and_old_inputs_remain_readable(self):
        request = submission()
        self.assertEqual(approved_featured_description(request), FACTS)
        self.assertEqual(prepare_v6_input(SNAPSHOT, request), request['prepared'])
        for change in ('facts', 'description', 'missing_facts', 'empty'):
            changed = deepcopy(request)
            if change == 'facts':
                changed['job']['facts'] = 'Other approved facts'
            elif change == 'description':
                changed['prepared']['today']['featured']['description'] = 'Invented'
            elif change == 'missing_facts':
                del changed['job']['facts']
            else:
                changed['job']['facts'] = ''
                changed['prepared']['today']['featured']['description'] = ''
            with self.subTest(change=change), self.assertRaises(ExecutionError):
                prepare_v6_input(SNAPSHOT, changed)
        self.assertEqual(prepare_v6_input(SNAPSHOT), prepare_input(SNAPSHOT))
        self.assertEqual(prepare_v6_input(SNAPSHOT, {'job': {'facts': FACTS}}),
                         prepare_input(SNAPSHOT))

    @unittest.skipUnless(AVAILABLE, 'Install approved producer wheels')
    def test_existing_official_request_field_accepts_facts_without_schema_extension(self):
        from quokka_llm_contracts import validate_request
        request = submission()['prepared']
        self.assertTrue(validate_request('brief', request))
        self.assertFalse(validate_request('brief', {**request, 'facts': FACTS}))
        request['today']['featured']['description'] = 'x'*101
        self.assertFalse(validate_request('brief', request))


@unittest.skipUnless(AVAILABLE, 'Install approved producer wheels and Pillow')
class FactsSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_decoder_and_current_reads_keep_facts_bound(self):
        binding, source, _, _ = material()
        snapshot = source.record['input_snapshot']
        prepared = prepare_input(snapshot, featured_description=FACTS)
        source = replace(source, submission=dict(prepared=deepcopy(prepared),
                                                job=dict(facts=FACTS)))
        resolve = AsyncMock(return_value=source)
        current = AsyncMock(return_value=deepcopy(prepared))
        guard = V6SourceResolver(binding.revision_binding(), resolve, current, LIMITS)
        await guard(binding.revision_binding(), purpose='generate', remaining=2)

        current.return_value['today']['featured']['price'] = 999999
        with self.assertRaises(ExecutionError):
            await guard(binding.revision_binding(), purpose='generate', remaining=2)
        current.return_value = deepcopy(prepared)
        source.submission['job']['facts'] = 'Different facts after registration'
        with self.assertRaises(ExecutionError):
            await guard(binding.revision_binding(), purpose='generate', remaining=2)
