"""Archive-only durable dispatch claims. No HTTP, worker, Image or R2 writes.

Pools are system capabilities: approver can issue but not consume; dispatcher
can consume but not issue. Neither has direct table access. Verified actor and
handler identities must be supplied by trusted server assembly, never a body.
"""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime,timezone
import json

from app.security.store_access import CONTEXT_SQL,METADATA_SQL
from app.services.ad_execution import ExecutionError
from app.services.archive_source import checked_uuid
from app.services.service_http import budget


async def audit(connection,*,approver):
    group='quokka_archive_approver' if approver else 'quokka_archive_dispatcher'
    identity=await connection.fetchrow(CONTEXT_SQL)
    roles=json.loads(identity['roles'])
    if (identity['current_role']!=group+'_login' or identity['session_role']!=group+'_login'
            or not identity['row_security'] or identity['read_only']
            or len(roles)!=2 or {r['rolname'] for r in roles}!={group,group+'_login'}
            or any(any(r[k] for k in ('rolsuper','rolbypassrls','rolcreatedb','rolcreaterole','rolreplication'))
                or r['rolcanlogin']!=r['rolname'].endswith('_login') for r in roles)):
        raise ExecutionError('ARCHIVE_DISPATCH_UNAVAILABLE')
    metadata=await connection.fetchrow(METADATA_SQL)
    columns,tables=json.loads(metadata['columns']),json.loads(metadata['tables'])
    if (metadata['schema_create'] or metadata['owns_objects'] or len(columns)>10000 or len(tables)>10000
            or any(any(c[k] for k in ('can_select','can_insert','can_update','can_reference')) for c in columns)
            or any(t['table_select'] or t['can_write'] for t in tables)):
        raise ExecutionError('ARCHIVE_DISPATCH_UNAVAILABLE')
    ledger={t['table_name'] for t in tables if t['schema_name']=='archive_dispatch'
        and t['relkind']=='r' and t['relrowsecurity'] and t['relforcerowsecurity']}
    if ledger!={'approvals','consumptions'}:
        raise ExecutionError('ARCHIVE_DISPATCH_UNAVAILABLE')
    functions=await connection.fetch("SELECT p.proname,has_function_privilege(session_user,p.oid,'EXECUTE') AS allowed "
        "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='archive_dispatch'")
    if {f['proname'] for f in functions if f['allowed']}!={('approve' if approver else 'consume')}:
        raise ExecutionError('ARCHIVE_DISPATCH_UNAVAILABLE')


class ArchiveDispatch:
    def __init__(self,pool,sources,*,approver=False):
        if type(approver) is not bool:
            raise ValueError('An explicit system role is required.')
        self.pool,self.sources,self.approver=pool,sources,approver

    @asynccontextmanager
    async def transaction(self):
        try:
            async with self.pool.acquire() as c:
                async with c.transaction():
                    await c.execute('SET TRANSACTION READ WRITE')
                    await audit(c,approver=self.approver)
                    yield c
            # Returning a successful claim requires the COMMIT reply, not just INSERT.
        except asyncio.CancelledError:
            raise
        except ExecutionError:
            raise
        except Exception:
            # A lost COMMIT reply may mean the ticket was consumed. Never expose
            # a submission or retry permission when commit success is uncertain.
            raise ExecutionError('ARCHIVE_DISPATCH_UNCONFIRMED') from None

    async def approve(self,actor,binding,*,handler_id,expires_at,authorize,remaining):
        if not self.approver:
            raise ExecutionError('ARCHIVE_DISPATCH_APPROVAL_FORBIDDEN')
        if (not isinstance(expires_at,datetime) or expires_at.tzinfo is None
                or expires_at.utcoffset() is None or expires_at<=datetime.now(timezone.utc)):
            raise ExecutionError('ARCHIVE_DISPATCH_APPROVAL_EXPIRED')
        async with asyncio.timeout(budget(remaining)):
            # Required external approval policy and source/engine checks happen
            # without holding SQL locks. A stored handler UUID is not permission.
            value=await self.sources.authorized_submission(actor,binding,handler_id=handler_id,
                authorize=authorize,remaining=remaining)
            async with self.transaction() as c:
                await c.fetchval('SELECT archive_dispatch.approve($1,$2,$3,$4,$5,$6)',actor,binding.job_id,
                    handler_id,binding.image_job_id,value['submission_sha256'],expires_at)
            return dict(image_job_id=str(binding.image_job_id),handler_id=str(handler_id),
                submission_sha256=value['submission_sha256'],approved=True)

    async def claim(self,actor,binding,*,handler_id,remaining):
        """Commit one consumption before releasing a private submit payload.

        A returned submit decision must be used at most once, in this invocation.
        Never persist/replay the payload as a new authorization. A crash after
        consumption can intentionally lose dispatch: only the same ID's status
        may then be queried. This is not an exactly-once delivery guarantee.
        """
        if self.approver:
            raise ExecutionError('ARCHIVE_DISPATCH_CONSUMPTION_FORBIDDEN')
        checked_uuid(actor);checked_uuid(handler_id)
        async with asyncio.timeout(budget(remaining)):
            # Fully validate original bytes/current engine before consuming.
            prepared=await self.sources.resolver(actor)(binding,purpose='read',remaining=remaining)
            row=await self.sources._row(actor,binding)
            if row['handler_id']!=handler_id or row['submission_sha256']!=prepared.submission_sha256:
                raise ExecutionError('ARCHIVE_SUBMISSION_NOT_AUTHORIZED')
            async with self.transaction() as c:
                won=await c.fetchval('SELECT archive_dispatch.consume($1,$2,$3,$4,$5)',actor,binding.job_id,
                    handler_id,binding.image_job_id,prepared.submission_sha256)
            result=dict(image_job_id=str(binding.image_job_id),handler_id=str(handler_id),
                submission_sha256=prepared.submission_sha256,mode='archive',
                action='submit' if won is True else 'lookup_only')
            if won is True:
                result['submission']=prepared.submission
            return result
