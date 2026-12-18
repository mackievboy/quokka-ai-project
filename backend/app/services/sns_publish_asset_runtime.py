"""Explicit development-only #123 asset activation, independent of Meta publishing."""
import os

from app.api.sns_publish_assets import attach_publish_assets
from app.core.config import ConfigurationError,load_database_settings
from app.core.database import open_database,close_database
from app.security.public_read_db import matches_development_project
from app.services.sns_publish_asset_db import ApproverPublishAssetDatabase
from app.services.sns_publish_asset_store import load_publish_jpeg_r2_settings,open_publish_jpeg_r2_components


def enabled(environ):
    value=(environ.get('SNS_PUBLISH_ASSETS_ENABLED') or '').strip().lower()
    if value in ('','0','false'): return False
    if value in ('1','true'): return True
    raise ConfigurationError('SNS_PUBLISH_ASSETS_ENABLED must be boolean.')


def approver_database_settings(environ):
    url=environ.get('SNS_APPROVER_DATABASE_URL')
    ca=environ.get('SNS_APPROVER_DATABASE_CA_FILE')
    if not url or not ca:
        raise ConfigurationError('A separate SNS approver DSN and CA are required.')
    settings=load_database_settings(None,{**environ,'DATABASE_URL':url,'DATABASE_SSL_ROOT_CERT':ca})
    if (settings.user.split('.')[0]!='quokka_sns_approver_login'
            or not matches_development_project(settings)):
        raise ConfigurationError('The designated development SNS approver login is required.')
    return settings


async def mount_publish_assets_if_enabled(app,resources,*,environ=None,approver_pool=None,
                                         components=None):
    """Caller owns injected resources. Defaults do not open any connection.

    JPEG conversion/storage configuration is the #123 contract. Its write issuer
    must actually provide that contract; #117's raw-body store URL cannot be
    substituted for a credential issuer. No dummy approval JWT is created here.
    """
    env=os.environ if environ is None else environ
    if not enabled(env): return None
    if approver_pool is None:
        settings=approver_database_settings(env)
        approver_pool=await open_database(settings)
        resources.push_async_callback(close_database,approver_pool,settings.connect_timeout)
    from app.services.sns_caption_consent import consent_enabled
    caption_consents=consent_enabled(env)
    database=ApproverPublishAssetDatabase(approver_pool,caption_consents=caption_consents)
    # Prove the exact session identity/RLS/grants before mounting the API. Actor
    # context is intentionally not set during this read-only startup audit.
    from app.services.sns_approvals import audit_approver
    async with approver_pool.acquire(timeout=5) as connection:
        async with connection.transaction(readonly=True):
            await audit_approver(connection,write=False,publish_assets=True,caption_consents=caption_consents)
    if components is None:
        settings=load_publish_jpeg_r2_settings(env_file=None,environ=env)
        components=await resources.enter_async_context(open_publish_jpeg_r2_components(settings=settings))
    service=attach_publish_assets(app,publish_asset_store=components.bind_store_service(database))
    app.state.publish_asset_db=database
    app.state.publish_asset_service=service
    return service
