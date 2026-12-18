"""Opt-in, five-minute Instagram publisher for previously consented ads."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from urllib.parse import urlsplit
from uuid import UUID, NAMESPACE_URL, uuid5

from app.services.sns_batch_policy import due_regions, publication_mode
from app.services.sns_preparation import PreparationService, PreparationSpec
from app.services.sns_publication import PublicationItem, PublicationError, fingerprint, require

logger = logging.getLogger(__name__)


class AutoInstagram:
    def __init__(self, owner):
        require(owner.require_caption_consent and owner.require_publish_asset_store,
                'INVALID_PUBLICATION_CONFIGURATION')
        self.owner = owner

    async def _waiting(self):
        ready=[]
        cursor_at=cursor_id=None
        while len(ready)<100:
            async with self.owner.publications.transaction() as db:
                rows = await db.fetch("""
                SELECT a.*, c.caption, c.carousel_allowed, c.source_data
                FROM sns_publish.approvals a
                JOIN sns_publish.caption_consents c ON c.approval_id=a.id
                WHERE a.account_id=$1 AND a.revoked_at IS NULL
                  AND a.valid_until>clock_timestamp()
                  AND ($2::timestamptz IS NULL OR (a.approved_at,a.id)>($2,$3::uuid))
                  AND NOT EXISTS (SELECT 1 FROM sns_publish.items i WHERE i.approval_id=a.id)
                  AND NOT EXISTS (SELECT 1 FROM sns_publish.preparations p
                   WHERE p.account_id=a.account_id AND p.input_data @>
                    jsonb_build_object('items',jsonb_build_array(jsonb_build_object('approval_id',a.id::text))))
                  AND sns_publish.caption_consent_is_current(a.id)
                ORDER BY a.approved_at,a.id LIMIT 100
                """, self.owner.account,cursor_at,cursor_id)
            if not rows:break
            cursor_at,cursor_id=rows[-1]['approved_at'],rows[-1]['id']
            for row in rows:
                source=json.loads(row['source_data']) if isinstance(row['source_data'],str) else row['source_data']
                try:
                    await self.owner._verify_completed_asset(row['approved_by'],row['store_id'],
                        row['job_id'],self._item(row))
                    ready.append((dict(row),source))
                except PublicationError:
                    continue
                if len(ready)==100:break
            if len(rows)<100:break
        return ready

    @staticmethod
    def _store(source, *, carousel):
        snapshot=source['input_snapshot']
        session=snapshot['session']
        store={'name':snapshot['store']['name'],'place':session['place_name'],
            'start_at':session['start_at'],'end_at':session['end_at'],
            'post':source['post'],'hashtags':source['hashtags']}
        if carousel:
            store['short_post']=source['short_post']
        return store

    @staticmethod
    def _item(row):
        return PublicationItem(row['id'],row['store_id'],row['job_id'],row['revision'],
            row['sns_attempt'],row['asset_id'],row['asset_sha256'],row['source_png_sha256'],
            row['input_snapshot_sha256'])

    async def _post(self, selected, *, region=None, window):
        owner=self.owner
        carousel=len(selected)>1
        items=tuple(self._item(row) for row,_ in selected)
        stores=[self._store(source,carousel=carousel) for _,source in selected]
        adapter=owner._adapter()
        caption=(await adapter.preview_many(stores,region) if carousel else selected[0][0]['caption'])
        request_id=uuid5(NAMESPACE_URL,'quokka:auto-instagram:v1:'+owner.account+':'+window.isoformat()+':'
            +','.join(str(item.approval_id) for item in items))
        valid_until=min(row['valid_until'] for row,_ in selected)
        spec=PreparationSpec(request_id,owner.account,items,
            fingerprint({'stores':stores,'region':region,'caption':caption}),valid_until,
            expected_caption=caption if carousel else None)
        urls=[];expiries=[]
        for (row,_),item in zip(selected,items):
            await owner._verify_completed_asset(row['approved_by'],item.store_id,item.job_id,item)
            url,expiry,sha=await owner.sign_jpeg(item)
            parts=urlsplit(url)
            require(sha==item.asset_sha256 and parts.scheme=='https' and parts.hostname
                    and parts.username is None and parts.password is None and not parts.fragment
                    and parts.query and parts.path and not any(ch.isspace() for ch in url),
                    'INPUT_CHANGED')
            urls.append(url);expiries.append(expiry)
        earliest=min(expiries)

        async def recheck(current):
            if current!=spec:return False
            async with owner.publications.transaction() as db:
                await db.execute('SELECT sns_publish.lock_sources($1::uuid[])',
                                 [item.approval_id for item in items])
                if await owner.publications._sources(db,spec.source_check(),check_caption=False) is not None:
                    return False
            for (row,_),item in zip(selected,items):
                try:await owner._verify_completed_asset(row['approved_by'],item.store_id,item.job_id,item)
                except PublicationError:return False
            return True

        async def payload(lease, *, url_expires_at):
            body={'request_id':str(spec.request_id),'deadline_at':lease.deadline_at.isoformat(),
                'images':urls,'url_expires_at':url_expires_at.isoformat(),'stores':stores}
            if carousel:body['region']=region
            return body

        async def validate(lease,body):
            expected=await payload(lease,url_expires_at=earliest)
            return body=={**expected,'prepare_call_id':body['prepare_call_id']} and await recheck(spec)

        async def accept(lease,reply):
            return (reply.plan is not None and reply.plan.items==items
                and reply.plan.included_indexes==tuple(range(len(items)))
                and not reply.plan.excluded_images and reply.plan.caption==caption
                and await recheck(lease.spec))

        async def no_retry(*_):return False
        producer=owner._adapter(payload,validate)
        preparation=PreparationService(owner.preparations,producer,recheck=recheck,
            retry_validator=no_retry,validate_reply=accept)
        await preparation.execute(spec,url_expires_at=earliest)
        limit=await producer.limit()
        require(limit['remaining']>0,'PUBLICATION_LIMIT')
        if not carousel:
            require(limit['used']*5<limit['total']*4,'PUBLICATION_LIMIT')
        return await owner.publisher.send(spec.request_id)

    async def run_once(self, now=None):
        now=datetime.now(timezone.utc) if now is None else now
        window,_=due_regions(now,[])
        waiting=await self._waiting()
        eligible=[]
        for row,source in waiting:
            try:
                await self.owner._verify_completed_asset(row['approved_by'],row['store_id'],
                    row['job_id'],self._item(row))
                eligible.append((row,source))
            except PublicationError:
                continue
        waiting=eligible
        published=[]
        while waiting:
            limit=await self.owner._adapter().limit()
            mode,count=publication_mode(limit['used'],limit['total'],len(waiting))
            if mode=='wait':break
            if mode=='single':
                selected=[waiting.pop(0)];region=None
            else:
                regional=[];seen_stores=set()
                for row,source in waiting:
                    if (row['carousel_allowed'] and source.get('region_code')
                            and source.get('region_name') and source.get('short_post')
                            and (source['region_code'],row['store_id']) not in seen_stores):
                        regional.append((source['region_code'],str(row['id'])))
                        seen_stores.add((source['region_code'],row['store_id']))
                _,groups=due_regions(now,regional)
                if not groups:break
                code,ids=groups[0]
                chosen=set(ids)
                selected=[entry for entry in waiting if str(entry[0]['id']) in chosen]
                waiting=[entry for entry in waiting if str(entry[0]['id']) not in chosen]
                region=selected[0][1]['region_name']
                require(all(source['region_name']==region and source['region_code']==code
                    for _,source in selected),'INPUT_CHANGED')
            try:
                result=await self._post(selected,region=region,window=window)
                published.append(result)
                if result['state']!='published':break
            except PublicationError as exc:
                logger.warning('SNS auto publication stopped: %s',exc.code)
                if exc.code in ('INPUT_CHANGED','NOT_AUTHORIZED','EXPIRED','PREPARATION_RESTART_FORBIDDEN'):
                    continue
                break
        return published


async def run_auto_instagram(service, *, stop):
    publisher=AutoInstagram(service)
    while not stop.is_set():
        now=datetime.now(timezone.utc)
        seconds=300-(now.minute%5*60+now.second+now.microsecond/1_000_000)
        try:await asyncio.wait_for(stop.wait(),timeout=seconds)
        except TimeoutError:
            try:await publisher.run_once()
            except asyncio.CancelledError:raise
            except Exception:logger.error('SNS auto publication cycle failed')
