"""Persistent count/money reservation adapter; never grants an Image permit.

Use a dedicated cost LOGIN/pool. Only two reviewed SQL functions are callable;
the service cannot approve/edit policies or access their tables directly.
"""
import asyncio
from dataclasses import asdict
from datetime import datetime
import json
from uuid import UUID

from app.core.config import ConfigurationError, _read_environment, load_database_settings
from app.core.management_database import _audit
from app.security.store_access import OwnerError
from app.services.ad_auto_coordinator import (AcceptedAdJobCandidate,
    ExecutionPolicyGrant, registration_request_key)
from app.services.ad_execution import Budgets, WorkflowPlan, ExecutionError, snapshot_hash
from app.services.source_assets import prepare_job_input

RESERVE_SIGNATURE = 'ad_auto_cost.reserve(uuid,uuid,uuid,integer,uuid,text,jsonb,jsonb)'
RELEASE_SIGNATURE = 'ad_auto_cost.request_release(uuid,uuid,integer,uuid)'


def load_cost_database(environ=None):
    values = _read_environment(None, environ)
    if not values.get('AUTO_COST_DATABASE_URL'):
        raise ConfigurationError('AUTO_COST_DATABASE_URL is required.')
    settings = load_database_settings(None, {**values, 'DATABASE_URL': values['AUTO_COST_DATABASE_URL']})
    if settings.user.split('.')[0] != 'quokka_auto_cost_login':
        raise ConfigurationError('The separate limited cost LOGIN is required.')
    return settings


async def audit_cost_connection(connection):
    await _audit(connection, readonly=False, login='quokka_auto_cost_login',
        groups={'quokka_auto_cost_call'}, select={}, insert={}, update={})
    functions = await connection.fetch("""
      SELECT p.oid::regprocedure::text AS signature,p.prosecdef,p.proconfig,
        r.rolname,r.rolcanlogin,r.rolsuper,r.rolbypassrls,
        has_function_privilege(session_user,p.oid,'EXECUTE') AS executable,
        EXISTS(SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
          WHERE a.grantee=0 AND a.privilege_type='EXECUTE') AS public_execute
      FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
      JOIN pg_roles r ON r.oid=p.proowner WHERE n.nspname='ad_auto_cost'
        AND has_function_privilege(session_user,p.oid,'EXECUTE')
    """)
    if {r['signature'] for r in functions} != {RESERVE_SIGNATURE, RELEASE_SIGNATURE}:
        raise ExecutionError('COST_STORE_NOT_APPROVED')
    for r in functions:
        if (not r['prosecdef'] or not r['executable'] or r['public_execute']
                or r['rolname'] != 'quokka_auto_cost_owner'
                or r['rolcanlogin'] or r['rolsuper'] or r['rolbypassrls']
                or r['proconfig'] != ['search_path=pg_catalog, pg_temp']):
            raise ExecutionError('COST_STORE_NOT_APPROVED')


class SQLExecutionPolicyProvider:
    """One explicit approved policy; retries preserve count and reserved money.

    `release_reservation` records a reconciliation request and retains quota;
    an exact same-job retry can reuse that reservation without a second debit.
    Releasing money automatically across separate enqueue/cost transactions is
    unsafe: a concurrent peer may have committed the same execution.
    """
    def __init__(self, pool, policy_id, *, budgets, plan, db_timeout=5):
        if (not isinstance(policy_id, UUID) or type(budgets) is not Budgets
                or type(plan) is not WorkflowPlan or type(db_timeout) not in (int,float)
                or not 0 < db_timeout <= 10):
            raise ValueError('An explicit bounded cost policy is required.')
        self.pool, self.policy_id = pool, policy_id
        self.budgets, self.plan, self.db_timeout = budgets, plan, db_timeout

    async def _call(self, query, *args):
        try:
            async with asyncio.timeout(self.db_timeout):
                async with self.pool.acquire(timeout=self.db_timeout) as connection:
                    async with connection.transaction():
                        await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_cost_connection(connection)
                        return await connection.fetchval(query, *args)
        except asyncio.CancelledError:
            raise
        except ExecutionError:
            raise
        except OwnerError:
            raise ExecutionError('COST_STORE_NOT_APPROVED') from None
        except Exception:
            # This also covers unknown COMMIT outcome. Keep the same key; do
            # not refund or create another reservation after a network error.
            raise ExecutionError('COST_RESERVATION_UNAVAILABLE') from None

    async def reserve_execution(self, candidate, target_revision, *, reservation_key, now):
        if (type(candidate) is not AcceptedAdJobCandidate or candidate.state != 'accepted'
                or candidate.target_revision != target_revision
                or reservation_key != registration_request_key(candidate.job_id, target_revision)
                or not isinstance(now, datetime) or now.utcoffset() is None):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        source = candidate.completed_source
        if source is None or candidate.job_view is None:
            return None
        if source.store_id != candidate.store_id or source.job_id != candidate.job_id:
            raise ExecutionError('SOURCE_BINDING_REJECTED')
        prepared = prepare_job_input(candidate.job_view, source)
        fingerprint = snapshot_hash(dict(store_id=str(candidate.store_id),job_id=str(candidate.job_id),
            source_asset_id=str(source.source_asset_id),source_sha256=source.source_sha256,prepared=prepared))
        raw = await self._call('SELECT ad_auto_cost.reserve($1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb)',
            self.policy_id,candidate.store_id,candidate.job_id,target_revision,reservation_key,fingerprint,
            json.dumps(asdict(self.budgets)),json.dumps(asdict(self.plan)))
        if raw is None:
            return None
        data = json.loads(raw) if isinstance(raw,str) else raw
        return ExecutionPolicyGrant(approved=True,cost_reservation_ref='cost:'+data['reservation_ref'],
            valid_from=datetime.fromisoformat(data['valid_from']),
            expires_at=datetime.fromisoformat(data['expires_at']),
            max_executions=data['max_executions'],used_executions=data['used_executions'],
            budgets=self.budgets,plan=self.plan,job_id=candidate.job_id,revision=target_revision,
            reservation_replayed=data['replayed'])

    async def release_reservation(self, candidate, target_revision, cost_reservation_ref, *, reason):
        if (type(candidate) is not AcceptedAdJobCandidate or candidate.target_revision != target_revision
                or type(cost_reservation_ref) is not str or not cost_reservation_ref.startswith('cost:')):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        try:
            reference = UUID(cost_reservation_ref[5:])
        except ValueError:
            raise ExecutionError('INVALID_EXECUTION_INPUT') from None
        await self._call('SELECT ad_auto_cost.request_release($1,$2,$3,$4)',
            self.policy_id,candidate.job_id,target_revision,reference)
