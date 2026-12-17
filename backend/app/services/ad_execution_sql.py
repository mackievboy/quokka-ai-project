"""PostgreSQL queue candidate. No external call occurs inside a transaction."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

import asyncpg

from app.security.store_access import CONTEXT_SQL, METADATA_SQL, OwnerError
from app.services.ad_result_read_sql import read_owner_status
from app.services.ad_execution import (Artifact, Binding, Budgets, CHANNEL_HOLD_REASONS, EnginePin, ExecutionError, Lease,
    Observation, RevisionBinding, StageLease, StageResult, WorkflowPlan, digest, observation_json,
    parse_observation, prepare_input, snapshot_hash, STAGE_HOLD_REASONS, validate_featured_description)

SELECTS = {
 ('public','ad_jobs'): {'id','store_id','created_by','input_snapshot','state','version'},
 ('public','store_memberships'): {'store_id','user_id','revoked_at'},
 ('public','stores'): {'id','deleted_at'},
 ('ad_execution','control'): {'id','max_active','max_pending'},
 ('ad_execution','heads'): {'job_id','store_id','current_revision','confirmed_revision'},
 ('ad_execution','runs'): {'job_id','revision','store_id','request_key','request_hash','snapshot_sha256','source_asset_id',
    'source_sha256','total_seconds','generation_seconds','storage_seconds','max_attempts','deadline','cancel_requested','created_at'},
 ('ad_execution','attempts'): {'job_id','revision','store_id','channel','attempt','dispatch_id','state','phase',
    'retry_safe','retry_key','lease_token','lease_until','observation','storage_receipt','created_at','updated_at','hold_reason'},
 ('ad_execution','events'): {'id','dispatch_id','previous_state','state','phase','happened_at'},
 ('ad_execution','engines'): {'version','package_sha256','approved'},
 ('ad_execution','workflows'): {'job_id','revision','store_id','image_job_id','image_parent_job_id','image_revision',
    'engine_version','engine_package_sha256','brief_seconds','image_submit_seconds','post_seconds','prepared_input',
    'stage','state','operation_id','lease_token','lease_until','image_submitted','brief_response','post_response',
    'post_source_dispatch_id','post_image_sha256','updated_at','hold_reason'},
 ('ad_execution','workflow_events'): {'id','job_id','revision','stage','state','operation_id','happened_at'},
}
INSERTS = {'heads': {'job_id','store_id','current_revision'},
 'runs': {'job_id','revision','store_id','request_key','request_hash','snapshot_sha256','source_asset_id',
    'source_sha256','total_seconds','generation_seconds','storage_seconds','max_attempts'},
 'attempts': {'job_id','revision','store_id','channel','attempt','dispatch_id','state','retry_key'},
 'workflows': {'job_id','revision','store_id','image_job_id','image_parent_job_id','image_revision',
    'engine_version','engine_package_sha256','brief_seconds','image_submit_seconds','post_seconds','prepared_input','operation_id'}}
UPDATES = {'control': {'id'}, 'heads': {'current_revision','confirmed_revision'},
 'runs': {'deadline','cancel_requested'}, 'attempts': {'state','phase','retry_safe','lease_token',
    'lease_until','observation','storage_receipt','updated_at','hold_reason'},
 'workflows': {'stage','state','operation_id','lease_token','lease_until','image_submitted','brief_response','post_response',
    'post_source_dispatch_id','post_image_sha256','updated_at','hold_reason'}}

AUTHORIZED = """EXISTS(SELECT 1 FROM public.ad_jobs j
 JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by
 JOIN public.stores s ON s.id=j.store_id
 WHERE j.id=a.job_id AND m.revoked_at IS NULL AND s.deleted_at IS NULL)"""
CURRENT = """a.revision=h.current_revision AND NOT EXISTS(
 SELECT 1 FROM ad_execution.attempts newer WHERE newer.job_id=a.job_id AND newer.revision=a.revision
 AND newer.channel=a.channel AND newer.attempt>a.attempt)"""
CONTEXT = """SELECT a.*,r.snapshot_sha256,r.source_asset_id,r.source_sha256,
 r.generation_seconds,r.storage_seconds,r.deadline AS execution_deadline,r.cancel_requested,
 h.current_revision,w.image_job_id,w.image_revision,w.engine_version,w.engine_package_sha256,
 w.state AS workflow_state FROM ad_execution.attempts a
 JOIN ad_execution.runs r USING(job_id,revision,store_id)
 JOIN ad_execution.workflows w USING(job_id,revision,store_id)
 JOIN ad_execution.heads h USING(job_id,store_id) """
WORKFLOW_CONTEXT = """SELECT w.*,r.snapshot_sha256,r.source_asset_id,r.source_sha256,
 r.total_seconds,r.deadline AS execution_deadline,r.cancel_requested,h.current_revision
 FROM ad_execution.workflows w JOIN ad_execution.runs r USING(job_id,revision,store_id)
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
    selects = dict(SELECTS)
    inserts = dict(INSERTS)
    runtime_key=('ad_execution','image_runtime_pins')
    if any((t['schema_name'],t['table_name'])==runtime_key for t in tables):
        selects[runtime_key]={'job_id','revision','pin_hash','pin'}
        inserts['image_runtime_pins']=selects[runtime_key]
    llm_key=('ad_execution','llm_stage_results')
    if any((t['schema_name'],t['table_name'])==llm_key for t in tables):
        selects[llm_key]={'job_id','revision','stage','operation_id','record','response_body'}
        inserts['llm_stage_results']=selects[llm_key]
    for c in columns:
        key, name = (c['schema_name'],c['table_name']),c['column_name']
        select = name in selects.get(key,())
        insert = key[0]=='ad_execution' and name in inserts.get(key[1],())
        update = key[0]=='ad_execution' and name in UPDATES.get(key[1],())
        if (c['can_select'] != select or c['can_insert'] != insert or c['can_update'] != update or c['can_reference']):
            raise ExecutionError('EXECUTOR_UNAVAILABLE')
        if select:
            found.add((*key,name))
    if found != {(*key,name) for key,names in selects.items() for name in names}:
        raise ExecutionError('EXECUTOR_UNAVAILABLE')
    for t in tables:
        if t['table_select'] or t['can_write']:
            raise ExecutionError('EXECUTOR_UNAVAILABLE')
        if (t['schema_name'],t['table_name']) in selects:
            if t['relkind']!='r' or not t['relrowsecurity'] or not t['relforcerowsecurity']:
                raise ExecutionError('EXECUTOR_UNAVAILABLE')


