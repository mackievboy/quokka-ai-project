"""Internal lifecycle only. No issuance, HTTP DTO, JPEG or external call authority."""
import asyncio
from contextlib import asynccontextmanager
import json
import math
from uuid import UUID

import asyncpg

from app.security.store_access import CONTEXT_SQL, METADATA_SQL
from app.services.sns_publication import PublicationError, identifier, require


class ApprovalConflict(PublicationError):
    def __init__(self, code, approval):
        super().__init__(code)
        self.approval = approval


async def audit_approver(connection, *, write):
    identity = await connection.fetchrow(CONTEXT_SQL)
    require(identity['current_role'] == identity['session_role'] == 'quokka_sns_approver_login'
            and identity['row_security'] and identity['read_only'] == (not write),
            'APPROVAL_DATABASE_UNAVAILABLE')
    roles = json.loads(identity['roles'])
    require(len(roles) == 2 and {r['rolname'] for r in roles}
            == {'quokka_sns_approver', 'quokka_sns_approver_login'}
            and all(not any(r[k] for k in ('rolsuper', 'rolbypassrls', 'rolcreaterole',
                                          'rolcreatedb', 'rolreplication'))
                    and r['rolcanlogin'] == (r['rolname'] == 'quokka_sns_approver_login') for r in roles),
            'APPROVAL_DATABASE_UNAVAILABLE')
    metadata = await connection.fetchrow(METADATA_SQL)
    columns, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    require(not metadata['schema_create'] and not metadata['owns_objects']
            and len(columns) <= 10000 and len(tables) <= 10000
            and all(not any(c[k] for k in ('can_select', 'can_insert', 'can_update', 'can_reference'))
                    for c in columns)
            and all(not t['table_select'] and not t['can_write'] for t in tables),
            'APPROVAL_DATABASE_UNAVAILABLE')
    functions = await connection.fetch("SELECT p.proname,p.prosecdef,p.proconfig,r.rolname "
        "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_roles r ON r.oid=p.proowner "
        "WHERE n.nspname='sns_publish' AND has_function_privilege(session_user,p.oid,'EXECUTE')")
    require(len(functions) == 2 and {f['proname'] for f in functions}
            == {'get_owner_approval', 'end_owner_approval'}
            and all(f['prosecdef'] and f['proconfig'] == ['search_path=pg_catalog']
                    and f['rolname'] == 'postgres' for f in functions), 'APPROVAL_DATABASE_UNAVAILABLE')


class ApprovalLifecycle:
    """Only a separate audited approver pool and a server-configured account.

    actor must be a verified JWT subject. No actor/account/image comes from a
    client body. The SQL boundary also verifies original issuer and membership.
    """
    def __init__(self, pool, account, *, timeout=5):
        self.account = identifier(account)
        require(type(timeout) in (int, float) and math.isfinite(timeout) and 0 < timeout <= 10,
                'INVALID_PUBLICATION_CONFIGURATION')
        self.pool, self.timeout = pool, timeout

    @asynccontextmanager
    async def transaction(self, actor, *, write=False):
        require(isinstance(actor, UUID), 'NOT_AUTHORIZED')
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    async with connection.transaction(isolation='read_committed', readonly=not write):
                        if write:
                            await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_approver(connection, write=write)
                        await connection.fetchval("SELECT set_config('quokka.user_id',$1,true)", str(actor))
                        yield connection
        except PublicationError:
            raise
        except asyncpg.InsufficientPrivilegeError as error:
            # Only the scoped SQL boundary's deliberate rejection is a 404-like
            # authorization failure. Missing grants or broken helpers are an
            # unavailable service, not evidence that a user's approval is absent.
            code = ('NOT_AUTHORIZED' if error.message == 'SNS_APPROVAL_NOT_FOUND'
                    else 'APPROVAL_DATABASE_UNAVAILABLE')
            raise PublicationError(code) from None
        except Exception:
            raise PublicationError('APPROVAL_DATABASE_UNAVAILABLE') from None

    async def get(self, actor, store, job, approval):
        self._ids(store, job, approval)
        async with self.transaction(actor) as connection:
            value = await connection.fetchval(
                'SELECT sns_publish.get_owner_approval($1,$2,$3,$4)', self.account, store, job, approval)
            return json.loads(value)

    async def revoke(self, actor, store, job, approval):
        return await self._end(actor, store, job, approval, 'revoked')

    async def expire(self, actor, store, job, approval):
        return await self._end(actor, store, job, approval, 'expired')

    async def _end(self, actor, store, job, approval, kind):
        self._ids(store, job, approval)
        async with self.transaction(actor, write=True) as connection:
            value = json.loads(await connection.fetchval(
                'SELECT sns_publish.end_owner_approval($1,$2,$3,$4,$5)',
                self.account, store, job, approval, kind))
            if not value['ok']:
                raise ApprovalConflict(value['code'], value['approval'])
            return value['approval']

    @staticmethod
    def _ids(*values):
        require(all(isinstance(value, UUID) for value in values), 'NOT_AUTHORIZED')
