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


def _instagram_enabled(environ) -> bool:
    raw = (environ.get('SNS_INSTAGRAM_ENABLED') or '').strip().lower()
    if raw in ('', '0', 'false'):
        return False
    if raw in ('1', 'true'):
        return True
    raise ConfigurationError('SNS_INSTAGRAM_ENABLED must be a boolean flag.')


async def mount_instagram_if_enabled(
    app,
    resources: AsyncExitStack,
    *,
    environ=None,
    publisher_pool=None,
    asset_db_session=None,
    sign_jpeg=None,
    clock_policy=None,
    write_credentials_provider=None,
    r2_transport=None,
    r2_issuer_transport=None,
    llm_jpeg_transport=None,
):
    """Opt-in Fail-Closed Instagram runtime assembly.

    Disabled by default (zero regression). When SNS_INSTAGRAM_ENABLED=1/true,
    all JPEG/R2 settings, LLM HTTP settings, account ID, publisher pool, audited
    PublishAssetDBSession, trusted JPEG signer, and approved clock policy must
    be present; otherwise raises ConfigurationError before mounting any route.
    """
    env = os.environ if environ is None else environ
    if not _instagram_enabled(env):
        app.state.instagram_service = None
        app.state.publish_asset_store = None
        return None

    from app.api.sns_owner import attach_instagram
    from app.services.sns_http_runtime import load_sns_http_connection
    from app.services.sns_publication import PublicationError, identifier
    from app.services.sns_publish_asset_store import (
        load_publish_jpeg_r2_settings,
        open_publish_jpeg_r2_components,
    )

    try:
        account_id = identifier((env.get('SNS_INSTAGRAM_ACCOUNT_ID') or '').strip())
        jpeg_r2_settings = load_publish_jpeg_r2_settings(env_file=None, environ=env)
        connection = load_sns_http_connection(env_file=None, environ=env)
    except (ConfigurationError, PublicationError):
        raise ConfigurationError('Instagram runtime configuration is incomplete or invalid.') from None

    if sign_jpeg is None:
        from app.services.sns_publish_signer import (
            has_publish_jpeg_signer_env,
            load_publish_jpeg_signer_settings,
            open_publish_jpeg_signer,
        )
        if has_publish_jpeg_signer_env(env):
            signer_settings = load_publish_jpeg_signer_settings(env_file=None, environ=env)
            sign_jpeg = await resources.enter_async_context(open_publish_jpeg_signer(signer_settings))

    if any(dep is None for dep in (publisher_pool, asset_db_session, sign_jpeg, clock_policy)):
        raise ConfigurationError('Instagram runtime dependencies are incomplete.')

    components = await resources.enter_async_context(
        open_publish_jpeg_r2_components(
            settings=jpeg_r2_settings,
            write_credentials_provider=write_credentials_provider,
            r2_transport=r2_transport,
            r2_issuer_transport=r2_issuer_transport,
            llm_jpeg_transport=llm_jpeg_transport,
        )
    )
    publish_asset_store = components.bind_store_service(asset_db_session)
    service = attach_instagram(
        app,
        publisher_pool=publisher_pool,
        account=account_id,
        connection=connection,
        sign_jpeg=sign_jpeg,
        clock_policy=clock_policy,
        publish_asset_store=publish_asset_store,
    )
    app.state.instagram_service = service
    app.state.publish_asset_store = publish_asset_store
    return service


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
            from app.services.sns_publish_asset_runtime import mount_publish_assets_if_enabled
            await mount_publish_assets_if_enabled(app, resources)
            from app.services.sns_caption_consent import mount_caption_consents_if_enabled
            mount_caption_consents_if_enabled(app,environ=os.environ)
            await mount_instagram_if_enabled(app, resources)
            auto_flag=(os.environ.get('SNS_AUTO_PUBLISH_ENABLED') or '').strip().lower()
            if auto_flag not in ('','0','false','1','true'):
                raise ConfigurationError('SNS_AUTO_PUBLISH_ENABLED must be a boolean flag.')
            app.state.sns_auto_publishing=auto_flag in ('1','true')
            if auto_flag in ('1','true'):
                if app.state.instagram_service is None or app.state.caption_consent_service is None:
                    raise ConfigurationError('SNS auto publishing requires Instagram and caption consent.')
                from app.services.sns_auto_publish import run_auto_instagram
                stop_auto=asyncio.Event()
                auto_task=asyncio.create_task(run_auto_instagram(app.state.instagram_service,stop=stop_auto))
                async def close_auto():
                    stop_auto.set()
                    await auto_task
                resources.push_async_callback(close_auto)
            yield
        finally:
            app.state.instagram_service = None
            app.state.publish_asset_store = None
            app.state.publish_asset_db = None
            app.state.publish_asset_service = None
            app.state.caption_consent_service = None
            app.state.sns_auto_publishing = False
            app.state.runtime = None
            app.state.images = None


def create_app():
    return result_app(development_lifespan)
