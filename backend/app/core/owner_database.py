"""Separate limited owner pool; trusted actor context is transaction-local only."""
import asyncio
from contextlib import asynccontextmanager
import math
from uuid import UUID

from app.core.config import ConfigurationError, _read_environment, load_database_settings
from app.security.store_access import OwnerError, OwnerUnavailable, audit_owner_connection


def load_owner_database(environ=None):
    values = _read_environment(None, environ)
    if not values.get('OWNER_DATABASE_URL'):
        raise ConfigurationError('OWNER_DATABASE_URL is required.')
    settings = load_database_settings(None, {**values,'DATABASE_URL':values['OWNER_DATABASE_URL']})
    if settings.user.split('.')[0] != 'quokka_owner_api_login':
        raise ConfigurationError('A separate limited owner LOGIN is required.')
    return settings


class OwnerDatabase:
    def __init__(self, pool, *, timeout=5.0, worker=False):
        if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<timeout<=10:
            raise ValueError('A finite owner database budget is required.')
        self.pool, self.timeout, self.worker = pool, timeout, worker

    @asynccontextmanager
    async def transaction(self, actor=None, *, write=False):
        if not self.worker and not isinstance(actor, UUID):
            raise OwnerUnavailable()
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    async with connection.transaction(isolation='read_committed',readonly=not write):
                        if write:
                            await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_owner_connection(connection,worker=self.worker,readonly=not write)
                        await connection.fetchval("SELECT set_config('quokka.user_id',$1,true)",
                                                  '' if self.worker else str(actor))
                        yield connection
        except OwnerError:
            raise
        except Exception:
            # Cancellation is BaseException and propagates after transaction cleanup.
            raise OwnerUnavailable() from None
