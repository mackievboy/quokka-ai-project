"""Opt-in management LOGIN with exact column grants and transaction-local actor."""
import asyncio
from contextlib import asynccontextmanager
import json
import math
from uuid import UUID

from app.core.config import ConfigurationError, _read_environment, load_database_settings
from app.security.store_access import (CONTEXT_SQL, METADATA_SQL, OWNER_COLUMNS,
    OWNER_INSERT, OwnerError, OwnerUnavailable)


def columns(text):
    return set(text.split())


SELECT = {**OWNER_COLUMNS,
    'stores': columns('id name description category_code base_region_code thumbnail_asset_id photo_asset_id is_public is_public_eligible deleted_at created_at updated_at'),
    'menus': columns('id store_id name price currency is_sold_out is_selling is_public display_order description is_featured image_asset_id deleted_at created_at updated_at'),
    'business_sessions': columns('id store_id start_at end_at early_end_at status is_closed_all is_public region_code place_name latitude longitude deleted_at created_at updated_at'),
    'regions': columns('code name level parent_code is_active'),
    'owner_source_assets': columns('id store_id created_by idempotency_key object_key content_type byte_length sha256 width height reservation_expires_at stored_at state revoked_at created_at updated_at'),
    'owner_ad_job_sources': columns('job_id store_id source_asset_id created_by store_intro featured_description created_at'),
    'owner_management_requests': columns('store_id created_by operation idempotency_key request_sha256 menu_id session_id created_at')}
INSERT = {
    'ad_jobs': OWNER_INSERT,
    'menus': columns('id store_id name price currency is_sold_out is_selling is_public display_order description is_featured image_asset_id'),
    'business_sessions': columns('id store_id start_at end_at early_end_at status is_closed_all is_public region_code place_name latitude longitude'),
    'owner_source_assets': columns('id store_id created_by idempotency_key content_type byte_length sha256 width height reservation_expires_at'),
    'owner_ad_job_sources': columns('job_id store_id source_asset_id created_by store_intro featured_description'),
    'owner_management_requests': columns('store_id created_by operation idempotency_key request_sha256 menu_id session_id')}
UPDATE = {
    'stores': columns('name description category_code base_region_code photo_asset_id is_public deleted_at'),
    'menus': columns('name price is_sold_out is_selling is_public display_order description is_featured image_asset_id deleted_at'),
    'business_sessions': columns('start_at end_at early_end_at status is_closed_all is_public region_code place_name latitude longitude deleted_at'),
    'owner_source_assets': columns('stored_at revoked_at')}

SOURCE_SELECT = {
    'stores': columns('id deleted_at'),
    'store_memberships': columns('store_id user_id revoked_at'),
    'ad_jobs': columns('id store_id created_by'),
    'owner_ad_job_sources': columns('job_id store_id source_asset_id store_intro featured_description'),
    'owner_source_assets': columns('id store_id object_key content_type byte_length sha256 width height stored_at revoked_at state')}


THUMBNAIL_SELECT = {
    **SELECT,
    'image_assets': columns('id store_id kind object_key content_type byte_length sha256 width height stored_at is_public_eligible revoked_at deleted_at created_at'),
}
THUMBNAIL_INSERT = {
    **INSERT,
    'image_assets': columns('id store_id kind content_type byte_length sha256 width height stored_at is_public_eligible'),
}
THUMBNAIL_UPDATE = {
    **UPDATE,
    'stores': UPDATE['stores'] | {'thumbnail_asset_id'},
    'image_assets': columns('stored_at is_public_eligible revoked_at'),
}


async def audit_management_connection(connection, *, readonly=True, thumbnails=False):
    select = THUMBNAIL_SELECT if thumbnails else SELECT
    insert = THUMBNAIL_INSERT if thumbnails else INSERT
    update = THUMBNAIL_UPDATE if thumbnails else UPDATE
    await _audit(connection,readonly=readonly,login='quokka_owner_management_login',
        groups={'quokka_owner_management','quokka_owner_api'},select=select,insert=insert,update=update)


async def audit_source_reader(connection, *, readonly=True):
    if not readonly:
        raise OwnerUnavailable()
    await _audit(connection,readonly=True,login='quokka_owner_source_reader',
        groups={'quokka_owner_source_read'},select=SOURCE_SELECT,insert={},update={})


