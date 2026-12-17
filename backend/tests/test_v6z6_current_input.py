"""Current projection reads selected rows, not the frozen job JSON as current state."""
from copy import deepcopy
import unittest
from uuid import UUID

from app.services.ad_execution import ExecutionError, prepare_input
from app.services.v6z6_current_input import SQLCurrentInputReader
from app.services.v6z6_validation import CurrentInputChanged
from test_v6z6_validation import material


class _Transaction:
    async def __aenter__(self): return self
    async def __aexit__(self, *_): pass


class _Pool:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.changed = None
        self.queries = []
        self.denied = False

    def acquire(self, *, timeout):
        return _TransactionPool(self)

    def transaction(self, *, readonly):
        assert readonly is True
        return _Transaction()

    async def fetchrow(self, query, *args):
        if self.denied:
            raise PermissionError('synthetic denied')
        self.queries.append((query, args))
        if 'FROM public.stores' in query:
            row = dict(name=self.snapshot['store']['name'],
                category_code=self.snapshot['store']['category_code'],
                category_name=self.snapshot['store']['category_name'], is_active=True)
        elif 'FROM public.menus' in query:
            assert type(args[0]) is UUID
            menu = next(m for m in self.snapshot['menus'] if m['id'] == str(args[0]))
            row = dict(name=menu['name'], price=menu['price'], currency=menu['currency'],
                is_sold_out=menu['is_sold_out'], is_selling=True)
        else:
            assert 'FROM public.business_sessions' in query and type(args[0]) is UUID
            session = self.snapshot['session']
            from datetime import datetime
            row = dict(status='confirmed', is_closed_all=False, early_end_at=None,
                start_at=datetime.fromisoformat(session['start_at'].replace('Z', '+00:00')),
                end_at=datetime.fromisoformat(session['end_at'].replace('Z', '+00:00')),
                region_code=session['region_code'], place_name=session['place_name'],
                latitude=session['latitude'], longitude=session['longitude'])
        if self.changed and self.changed[0] in row:
            row[self.changed[0]] = self.changed[1]
        return row


class _TransactionPool:
    def __init__(self, pool): self.pool = pool
    async def __aenter__(self): return self.pool
    async def __aexit__(self, *_): pass


class CurrentInputTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        binding, source, _, _ = material()
        self.binding = binding.revision_binding()
        self.snapshot = deepcopy(source.record['input_snapshot'])
        self.pool = _Pool(self.snapshot)
        self.reader = SQLCurrentInputReader(self.pool, self.binding, self.snapshot)

    async def test_reads_actual_selected_rows_and_rejects_price_change(self):
        current = await self.reader(self.binding, purpose='generate', remaining=2)
        self.assertEqual(current, prepare_input(self.snapshot))
        self.assertEqual(len(self.pool.queries), 3)
        self.pool.changed = ('price', 999999)
        changed = await self.reader(self.binding, purpose='generate', remaining=2)
        self.assertNotEqual(changed, prepare_input(self.snapshot))

    async def test_closed_session_sold_out_and_missing_privilege_fail_closed(self):
        for change in (('is_sold_out', True), ('is_closed_all', True), ('status', 'cancelled')):
            self.pool.changed = change
            with self.subTest(change=change), self.assertRaises(CurrentInputChanged):
                await self.reader(self.binding, purpose='generate', remaining=2)
        self.pool.changed = None
        self.pool.denied = True
        with self.assertRaises(ExecutionError) as error:
            await self.reader(self.binding, purpose='generate', remaining=2)
        self.assertEqual(error.exception.code, 'V6_CURRENT_READER_UNAVAILABLE')

    async def test_frozen_description_keeps_current_price_and_session_checks(self):
        facts = 'Round food on a griddle. Visible surface and edges.'
        reader = SQLCurrentInputReader(self.pool, self.binding, self.snapshot,
                                       featured_description=facts)
        actual = await reader(self.binding, purpose='generate', remaining=2)
        self.assertEqual(actual, prepare_input(self.snapshot, featured_description=facts))
        self.pool.changed = ('price', 999999)
        changed = await reader(self.binding, purpose='generate', remaining=2)
        self.assertEqual(changed['today']['featured']['description'], facts)
        self.assertNotEqual(changed['today']['featured']['price'],
                            actual['today']['featured']['price'])
        self.pool.changed = ('status', 'cancelled')
        with self.assertRaises(CurrentInputChanged):
            await reader(self.binding, purpose='generate', remaining=2)
