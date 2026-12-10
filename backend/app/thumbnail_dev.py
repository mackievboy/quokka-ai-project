"""Explicit dev factory after thumbnail migration; no import-time settings or network."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timezone
from fastapi import FastAPI
from app.main import create_app as assemble
from app.core.config import load_cursor_settings, load_database_settings
from app.core.database import open_database, close_database
from app.core.r2_issuer import load_r2_issuer_settings
from app.core.thumbnails import load_thumbnail_settings, load_thumbnail_database
from app.security.public_read_db import matches_development_project, audit_public_reader, audit_thumbnail_reader
from app.services.public_read_source import PublicReadRuntime
from app.services.public_read_sql import SQLPublicReadSource
from app.services.r2_issuer import R2IssuerClient
from app.services.r2_reader import R2ObjectReader
from app.services.thumbnail_sql import SQLThumbnailRepository
from app.services.thumbnails import ThumbnailRuntime, ImageUnavailable

def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.public_read_runtime = app.state.thumbnail_runtime = None
        async with AsyncExitStack() as resources:
            try:
                public_db = load_database_settings(env_file=None)
                image_db = load_thumbnail_database(env_file=None)
                if not all(matches_development_project(s) for s in (public_db, image_db)):
                    raise ValueError("Only the designated development database is permitted.")
                settings = load_thumbnail_settings(env_file=None)
                public_pool = await open_database(public_db)
                resources.push_async_callback(close_database, public_pool, public_db.connect_timeout)
                image_pool = await open_database(image_db)
                resources.push_async_callback(close_database, image_pool, image_db.connect_timeout)
                for pool, image in ((public_pool, False), (image_pool, True)):
                    async with asyncio.timeout(5):
                        async with pool.acquire(timeout=5) as connection:
                            async with connection.transaction(isolation="repeatable_read", readonly=True):
                                result = (await audit_thumbnail_reader(connection) if image else
                                          await audit_public_reader(connection, thumbnails=True))
                                if not result.passed:
                                    raise ImageUnavailable()
                issuer = await resources.enter_async_context(R2IssuerClient(load_r2_issuer_settings(env_file=None)))
                reader = await resources.enter_async_context(R2ObjectReader(settings.endpoint, settings.bucket))
                app.state.public_read_runtime = PublicReadRuntime(
                    SQLPublicReadSource(public_pool, thumbnails=True),
                    load_cursor_settings(env_file=None).codec(lambda: datetime.now(timezone.utc)),
                    thumbnail_origin=settings.origin)
                app.state.thumbnail_runtime = ThumbnailRuntime(SQLThumbnailRepository(image_pool), issuer, reader,
                                                                 settings.max_bytes)
                yield
            finally:
                app.state.public_read_runtime = app.state.thumbnail_runtime = None

    def current(name):
        value = getattr(application.state, name, None)
        if value is None:
            raise ImageUnavailable()
        return value
    application = assemble(public_read_runtime=lambda: current("public_read_runtime"),
                           thumbnail_runtime=lambda: current("thumbnail_runtime"), lifespan_handler=lifespan)
    application.state.public_read_runtime = application.state.thumbnail_runtime = None
    return application
