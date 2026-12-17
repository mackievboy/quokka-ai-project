"""Explicit candidate owner factory; no default activation or import-time I/O."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime
import os

from app.main import create_app as assemble
from app.core.config import ConfigurationError,load_jwt_settings,load_log_level
from app.core.database import open_database,close_database
from app.core.logging import configure_logging
from app.core.owner_database import OwnerDatabase,load_owner_database
from app.security.jwt import jwt_verifier
from app.security.public_read_db import matches_development_project
from app.security.store_access import OwnerUnavailable,audit_owner_connection
from app.services.ad_jobs import OwnerRuntime
from app.services.ad_jobs_sql import OwnerRepository


def create_app():
    @asynccontextmanager
    async def lifespan(app):
        app.state.owner_runtime=None
        async with AsyncExitStack() as resources:
            try:
                configure_logging(load_log_level(env_file=None))
                settings=load_owner_database()
                if not matches_development_project(settings):
                    raise ConfigurationError('Only the designated development database is permitted.')
                async with asyncio.timeout(settings.connect_timeout):
                    pool=await open_database(settings)
                    resources.push_async_callback(close_database,pool,settings.connect_timeout)
                    async with pool.acquire(timeout=settings.connect_timeout) as connection:
                        async with connection.transaction(readonly=True):
                            await audit_owner_connection(connection)
                    verifier=await resources.enter_async_context(jwt_verifier(load_jwt_settings(env_file=None)))
                handoff_dir = os.environ.get("QUOKKA_IMAGE_MOCK_ADMISSIONS_DIR")
                handoff_store = os.environ.get("QUOKKA_IMAGE_MOCK_STORE_ID")
                handoff_until = os.environ.get("QUOKKA_IMAGE_MOCK_UNTIL")
                mock_handoff = None
                if handoff_dir or handoff_store or handoff_until:
                    if not (handoff_dir and handoff_store and handoff_until):
                        raise ConfigurationError("Synthetic Image handoff requires a directory, store and expiry.")
                    from app.services.mock_image_handoff import MockImageHandoff
                    mock_handoff = MockImageHandoff(handoff_dir, handoff_store,
                                                     until=datetime.fromisoformat(handoff_until))
                app.state.owner_runtime=OwnerRuntime(verifier,OwnerRepository(OwnerDatabase(pool)),
                                                     mock_image_handoff=mock_handoff)
                yield
            finally:
                app.state.owner_runtime=None
    def current():
        if application.state.owner_runtime is None:
            raise OwnerUnavailable()
        return application.state.owner_runtime
    application=assemble(owner_runtime=current,lifespan_handler=lifespan)
    application.state.owner_runtime=None
    return application