async def _audit(connection, *, readonly, login, groups, select, insert, update):
    identity = await connection.fetchrow(CONTEXT_SQL)
    roles = json.loads(identity['roles'])
    if (identity['current_role'] != login or identity['session_role'] != login
            or not identity['row_security'] or identity['read_only'] != readonly
            or len(roles) != len(groups)+1
            or {r['rolname'] for r in roles} != groups|{login}):
        raise OwnerUnavailable()
    for role in roles:
        if (any(role[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication'))
                or role['rolcanlogin'] != (role['rolname']==login)):
            raise OwnerUnavailable()
    metadata = await connection.fetchrow(METADATA_SQL)
    values, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    if metadata['schema_create'] or metadata['owns_objects'] or len(values)>10000 or len(tables)>10000:
        raise OwnerUnavailable()
    found = set()
    for value in values:
        table, name = value['table_name'], value['column_name']
        public = value['schema_name']=='public'
        for privilege, allowed in (('can_select',select),('can_insert',insert),('can_update',update)):
            if value[privilege] != (public and name in allowed.get(table,())):
                raise OwnerUnavailable()
        if value['can_reference']:
            raise OwnerUnavailable()
        if value['can_select']:
            found.add((table,name))
    if found != {(table,name) for table,names in select.items() for name in names}:
        raise OwnerUnavailable()
    seen_tables = set()
    for table in tables:
        if table['table_select'] or table['can_write']:
            raise OwnerUnavailable()
        if table['schema_name']=='public' and table['table_name'] in select:
            if table['relkind']!='r' or not table['relrowsecurity'] or not table['relforcerowsecurity']:
                raise OwnerUnavailable()
            seen_tables.add(table['table_name'])
    if seen_tables != set(select):
        raise OwnerUnavailable()


def load_management_database(environ=None):
    values = _read_environment(None,environ)
    if not values.get('MANAGEMENT_DATABASE_URL'):
        raise ConfigurationError('MANAGEMENT_DATABASE_URL is required.')
    settings = load_database_settings(None,{**values,'DATABASE_URL':values['MANAGEMENT_DATABASE_URL']})
    if settings.user.split('.')[0] != 'quokka_owner_management_login':
        raise ConfigurationError('A separate limited management LOGIN is required.')
    return settings


def load_source_reader_database(environ=None):
    values=_read_environment(None,environ)
    if not values.get('OWNER_SOURCE_DATABASE_URL'):
        raise ConfigurationError('OWNER_SOURCE_DATABASE_URL is required.')
    settings=load_database_settings(None,{**values,'DATABASE_URL':values['OWNER_SOURCE_DATABASE_URL']})
    if settings.user.split('.')[0]!='quokka_owner_source_reader':
        raise ConfigurationError('The separate limited source reader LOGIN is required.')
    return settings


class ManagementDatabase:
    worker = False
    management = True
    requires_actor = True

    def __init__(self,pool,*,timeout=5.0,thumbnails=False):
        if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<timeout<=10:
            raise ValueError('A bounded management database budget is required.')
        self.pool,self.timeout = pool,timeout
        if type(thumbnails) is not bool:
            raise ValueError('An explicit thumbnail permission mode is required.')
        self.thumbnails = thumbnails

    async def audit(self,connection,*,readonly=True):
        await audit_management_connection(connection,readonly=readonly,thumbnails=self.thumbnails)

    @asynccontextmanager
    async def transaction(self,actor=None,*,write=False):
        if (self.requires_actor and not isinstance(actor,UUID)) or (not self.requires_actor and (write or actor is not None)):
            raise OwnerUnavailable()
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    async with connection.transaction(isolation='read_committed',readonly=not write):
                        if write:
                            await connection.execute('SET TRANSACTION READ WRITE')
                        await self.audit(connection,readonly=not write)
                        if self.requires_actor:
                            await connection.fetchval("SELECT set_config('quokka.user_id',$1,true)",str(actor))
                        yield connection
        except OwnerError:
            raise
        except Exception:
            raise OwnerUnavailable() from None


class SourceReaderDatabase(ManagementDatabase):
    management = False
    requires_actor = False
    audit = staticmethod(audit_source_reader)

    @asynccontextmanager
    async def transaction(self, *, store_id, job_id):
        if not isinstance(store_id, UUID) or not isinstance(job_id, UUID):
            raise OwnerUnavailable()
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    async with connection.transaction(readonly=True):
                        await self.audit(connection, readonly=True)
                        await connection.fetchval("SELECT set_config('quokka.source_store_id',$1,true)", str(store_id))
                        await connection.fetchval("SELECT set_config('quokka.source_job_id',$1,true)", str(job_id))
                        yield connection
        except OwnerError:
            raise
        except Exception:
            raise OwnerUnavailable() from None