def binding(row):
    return Binding(*(row[key] for key in ('store_id','job_id','revision','channel','attempt','dispatch_id',
                                         'snapshot_sha256','source_asset_id','source_sha256','image_job_id','image_revision')),
                   EnginePin(row['engine_version'],row['engine_package_sha256']))


def revision_binding(row):
    return RevisionBinding(*(row[k] for k in ('store_id','job_id','revision','snapshot_sha256','source_asset_id',
        'source_sha256','image_job_id','image_revision')),EnginePin(row['engine_version'],row['engine_package_sha256']))


def _job_filter(trial_binding, alias, *, start=1):
    if trial_binding is None:
        return '', ()
    if type(trial_binding) is not RevisionBinding or trial_binding.revision != 1:
        raise ExecutionError('INVALID_IMAGE_TRIAL')
    return f' AND {alias}.job_id=${start} AND {alias}.revision=${start + 1}', (
        trial_binding.job_id, trial_binding.revision,
    )


def _check_trial_binding(row, trial_binding):
    if trial_binding is not None and revision_binding(row) != trial_binding:
        raise ExecutionError('IMAGE_CANDIDATE_BINDING_REJECTED')


def lease(row):
    return Lease(binding(row), row['lease_token'], row['lease_until'], row['storage_seconds'],
        row['generation_seconds'], row['execution_deadline'],
        parse_observation(row['observation']) if row['observation'] else None, row['cancel_requested'])


