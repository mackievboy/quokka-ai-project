"""Read-only PostgreSQL connectivity foundation, not a user-authorized data layer."""

import asyncio
import logging
import ssl
import sys

import asyncpg

from .config import ConfigurationError, DatabaseSettings, load_database_settings

logger = logging.getLogger(__name__)


class DatabaseConnectionError(RuntimeError):
    """A sanitized connection error; driver messages can contain private information."""


def _ssl_context(settings: DatabaseSettings) -> ssl.SSLContext:
    try:
        context = ssl.create_default_context(cafile=settings.ssl_root_cert)
    except (OSError, ValueError):
        raise ConfigurationError("The PostgreSQL root CA certificate could not be loaded.") from None
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


async def open_database(settings: DatabaseSettings) -> asyncpg.Pool:
    """Open a small verified-TLS pool and prove connectivity without reading tables."""
    context = _ssl_context(settings)
    pool = None
    try:
        pool = await asyncpg.create_pool(
            host=settings.host,
            port=settings.port,
            user=settings.user,
            password=settings.password,
            database=settings.database,
            ssl=context,
            min_size=0,
            max_size=settings.pool_max_size,
            timeout=settings.connect_timeout,
            command_timeout=settings.command_timeout,
            # Also works with Supabase transaction pooler URLs supplied by developers.
            statement_cache_size=0,
            server_settings={
                "application_name": "quokka-backend",
                "default_transaction_read_only": "on",
            },
        )
        async with pool.acquire(timeout=settings.connect_timeout) as connection:
            async with connection.transaction(readonly=True):
                if await connection.fetchval("SELECT 1") != 1:
                    raise DatabaseConnectionError("PostgreSQL connection check returned an unexpected result.")
        return pool
    except asyncio.CancelledError:
        if pool is not None:
            pool.terminate()
        raise
    except Exception as exc:
        if pool is not None:
            pool.terminate()
        if isinstance(exc, ssl.SSLCertVerificationError):
            message = "PostgreSQL TLS certificate verification failed. Check the server CA and hostname."
        elif isinstance(exc, (TimeoutError, asyncpg.exceptions.QueryCanceledError)):
            message = "PostgreSQL connection check timed out."
        else:
            message = "PostgreSQL connection check failed. Check credentials, network and database availability."
        raise DatabaseConnectionError(message) from None


async def close_database(pool: asyncpg.Pool, timeout: float) -> None:
    """Do not let borrowed connections indefinitely block application shutdown."""
    try:
        await asyncio.wait_for(pool.close(), timeout=timeout)
    except asyncio.CancelledError:
        pool.terminate()
        raise
    except Exception:
        pool.terminate()
        logger.warning("PostgreSQL pool required forced shutdown.")


async def _connection_check() -> None:
    settings = load_database_settings()
    pool = await open_database(settings)
    try:
        print("PostgreSQL connection check passed (read-only SELECT 1).")
    finally:
        await close_database(pool, settings.connect_timeout)


if __name__ == "__main__":
    try:
        asyncio.run(_connection_check())
    except (ConfigurationError, DatabaseConnectionError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
