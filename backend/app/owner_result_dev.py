"""Development owner result service with an independently audited read-only login."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import os
from pathlib import Path

from dotenv import dotenv_values
from fastapi import APIRouter, FastAPI, Request, Response

from app.api.owner_common import OwnerNoStoreMiddleware, OwnerRoute, authorized, path_id, query
from app.core.config import ConfigurationError, load_jwt_settings, load_log_level
from app.core.database import close_database, open_database
from app.core.logging import configure_logging
from app.core.owner_result_database import OwnerResultDatabase, audit_owner_result_connection, load_owner_result_database
from app.security.jwt import jwt_verifier
from app.security.public_read_db import DEVELOPMENT_PROJECT_REF, matches_development_project
from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.ad_jobs import OwnerRuntime
from app.services.ad_result_read_sql import OwnerResultRepository
from app.services.owner_result_images import ASSET_TYPES, configure_owner_result_images


SECRET = Path('/etc/quokka-owner-result/owner-result-db.env')
RESULT_PATH = '/owner/stores/{store_id}/ad-jobs/{job_id}/result'
RESULT_FIELDS = ('state', 'stage', 'admission_state', 'admission_version', 'current_revision', 'confirmed_revision')
ARCHIVE_FIELDS = ('mode', 'fixture_id', 'brief_applied', 'publish_eligible')


def result_database_settings():
    values = dotenv_values(SECRET, encoding='utf-8', interpolate=False)
    if set(values) != {'OWNER_RESULT_DATABASE_URL'}:
        raise ConfigurationError('The result secret file must contain only the owner result URL.')
    settings = load_owner_result_database(values)
    if (not matches_development_project(settings) or settings.port != 5432
            or settings.ssl_root_cert != SECRET.with_name('supabase-ca.pem')):
        raise ConfigurationError('A verified-TLS connection to the designated development database is required.')
    return settings


def result_app(lifespan):
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.state.runtime = None
    app.state.images = None
    app.add_middleware(OwnerNoStoreMiddleware)
    router = APIRouter(route_class=OwnerRoute)

    @app.get('/health')
    async def health():
        return {'status': 'ok'}

    @router.get(RESULT_PATH)
    async def result(request: Request):
        async with authorized(request, request.app.state.runtime) as (runtime, actor):
            query(request, set())
            store, job = path_id(request, 'store_id'), path_id(request, 'job_id')
            view = await runtime.repository.owner_status(actor, store, job, include_admission=True,
                                                         include_assets=request.app.state.images is not None)
            saved = view['confirmed_result']
            prefix = RESULT_PATH.format(store_id=store, job_id=job) + '/assets/'
            assets = {name: {'uri': prefix + name, 'content_type': image.content_type}
                      for name, image in view.get('assets', {}).items()}
            return {'item': {
                'store_id': str(store), 'job_id': str(job),
                **{field: view[field] for field in RESULT_FIELDS},
                **{field: view[field] for field in ARCHIVE_FIELDS if field in view},
                'channels': [{key: row[key] for key in ('channel', 'state', 'attempt')} for row in view['channels']],
                'confirmed_result': None if saved is None else {**saved, 'assets': assets},
            }}

    @router.get(RESULT_PATH + '/assets/{asset}')
    async def asset(request: Request, asset: str):
        async with authorized(request, request.app.state.runtime) as (runtime, actor):
            query(request, set())
            store, job = path_id(request, 'store_id'), path_id(request, 'job_id')
            if asset not in ASSET_TYPES:
                raise OwnerError('JOB_NOT_FOUND')
            images = request.app.state.images
            if images is None:
                view = await runtime.repository.owner_status(actor, store, job, include_admission=True)
                if view['confirmed_result'] is None:
                    raise OwnerError('JOB_NOT_FOUND')
                raise OwnerUnavailable()
            metadata = await runtime.repository.owner_asset(actor, store, job, asset)
            body = await images.get(metadata)
            # Recheck in a fresh transaction after the R2 read.
            current = await runtime.repository.owner_asset(actor, store, job, asset)
            if current != metadata:
                raise OwnerUnavailable()
            return Response(body, media_type=metadata.content_type, headers={'X-Content-Type-Options': 'nosniff'})

    app.include_router(router)
    return app


@asynccontextmanager
async def development_lifespan(app):
    configure_logging(load_log_level(env_file=None))
    settings = result_database_settings()
    jwt = load_jwt_settings(env_file=None)
    if jwt.project_url != f'https://{DEVELOPMENT_PROJECT_REF}.supabase.co':
        raise ConfigurationError('The designated development JWT issuer is required.')
    async with AsyncExitStack() as resources:
        async with asyncio.timeout(settings.connect_timeout * 2):
            pool = await open_database(settings)
            resources.push_async_callback(close_database, pool, settings.connect_timeout)
            async with pool.acquire(timeout=settings.connect_timeout) as connection:
                async with connection.transaction(readonly=True):
                    await audit_owner_result_connection(connection)
            verifier = await resources.enter_async_context(jwt_verifier(jwt))
        r2_config = os.environ.get('OWNER_RESULT_R2_CONFIG_FILE')
        if r2_config:
            images = configure_owner_result_images(r2_config)
            await resources.enter_async_context(images.reader)
            app.state.images = images
        app.state.runtime = OwnerRuntime(verifier, OwnerResultRepository(OwnerResultDatabase(pool)))
        try:
            yield
        finally:
            app.state.runtime = None
            app.state.images = None


def create_app():
    return result_app(development_lifespan)
