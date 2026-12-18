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


ASSET_SELECT = frozenset('id store_id job_id revision sns_attempt source_png_sha256 asset_sha256 object_key content_type byte_length width height reservation_expires_at stored_at state revoked_at created_by created_at updated_at'.split())
ASSET_INSERT = frozenset('id store_id job_id revision sns_attempt source_png_sha256 asset_sha256 content_type byte_length width height reservation_expires_at created_by'.split())
ASSET_UPDATE = frozenset(('stored_at', 'revoked_at', 'updated_at'))


async def audit_approver(connection, *, write, publish_assets=False,caption_consents=False):
    require(type(caption_consents) is bool,'INVALID_PUBLICATION_CONFIGURATION')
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
    require(type(publish_assets) is bool and not metadata['schema_create'] and not metadata['owns_objects']
            and len(columns) <= 10000 and len(tables) <= 10000,
            'APPROVAL_DATABASE_UNAVAILABLE')
    found = set()
    for column in columns:
        asset = (publish_assets and column['schema_name']=='sns_publish'
                 and column['table_name']=='publish_assets')
        name = column['column_name']
        require(column['can_select']==(asset and name in ASSET_SELECT)
                and column['can_insert']==(asset and name in ASSET_INSERT)
                and column['can_update']==(asset and name in ASSET_UPDATE)
                and not column['can_reference'], 'APPROVAL_DATABASE_UNAVAILABLE')
        if asset: found.add(name)
    require(found==(set(ASSET_SELECT) if publish_assets else set()), 'APPROVAL_DATABASE_UNAVAILABLE')
    asset_tables=[]
    for table in tables:
        require(not table['table_select'] and not table['can_write'], 'APPROVAL_DATABASE_UNAVAILABLE')
        if publish_assets and table['schema_name']=='sns_publish' and table['table_name']=='publish_assets':
            require(table['relkind']=='r' and table['relrowsecurity'] and table['relforcerowsecurity'],
                    'APPROVAL_DATABASE_UNAVAILABLE')
            asset_tables.append(table)
    require(len(asset_tables)==int(publish_assets), 'APPROVAL_DATABASE_UNAVAILABLE')
    functions = await connection.fetch("SELECT p.proname,p.prosecdef,p.proconfig,r.rolname "
        "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_roles r ON r.oid=p.proowner "
        "WHERE n.nspname='sns_publish' AND has_function_privilege(session_user,p.oid,'EXECUTE')")
    expected={'get_owner_approval', 'end_owner_approval'}
    if publish_assets: expected.add('publish_asset_scope')
    if caption_consents: expected.update(('caption_consent_source','issue_caption_consent'))
    require(len(functions) == len(expected) and {f['proname'] for f in functions} == expected
            and all(f['prosecdef'] and f['proconfig'] == ['search_path=pg_catalog']
                    and f['rolname'] == 'postgres' for f in functions), 'APPROVAL_DATABASE_UNAVAILABLE')


class ApprovalLifecycle:
    """Only a separate audited approver pool and a server-configured account.

    actor must be a verified JWT subject. No actor/account/image comes from a
    client body. The SQL boundary also verifies original issuer and membership.
    """
    def __init__(self, pool, account, *, timeout=5, publish_assets=False,caption_consents=False):
        self.account = identifier(account)
        require(type(timeout) in (int, float) and math.isfinite(timeout) and 0 < timeout <= 10,
                'INVALID_PUBLICATION_CONFIGURATION')
        require(type(publish_assets) is bool, 'INVALID_PUBLICATION_CONFIGURATION')
        self.pool, self.timeout, self.publish_assets = pool, timeout, publish_assets
        require(type(caption_consents) is bool,'INVALID_PUBLICATION_CONFIGURATION')
        self.caption_consents=caption_consents

    @asynccontextmanager
    async def transaction(self, actor, *, write=False):
        require(isinstance(actor, UUID), 'NOT_AUTHORIZED')
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    async with connection.transaction(isolation='read_committed', readonly=not write):
                        if write:
                            await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_approver(connection, write=write, publish_assets=self.publish_assets,
                                             caption_consents=self.caption_consents)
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
