"""RC2-only transaction boundary; the general executor is unchanged."""
from contextlib import asynccontextmanager
import asyncpg

from app.services.ad_execution import ExecutionError
from app.services.ad_execution_sql import ExecutionRepository, audit_executor
from app.services.image_trial_db_diagnostics import trial_transaction


class TrialExecutionRepository(ExecutionRepository):
    def __init__(self, pool, trace, *, db_timeout):
        super().__init__(trace.wrap_pool(pool), db_timeout=db_timeout)
        self.trace = trace

    @asynccontextmanager
    async def transaction(self, *, isolation='read_committed'):
        try:
            async with trial_transaction(self.pool, self.trace, timeout=self.db_timeout,
                                         isolation=isolation, audit=audit_executor) as connection:
                yield connection
        except ExecutionError:
            raise
        except asyncpg.CheckViolationError as error:
            code = ('ARCHIVE_NOT_EXECUTABLE' if error.constraint_name ==
                    'archive_review_is_not_executable' else 'EXECUTOR_UNAVAILABLE')
            raise ExecutionError(code) from None
        except Exception:
            raise ExecutionError('EXECUTOR_UNAVAILABLE') from None
