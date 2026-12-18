"""Compose accepted-job registration with three separately audited DB pools.

This is the admission half of a worker runtime, not an Image/model executor.
The outer factory supplies trusted settings and explicit enablement, then passes
the yielded coordinator to AutoWorkerRunner(coordinator=...). No import-time I/O,
policy approval, HTTP request, or implicit DB/environment configuration occurs.
"""
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from app.core.config import DatabaseSettings
from app.core.database import open_database, close_database
from app.core.management_database import SourceReaderDatabase, audit_source_reader
from app.services.ad_auto_coordinator import AdmissionCoordinator, CoordinatorConfig
from app.services.ad_auto_cost import SQLExecutionPolicyProvider, audit_cost_connection
from app.services.ad_auto_sql import SQLAdmissionSourceProvider, SQLRegistrationInspector
from app.services.ad_execution import Budgets, WorkflowPlan, ExecutionError
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.source_assets import JobSourceReader


@dataclass(frozen=True, repr=False)
class AdmissionRuntimeSettings:
    executor: DatabaseSettings
    source_reader: DatabaseSettings
    cost: DatabaseSettings
    store_id: UUID
    policy_id: UUID
    budgets: Budgets
    plan: WorkflowPlan
    job_id: UUID | None = None
    worker_id: str = 'ad-auto-admission'

    def __post_init__(self):
        expected = ((self.executor, 'quokka_ad_executor_login'),
                    (self.source_reader, 'quokka_owner_source_reader'),
                    (self.cost, 'quokka_auto_cost_login'))
        for settings, role in expected:
            if (type(settings) is not DatabaseSettings
                    or settings.user.split('.', 1)[0] != role
                    or settings.ssl_root_cert is None):
                raise ExecutionError('ADMISSION_DATABASE_SETTINGS_REJECTED')
        if (not isinstance(self.store_id, UUID) or not isinstance(self.policy_id, UUID)
                or (self.job_id is not None and not isinstance(self.job_id, UUID))
                or type(self.budgets) is not Budgets or type(self.plan) is not WorkflowPlan):
            raise ExecutionError('INVALID_COORDINATOR_CONFIG')
        CoordinatorConfig(enabled=True, worker_id=self.worker_id)


def assemble_admission_coordinator(settings, executor_pool, source_pool, cost_pool):
    """Connect existing adapters; pool ownership remains with the outer factory."""
    if type(settings) is not AdmissionRuntimeSettings:
        raise ExecutionError('INVALID_COORDINATOR_CONFIG')
    if len({id(executor_pool), id(source_pool), id(cost_pool)}) != 3:
        raise ExecutionError('ADMISSION_DATABASE_POOLS_NOT_SEPARATE')
    repository = V6ExecutionRepository(executor_pool)
    reader = JobSourceReader(SourceReaderDatabase(source_pool))
    return AdmissionCoordinator(
        repository,
        source_provider=SQLAdmissionSourceProvider(
            repository, reader, store_id=settings.store_id, job_id=settings.job_id),
        policy_provider=SQLExecutionPolicyProvider(
            cost_pool, settings.policy_id, budgets=settings.budgets, plan=settings.plan),
        registration_inspector=SQLRegistrationInspector(repository),
        config=CoordinatorConfig(enabled=True, worker_id=settings.worker_id),
    )


@asynccontextmanager
async def open_admission_runtime(settings=None, *, enabled=False):
    """Yield None while disabled; otherwise audit pools before any registration.

    The context opens no model, Image, or R2 clients. All pools are closed in
    reverse order on normal exit, startup failure, or cancellation. Registration
    only happens when the caller explicitly invokes register_pending, normally
    through AutoWorkerRunner. The cost adapter reserves against an existing
    approved SQL policy; this function never creates or approves that policy.
    """
    if type(enabled) is not bool:
        raise ExecutionError('INVALID_COORDINATOR_CONFIG')
    if not enabled:
        yield None
        return
    if type(settings) is not AdmissionRuntimeSettings:
        raise ExecutionError('INVALID_COORDINATOR_CONFIG')
    async with AsyncExitStack() as resources:
        pools = []
        for database in (settings.executor, settings.source_reader, settings.cost):
            pool = await open_database(database)
            resources.push_async_callback(close_database, pool, database.connect_timeout)
            pools.append(pool)
        coordinator = assemble_admission_coordinator(settings, *pools)
        async with coordinator.enqueue_target.transaction():
            pass  # Existing executor transaction performs exact role/grant audit.
        async with pools[1].acquire(timeout=settings.source_reader.connect_timeout) as connection:
            async with connection.transaction(readonly=True):
                await audit_source_reader(connection)
        async with pools[2].acquire(timeout=settings.cost.connect_timeout) as connection:
            async with connection.transaction():
                await connection.execute('SET TRANSACTION READ WRITE')
                await audit_cost_connection(connection)
        yield coordinator
