"""Read current selected store/menu/session values using an approved read pool.

This reader grants nothing. The supplied login must already have the minimal
SELECT permissions and RLS visibility; missing access fails closed. Mood,
promotion and an explicitly supplied approved description remain frozen inputs.
The description is not represented as a newly queried menu column.
"""
import asyncio
from copy import deepcopy
from uuid import UUID

from app.services.ad_execution import ExecutionError, RevisionBinding, prepare_input
from app.services.service_http import budget
from app.services.v6z6_validation import CurrentInputChanged


class SQLCurrentInputReader:
    def __init__(self, pool, binding, snapshot, *, featured_description=None, store_intro=None):
        if (not callable(getattr(pool, 'acquire', None)) or type(binding) is not RevisionBinding
                or type(snapshot) is not dict or type(snapshot.get('store')) is not dict
                or snapshot['store'].get('id') != str(binding.store_id)):
            raise ExecutionError('V6_CURRENT_READER_UNAVAILABLE')
        binding.__post_init__()
        prepare_input(snapshot, featured_description=featured_description, store_intro=store_intro)
        self.pool, self.binding, self.snapshot = pool, binding, deepcopy(snapshot)
        self.featured_description = featured_description
        self.store_intro = store_intro

    async def __call__(self, binding, *, purpose, remaining):
        if binding != self.binding or purpose != 'generate':
            raise ExecutionError('V6_CURRENT_READER_UNAVAILABLE')
        seconds = budget(remaining)
        try:
            async with asyncio.timeout(seconds):
                async with self.pool.acquire(timeout=seconds) as connection:
                    async with connection.transaction(readonly=True):
                        store = await connection.fetchrow(
                            'SELECT s.name,s.category_code,c.name AS category_name,c.is_active '
                            'FROM public.stores s JOIN public.store_categories c ON c.code=s.category_code '
                            'WHERE s.id=$1 AND s.deleted_at IS NULL', binding.store_id)
                        if store is None or store['is_active'] is not True:
                            raise CurrentInputChanged()
                        snapshot = deepcopy(self.snapshot)
                        snapshot['store'].update(name=store['name'], category_code=store['category_code'],
                                                 category_name=store['category_name'])
                        for menu in snapshot['menus']:
                            row = await connection.fetchrow(
                                'SELECT name,price,currency,is_sold_out,is_selling '
                                'FROM public.menus WHERE id=$1 AND store_id=$2 AND deleted_at IS NULL',
                                UUID(menu['id']), binding.store_id)
                            if row is None or row['is_selling'] is not True or row['is_sold_out'] is True:
                                raise CurrentInputChanged()
                            menu.update(name=row['name'], price=row['price'], currency=row['currency'],
                                        is_sold_out=row['is_sold_out'])
                        session = snapshot['session']
                        row = await connection.fetchrow(
                            'SELECT start_at,end_at,early_end_at,status,is_closed_all,region_code,place_name,'
                            'latitude,longitude FROM public.business_sessions '
                            'WHERE id=$1 AND store_id=$2 AND deleted_at IS NULL',
                            UUID(session['id']), binding.store_id)
                        if (row is None or row['status'] != 'confirmed' or row['is_closed_all'] is True
                                or row['early_end_at'] is not None):
                            raise CurrentInputChanged()
                        for key in ('start_at','end_at','region_code','place_name','latitude','longitude'):
                            value = row[key]
                            session[key] = value.isoformat() if key in ('start_at','end_at') else value
                        return prepare_input(snapshot,
                                             featured_description=self.featured_description,
                                             store_intro=self.store_intro)
        except asyncio.CancelledError:
            raise
        except CurrentInputChanged:
            raise
        except Exception:
            raise ExecutionError('V6_CURRENT_READER_UNAVAILABLE') from None
