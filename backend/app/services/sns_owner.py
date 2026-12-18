"""Opt-in single-image publishing. A confirmed generation alone grants no posting rights."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit
from uuid import uuid5

from app.schemas.ad_jobs import InputSnapshot
from app.services.sns_preparation import PreparationRepository, PreparationService, PreparationSpec
from app.services.sns_prepare_response import SNSPrepareResponseDecoder
from app.services.sns_publication import (PreparedPublication, PublicationItem, PublicationService,
    PublicationError, aware, fingerprint, identifier, require)


@dataclass(frozen=True, repr=False)
class ApprovedInput:
    spec: PreparationSpec
    store: dict
    expected_caption: str | None = None


def approved_input(actor, store, job, account, view, approval, snapshot):
    """Only call with a fresh, actor-authorized owner result and a separate SNS grant."""
    now = datetime.now(timezone.utc)
    require(actor is not None and approval is not None and view is not None and view.get("state") == "stored"
            and not view.get("mode") and view.get("publish_eligible") is True
            and approval["approved_by"] == actor and approval["account_id"] == account
            and approval["store_id"] == store and approval["job_id"] == job
            and approval["revoked_at"] is None
            and aware(approval["approved_at"]) <= now < aware(approval["valid_until"]),
            "NOT_AUTHORIZED")
    result = view["confirmed_result"]
    png = view["assets"].get("sns_final")
    revision = approval["revision"]
    require(result and result["revision"] == view["confirmed_revision"] == view["current_revision"] == revision
            and png and png.content_type == "image/png" and png.sha256 == approval["source_png_sha256"]
            and [c["attempt"] for c in view["channels"] if c["channel"] == "sns" and c["state"] == "stored"]
            == [approval["sns_attempt"]] and fingerprint(snapshot) == approval["input_snapshot_sha256"],
            "INPUT_CHANGED")
    source = InputSnapshot.model_validate_json(json.dumps(snapshot, allow_nan=False))
    require(source.store.id == str(store) and source.session.place_name and result["instagram_caption"]
            and type(result["hashtags"]) is list, "INPUT_CHANGED")
    item = PublicationItem(approval["id"], store, job, revision, approval["sns_attempt"],
        approval["asset_id"], approval["asset_sha256"], png.sha256, fingerprint(snapshot))
    content = dict(name=source.store.name, place=source.session.place_name,
        start_at=source.session.start_at.isoformat(), end_at=source.session.end_at.isoformat(),
        post=result["instagram_caption"], hashtags=result["hashtags"])
    # Stable across double taps and process restarts. Signed URLs are intentionally excluded.
    spec = PreparationSpec(uuid5(item.approval_id, "instagram-single-v1"), account, (item,),
                           fingerprint(content), min(approval["valid_until"], source.session.end_at))
    require(spec.valid_until > now, "EXPIRED")
    caption=approval.get('caption')
    if caption is not None:
        from app.services.sns_caption_consent import caption_digest
        require(caption_digest(caption)==approval.get('caption_sha256')
                and fingerprint(content)==approval.get('content_hash'),'INPUT_CHANGED')
    return ApprovedInput(spec, content, caption)


def owner_source(results, publications, account):
    async def read(actor, store, job):
        view = await results.owner_status(actor, store, job, include_assets=True)
        require(view and view.get("confirmed_revision"), "NOT_AUTHORIZED")
        async with publications.transaction() as db:
            caption_join = (' LEFT JOIN sns_publish.caption_consents cc ON cc.approval_id=a.id '
                            if getattr(publications,'caption_consents',False) else '')
            caption_columns = (', cc.caption, cc.caption_sha256, cc.content_hash '
                               if caption_join else '')
            row = await db.fetchrow("""
                SELECT a.*, j.input_snapshot """ + caption_columns + """ FROM sns_publish.approvals a
                JOIN public.ad_jobs j ON j.id=a.job_id AND j.store_id=a.store_id
                """ + caption_join + """
                WHERE a.store_id=$1 AND a.job_id=$2 AND a.revision=$3
                  AND a.account_id=$4 AND a.approved_by=$5
                  AND a.revoked_at IS NULL
                ORDER BY a.sns_attempt DESC LIMIT 1
            """, store, job, view["confirmed_revision"], account, actor)
            require(row is not None, "NOT_AUTHORIZED")
            raw = row["input_snapshot"]
            return approved_input(actor, store, job, account, view, row,
                                  json.loads(raw) if isinstance(raw, str) else raw)
    return read


class OwnerInstagram:
    """The caller supplies a trusted, hash-checking JPEG signer and approved clock policy."""
    def __init__(self, publications, load, account, connection, sign_jpeg, clock_policy,
                 *, publish_asset_store=None, require_publish_asset_store=False,require_caption_consent=True):
        require(require_caption_consent is True,'INVALID_PUBLICATION_CONFIGURATION')
        require(all(callable(v) for v in (load, sign_jpeg, clock_policy, connection.adapter)),
                "INVALID_PUBLICATION_CONFIGURATION")
        if require_publish_asset_store or publish_asset_store is not None:
            repository = getattr(publish_asset_store, "repository", None)
            require(
                publish_asset_store is not None
                and repository is not None
                and callable(getattr(repository, "verify_completed", None)),
                "INVALID_PUBLICATION_CONFIGURATION",
            )
        self.publications, self.load = publications, load
        self.account = identifier(account)
        self.connection, self.sign_jpeg, self.clock_policy = connection, sign_jpeg, clock_policy
        self.publish_asset_store = publish_asset_store
        self.require_publish_asset_store = bool(require_publish_asset_store)
        self.require_caption_consent = bool(require_caption_consent)
        self.preparations = PreparationRepository(publications)
        self.publisher = PublicationService(publications, self, timeout_seconds=180, allowed_accounts=(account,))

    async def _verify_completed_asset(self, actor, store, job, item):
        if self.publish_asset_store is None:
            if self.require_publish_asset_store:
                raise PublicationError("INVALID_PUBLICATION_CONFIGURATION")
            return
        verified = await self.publish_asset_store.repository.verify_completed(
            actor, store, item.asset_id, expected_sha256=item.asset_sha256,
        )
        require(
            verified is not None
            and verified.store_id == store
            and verified.job_id == job
            and verified.revision == item.revision
            and verified.sns_attempt == item.sns_attempt
            and verified.source_png_sha256 == item.source_png_sha256
            and verified.asset_sha256 == item.asset_sha256,
            "INPUT_CHANGED",
        )

    async def publish(self, claim):
        return await self._adapter().publish(claim)

    async def lookup(self, plan):
        return await self._adapter().lookup(plan)

    def _adapter(self, source=None, validate=None):
        async def blocked(*args, **kwargs):
            raise PublicationError("PREPARATION_NOT_AUTHORIZED")
        return self.connection.adapter(prepare_source=source or blocked,
            validate_prepare_request=validate or blocked,
            decode_prepare_response=SNSPrepareResponseDecoder(clock_policy=self.clock_policy),
            reserve_prepare_call=self.preparations.reserve_call)

    async def prepare(self, actor, store, job):
        if self.require_publish_asset_store and self.publish_asset_store is None:
            raise PublicationError("INVALID_PUBLICATION_CONFIGURATION")
        source = await self.load(actor, store, job)
        self._caption_matches(source)
        spec = source.spec
        try:
            return await self._preview(source)
        except PublicationError as exc:
            if exc.code != "PUBLICATION_NOT_FOUND":
                raise
        item = spec.items[0]
        await self._verify_completed_asset(actor, store, job, item)
        # A publisher-specific asset, never an arbitrary client URL or the SNS PNG.
        url, expiry, sha = await self.sign_jpeg(item)
        parts = urlsplit(url)
        require(sha == item.asset_sha256 and parts.scheme == "https" and parts.hostname
                and parts.username is None and parts.password is None and not parts.fragment
                and parts.query and parts.path and not any(c.isspace() for c in url), "INPUT_CHANGED")

        async def recheck(current):
            if current != spec or await self.load(actor, store, job) != source:
                return False
            try:
                await self._verify_completed_asset(actor, store, job, item)
            except PublicationError:
                return False
            return True

        async def payload(lease, *, url_expires_at):
            require(lease.spec == spec and url_expires_at == expiry)
            return dict(request_id=str(spec.request_id), deadline_at=lease.deadline_at.isoformat(),
                        images=[url], url_expires_at=expiry.isoformat(), stores=[source.store])

        async def validate(lease, body):
            expected = await payload(lease, url_expires_at=expiry)
            return body == {**expected, "prepare_call_id": body["prepare_call_id"]} and await recheck(spec)

        async def accept(lease, reply):
            try:
                accepted=(reply.plan is not None and reply.plan.items == spec.items
                    and reply.plan.included_indexes == (0,)
                    and self._caption_matches(source,reply.plan.caption) and await recheck(lease.spec))
            except PublicationError:
                if self.require_caption_consent or source.expected_caption is not None:
                    await self.preparations.record_rejected_reply(lease,reply)
                raise
            if not accepted and (self.require_caption_consent or source.expected_caption is not None):
                await self.preparations.record_rejected_reply(lease,reply)
            return accepted

        async def no_retry(*args):
            return False

        adapter = self._adapter(payload, validate)
        require((await adapter.limit())["remaining"] > 0, "PUBLICATION_LIMIT")
        service = PreparationService(self.preparations, adapter, recheck=recheck,
                                     retry_validator=no_retry, validate_reply=accept)
        await service.execute(spec, url_expires_at=expiry)
        return await self.status(actor, store, job)

    async def _preview(self, source, *, find_automatic=False):
        try:
            saved = await self.publications.get(source.spec.request_id)
        except PublicationError as exc:
            if exc.code != 'PUBLICATION_NOT_FOUND' or not find_automatic:
                raise
            saved = await self.publications.get_by_approval(source.spec.items[0].approval_id)
        plan = PreparedPublication.from_data(saved["plan"])
        require(plan.account_id == self.account and plan.sha256 == saved["plan_hash"], "INPUT_CHANGED")
        matching = [i for i, item in enumerate(plan.items) if item == source.spec.items[0]]
        require(len(matching) == 1 and matching[0] in plan.included_indexes, "INPUT_CHANGED")
        # Bind the final caption to the exact confirmed copy used during prepare.
        async with self.publications.transaction() as db:
            original = await db.fetchrow(
                "SELECT input_hash,input_data FROM sns_publish.preparations WHERE request_id=$1 "
                "AND state='finished' AND outcome='prepared' ORDER BY attempt DESC LIMIT 1",
                plan.request_id)
        require(original is not None, "INPUT_CHANGED")
        if len(plan.items) == 1:
            if plan.request_id == source.spec.request_id:
                require(original['input_hash'] == source.spec.sha256, "INPUT_CHANGED")
            else:
                input_data = original['input_data']
                if isinstance(input_data, str):
                    input_data = json.loads(input_data)
                require(input_data.get('items') == [source.spec.items[0].data()], 'INPUT_CHANGED')
            self._caption_matches(source, plan.caption)
        else:
            input_data = original['input_data']
            if isinstance(input_data, str):
                input_data = json.loads(input_data)
            require(input_data.get('expected_caption') == plan.caption, 'INPUT_CHANGED')
        return dict(state=saved["state"], caption=plan.caption, plan_hash=plan.sha256,
                    revision=plan.items[matching[0]].revision, image_sha256=plan.items[matching[0]].asset_sha256,
                    media_id=saved["media_id"])

    def _caption_matches(self,source,caption=None):
        if self.require_caption_consent or source.expected_caption is not None:
            from app.services.sns_caption_consent import caption_digest
            caption_digest(source.expected_caption)
            require(caption is None or caption==source.expected_caption,'INPUT_CHANGED')
        return True

    async def status(self, actor, store, job):
        return await self._preview(await self.load(actor, store, job), find_automatic=True)

    async def approve(self, actor, store, job, expected_hash):
        source = await self.load(actor, store, job)
        preview = await self._preview(source)
        require(preview["plan_hash"] == expected_hash, "INPUT_CHANGED")
        if preview["state"] != "prepared":
            return preview
        require(await self.load(actor, store, job) == source, "INPUT_CHANGED")
        # claim() locks this immutable plan, rechecks the grant and commits sending before HTTP.
        saved = await self.publisher.send(source.spec.request_id)
        return {**preview, "state": saved["state"], "media_id": saved["media_id"]}