class ExecutionRepository:
    # Backend-private discriminator in immutable prepared_input, not an AI wire field.
    llm_format = 'legacy'

    def _format_filter(self, alias='w'):
        if alias not in ('w','wf') or self.llm_format not in ('legacy','v6z6'):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        return f" AND COALESCE({alias}.prepared_input->>'_backend_llm_format','legacy')='{self.llm_format}'"

    def _attempt_format_filter(self):
        return (' AND EXISTS(SELECT 1 FROM ad_execution.workflows wf WHERE wf.job_id=a.job_id '
                'AND wf.revision=a.revision'+self._format_filter('wf')+')')

    def __init__(self, pool, *, db_timeout=5):
        if type(db_timeout) not in (int,float) or not 0<db_timeout<=10:
            raise ValueError('A bounded executor DB timeout is required.')
        self.pool, self.db_timeout = pool, db_timeout

    @asynccontextmanager
    async def transaction(self,*,isolation='read_committed'):
        try:
            async with asyncio.timeout(self.db_timeout):
                async with self.pool.acquire(timeout=self.db_timeout) as connection:
                    async with connection.transaction(isolation=isolation):
                        await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_executor(connection)
                        yield connection
        except ExecutionError:
            raise
        except asyncpg.CheckViolationError as error:
            code = 'ARCHIVE_NOT_EXECUTABLE' if error.constraint_name == 'archive_review_is_not_executable' else 'EXECUTOR_UNAVAILABLE'
            raise ExecutionError(code) from None
        except Exception:
            raise ExecutionError('EXECUTOR_UNAVAILABLE') from None

    async def _control(self, c):
        row = await c.fetchrow('SELECT id,max_active,max_pending FROM ad_execution.control WHERE id FOR UPDATE')
        if row is None:
            raise ExecutionError('EXECUTOR_NOT_CONFIGURED')
        return row

    async def enqueue(self, store_id, job_id, source_asset_id, source_sha256, budgets, request_key, *,
                      plan, expected_revision=0, image_job_id=None, featured_description=None, store_intro=None):
        """Trusted backend command after original-asset authorization; no HTTP route."""
        if any(not isinstance(v, UUID) for v in (store_id,job_id,source_asset_id,request_key)) or type(budgets) is not Budgets:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(expected_revision) is not int or not 0<=expected_revision<2147483647:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if image_job_id is not None and (not isinstance(image_job_id, UUID) or expected_revision != 0):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if (featured_description is not None or store_intro is not None) and self.llm_format != 'v6z6':
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        validate_featured_description(featured_description)
        if store_intro is not None and (type(store_intro) is not str or not store_intro.strip() or len(store_intro)>50):
            raise ExecutionError('AD_INPUT_REJECTED', ('store.intro',))
        digest(source_sha256)
        if type(plan) is not WorkflowPlan or plan.brief_seconds+plan.image_submit_seconds+plan.post_seconds+budgets.storage_seconds>=budgets.total_seconds:
            raise ExecutionError('INVALID_STAGE_BUDGETS')
        request = dict(source_asset_id=str(source_asset_id),source_sha256=source_sha256,
            budgets=asdict(budgets),plan=asdict(plan),expected_revision=expected_revision)
        if image_job_id is not None:
            request['image_job_id'] = str(image_job_id)
        if self.llm_format != 'legacy':
            request['llm_format'] = self.llm_format
        if featured_description is not None:
            request['featured_description'] = featured_description
        if store_intro is not None:
            request['store_intro'] = store_intro
        fingerprint = snapshot_hash(request)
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
            if not await c.fetchval('SELECT approved FROM ad_execution.engines WHERE version=$1 AND package_sha256=$2',
                                   plan.engine.version,plan.engine.package_sha256):
                raise ExecutionError('ENGINE_NOT_APPROVED')
            prepared=prepare_input(json.loads(job['input_snapshot']),
                                   featured_description=featured_description,
                                   store_intro=store_intro)
            if self.llm_format != 'legacy':
                prepared={'_backend_llm_format':self.llm_format,'request':prepared}
            pending = await c.fetchval("SELECT count(*) FROM ad_execution.attempts WHERE state IN ('queued','running','unknown')")
            if pending+2>control['max_pending']:
                raise ExecutionError('QUEUE_FULL')
            head = await c.fetchrow('SELECT current_revision FROM ad_execution.heads WHERE job_id=$1 FOR UPDATE',job_id)
            if (head['current_revision'] if head else 0) != expected_revision:
                raise ExecutionError('REVISION_CONFLICT')
            revision = expected_revision+1
            parent=None
            image_revision=1
            if head:
                old=await c.fetchrow('SELECT image_job_id,image_revision,engine_version,engine_package_sha256 FROM ad_execution.workflows WHERE job_id=$1 AND revision=$2',job_id,expected_revision)
                if old is None or (old['engine_version'],old['engine_package_sha256'])!=(plan.engine.version,plan.engine.package_sha256):
                    raise ExecutionError('PINNED_ENGINE_CONFLICT')
                parent=old['image_job_id']; image_revision=old['image_revision']+1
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
            await c.execute('INSERT INTO ad_execution.workflows(job_id,revision,store_id,image_job_id,image_parent_job_id,image_revision,'
                'engine_version,engine_package_sha256,brief_seconds,image_submit_seconds,post_seconds,prepared_input,operation_id) '
                'VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12::jsonb,$13)',job_id,revision,store_id,image_job_id or uuid4(),parent,image_revision,
                plan.engine.version,plan.engine.package_sha256,plan.brief_seconds,plan.image_submit_seconds,plan.post_seconds,json.dumps(prepared),uuid4())
            return revision

    async def _sweep(self, c, trial_binding=None):
        attempt_filter, args = _job_filter(trial_binding, 'a')
        workflow_filter, _ = _job_filter(trial_binding, 'w')
        attempt_filter += self._attempt_format_filter()
        workflow_filter += self._format_filter()
        await c.execute("UPDATE ad_execution.attempts a SET state='unknown',lease_token=NULL,updated_at=clock_timestamp() "
            "WHERE a.state='running' AND a.lease_until<=clock_timestamp()" + attempt_filter, *args)
        await c.execute("UPDATE ad_execution.workflows w SET state='unknown',lease_token=NULL,updated_at=clock_timestamp() "
            "WHERE w.state='running' AND w.lease_until<=clock_timestamp()" + workflow_filter, *args)
        await c.execute("UPDATE ad_execution.workflows w SET state='held',updated_at=clock_timestamp() "
            'FROM ad_execution.runs r,ad_execution.heads h WHERE r.job_id=w.job_id AND r.revision=w.revision '
            "AND h.job_id=w.job_id AND w.state='queued' AND (w.revision<>h.current_revision OR r.cancel_requested "
            'OR (r.deadline IS NOT NULL AND r.deadline<=clock_timestamp()) '
            'OR NOT EXISTS(SELECT 1 FROM public.ad_jobs j JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by '
            'JOIN public.stores s ON s.id=j.store_id WHERE j.id=w.job_id AND m.revoked_at IS NULL AND s.deleted_at IS NULL) '
            'OR NOT EXISTS(SELECT 1 FROM ad_execution.engines e WHERE e.version=w.engine_version AND e.package_sha256=w.engine_package_sha256 AND e.approved))'
            + workflow_filter, *args)
        await c.execute("UPDATE ad_execution.attempts a SET state='held',updated_at=clock_timestamp() FROM ad_execution.workflows w "
            "WHERE a.job_id=w.job_id AND a.revision=w.revision AND a.state='queued' AND w.state='held'"
            + attempt_filter, *args)

    async def _active(self,c):
        return await c.fetchval("SELECT (SELECT count(*) FROM ad_execution.attempts WHERE state IN ('running','unknown'))+"
            "(SELECT count(*) FROM ad_execution.workflows WHERE state IN ('running','unknown'))")

    async def _stage_lease(self,c,row):
        post_image=None
        if row['stage']=='post':
            source=await c.fetchrow(CONTEXT+' WHERE a.dispatch_id=$1',row['post_source_dispatch_id'])
            result=parse_observation(source['observation'])
            asset=next(a for a in result.artifacts if a.name=='sns_final')
            post_image=(binding(source),asset)
        return StageLease(revision_binding(row),row['stage'],row['operation_id'],row['lease_token'],row['lease_until'],
            json.loads(row['prepared_input']),json.loads(row['brief_response']) if row['brief_response'] else None,
            post_image,row['image_parent_job_id'])

    async def claim_stage(self, *, trial_binding=None, allowed_stages=None):
        trial_filter, args = _job_filter(trial_binding, 'w')
        trial_filter += self._format_filter()
        if allowed_stages is not None:
            stages = tuple(allowed_stages)
            if not stages or any(stage not in ('brief', 'image', 'post') for stage in stages):
                raise ExecutionError('INVALID_STAGE')
            quoted = ','.join(f"'{stage}'" for stage in stages)
            trial_filter += f" AND w.stage IN ({quoted})"
        elif trial_binding is not None and self.llm_format == 'legacy':
            trial_filter += " AND w.stage IN ('brief','image')"
        async with self.transaction() as c:
            control=await self._control(c)
            await self._sweep(c, trial_binding)
            if await self._active(c)>=control['max_active']: return None
            # No new paid call for an expired/cancelled/superseded workflow or revoked engine.
            row=await c.fetchrow(WORKFLOW_CONTEXT+" WHERE w.state='queued' AND w.revision=h.current_revision "
                'AND NOT r.cancel_requested AND (r.deadline IS NULL OR r.deadline>clock_timestamp()) '
                'AND EXISTS(SELECT 1 FROM public.ad_jobs j JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by '
                'JOIN public.stores s ON s.id=j.store_id WHERE j.id=w.job_id AND m.revoked_at IS NULL AND s.deleted_at IS NULL) '
                'AND EXISTS(SELECT 1 FROM ad_execution.engines e WHERE e.version=w.engine_version AND e.package_sha256=w.engine_package_sha256 AND e.approved) '
                "AND (w.stage<>'post' OR EXISTS(SELECT 1 FROM ad_execution.attempts a WHERE a.job_id=w.job_id AND a.revision=w.revision "
                "AND a.channel='sns' AND a.state='stored'))" + trial_filter
                + " ORDER BY w.updated_at,w.job_id LIMIT 1 FOR UPDATE OF w SKIP LOCKED", *args)
            if row is None: return None
            _check_trial_binding(row, trial_binding)
            await c.execute('UPDATE ad_execution.runs SET deadline=COALESCE(deadline,clock_timestamp()+total_seconds*interval \'1 second\') WHERE job_id=$1 AND revision=$2',row['job_id'],row['revision'])
            seconds=row[{'brief':'brief_seconds','image':'image_submit_seconds','post':'post_seconds'}[row['stage']]]
            if row['stage']=='post':
                source=await c.fetchrow(CONTEXT+" WHERE a.job_id=$1 AND a.revision=$2 AND a.channel='sns' AND a.state='stored' ORDER BY a.attempt DESC LIMIT 1",row['job_id'],row['revision'])
                result=parse_observation(source['observation'])
                images=[a for a in result.artifacts if a.name=='sns_final']
                if len(images)!=1:
                    raise ExecutionError('POST_IMAGE_NOT_AVAILABLE')
                await c.execute('UPDATE ad_execution.workflows SET post_source_dispatch_id=$3,post_image_sha256=$4 WHERE job_id=$1 AND revision=$2',row['job_id'],row['revision'],source['dispatch_id'],images[0].sha256)
            await c.execute("UPDATE ad_execution.workflows w SET state='running',lease_token=$3,lease_until=LEAST(r.deadline,"
                "clock_timestamp()+$4*interval '1 second'),updated_at=clock_timestamp() FROM ad_execution.runs r "
                'WHERE w.job_id=$1 AND w.revision=$2 AND r.job_id=w.job_id AND r.revision=w.revision',row['job_id'],row['revision'],uuid4(),seconds)
            return await self._stage_lease(c,await c.fetchrow(WORKFLOW_CONTEXT+' WHERE w.job_id=$1 AND w.revision=$2',row['job_id'],row['revision']))

    async def _locked_stage(self,c,value):
        row=await c.fetchrow(WORKFLOW_CONTEXT+' WHERE w.job_id=$1 AND w.revision=$2 AND w.operation_id=$3 AND w.lease_token=$4 '
            "AND w.state='running' AND w.lease_until>clock_timestamp()"+self._format_filter()+' FOR UPDATE OF w',value.binding.job_id,value.binding.revision,value.operation_id,value.token)
        if row is None or revision_binding(row)!=value.binding or row['stage']!=value.stage:
            raise ExecutionError('STALE_STAGE_LEASE')
        return row

    async def stage_uncertain(self,value):
        async with self.transaction() as c:
            await self._locked_stage(c,value)
            await c.execute("UPDATE ad_execution.workflows SET state='unknown',lease_token=NULL,updated_at=clock_timestamp() WHERE job_id=$1 AND revision=$2",value.binding.job_id,value.binding.revision)

    async def hold_stage(self,value,reason):
        if reason is not None and reason not in STAGE_HOLD_REASONS:
            raise ExecutionError('INVALID_HOLD_REASON')
        async with self.transaction() as c:
            await self._locked_stage(c,value)
            await c.execute("UPDATE ad_execution.workflows SET state='held',hold_reason=$3,lease_token=NULL,"
                'lease_until=NULL,updated_at=clock_timestamp() WHERE job_id=$1 AND revision=$2',
                value.binding.job_id,value.binding.revision,reason)

    async def authorize_stage(self,value):
        """Recheck immediately before a paid call; never retain DB locks across HTTP."""
        async with self.transaction() as c:
            row=await self._locked_stage(c,value)
            allowed=await c.fetchval('SELECT EXISTS(SELECT 1 FROM public.ad_jobs j '
                'JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by '
                'JOIN public.stores s ON s.id=j.store_id WHERE j.id=$1 AND m.revoked_at IS NULL AND s.deleted_at IS NULL) '
                'AND EXISTS(SELECT 1 FROM ad_execution.engines e WHERE e.version=$2 AND e.package_sha256=$3 AND e.approved)',
                value.binding.job_id,value.binding.engine.version,value.binding.engine.package_sha256)
            allowed=allowed and not row['cancel_requested'] and row['current_revision']==value.binding.revision
            if not allowed:
                await c.execute("UPDATE ad_execution.workflows SET state='held',lease_token=NULL,updated_at=clock_timestamp() WHERE job_id=$1 AND revision=$2",value.binding.job_id,value.binding.revision)
            return bool(allowed)

    async def finish_stage(self,value,result):
        if type(result) is not StageResult or (result.binding,result.stage,result.operation_id)!=(value.binding,value.stage,value.operation_id):
            raise ExecutionError('MISBOUND_STAGE_RESULT')
        response,held=result.validated_response()
        async with self.transaction() as c:
            await self._control(c)
            row=await self._locked_stage(c,value)
            superseded=row['current_revision']!=value.binding.revision or row['cancel_requested']
            state='held' if held or superseded else 'queued'
            stage={'brief':'image','image':'post','post':'post'}[value.stage]
            if value.stage=='post' and not held and not superseded: state='succeeded'
            # Fixed column selection from a local enum, never external SQL text.
            field={'brief':'brief_response','post':'post_response','image':None}[value.stage]
            extra=(f',{field}=$6::jsonb' if field else ',image_submitted=true')
            args=[value.binding.job_id,value.binding.revision,stage,state,uuid4()]
            if field: args.append(json.dumps(response,ensure_ascii=False,allow_nan=False))
            await c.execute('UPDATE ad_execution.workflows SET stage=$3,state=$4,operation_id=$5,lease_token=NULL,updated_at=clock_timestamp()'+extra+
                ' WHERE job_id=$1 AND revision=$2',*args)
            await self._promote(c,value.binding.job_id,value.binding.revision)

    async def reconcile_image_stage(self, job_id, revision, *, trial_binding=None):
        """Only Image has remote lookup. Unknown LLM stages cannot be re-claimed."""
        if trial_binding is not None and (job_id, revision) != (trial_binding.job_id, trial_binding.revision):
            raise ExecutionError('IMAGE_CANDIDATE_BINDING_REJECTED')
        async with self.transaction() as c:
            await self._control(c); await self._sweep(c, trial_binding)
            row=await c.fetchrow(WORKFLOW_CONTEXT+" WHERE w.job_id=$1 AND w.revision=$2 AND w.stage='image' AND w.state='unknown'"+self._format_filter()+' FOR UPDATE OF w',job_id,revision)
            if row is None: raise ExecutionError('STAGE_NOT_RECONCILABLE')
            _check_trial_binding(row, trial_binding)
            await c.execute("UPDATE ad_execution.workflows SET state='running',lease_token=$3,lease_until=clock_timestamp()+image_submit_seconds*interval '1 second' WHERE job_id=$1 AND revision=$2",job_id,revision,uuid4())
            return await self._stage_lease(c,await c.fetchrow(WORKFLOW_CONTEXT+' WHERE w.job_id=$1 AND w.revision=$2',job_id,revision))

    async def claim(self, *, trial_binding=None):
        trial_filter, args = _job_filter(trial_binding, 'a')
        trial_filter += self._attempt_format_filter()
        async with self.transaction() as c:
            control = await self._control(c)
            # Unknown remote work still occupies capacity; expiry is not proof of shutdown.
            await self._sweep(c, trial_binding)
            await c.execute("UPDATE ad_execution.attempts a SET state='held',updated_at=clock_timestamp() FROM ad_execution.runs r "
                "WHERE a.job_id=r.job_id AND a.revision=r.revision AND a.state='queued' AND "
                "((r.deadline IS NOT NULL AND r.deadline<=clock_timestamp()) OR NOT "+AUTHORIZED+')'
                + trial_filter, *args)
            active = await self._active(c)
            if active>=control['max_active']:
                return None
            row = await c.fetchrow(CONTEXT+' WHERE '+CURRENT+' AND '+AUTHORIZED+
                " AND a.state='queued' AND NOT r.cancel_requested AND w.image_submitted AND w.state<>'held' "
                "AND r.deadline-CASE WHEN w.post_response IS NULL THEN w.post_seconds ELSE 0 END*interval '1 second'>clock_timestamp() "
                'AND (a.attempt=1 OR EXISTS(SELECT 1 FROM ad_execution.engines e WHERE e.version=w.engine_version AND e.package_sha256=w.engine_package_sha256 AND e.approved)) '
                + trial_filter + (' AND a.attempt=1' if trial_binding is not None else '')
                + ' ORDER BY a.created_at,a.dispatch_id LIMIT 1 FOR UPDATE OF a SKIP LOCKED', *args)
            if row is None:
                return None
            _check_trial_binding(row, trial_binding)
            await c.execute('UPDATE ad_execution.runs SET deadline=COALESCE(deadline,clock_timestamp()+total_seconds*interval \'1 second\') '
                'WHERE job_id=$1 AND revision=$2',row['job_id'],row['revision'])
            await c.execute("UPDATE ad_execution.attempts a SET state='running',lease_token=$2,lease_until="
                "LEAST(r.deadline-CASE WHEN w.post_response IS NULL THEN w.post_seconds ELSE 0 END*interval '1 second',"
                "clock_timestamp()+(r.generation_seconds+r.storage_seconds)*interval '1 second'),updated_at=clock_timestamp() "
                'FROM ad_execution.runs r JOIN ad_execution.workflows w USING(job_id,revision,store_id) '
                'WHERE a.dispatch_id=$1 AND r.job_id=a.job_id AND r.revision=a.revision',row['dispatch_id'],uuid4())
            return lease(await c.fetchrow(CONTEXT+' WHERE a.dispatch_id=$1',row['dispatch_id']))

    async def reconcile_claim(self, dispatch_id, *, trial_binding=None):
        trial_filter, args = _job_filter(trial_binding, 'a', start=2)
        trial_filter += self._attempt_format_filter()
        if trial_binding is not None:
            trial_filter += ' AND a.attempt=1'
        async with self.transaction() as c:
            await self._control(c)
            await c.execute("UPDATE ad_execution.attempts a SET state='unknown',lease_token=NULL WHERE a.dispatch_id=$1 "
                "AND a.state='running' AND a.lease_until<=clock_timestamp()" + trial_filter, dispatch_id, *args)
            row = await c.fetchrow(CONTEXT+" WHERE a.dispatch_id=$1 AND a.state='unknown'" + trial_filter
                + " FOR UPDATE OF a", dispatch_id, *args)
            if row is None:
                raise ExecutionError('RECONCILIATION_CONFLICT')
            _check_trial_binding(row, trial_binding)
            # Read-only provider lookup/GET has an explicit separate bounded allowance.
            await c.execute("UPDATE ad_execution.attempts SET state='running',lease_token=$2,lease_until="
                "clock_timestamp()+$3*interval '1 second',updated_at=clock_timestamp() WHERE dispatch_id=$1",
                dispatch_id,uuid4(),row['generation_seconds']+row['storage_seconds'])
            return lease(await c.fetchrow(CONTEXT+' WHERE a.dispatch_id=$1',dispatch_id))

    async def _locked(self, c, value, *, current=True):
        row = await c.fetchrow(CONTEXT+' WHERE a.dispatch_id=$1 AND a.lease_token=$2 '
            "AND a.state='running' AND a.lease_until>clock_timestamp()"+self._format_filter()+' FOR UPDATE OF a',value.binding.dispatch_id,value.token)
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

    async def may_retry_dispatch(self,value):
        async with self.transaction() as c:
            row=await self._locked(c,value,current=False)
            allowed=await c.fetchval('SELECT '+AUTHORIZED+' AND EXISTS(SELECT 1 FROM ad_execution.engines e '
                'WHERE e.version=$2 AND e.package_sha256=$3 AND e.approved) FROM ad_execution.attempts a WHERE a.dispatch_id=$1',
                value.binding.dispatch_id,value.binding.engine.version,value.binding.engine.package_sha256)
            return bool(allowed and not row['cancel_requested'] and row['current_revision']==value.binding.revision
                        and row['workflow_state'] not in ('held','unknown'))

    async def hold(self, value, *, reason=None):
        if reason is not None and reason not in CHANNEL_HOLD_REASONS:
            raise ExecutionError('INVALID_HOLD_REASON')
        async with self.transaction() as c:
            row=await self._locked(c,value,current=False)
            if reason is not None and (not row['observation'] or parse_observation(row['observation']).outcome!='rendered'):
                raise ExecutionError('TERMINAL_RESULT_REQUIRED')
            await c.execute("UPDATE ad_execution.attempts SET state='held',hold_reason=$2,lease_token=NULL,lease_until=NULL,"
                'updated_at=clock_timestamp() WHERE dispatch_id=$1',value.binding.dispatch_id,reason)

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
            await self._promote(c,value.binding.job_id,value.binding.revision)

    async def _promote(self,c,job_id,revision):
            await c.execute('UPDATE ad_execution.heads h SET confirmed_revision=$2 WHERE h.job_id=$1 AND h.current_revision=$2 '
                'AND NOT EXISTS(SELECT 1 FROM ad_execution.runs r WHERE r.job_id=h.job_id AND r.revision=$2 AND r.cancel_requested) '
                "AND EXISTS(SELECT 1 FROM ad_execution.workflows w JOIN ad_execution.attempts sns ON sns.dispatch_id=w.post_source_dispatch_id "
                "WHERE w.job_id=h.job_id AND w.revision=$2 AND w.stage='post' AND w.state='succeeded' "
                "AND w.post_response IS NOT NULL AND sns.state='stored' AND sns.channel='sns' "
                "AND EXISTS(SELECT 1 FROM jsonb_array_elements(sns.observation->'artifacts') asset "
                "WHERE asset->>'name'='sns_final' AND asset->>'sha256'=w.post_image_sha256)) "
                'AND NOT EXISTS(SELECT 1 FROM ad_execution.attempts a WHERE a.job_id=h.job_id AND a.revision=$2 '
                "AND a.attempt=(SELECT max(b.attempt) FROM ad_execution.attempts b WHERE b.job_id=a.job_id AND b.revision=a.revision AND b.channel=a.channel) AND a.state<>'stored') "
                'AND EXISTS(SELECT 1 FROM public.ad_jobs j JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by '
                'JOIN public.stores s ON s.id=j.store_id WHERE j.id=h.job_id AND m.revoked_at IS NULL AND s.deleted_at IS NULL)',
                job_id,revision)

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
                    or row['workflow_state'] in ('held','unknown')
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

    async def workflow_status(self,job_id,revision):
        async with self.transaction() as c:
            row=await c.fetchrow(WORKFLOW_CONTEXT+' WHERE w.job_id=$1 AND w.revision=$2',job_id,revision)
            return dict(row) if row else None

    async def owner_status(self, actor, store_id, job_id):
        """Retain the existing internal caller contract. HTTP uses OwnerResultRepository."""
        if any(not isinstance(value, UUID) for value in (actor, store_id, job_id)):
            raise ExecutionError('JOB_NOT_AUTHORIZED')
        async with self.transaction(isolation='repeatable_read') as connection:
            try:
                return await read_owner_status(connection, actor, store_id, job_id)
            except OwnerError as error:
                if error.code == 'JOB_NOT_FOUND':
                    raise ExecutionError('JOB_NOT_AUTHORIZED') from None
                raise
