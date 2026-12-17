"""Owner-authorized #123 registration/preview. No approval, Meta or publication."""
from dataclasses import dataclass
import hashlib
from uuid import UUID

from app.services.sns_publication import fingerprint, require


@dataclass(frozen=True, repr=False)
class ConfirmedPNG:
    revision: int
    sns_attempt: int
    asset: object
    content_hash: str


class OwnerPublishAssets:
    def __init__(self, results, images, store):
        require(callable(getattr(results,'owner_status',None))
                and callable(getattr(images,'get',None))
                and callable(getattr(store,'ensure_publish_asset',None))
                and callable(getattr(store,'read_verified_jpeg',None)),
                'INVALID_PUBLICATION_CONFIGURATION')
        self.results,self.images,self.store=results,images,store

    async def source(self, actor, store, job):
        require(all(isinstance(v,UUID) for v in (actor,store,job)),'NOT_AUTHORIZED')
        view=await self.results.owner_status(actor,store,job,include_assets=True)
        require(type(view) is dict and view.get('state')=='stored' and not view.get('mode')
                and view.get('publish_eligible') is True,'PUBLICATION_NOT_FOUND')
        revision=view.get('confirmed_revision')
        require(type(revision) is int and revision>0 and revision==view.get('current_revision'),
                'INPUT_CHANGED')
        confirmed=view.get('confirmed_result')
        png=view.get('assets',{}).get('sns_final')
        attempts=[row['attempt'] for row in view.get('channels',())
                  if row.get('channel')=='sns' and row.get('state')=='stored']
        require(len(attempts)==1 and type(attempts[0]) is int and 0<attempts[0]<=5
                and type(confirmed) is dict and confirmed.get('revision')==revision
                and png is not None and png.content_type=='image/png','INPUT_CHANGED')
        require(f'/ad-jobs/{job}/revisions/{revision}/sns/{attempts[0]}/' in png.object_key
                and png.object_key.startswith(f'stores/{store}/'),'INPUT_CHANGED')
        return ConfirmedPNG(revision,attempts[0],png,fingerprint(confirmed))

    async def register(self, actor, store, job):
        source=await self.source(actor,store,job)
        async def recheck(): return await self.source(actor,store,job)==source
        body=await self.images.get(source.asset)
        require(type(body) is bytes and len(body)==source.asset.byte_length
                and hashlib.sha256(body).hexdigest()==source.asset.sha256,'INPUT_CHANGED')
        require(await recheck(),'INPUT_CHANGED')
        record,replayed=await self.store.ensure_publish_asset(actor=actor,store_id=store,
            job_id=job,revision=source.revision,sns_attempt=source.sns_attempt,
            png_bytes=body,expected_png_sha256=source.asset.sha256,recheck_access=recheck,
            verify_existing_bytes=True)
        require((record.store_id,record.job_id,record.revision,record.sns_attempt,record.source_png_sha256)
                ==(store,job,source.revision,source.sns_attempt,source.asset.sha256)
                and record.stored_at is not None and record.revoked_at is None
                and type(replayed) is bool,'INPUT_CHANGED')
        require(await recheck(),'INPUT_CHANGED')
        # The full caption is produced by LLM preview, not assembled here. Its
        # approval hash must not be guessed from a partial generated post.
        return record.to_api_dict(),replayed

    async def content(self, actor, store, job):
        source=await self.source(actor,store,job)
        async def recheck(): return await self.source(actor,store,job)==source
        body=await self.store.read_verified_jpeg(actor=actor,store_id=store,job_id=job,
            revision=source.revision,sns_attempt=source.sns_attempt,
            source_png_sha256=source.asset.sha256,recheck_access=recheck)
        require(await recheck(),'INPUT_CHANGED')
        return body
