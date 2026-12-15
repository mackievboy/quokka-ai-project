"""Quokka AI backend application entry point."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from .api.thumbnails import create_thumbnail_router, NoStoreImages
from .api.ads import create_owner_router
from .api.owner_common import OwnerNoStoreMiddleware
from .api.owner_registration import OwnerRegistrationNoStoreMiddleware, create_owner_registration_router
from .api.public_read import create_public_read_router
from .api.verification import VerificationNoStoreMiddleware, create_verification_router
from .core.config import ConfigurationError, load_database_settings, load_log_level
from .core.database import DatabaseConnectionError, close_database, open_database
from .core.logging import configure_logging
from .core.http_logging import HTTPAccessMiddleware
from .services.public_read_source import PublicReadRuntime
from .services.verification import VerificationRuntime

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.db_pool = None
    try:
        configure_logging(load_log_level())
        settings = load_database_settings()
        pool = await open_database(settings)
    except ConfigurationError:
        logger.error("Backend startup failed: configuration error.")
        raise
    except DatabaseConnectionError:
        logger.error("Backend startup failed: database connection error.")
        raise
    app.state.db_pool = pool
    logger.info("Backend startup completed.")
    try:
        yield
    finally:
        app.state.db_pool = None
        await close_database(pool, settings.connect_timeout)
        logger.info("Backend shutdown completed.")


def health() -> dict[str, str]:
    """Return the service health status."""
    return {"status": "ok"}


def create_app(
    *,
    public_read_runtime: PublicReadRuntime | Callable[[], PublicReadRuntime] | None = None,
    verification_runtime: VerificationRuntime | Callable[[], VerificationRuntime] | None = None,
    thumbnail_runtime=None,
    owner_runtime=None,
    owner_registration_runtime=None,
    lifespan_handler: Callable[[FastAPI], AbstractAsyncContextManager] = lifespan,
) -> FastAPI:
    """Construct an isolated app without reading settings or opening connections."""
    application = FastAPI(title="Quokka AI Backend", lifespan=lifespan_handler)
    application.add_middleware(HTTPAccessMiddleware)
    application.get("/health")(health)
    if public_read_runtime is not None:
        application.include_router(create_public_read_router(public_read_runtime))
    if verification_runtime is not None:
        application.add_middleware(VerificationNoStoreMiddleware)
        application.include_router(create_verification_router(verification_runtime))
    if thumbnail_runtime is not None:
        application.add_middleware(NoStoreImages)
        application.include_router(create_thumbnail_router(thumbnail_runtime))
    if owner_runtime is not None:
        application.add_middleware(OwnerNoStoreMiddleware)
        application.include_router(create_owner_router(owner_runtime))
    if owner_registration_runtime is not None:
        application.add_middleware(OwnerRegistrationNoStoreMiddleware)
        application.include_router(create_owner_registration_router(owner_registration_runtime))
    return application


app = create_app()
