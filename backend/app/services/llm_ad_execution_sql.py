"""Opt-in v6z6 repository. Legacy response validation remains unchanged."""
from dataclasses import replace
import json
from uuid import UUID, uuid4

from app.services.ad_execution import ExecutionError, RevisionBinding, StageResult
from app.services.ad_execution_sql import AUTHORIZED, CONTEXT, CURRENT, ExecutionRepository, binding
from app.services.llm_ad_results import decode_result, encode_result
from app.services.service_http import json_bytes


class V6ExecutionRepository(ExecutionRepository):
    llm_format = 'v6z6'

    def __init__(self, pool, *, db_timeout=5, target_binding=None):
        super().__init__(pool,db_timeout=db_timeout)
        if target_binding is not None:
            if type(target_binding) is not RevisionBinding or target_binding.revision != 1:
                raise ExecutionError('INVALID_V6_TRIAL_BINDING')
            target_binding.__post_init__()
        self.target_binding=target_binding

    def _scope(self, requested):
        if self.target_binding is not None and requested is not None and requested != self.target_binding:
            raise ExecutionError('INVALID_V6_TRIAL_BINDING')
        return self.target_binding if self.target_binding is not None else requested

    async def claim_stage(self, *, trial_binding=None, allowed_stages=None):
        return await super().claim_stage(trial_binding=self._scope(trial_binding),
                                         allowed_stages=allowed_stages)

    async def claim(self, *, trial_binding=None):
        return await super().claim(trial_binding=self._scope(trial_binding))

    async def reconcile_image_stage(self, job_id, revision, *, trial_binding=None):
        return await super().reconcile_image_stage(job_id,revision,trial_binding=self._scope(trial_binding))

    async def reconcile_claim(self, dispatch_id, *, trial_binding=None):
        return await super().reconcile_claim(dispatch_id,trial_binding=self._scope(trial_binding))

    async def initial_storage_dispatches(self):
        target = self.target_binding
        if target is None:
            raise ExecutionError('R2_JOB_SCOPE_UNAVAILABLE')
        async with self.transaction() as connection:
            rows = await connection.fetch(CONTEXT + ' WHERE a.store_id=$1 AND a.job_id=$2 '
                'AND a.revision=$3 AND a.attempt=1 AND NOT r.cancel_requested AND '
                + CURRENT + ' AND ' + AUTHORIZED + self._format_filter(),
                target.store_id, target.job_id, target.revision)
        attempts = [binding(row) for row in rows]
        if (len(attempts) != 2 or {value.channel for value in attempts} != {'sns', 'landing'}
                or any(value.revision_binding() != target for value in attempts)):
            raise ExecutionError('R2_JOB_SCOPE_UNAVAILABLE')
        return {value.channel: value.dispatch_id for value in attempts}

    async def _locked_stage(self, connection, value):
        if self.target_binding is not None and value.binding != self.target_binding:
            raise ExecutionError('STALE_STAGE_LEASE')
        return await super()._locked_stage(connection,value)

    async def _locked(self, connection, value, *, current=True):
        if self.target_binding is not None and value.binding.revision_binding() != self.target_binding:
            raise ExecutionError('STALE_LEASE')
        return await super()._locked(connection,value,current=current)

    async def enqueue(self, *args, **kwargs):
        # Fail closed before inserting a job if the append-only record store is absent.
        async with self.transaction() as connection:
            if not await connection.fetchval("SELECT to_regclass('ad_execution.llm_stage_results') IS NOT NULL"):
                raise ExecutionError('V6_RESULT_STORE_REQUIRED')
        return await super().enqueue(*args, **kwargs)

    async def _stage_lease(self, connection, row):
        value = await super()._stage_lease(connection, row)
        prepared = value.prepared_input
        if set(prepared) != {'_backend_llm_format','request'} or prepared['_backend_llm_format'] != 'v6z6':
            raise ExecutionError('INVALID_V6_WORKFLOW')
        post_image = value.post_image
        if post_image is not None:
            source, artifact = post_image
            # asyncpg UUID values compare equal to stdlib UUIDs, but the
            # producer's strict SNS verifier requires the exact stdlib type.
            # Normalize only this v6z6 DB-to-producer boundary, preserving IDs.
            identifiers = ('store_id', 'job_id', 'source_asset_id',
                           'image_job_id', 'dispatch_id')
            source = replace(source, **{
                name: UUID(str(getattr(source, name))) for name in identifiers})
            post_image = (source, artifact)
        return replace(value, prepared_input=prepared['request'], post_image=post_image)

    async def saved_result(self, value, stage='brief'):
        if stage not in ('brief','post'):
            raise ExecutionError('INVALID_STAGE')
        async with self.transaction() as connection:
            # Require the live lease/version/operation. Worker and resolver recheck authority.
            row = await self._locked_stage(connection,value)
            saved = await connection.fetchrow('SELECT record,response_body FROM ad_execution.llm_stage_results '
                'WHERE job_id=$1 AND revision=$2 AND stage=$3',value.binding.job_id,value.binding.revision,stage)
            raw = row[stage+'_response']
            if not saved or raw is None:
                raise ExecutionError('V6_RESULT_NOT_SAVED')
            return decode_result(value,stage,json.loads(raw),json.loads(saved['record']),body=bytes(saved['response_body']))

    async def finish_stage(self, value, result):
        if value.stage == 'image':
            if type(result) is not StageResult:
                raise ExecutionError('MISBOUND_STAGE_RESULT')
            return await super().finish_stage(value,result)
        response, record = encode_result(value,result)
        async with self.transaction() as connection:
            await self._control(connection)
            row = await self._locked_stage(connection,value)
            if json.loads(row['prepared_input'])['request'] != value.prepared_input:
                raise ExecutionError('MISBOUND_V6_RESULT')
            if value.stage == 'post':
                previous = await connection.fetchrow('SELECT record,response_body FROM ad_execution.llm_stage_results '
                    "WHERE job_id=$1 AND revision=$2 AND stage='brief'",value.binding.job_id,value.binding.revision)
                if previous is None:
                    raise ExecutionError('V6_RESULT_NOT_SAVED')
                brief = decode_result(value,'brief',json.loads(row['brief_response']),json.loads(previous['record']),
                                      body=bytes(previous['response_body']))
                if brief.held:
                    raise ExecutionError('MISBOUND_V6_RESULT')
            superseded = row['current_revision'] != value.binding.revision or row['cancel_requested']
            held = result.result.held or superseded
            state = 'held' if held else ('succeeded' if value.stage == 'post' else 'queued')
            stage = 'post' if value.stage == 'post' else 'image'
            await connection.execute('INSERT INTO ad_execution.llm_stage_results '
                '(job_id,revision,stage,operation_id,record,response_body) VALUES($1,$2,$3,$4,$5::jsonb,$6)',
                value.binding.job_id,value.binding.revision,value.stage,value.operation_id,
                json_bytes(record,16384).decode(),result.result.body)
            # Select only from a private enum; retain the entire producer JSON value.
            field = {'brief':'brief_response','post':'post_response'}[value.stage]
            await connection.execute('UPDATE ad_execution.workflows SET stage=$3,state=$4,operation_id=$5,'
                'lease_token=NULL,lease_until=NULL,updated_at=clock_timestamp(),'+field+'=$6::jsonb '
                'WHERE job_id=$1 AND revision=$2',value.binding.job_id,value.binding.revision,stage,state,
                uuid4(),json_bytes(response,65536).decode())
            await self._promote(connection,value.binding.job_id,value.binding.revision)
