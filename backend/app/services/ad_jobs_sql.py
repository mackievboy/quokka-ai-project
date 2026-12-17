"""Parameter-bound admission and reads under membership RLS; immutable inputs."""
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

import asyncpg

from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import InputSnapshot, JobCreate, JobEvent, JobView, StoreView, idempotency_key
from app.security.store_access import OwnerError, OwnerUnavailable
from app.schemas.owner_selection import OwnerMenu, OwnerBusinessSession

JOB_COLUMNS = 'id,store_id,state,version,input_snapshot,created_at,updated_at'
SNAPSHOT_SQL = """
SELECT jsonb_build_object('id',s.id::text,'name',s.name,'category_code',s.category_code,'category_name',c.name) AS store,
 (SELECT jsonb_agg(to_jsonb(m)) FROM (
   SELECT id::text,name,price,currency,is_sold_out FROM public.menus
   WHERE store_id=$1 AND id=ANY($2::uuid[]) AND is_selling {menu_filter} ORDER BY array_position($2::uuid[],id)
 ) m) AS menus,
 (SELECT jsonb_build_object('id',b.id::text,'start_at',b.start_at,'end_at',b.end_at,
   'region_code',b.region_code,'place_name',b.place_name,'latitude',b.latitude,'longitude',b.longitude)
   FROM public.business_sessions b WHERE b.store_id=$1 AND b.id=$3 AND b.status='confirmed' AND NOT b.is_closed_all {session_filter}) AS session
FROM public.stores s JOIN public.store_categories c ON c.code=s.category_code AND c.is_active WHERE s.id=$1 {store_filter}
"""


def job_view(row):
    snapshot = InputSnapshot.model_validate_json(row['input_snapshot'])
    return JobView(id=str(row['id']),store_id=str(row['store_id']),state=row['state'],version=row['version'],
        input_snapshot=snapshot,created_at=row['created_at'],updated_at=row['updated_at'])


def page_limit(value):
    if type(value) is not int or not 1<=value<=100:
        raise OwnerError('INVALID_QUERY',('limit',))
    return value


