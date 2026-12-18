"""Explicit development factory. No migration, model call or default activation."""
import asyncio
from contextlib import AsyncExitStack,asynccontextmanager
from importlib import import_module
import os
import re

from app.main import create_app as assemble
from app.api.ads import create_owner_router
from app.api.owner_common import OwnerNoStoreMiddleware
from app.api.owner_management import create_management_router
from app.core.config import ConfigurationError,load_jwt_settings,load_log_level
from app.core.database import open_database,close_database
from app.core.management_database import (load_management_database,ManagementDatabase,
    audit_management_connection)
from app.core.logging import configure_logging
from app.security.jwt import jwt_verifier
from app.security.public_read_db import matches_development_project
from app.security.store_access import OwnerUnavailable
from app.services.ad_execution import prepare_input
from app.services.mock_image_handoff import load_mock_image_handoff
from app.services.owner_management import ManagementRepository,ManagementRuntime
from app.services.source_assets import OriginalUpload
from app.services.source_jpeg import SourceJPEGLimits,SourceJPEGDecoder
from app.services.storage import R2PrivateStore
from app.services.store_thumbnails import DEFAULT_THUMBNAIL_MAX_BYTES, StoreThumbnailPublisher


def assemble_management(runtime,*,lifespan_handler):
    application=assemble(lifespan_handler=lifespan_handler)
    application.add_middleware(OwnerNoStoreMiddleware)
    application.include_router(create_owner_router(runtime,management=True))
    application.include_router(create_management_router(runtime))
    return application


def _integer(name,*,default=None,maximum):
    value=os.environ.get(name)
    if value is None: return default
    if re.fullmatch('[1-9][0-9]{0,7}',value) is None or int(value)>maximum:
        raise ConfigurationError('A bounded management setting is required.')
    return int(value)


def create_app():
    @asynccontextmanager
    async def lifespan(application):
        application.state.owner_runtime=None
        mock_handoff=load_mock_image_handoff(os.environ)
        async with AsyncExitStack() as resources:
            try:
                configure_logging(load_log_level(env_file=None))
                settings=load_management_database()
                if not matches_development_project(settings):
                    raise ConfigurationError('Only the designated development database is permitted.')
                async with asyncio.timeout(settings.connect_timeout):
                    pool=await open_database(settings)
                    resources.push_async_callback(close_database,pool,settings.connect_timeout)
                    thumbnail_factory=os.environ.get('OWNER_THUMBNAIL_STORAGE_FACTORY')
                    async with pool.acquire(timeout=settings.connect_timeout) as connection:
                        async with connection.transaction(readonly=True):
                            await audit_management_connection(connection,thumbnails=bool(thumbnail_factory))
                    verifier=await resources.enter_async_context(jwt_verifier(load_jwt_settings(env_file=None)))
                repository=ManagementRepository(ManagementDatabase(pool,thumbnails=bool(thumbnail_factory)),ad_input_preflight=prepare_input)
                decoder=SourceJPEGDecoder(SourceJPEGLimits(10485760,4096,4096,12000000),
                    concurrency=_integer('OWNER_JPEG_DECODE_CONCURRENCY',default=1,maximum=4))
                resources.push_async_callback(decoder.aclose)
                uploader=None
                lifetime=_integer('OWNER_SOURCE_RESERVATION_SECONDS',maximum=86400)
                storage_factory=os.environ.get('OWNER_SOURCE_STORAGE_FACTORY')
                if storage_factory:
                    # Trusted deployment config only. No request can choose code,
                    # endpoint, bucket, TLS policy or credential issuer.
                    if re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*',storage_factory) is None or lifetime is None:
                        raise ConfigurationError('A reviewed storage factory and reservation lifetime are required.')
                    module,name=storage_factory.split(':')
                    storage=await resources.enter_async_context(getattr(import_module(module),name)())
                    if not isinstance(storage,R2PrivateStore):
                        raise ConfigurationError('The bounded private R2 store is required.')
                    uploader=OriginalUpload(repository.sources,storage)
                thumbnail_publisher=None
                if thumbnail_factory:
                    if (uploader is None or lifetime is None
                            or re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*',thumbnail_factory) is None):
                        raise ConfigurationError('A reviewed thumbnail storage factory and source uploader are required.')
                    t_module,t_name=thumbnail_factory.split(':')
                    t_storage=await resources.enter_async_context(getattr(import_module(t_module),t_name)())
                    if not isinstance(t_storage,R2PrivateStore):
                        raise ConfigurationError('The bounded private R2 store is required for public thumbnails.')
                    thumb_max_bytes=_integer('THUMBNAIL_MAX_BYTES',default=DEFAULT_THUMBNAIL_MAX_BYTES,maximum=16777216)
                    thumbnail_publisher=StoreThumbnailPublisher(
                        uploader,t_storage,max_bytes=thumb_max_bytes,reservation_seconds=lifetime)
                application.state.owner_runtime=ManagementRuntime(verifier,repository,decoder=decoder,
                    uploader=uploader,reservation_seconds=lifetime,
                    mock_image_handoff=mock_handoff,
                    photo_concurrency=_integer('OWNER_SOURCE_PHOTO_CONCURRENCY',default=1,maximum=4),
                    thumbnail_publisher=thumbnail_publisher)
                yield
            finally:
                application.state.owner_runtime=None
    def current():
        value=application.state.owner_runtime
        if value is None: raise OwnerUnavailable()
        return value
    application=assemble_management(current,lifespan_handler=lifespan)
    application.state.owner_runtime=None
    return application
