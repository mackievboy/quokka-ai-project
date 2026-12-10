"""PostgreSQL queue candidate. No external call occurs inside a transaction."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.security.store_access import CONTEXT_SQL, METADATA_SQL
from app.services.ad_execution import (Artifact, Binding, Budgets, ExecutionError, Lease,
    Observation, digest, observation_json, parse_observation, snapshot_hash)

SELECTS = {
 ('public','ad_jobs'): {'id','store_id','created_by','input_snapshot','state'},
 ('public','store_memberships'): {'store_id','user_id','revoked_at'},
 ('public','stores'): {'id','deleted_at'},
 ('ad_execution','control'): {'id','max_active','max_pending'},
 ('ad_execution','heads'): {'job_id','store_id','current_revision','confirmed_revision'},
 ('ad_execution','runs'): {'job_id','revision','store_id','request_key','request_hash','snapshot_sha256','source_asset_id',
    'source_sha256','total_seconds','generation_seconds','storage_seconds','max_attempts','deadline','cancel_requested','created_at'},
 ('ad_execution','attempts'): {'job_id','revision','store_id','channel','attempt','dispatch_id','state','phase',
    'retry_safe','retry_key','lease_token','lease_until','observation','storage_receipt','created_at','updated_at'},
 ('ad_execution','events'): {'id','dispatch_id','previous_state','state','phase','happened_at'},
}
INSERTS = {'heads': {'job_id','store_id','current_revision'},
 'runs': {'job_id','revision','store_id','request_key','request_hash','snapshot_sha256','source_asset_id',
    'source_sha256','total_seconds','generation_seconds','storage_seconds','max_attempts'},
 'attempts': {'job_id','revision','store_id','channel','attempt','dispatch_id','state','retry_key'}}
UPDATES = {'control': {'id'}, 'heads': {'current_revision','confirmed_revision'},
 'runs': {'deadline','cancel_requested'}, 'attempts': {'state','phase','retry_safe','lease_token',
    'lease_until','observation','storage_receipt','updated_at'}}

AUTHORIZED = """EXISTS(SELECT 1 FROM public.ad_jobs j
 JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by
 JOIN public.stores s ON s.id=j.store_id
 WHERE j.id=a.job_id AND m.revoked_at IS NULL AND s.deleted_at IS NULL)"""
CURRENT = """a.revision=h.current_revision AND NOT EXISTS(
 SELECT 1 FROM ad_execution.attempts newer WHERE newer.job_id=a.job_id AND newer.revision=a.revision
 AND newer.channel=a.channel AND newer.attempt>a.attempt)"""
CONTEXT = """SELECT a.*,r.snapshot_sha256,r.source_asset_id,r.source_sha256,
 r.generation_seconds,r.storage_seconds,r.deadline AS execution_deadline,r.cancel_requested,
 h.current_revision FROM ad_execution.attempts a
 JOIN ad_execution.runs r USING(job_id,revision,store_id)
 JOIN ad_execution.heads h USING(job_id,store_id) """


async def audit_executor(connection):
    identity = await connection.fetchrow(CONTEXT_SQL)
    group, login = 'quokka_ad_executor', 'quokka_ad_executor_login'
    roles = json.loads(identity['roles'])
    if (identity['current_role'] != login or identity['session_role'] != login or not identity['row_security']
            or identity['read_only'] or {r['rolname'] for r in roles} != {group,login} or len(roles) != 2
            or any(any(r[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication'))
                   or r['rolcanlogin'] != (r['rolname']==login) for r in roles)):
        raise ExecutionError('EXECUTOR_UNAVAILABLE')
    metadata = await connection.fetchrow(METADATA_SQL)
    columns, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    if metadata['schema_create'] or metadata['owns_objects'] or len(columns)>10000 or len(tables)>10000:
        raise ExecutionError('EXECUTOR_UNAVAILABLE')
    found = set()
    for c in columns:
        key, name = (c['schema_name'],c['table_name']),c['column_name']
        select = name in SELECTS.get(key,())
        insert = key[0]=='ad_execution' and name in INSERTS.get(key[1],())
        update = key[0]=='ad_execution' and name in UPDATES.get(key[1],())
        if (c['can_select'] != select or c['can_insert'] != insert or c['can_update'] != update or c['can_reference']):
            raise ExecutionError('EXECUTOR_UNAVAILABLE')
        if select:
            found.add((*key,name))
    if found != {(*key,name) for key,names in SELECTS.items() for name in names}:
        raise ExecutionError('EXECUTOR_UNAVAILABLE')
    for t in tables:
        if t['table_select'] or t['can_write']:
            raise ExecutionError('EXECUTOR_UNAVAILABLE')
        if (t['schema_name'],t['table_name']) in SELECTS:
            if t['relkind']!='r' or not t['relrowsecurity'] or not t['relforcerowsecurity']:
                raise ExecutionError('EXECUTOR_UNAVAILABLE')


def binding(row):
    return Binding(*(row[key] for key in ('store_id','job_id','revision','channel','attempt','dispatch_id',
                                         'snapshot_sha256','source_asset_id','source_sha256')))


def lease(row):
    return Lease(binding(row), row['lease_token'], row['lease_until'], row['storage_seconds'],
        row['generation_seconds'], row['execution_deadline'],
        parse_observation(row['observation']) if row['observation'] else None, row['cancel_requested'])


class ExecutionRepository:
    def __init__(self, pool, *, db_timeout=5):
        if type(db_timeout) not in (int,float) or not 0<db_timeout<=10:
            raise ValueError('A bounded executor DB timeout is required.')
        self.pool, self.db_timeout = pool, db_timeout

    @asynccontextmanager
    async def transaction(self):
        try:
            async with asyncio.timeout(self.db_timeout):
                async with self.pool.acquire(timeout=self.db_timeout) as connection:
                    async with connection.transaction(isolation='read_committed'):
                        await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_executor(connection)
                        yield connection
        except ExecutionError:
            raise
        except Exception:
            raise ExecutionError('EXECUTOR_UNAVAILABLE') from None

    async def _control(self, c):
        row = await c.fetchrow('SELECT id,max_active,max_pending FROM ad_execution.control WHERE id FOR UPDATE')
        if row is None:
            raise ExecutionError('EXECUTOR_NOT_CONFIGURED')
        return row

    async def enqueue(self, store_id, job_id, source_asset_id, source_sha256, budgets, request_key, *, expected_revision=0):
        """Trusted backend command after original-asset authorization; no HTTP route."""
        if any(not isinstance(v, UUID) for v in (store_id,job_id,source_asset_id,request_key)) or type(budgets) is not Budgets:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(expected_revision) is not int or not 0<=expected_revision<2147483647:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        digest(source_sha256)
        fingerprint = snapshot_hash(dict(source_asset_id=str(source_asset_id),source_sha256=source_sha256,
            budgets=asdict(budgets),expected_revision=expected_revision))
        async with self.transaction() as c:
            control = await self._control(c)
            job = await c.fetchrow('SELECT j.input_snapshot FROM public.ad_jobs j '
                'JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by '
                'JOIN public.stores s ON s.id=j.store_id WHERE j.id=$1 AND j.store_id=$2 '
                "AND m.revoked_at IS NULL AND s.deleted_at IS NULL AND j.state IN ('accepted','processing')",job_id,store_id)
            if job is None:
                raise ExecutionError('JOB_NOT_AUTHORIZED')
            existing = await c.fetchrow('SELECT revision,request_hash FROM ad_execution.runs WHERE job_id=$1 AND request_key=$2',job_id,request_key)
            if existing:
                if existing['request_hash'] != fingerprint:
                    raise ExecutionError('IDEMPOTENCY_CONFLICT')
                return existing['revision']
            pending = await c.fetchval("SELECT count(*) FROM ad_execution.attempts WHERE state IN ('queued','running','unknown')")
            if pending+2>control['max_pending']:
                raise ExecutionError('QUEUE_FULL')
            head = await c.fetchrow('SELECT current_revision FROM ad_execution.heads WHERE job_id=$1 FOR UPDATE',job_id)
            if (head['current_revision'] if head else 0) != expected_revision:
                raise ExecutionError('REVISION_CONFLICT')
            revision = expected_revision+1
            if head:
                await c.execute('UPDATE ad_execution.heads SET current_revision=$2 WHERE job_id=$1',job_id,revision)
                await c.execute("UPDATE ad_execution.attempts SET state='held',updated_at=clock_timestamp() WHERE job_id=$1 AND state='queued'",job_id)
            else:
                await c.execute('INSERT INTO ad_execution.heads(job_id,store_id,current_revision) VALUES($1,$2,$3)',job_id,store_id,revision)
            await c.execute('INSERT INTO ad_execution.runs(job_id,revision,store_id,request_key,request_hash,snapshot_sha256,'
                'source_asset_id,source_sha256,total_seconds,generation_seconds,storage_seconds,max_attempts) '
                'VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)',job_id,revision,store_id,request_key,fingerprint,
                snapshot_hash(json.loads(job['input_snapshot'])),source_asset_id,source_sha256,
                budgets.total_seconds,budgets.generation_seconds,budgets.storage_seconds,budgets.max_attempts)
            for channel in ('sns','landing'):
                await c.execute('INSERT INTO ad_execution.attempts(job_id,revision,store_id,channel,attempt,dispatch_id,state) '
                    "VALUES($1,$2,$3,$4,1,$5,'queued')",job_id,revision,store_id,channel,uuid4())
            return revision

    async def claim(self):
        async with self.transaction() as c:
            control = await self._control(c)
            # Unknown remote work still occupies capacity; expiry is not proof of shutdown.
            await c.execute("UPDATE ad_execution.attempts SET state='unknown',lease_token=NULL,updated_at=clock_timestamp() "
                "WHERE state='running' AND lease_until<=clock_timestamp()")
            await c.execute("UPDATE ad_execution.attempts a SET state='held',updated_at=clock_timestamp() FROM ad_execution.runs r "
                "WHERE a.job_id=r.job_id AND a.revision=r.revision AND a.state='queued' AND "
                "((r.deadline IS NOT NULL AND r.deadline<=clock_timestamp()) OR NOT "+AUTHORIZED+')')
            active = await c.fetchval("SELECT count(*) FROM ad_execution.attempts WHERE state IN ('running','unknown')")
            if active>=control['max_active']:
                return None
            row = await c.fetchrow(CONTEXT+' WHERE '+CURRENT+' AND '+AUTHORIZED+
                " AND a.state='queued' AND NOT r.cancel_requested AND (r.deadline IS NULL OR r.deadline>clock_timestamp()) "
                'ORDER BY a.created_at,a.dispatch_id LIMIT 1 FOR UPDATE OF a SKIP LOCKED')
            if row is None:
                return None
            await c.execute('UPDATE ad_execution.runs SET deadline=COALESCE(deadline,clock_timestamp()+total_seconds*interval \'1 second\') '
                'WHERE job_id=$1 AND revision=$2',row['job_id'],row['revision'])
            await c.execute("UPDATE ad_execution.attempts a SET state='running',lease_token=$2,lease_until="
                "LEAST(r.deadline,clock_timestamp()+(r.generation_seconds+r.storage_seconds)*interval '1 second'),updated_at=clock_timestamp() "
                'FROM ad_execution.runs r WHERE a.dispatch_id=$1 AND r.job_id=a.job_id AND r.revision=a.revision',row['dispatch_id'],uuid4())
            return lease(await c.fetchrow(CONTEXT+' WHERE a.dispatch_id=$1',row['dispatch_id']))

    async def reconcile_claim(self, dispatch_id):
        async with self.transaction() as c:
            await self._control(c)
            await c.execute("UPDATE ad_execution.attempts SET state='unknown',lease_token=NULL WHERE dispatch_id=$1 "
                "AND state='running' AND lease_until<=clock_timestamp()",dispatch_id)
            row = await c.fetchrow(CONTEXT+" WHERE a.dispatch_id=$1 AND a.state='unknown' FOR UPDATE OF a",dispatch_id)
            if row is None:
                raise ExecutionError('RECONCILIATION_CONFLICT')
            # Read-only provider lookup/GET has an explicit separate bounded allowance.
            await c.execute("UPDATE ad_execution.attempts SET state='running',lease_token=$2,lease_until="
                "clock_timestamp()+$3*interval '1 second',updated_at=clock_timestamp() WHERE dispatch_id=$1",
                dispatch_id,uuid4(),row['generation_seconds']+row['storage_seconds'])
            return lease(await c.fetchrow(CONTEXT+' WHERE a.dispatch_id=$1',dispatch_id))

    async def _locked(self, c, value, *, current=True):
        row = await c.fetchrow(CONTEXT+' WHERE a.dispatch_id=$1 AND a.lease_token=$2 '
            "AND a.state='running' AND a.lease_until>clock_timestamp() FOR UPDATE OF a",value.binding.dispatch_id,value.token)
        if row is None or binding(row)!=value.binding:
            raise ExecutionError('STALE_LEASE')
        if current and row['current_revision']!=value.binding.revision:
            raise ExecutionError('STALE_REVISION')
        return row

    async def observe(self, value, result):
        if type(result) is not Observation or result.binding != value.binding:
            raise ExecutionError('MISBOUND_OBSERVATION')
        async with self.transaction() as c:
            row = await self._locked(c,value,current=False)
            if row['observation']:
                previous = parse_observation(row['observation'])
                if previous.outcome=='rendered' and result!=previous:
                    raise ExecutionError('ARTIFACT_CHANGED')
            state = 'running' if result.outcome=='rendered' else result.outcome
            await c.execute('UPDATE ad_execution.attempts SET observation=$2::jsonb,state=$3,retry_safe=$4,'
                "phase=CASE WHEN $3='running' THEN 'storage' ELSE phase END,updated_at=clock_timestamp() WHERE dispatch_id=$1",
                value.binding.dispatch_id,observation_json(result),state,result.retry_safe)

    async def uncertain(self, value):
        async with self.transaction() as c:
            await self._locked(c,value,current=False)
            await c.execute("UPDATE ad_execution.attempts SET state='unknown',lease_token=NULL,updated_at=clock_timestamp() WHERE dispatch_id=$1",
                value.binding.dispatch_id)

    async def may_store(self, value):
        async with self.transaction() as c:
            row = await self._locked(c,value,current=False)
            authorized = await c.fetchval('SELECT '+AUTHORIZED+' FROM ad_execution.attempts a WHERE a.dispatch_id=$1',value.binding.dispatch_id)
            return authorized and not row['cancel_requested'] and row['current_revision']==value.binding.revision

    async def hold(self, value):
        async with self.transaction() as c:
            await self._locked(c,value,current=False)
            await c.execute("UPDATE ad_execution.attempts SET state='held',lease_token=NULL,updated_at=clock_timestamp() WHERE dispatch_id=$1",value.binding.dispatch_id)

    async def complete(self, value, receipts):
        async with self.transaction() as c:
            # Serialize final reference decisions; concurrent channel commits must see each other.
            await self._control(c)
            row = await self._locked(c,value,current=False)
            if not row['observation']:
                raise ExecutionError('UNVERIFIED_STORAGE')
            observed = parse_observation(row['observation'])
            expected = [dict(object_key=a.object_key(value.binding),content_type=a.content_type,
                byte_length=a.byte_length,sha256=a.sha256) for a in observed.artifacts]
            # Storage helper is trusted; no HTTP route accepts these receipts.
            try:
                observed_receipts = []
                for receipt in receipts:
                    item = dict(receipt)
                    verified_at = datetime.fromisoformat(item.pop('verified_at'))
                    if verified_at.tzinfo is None or verified_at>datetime.now(timezone.utc):
                        raise ValueError()
                    observed_receipts.append(item)
            except (ValueError,KeyError,TypeError):
                raise ExecutionError('UNVERIFIED_STORAGE') from None
            if observed.outcome!='rendered' or observed_receipts!=expected:
                raise ExecutionError('UNVERIFIED_STORAGE')
            await c.execute("UPDATE ad_execution.attempts SET state='stored',storage_receipt=$2::jsonb,lease_token=NULL,"
                'updated_at=clock_timestamp() WHERE dispatch_id=$1',value.binding.dispatch_id,json.dumps(receipts))
            await c.execute('UPDATE ad_execution.heads h SET confirmed_revision=$2 WHERE h.job_id=$1 AND h.current_revision=$2 '
                'AND NOT EXISTS(SELECT 1 FROM ad_execution.runs r WHERE r.job_id=h.job_id AND r.revision=$2 AND r.cancel_requested) '
                'AND NOT EXISTS(SELECT 1 FROM ad_execution.attempts a WHERE a.job_id=h.job_id AND a.revision=$2 '
                "AND a.attempt=(SELECT max(b.attempt) FROM ad_execution.attempts b WHERE b.job_id=a.job_id AND b.revision=a.revision AND b.channel=a.channel) AND a.state<>'stored') "
                'AND EXISTS(SELECT 1 FROM public.ad_jobs j JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by '
                'JOIN public.stores s ON s.id=j.store_id WHERE j.id=h.job_id AND m.revoked_at IS NULL AND s.deleted_at IS NULL)',
                value.binding.job_id,value.binding.revision)

    async def retry(self, job_id, revision, channel, previous_attempt, request_key):
        if channel not in ('sns','landing') or not isinstance(request_key, UUID) or type(previous_attempt) is not int:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        async with self.transaction() as c:
            control = await self._control(c)
            row = await c.fetchrow(CONTEXT+' WHERE a.job_id=$1 AND a.revision=$2 AND a.channel=$3 '
                'AND '+CURRENT+' AND '+AUTHORIZED+' FOR UPDATE OF a',job_id,revision,channel)
            if row is None:
                raise ExecutionError('RETRY_CONFLICT')
            replay = await c.fetchrow('SELECT attempt FROM ad_execution.attempts WHERE job_id=$1 AND revision=$2 AND channel=$3 AND retry_key=$4',job_id,revision,channel,request_key)
            if replay:
                if replay['attempt']!=previous_attempt+1:
                    raise ExecutionError('IDEMPOTENCY_CONFLICT')
                return replay['attempt']
            run = await c.fetchrow('SELECT max_attempts,deadline,cancel_requested,deadline>clock_timestamp() AS in_time FROM ad_execution.runs WHERE job_id=$1 AND revision=$2',job_id,revision)
            if (row['attempt']!=previous_attempt or row['state']!='failed' or not row['retry_safe']
                    or previous_attempt>=run['max_attempts'] or run['cancel_requested'] or not run['in_time']):
                raise ExecutionError('RETRY_NOT_CONFIRMED_SAFE')
            if await c.fetchval("SELECT count(*) FROM ad_execution.attempts WHERE state IN ('queued','running','unknown')")>=control['max_pending']:
                raise ExecutionError('QUEUE_FULL')
            await c.execute('INSERT INTO ad_execution.attempts(job_id,revision,store_id,channel,attempt,dispatch_id,state,retry_key) '
                "VALUES($1,$2,$3,$4,$5,$6,'queued',$7)",job_id,revision,row['store_id'],channel,previous_attempt+1,uuid4(),request_key)
            return previous_attempt+1

    async def cancel(self, job_id, revision):
        async with self.transaction() as c:
            await self._control(c)
            await c.execute('UPDATE ad_execution.runs SET cancel_requested=true WHERE job_id=$1 AND revision=$2',job_id,revision)
            await c.execute("UPDATE ad_execution.attempts SET state='cancelled',updated_at=clock_timestamp() "
                "WHERE job_id=$1 AND revision=$2 AND state='queued'",job_id,revision)

    async def status(self, job_id):
        """Internal view, not an owner API. Includes prior versions for recovery."""
        async with self.transaction() as c:
            head = await c.fetchrow('SELECT job_id,store_id,current_revision,confirmed_revision FROM ad_execution.heads WHERE job_id=$1',job_id)
            rows = await c.fetch(CONTEXT+' WHERE a.job_id=$1 ORDER BY a.revision,a.channel,a.attempt',job_id)
            return dict(head) if head else None, [dict(r) for r in rows]
