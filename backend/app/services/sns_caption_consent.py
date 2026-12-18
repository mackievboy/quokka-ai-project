"""Exact final-caption consent. No model, Meta, R2 writes or client-supplied facts."""
from hashlib import sha256
import json
from uuid import UUID

from app.schemas.ad_jobs import InputSnapshot
from app.services.sns_publication import canonical, fingerprint, identifier, require


def consent_enabled(environ):
    from app.core.config import ConfigurationError
    value=(environ.get('SNS_CAPTION_CONSENT_ENABLED') or '').strip().lower()
    if value in ('','0','false'): return False
    if value in ('1','true'): return True
    raise ConfigurationError('SNS_CAPTION_CONSENT_ENABLED must be boolean.')


def mount_caption_consents_if_enabled(app,*,environ):
    from app.core.config import ConfigurationError
    from app.api.sns_caption_consent import caption_consent_router
    from app.services.sns_http_runtime import load_sns_http_connection
    if not consent_enabled(environ): return None
    database=getattr(app.state,'publish_asset_db',None)
    if database is None or database.caption_consents is not True:
        raise ConfigurationError('Caption consent requires the audited publish asset runtime.')
    connection=load_sns_http_connection(environ=environ)
    async def blocked(*args,**kwargs):
        raise AssertionError('Consent may only call LLM preview')
    client=connection.adapter(prepare_source=blocked,validate_prepare_request=blocked,
        decode_prepare_response=blocked)
    repository=CaptionConsentRepository(database,environ.get('SNS_INSTAGRAM_ACCOUNT_ID'))
    service=CaptionConsents(repository,client.preview)
    app.include_router(caption_consent_router(service))
    app.state.caption_consent_service=service
    return service


def caption_digest(caption):
    require(type(caption) is str and bool(caption.strip()) and len(caption)<=2200,'INPUT_CHANGED')
    try: return sha256(caption.encode('utf-8')).hexdigest()
    except UnicodeError:
        from app.services.sns_publication import PublicationError
        raise PublicationError('INPUT_CHANGED') from None


class CaptionConsentRepository:
    def __init__(self,database,account):
        require(database.caption_consents is True,'INVALID_PUBLICATION_CONFIGURATION')
        self.database,self.account=database,identifier(account)

    async def source(self,actor,store,job):
        async with self.database.transaction(actor,store,readonly=True) as db:
            raw=await db.fetchval('SELECT sns_publish.caption_consent_source($1,$2)',store,job)
        require(raw is not None,'NOT_AUTHORIZED')
        return json.loads(raw)

    async def issue(self,actor,store,job,source,content,caption,preview_hash,carousel_allowed):
        async with self.database.transaction(actor,store) as db:
            raw=await db.fetchval('SELECT sns_publish.issue_caption_consent($1,$2,$3,$4::jsonb,$5,$6,$7,$8,$9)',
                self.account,store,job,json.dumps(source),canonical(content).decode('utf-8'),caption,preview_hash,
                canonical(source['input_snapshot']).decode('utf-8'),carousel_allowed)
        result=json.loads(raw)
        require('error' not in result,result.get('error','INPUT_CHANGED'))
        return result


class CaptionConsents:
    def __init__(self,repository,preview):
        self.repository,self.llm_preview=repository,preview

    async def _preview(self,actor,store,job):
        require(all(isinstance(v,UUID) for v in (actor,store,job)),'NOT_AUTHORIZED')
        source=await self.repository.source(actor,store,job)
        require(source['store_id']==str(store) and source['job_id']==str(job),'INPUT_CHANGED')
        snapshot=InputSnapshot.model_validate_json(json.dumps(source['input_snapshot'],allow_nan=False))
        content=dict(name=snapshot.store.name,place=snapshot.session.place_name,
            start_at=snapshot.session.start_at.isoformat(),end_at=snapshot.session.end_at.isoformat(),
            post=source['post'],hashtags=source['hashtags'])
        caption=await self.llm_preview(content)
        digest=caption_digest(caption)
        require(await self.repository.source(actor,store,job)==source,'INPUT_CHANGED')
        manifest=dict(actor=str(actor),account=self.repository.account,source=source,caption=caption)
        public=dict(caption=caption,caption_sha256=digest,preview_hash=fingerprint(manifest),
            revision=source['revision'],sns_attempt=source['sns_attempt'],asset_id=source['asset_id'],
            image_sha256=source['asset_sha256'],source_png_sha256=source['source_png_sha256'],
            valid_until=source['valid_until'],
            preview_uri=f'/owner/stores/{store}/ad-jobs/{job}/instagram/publish-asset/content')
        return source,content,public

    async def preview(self,actor,store,job):
        return (await self._preview(actor,store,job))[2]

    async def consent(self,actor,store,job,expected_hash,scope='single'):
        require(scope in ('single','single-and-regional-carousel'),'INPUT_CHANGED')
        source,content,preview=await self._preview(actor,store,job)
        require(preview['preview_hash']==expected_hash,'INPUT_CHANGED')
        return await self.repository.issue(actor,store,job,source,content,preview['caption'],expected_hash,
            scope=='single-and-regional-carousel')
