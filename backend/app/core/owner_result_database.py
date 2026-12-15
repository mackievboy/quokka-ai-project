"""Backend-only owner result login with an audited read-only actor transaction."""

import asyncio
from contextlib import asynccontextmanager
import json
import math
from uuid import UUID

from app.core.config import ConfigurationError, _read_environment, load_database_settings
from app.security.store_access import CONTEXT_SQL, METADATA_SQL, OwnerError, OwnerUnavailable


GROUP = 'quokka_ad_result_reader'
LOGIN = GROUP + '_login'
SELECT_COLUMNS = {
    ('public', 'store_memberships'): {'store_id', 'user_id', 'revoked_at'},
    ('public', 'stores'): {'id', 'deleted_at'},
    ('public', 'ad_jobs'): {'id', 'store_id', 'state', 'version'},
    ('ad_execution', 'heads'): {'job_id', 'store_id', 'current_revision', 'confirmed_revision'},
    ('ad_execution', 'runs'): {'job_id', 'store_id', 'revision', 'max_attempts', 'deadline', 'cancel_requested'},
    ('ad_execution', 'attempts'): {'job_id', 'store_id', 'revision', 'channel', 'attempt', 'state', 'retry_safe', 'hold_reason'},
    ('ad_execution', 'workflows'): {'job_id', 'store_id', 'revision', 'stage', 'state', 'hold_reason', 'post_response'},
}


def load_owner_result_database(environ=None):
    values = _read_environment(None, environ)
    url = values.get('OWNER_RESULT_DATABASE_URL')
    if not url:
        raise ConfigurationError('OWNER_RESULT_DATABASE_URL is required.')
    settings = load_database_settings(None, {**values, 'DATABASE_URL': url})
    if settings.user.split('.')[0] != LOGIN:
        raise ConfigurationError('A separate limited owner result LOGIN is required.')
    return settings


async def audit_owner_result_connection(connection):
    identity = await connection.fetchrow(CONTEXT_SQL)
    if (identity['current_role'] != LOGIN or identity['session_role'] != LOGIN
            or not identity['read_only'] or not identity['row_security']):
        raise OwnerUnavailable()
    roles = json.loads(identity['roles'])
    if len(roles) != 2 or {role['rolname'] for role in roles} != {GROUP, LOGIN}:
        raise OwnerUnavailable()
    elevated = ('rolsuper', 'rolbypassrls', 'rolcreaterole', 'rolcreatedb', 'rolreplication')
    if any(any(role[flag] for flag in elevated) or role['rolcanlogin'] != (role['rolname'] == LOGIN) for role in roles):
        raise OwnerUnavailable()

    metadata = await connection.fetchrow(METADATA_SQL)
    columns, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    if metadata['schema_create'] or metadata['owns_objects'] or max(len(columns), len(tables)) > 10000:
        raise OwnerUnavailable()
    expected = {(*table, name) for table, names in SELECT_COLUMNS.items() for name in names}
    actual = {(row['schema_name'], row['table_name'], row['column_name']) for row in columns if row['can_select']}
    if actual != expected or any(row['can_insert'] or row['can_update'] or row['can_reference'] for row in columns):
        raise OwnerUnavailable()
    if any(row['table_select'] or row['can_write'] for row in tables):
        raise OwnerUnavailable()
    protected = {(row['schema_name'], row['table_name']) for row in tables
                 if row['relkind'] == 'r' and row['relrowsecurity'] and row['relforcerowsecurity']}
    if not SELECT_COLUMNS.keys() <= protected:
        raise OwnerUnavailable()


class OwnerResultDatabase:
    def __init__(self, pool, *, timeout=5.0):
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 10:
            raise ValueError('A finite owner result database budget is required.')
        self.pool, self.timeout = pool, timeout

    @asynccontextmanager
    async def transaction(self, actor: UUID):
        if not isinstance(actor, UUID):
            raise OwnerUnavailable()
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    async with connection.transaction(isolation='repeatable_read', readonly=True):
                        await audit_owner_result_connection(connection)
                        await connection.fetchval("SELECT set_config('quokka.user_id',$1,true)", str(actor))
                        yield connection
        except OwnerError:
            raise
        except Exception:
            raise OwnerUnavailable() from None
