"""Factory lifecycle tests: no config reads during construction; cleanup on audit failure."""
from contextlib import asynccontextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from app import thumbnail_dev
from app.core.config import CursorSettings
from app.services.thumbnails import ImageUnavailable

class Pool:
    @asynccontextmanager
    async def acquire(self, **kwargs):
        yield self
    @asynccontextmanager
    async def transaction(self, **kwargs):
        yield self

@asynccontextmanager
async def resource(value):
    yield value

class ThumbnailFactoryTests(unittest.IsolatedAsyncioTestCase):
    async def check_factory(self, allowed):
        pools=[Pool(),Pool()]
        database=SimpleNamespace(connect_timeout=1)
        cursor=CursorSettings(b"synthetic-cursor-secret-material-123","test","v1")
        settings=SimpleNamespace(endpoint="https://"+"0"*32+".r2.cloudflarestorage.com",
            bucket="dev-bucket",max_bytes=1024,origin=None)
        with (patch.object(thumbnail_dev,"load_database_settings",return_value=database) as load,
              patch.object(thumbnail_dev,"load_thumbnail_database",return_value=database),
              patch.object(thumbnail_dev,"matches_development_project",return_value=True),
              patch.object(thumbnail_dev,"load_thumbnail_settings",return_value=settings),
              patch.object(thumbnail_dev,"load_r2_issuer_settings",return_value=object()),
              patch.object(thumbnail_dev,"load_cursor_settings",return_value=cursor),
              patch.object(thumbnail_dev,"open_database",AsyncMock(side_effect=pools)) as opened,
              patch.object(thumbnail_dev,"close_database",AsyncMock()) as closed,
              patch.object(thumbnail_dev,"audit_public_reader",AsyncMock(return_value=SimpleNamespace(passed=allowed))),
              patch.object(thumbnail_dev,"audit_thumbnail_reader",AsyncMock(return_value=SimpleNamespace(passed=allowed))),
              patch.object(thumbnail_dev,"R2IssuerClient",side_effect=lambda settings:resource(object())),
              patch.object(thumbnail_dev,"R2ObjectReader",side_effect=lambda *args:resource(object()))):
            app=thumbnail_dev.create_app()
            load.assert_not_called()
            opened.assert_not_called()
            if allowed:
                async with app.router.lifespan_context(app):
                    self.assertIsNotNone(app.state.thumbnail_runtime)
                    self.assertIsNone(app.state.public_read_runtime.thumbnail_origin)
            else:
                with self.assertRaises(ImageUnavailable):
                    async with app.router.lifespan_context(app):
                        pass
            self.assertIsNone(app.state.thumbnail_runtime)
            self.assertIsNone(app.state.public_read_runtime)
            self.assertEqual(closed.await_count,2)

    async def test_opt_in_lifecycle_constructs_without_io_and_releases_both_pools(self):
        await self.check_factory(True)

    async def test_wrong_role_or_missing_migration_fails_closed_and_releases_pools(self):
        await self.check_factory(False)
