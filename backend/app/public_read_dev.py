"""Explicit development-only public SQL app factory; no import-time I/O."""

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI

from app.core.config import (ConfigurationError, load_cursor_settings,
                             load_database_settings, load_log_level)
from app.core.database import DatabaseConnectionError, close_database, open_database
from app.core.logging import configure_logging
from app.main import create_app as create_backend_app
from app.security.public_read_db import audit_public_reader, matches_development_project
from app.services.public_read_source import PublicReadRuntime, ReadSourceUnavailable
from app.services.public_read_sql import SQLPublicReadSource

logger = logging.getLogger(__name__)


def create_app(*, source_timeout: float = 5.0) -> FastAPI:
    """Select explicitly with uvicorn --factory app.public_read_dev:create_app.

    Settings are read at startup from process environment only. The root .env,
    administrator credentials and local restricted-login file are never loaded
    implicitly. This factory does not open a socket or activate the default app.
    """
    # Validate the programmatic timeout before opening any external resources.
    if (type(source_timeout) not in (int, float)
            or not 0 < source_timeout < float("inf")):
        raise ConfigurationError("A finite positive public-read source timeout is required.")

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.db_pool = None
        application.state.public_read_runtime = None
        pool = None
        settings = None
        try:
            try:
                configure_logging(load_log_level(env_file=None))
                settings = load_database_settings(env_file=None)
                cursor = load_cursor_settings(env_file=None)
                if not matches_development_project(settings):
                    raise ConfigurationError("Public-read development requires the designated development project.")
                # One startup deadline includes pool creation, probe and role audit.
                async with asyncio.timeout(settings.connect_timeout):
                    pool = await open_database(settings)
                    async with pool.acquire(timeout=settings.connect_timeout) as connection:
                        async with connection.transaction(isolation="repeatable_read", readonly=True):
                            if not (await audit_public_reader(connection)).passed:
                                raise ReadSourceUnavailable()
                runtime = PublicReadRuntime(
                    SQLPublicReadSource(pool, acquire_timeout=min(settings.connect_timeout, source_timeout)),
                    cursor.codec(lambda: datetime.now(timezone.utc)),
                    source_timeout=source_timeout,
                )
            except ConfigurationError:
                logger.error("Public-read development startup failed: configuration error.")
                raise
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.error("Public-read development startup failed: database verification error.")
                raise DatabaseConnectionError("Public-read development database verification failed.") from None

            application.state.db_pool = pool
            application.state.public_read_runtime = runtime
            logger.info("Public-read development startup completed.")
            yield
        finally:
            # Revoke the runtime before closing its pool, including startup failure.
            application.state.public_read_runtime = None
            application.state.db_pool = None
            if pool is not None:
                await close_database(pool, settings.connect_timeout)

    def current_runtime() -> PublicReadRuntime:
        runtime = application.state.public_read_runtime
        if runtime is None:
            raise ReadSourceUnavailable()
        return runtime

    application = create_backend_app(
        public_read_runtime=current_runtime, lifespan_handler=lifespan,
    )
    application.state.db_pool = None
    application.state.public_read_runtime = None
    return application