class OwnerRepository:
    def __init__(self, database: OwnerDatabase, *, ad_input_preflight=None, source_assets=None):
        if database.worker:
            raise ValueError('Owner repository requires the owner role.')
        self.database = database
        self.ad_input_preflight = ad_input_preflight
        self.source_assets = source_assets
        self.management = getattr(database,'management',False)

    async def require_store(self, connection, store_id):
        suffix=' AND deleted_at IS NULL' if self.management else ''
        if await connection.fetchval('SELECT id FROM public.stores WHERE id=$1'+suffix,store_id) is None:
            raise OwnerError('STORE_NOT_FOUND')

    async def list_stores(self, actor, *, limit=20, after=None):
        page_limit(limit)
        async with self.database.transaction(actor) as connection:
            active=' AND deleted_at IS NULL' if self.management else ''
            rows = await connection.fetch('SELECT id,name,category_code FROM public.stores '
                'WHERE ($1::uuid IS NULL OR id>$1)'+active+' ORDER BY id LIMIT $2',after,limit+1)
            return [StoreView(id=str(r['id']),name=r['name'],category_code=r['category_code']) for r in rows[:limit]], (
                str(rows[limit-1]['id']) if len(rows)>limit else None)

    async def list_menus(self, actor, store_id, *, limit=20, after=None):
        page_limit(limit)
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection, store_id)
            active=' AND deleted_at IS NULL' if self.management else ''
            rows = await connection.fetch('SELECT id,name,price,currency,is_selling,is_sold_out '
                'FROM public.menus WHERE store_id=$1 AND ($2::uuid IS NULL OR id>$2)'+active+' ORDER BY id LIMIT $3',
                store_id, after, limit+1)
            items = [OwnerMenu(id=str(r['id']), name=r['name'], price=r['price'], currency=r['currency'],
                is_selling=r['is_selling'], is_sold_out=r['is_sold_out'],
                ad_selectable=r['is_selling'] and not r['is_sold_out'] and r['price'] is not None)
                for r in rows[:limit]]
            return items, str(rows[limit-1]['id']) if len(rows)>limit else None

    async def list_business_sessions(self, actor, store_id, *, limit=20, after=None):
        page_limit(limit)
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection, store_id)
            active=' AND deleted_at IS NULL' if self.management else ''
            rows = await connection.fetch('SELECT id,start_at,end_at,early_end_at,place_name,status,is_closed_all '
                'FROM public.business_sessions WHERE store_id=$1 AND ($2::uuid IS NULL OR id>$2)'+active+' ORDER BY id LIMIT $3',
                store_id, after, limit+1)
            now = datetime.now(timezone.utc)
            items = [OwnerBusinessSession(id=str(r['id']), start_at=r['start_at'], end_at=r['end_at'],
                early_end_at=r['early_end_at'], place_name=r['place_name'], status=r['status'],
                is_closed_all=r['is_closed_all'],
                ad_selectable=r['status']=='confirmed' and not r['is_closed_all']
                    and r['early_end_at'] is None and r['end_at']>now)
                for r in rows[:limit]]
            return items, str(rows[limit-1]['id']) if len(rows)>limit else None

    async def submit(self, actor, store_id, key, values: JobCreate):
        idempotency_key(key)
        fingerprint = values.fingerprint()
        async with self.database.transaction(actor,write=True) as connection:
            if self.management:
                # Share the manager-write lock so snapshot and frozen facts
                # cannot mix different app edits during one admission.
                await connection.execute('SELECT pg_advisory_xact_lock(hashtextextended($1,0))','management:'+str(store_id))
            await self.require_store(connection,store_id)
            async def existing():
                return await connection.fetchrow(f'SELECT {JOB_COLUMNS},request_hash FROM public.ad_jobs '
                    'WHERE store_id=$1 AND created_by=$2 AND idempotency_key=$3',store_id,actor,key)
            row = await existing()
            if row is not None:
                if row['request_hash'] != fingerprint:
                    raise OwnerError('IDEMPOTENCY_CONFLICT')
                return job_view(row), True
            if values.source_asset_id is not None:
                if self.source_assets is None:
                    raise OwnerUnavailable()
                await self.source_assets.lock_completed(connection,store_id,UUID(values.source_asset_id))
            sql=SNAPSHOT_SQL.format(
                menu_filter='AND deleted_at IS NULL AND NOT is_sold_out AND price IS NOT NULL' if self.management else '',
                session_filter='AND b.deleted_at IS NULL AND b.early_end_at IS NULL AND b.end_at>CURRENT_TIMESTAMP' if self.management else '',
                store_filter='AND s.deleted_at IS NULL' if self.management else '')
            source = await connection.fetchrow(sql,store_id,[UUID(v) for v in values.menu_ids],UUID(values.session_id))
            if source is None or source['menus'] is None or source['session'] is None:
                raise OwnerError('INVALID_SELECTION',('menu_ids','session_id'))
            menus = json.loads(source['menus'])
            if len(menus)!=len(values.menu_ids):
                raise OwnerError('INVALID_SELECTION',('menu_ids',))
            payload = dict(schema_version=1,store=json.loads(source['store']),menus=menus,
                session=json.loads(source['session']),featured_menu_id=values.featured_menu_id,
                mood=values.mood,promotion=values.promotion)
            snapshot = InputSnapshot.model_validate_json(json.dumps(payload,allow_nan=False))
            if self.ad_input_preflight is not None:
                from app.services.ad_execution import ExecutionError
                try:
                    self.ad_input_preflight(snapshot.model_dump(mode='json'))
                except ExecutionError as error:
                    fields=set()
                    for field in error.fields:
                        fields.add('mood' if field=='today.mood' else 'promotion' if field=='today.promotion'
                                   else 'session_id' if field.startswith('today.') else 'menu_ids')
                    raise OwnerError('INVALID_SELECTION',sorted(fields)) from None
            encoded = snapshot.model_dump_json()
            row = await connection.fetchrow(f'INSERT INTO public.ad_jobs '
                '(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) VALUES($1,$2,$3,$4,$5,$6::jsonb) '
                f'ON CONFLICT(store_id,created_by,idempotency_key) DO NOTHING RETURNING {JOB_COLUMNS}',
                uuid4(),store_id,actor,key,fingerprint,encoded)
            if row is not None:
                if values.source_asset_id is not None:
                    await self.source_assets.bind(connection,actor,store_id,row['id'],UUID(values.source_asset_id),UUID(values.featured_menu_id))
                return job_view(row), False
            # READ COMMITTED sees the unique-constraint winner after its commit.
            row = await existing()
            if row is None:
                raise OwnerError('STORE_NOT_FOUND')
            if row['request_hash'] != fingerprint:
                raise OwnerError('IDEMPOTENCY_CONFLICT')
            return job_view(row), True

    async def list_jobs(self, actor, store_id, *, limit=20, after=None):
        page_limit(limit)
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection, store_id)
            anchor = None
            if after is not None:
                anchor = await connection.fetchval('SELECT created_at FROM public.ad_jobs '
                    'WHERE store_id=$1 AND id=$2', store_id, after)
                if anchor is None:
                    raise OwnerError('INVALID_QUERY', ('after',))
            rows = await connection.fetch(f'SELECT {JOB_COLUMNS} FROM public.ad_jobs '
                'WHERE store_id=$1 AND ($2::timestamptz IS NULL OR (created_at,id)<($2,$3::uuid)) '
                'ORDER BY created_at DESC,id DESC LIMIT $4', store_id, anchor, after, limit+1)
            return [job_view(r) for r in rows[:limit]], str(rows[limit-1]['id']) if len(rows)>limit else None

    async def get_job(self, actor, store_id, job_id):
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection,store_id)
            row = await connection.fetchrow(f'SELECT {JOB_COLUMNS} FROM public.ad_jobs WHERE store_id=$1 AND id=$2',store_id,job_id)
            if row is None:
                raise OwnerError('JOB_NOT_FOUND')
            return job_view(row)

    async def events(self, actor, store_id, job_id, *, limit=20, after_version=None):
        page_limit(limit)
        if after_version is not None and (type(after_version) is not int or after_version<0):
            raise OwnerError('INVALID_QUERY',('after_version',))
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection,store_id)
            if not await connection.fetchval('SELECT id FROM public.ad_jobs WHERE store_id=$1 AND id=$2',store_id,job_id):
                raise OwnerError('JOB_NOT_FOUND')
            rows = await connection.fetch('SELECT version,previous_state,state,happened_at FROM public.ad_job_events '
                'WHERE store_id=$1 AND job_id=$2 AND version>$3 ORDER BY version LIMIT $4',
                store_id,job_id,-1 if after_version is None else after_version,limit+1)
            return [JobEvent(**dict(r)) for r in rows[:limit]], (rows[limit-1]['version'] if len(rows)>limit else None)


class JobWorkerRepository:
    """Trusted internal CAS only. Not exposed through an owner HTTP route."""
    def __init__(self, database: OwnerDatabase):
        if not database.worker:
            raise ValueError('A separate worker role is required.')
        self.database = database

    async def advance(self, job_id, expected_version, state):
        if type(expected_version) is not int or not 0<=expected_version<2147483647 or state not in {'processing','failed','needs_reconciliation'}:
            raise OwnerError('TRANSITION_REJECTED')
        async with self.database.transaction(write=True) as connection:
            try:
                row = await connection.fetchrow(f'UPDATE public.ad_jobs SET state=$2,version=version+1 '
                    f'WHERE id=$1 AND version=$3 RETURNING {JOB_COLUMNS}',job_id,state,expected_version)
            except asyncpg.RaiseError:
                raise OwnerError('TRANSITION_REJECTED') from None
            if row is None:
                raise OwnerError('VERSION_CONFLICT')
            return job_view(row)
