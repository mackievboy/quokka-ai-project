"""Backend-internal publication candidate; no LLM wire schema or live adapter."""
import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Protocol
from uuid import UUID


class PublicationError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__('Publication could not be completed.')


def require(condition, code='INVALID_PUBLICATION'):
    if not condition:
        raise PublicationError(code)


def identifier(value):
    require(type(value) is str and re.fullmatch(r'[0-9]{1,32}', value) is not None)
    return value


def digest(value):
    require(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None)
    return value


def aware(value):
    require(isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None)
    return value.astimezone(timezone.utc)


def canonical(value):
    try:
        body = json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'), allow_nan=False).encode('utf-8')
        require(len(body) <= 65536)
        return body
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise PublicationError('INVALID_PUBLICATION') from None


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


@dataclass(frozen=True, repr=False)
class PublicationItem:
    """An original input position, bound to an independently registered approval."""
    approval_id: UUID
    store_id: UUID
    job_id: UUID
    revision: int
    sns_attempt: int
    asset_id: UUID
    asset_sha256: str
    source_png_sha256: str
    input_snapshot_sha256: str

    def __post_init__(self):
        require(all(isinstance(v, UUID) for v in
                    (self.approval_id, self.store_id, self.job_id, self.asset_id)))
        require(all(type(v) is int and 0 < v <= 2147483647 for v in (self.revision, self.sns_attempt)))
        for value in (self.asset_sha256, self.source_png_sha256, self.input_snapshot_sha256):
            digest(value)

    def data(self):
        return {key: str(value) if isinstance(value, UUID) else value
                for key, value in asdict(self).items()}


@dataclass(frozen=True, repr=False)
class ExcludedImage:
    index: int
    reason: str
    http_status: int | None = None
    meta_code: int | None = None
    meta_subcode: int | None = None

    def __post_init__(self):
        require(type(self.index) is int and 0 <= self.index < 10)
        # #74: unknown container errors/timeouts stop the entire preparation.
        require(self.reason == 'image_rejected')
        require(self.http_status is None or
                (type(self.http_status) is int and 100 <= self.http_status <= 599))
        for code in (self.meta_code, self.meta_subcode):
            require(code is None or (type(code) is int and 0 <= code <= 2147483647))

    def data(self):
        # Absent evidence keeps historical plan fingerprints unchanged.
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True, repr=False)
class PreparedPublication:
    request_id: UUID
    account_id: str
    container_id: str
    caption: str
    items: tuple[PublicationItem, ...]
    included_indexes: tuple[int, ...]
    excluded_images: tuple[ExcludedImage, ...]
    expires_at: datetime

    def __post_init__(self):
        require(isinstance(self.request_id, UUID))
        identifier(self.account_id)
        identifier(self.container_id)
        # Full Instagram text validation stays with LLM's approved caption builder.
        require(type(self.caption) is str and bool(self.caption.strip()) and len(self.caption) <= 2200)
        require(type(self.items) is tuple and 1 <= len(self.items) <= 10
                and all(type(v) is PublicationItem for v in self.items))
        for item in self.items:
            item.__post_init__()
        require(len({v.job_id for v in self.items}) == len(self.items)
                and len({v.approval_id for v in self.items}) == len(self.items))
        require(type(self.included_indexes) is tuple and 1 <= len(self.included_indexes) <= len(self.items)
                and all(type(v) is int and 0 <= v < len(self.items) for v in self.included_indexes)
                and tuple(sorted(set(self.included_indexes))) == self.included_indexes)
        require(type(self.excluded_images) is tuple and all(type(v) is ExcludedImage for v in self.excluded_images))
        for excluded in self.excluded_images:
            excluded.__post_init__()
        omitted = tuple(v.index for v in self.excluded_images)
        require(omitted == tuple(sorted(set(omitted)))
                and not set(omitted) & set(self.included_indexes)
                and set(omitted) | set(self.included_indexes) == set(range(len(self.items))))
        aware(self.expires_at)
        canonical(self.data())

    @property
    def single_image_fallback(self):
        return len(self.items) > 1 and len(self.included_indexes) == 1

    def data(self):
        return dict(request_id=str(self.request_id), account_id=self.account_id,
                    container_id=self.container_id, caption=self.caption,
                    items=[v.data() for v in self.items], included_indexes=list(self.included_indexes),
                    excluded_images=[v.data() for v in self.excluded_images],
                    expires_at=aware(self.expires_at).isoformat())

    @property
    def sha256(self):
        return fingerprint(self.data())

    @classmethod
    def from_data(cls, value):
        try:
            items = tuple(PublicationItem(**{k: UUID(v) if k.endswith('_id') else v
                                            for k, v in item.items()}) for item in value['items'])
            return cls(UUID(value['request_id']), value['account_id'], value['container_id'],
                       value['caption'], items, tuple(value['included_indexes']),
                       tuple(ExcludedImage(**v) for v in value['excluded_images']),
                       datetime.fromisoformat(value['expires_at']))
        except Exception:
            raise PublicationError('INVALID_SAVED_PUBLICATION') from None


@dataclass(frozen=True, repr=False)
class SendClaim:
    plan: PreparedPublication
    token: UUID

    def __post_init__(self):
        require(type(self.plan) is PreparedPublication and isinstance(self.token, UUID))

    def authorization(self):
        """Identifiers echoed by the v1 publish response."""
        return dict(account_id=self.plan.account_id, container_id=self.plan.container_id,
                    plan_hash=self.plan.sha256, send_id=str(self.token))


V1_NOT_SENT_STATUS = {
    'SERVICE_UNAVAILABLE': 503,
    'ACCOUNT_MISMATCH': 409,
    'PUBLISH_IN_PROGRESS': 409,
    'CONTAINER_EXPIRED': 409,
    'CONTAINER_NOT_READY': 409,
    'META_REJECTED': 424,
    'META_UNAVAILABLE': 424,
}
V1_META_REJECTIONS = {
    'PUBLISH_LIMIT_REACHED': {(9, 2207042)},
    'PUBLISH_REJECTED': {(4, 2207051), (25, 2207050), (9007, 2207027), (-2, 2207020)},
}
PUBLISH_CONFIGURATION_ERROR = 'SNS_PUBLISH_CONFIGURATION_ERROR'
TERMINAL_PUBLICATION_ERRORS = ('not_sent', 'rejected')


@dataclass(frozen=True, repr=False)
class PublishReceipt:
    media_id: str | None
    account_id: str
    container_id: str
    send_id: UUID
    plan_hash: str
    outcome: str = 'published'
    media_publish_sent: bool = True
    error_code: str | None = None
    http_status: int | None = None
    meta_http_status: int | None = None
    meta_code: int | None = None
    meta_subcode: int | None = None

    def __post_init__(self):
        identifier(self.account_id)
        identifier(self.container_id)
        require(isinstance(self.send_id, UUID))
        digest(self.plan_hash)
        require(self.outcome in ('published','already_published','uncertain','not_sent','rejected'))
        require(type(self.media_publish_sent) is bool)
        if self.outcome == 'published':
            identifier(self.media_id)
            require(self.media_publish_sent and self.error_code is None)
        else:
            require(self.media_id is None)
        if self.outcome == 'not_sent':
            require(not self.media_publish_sent)
        if self.outcome in ('rejected','uncertain'):
            require(self.media_publish_sent)
        if self.outcome == 'already_published':
            require(not self.media_publish_sent and self.error_code is None)
        if self.outcome in ('not_sent','rejected'):
            require(type(self.error_code) is str and re.fullmatch('[A-Z][A-Z0-9_]{0,79}', self.error_code))
        elif self.outcome != 'already_published':
            require(self.error_code is None)
        self._validate_http_evidence()

    def _validate_http_evidence(self):
        if self.http_status is None:
            require(self.meta_http_status is None and self.meta_code is None and self.meta_subcode is None)
            return
        require(type(self.http_status) is int)
        require(self.meta_http_status is None or type(self.meta_http_status) is int
                and 100 <= self.meta_http_status <= 599)
        for value in (self.meta_code, self.meta_subcode):
            require(value is None or type(value) is int and -(2**31) <= value < 2**31)
        if self.outcome == 'not_sent':
            require(self.http_status == V1_NOT_SENT_STATUS.get(self.error_code))
        else:
            require(self.outcome == 'rejected' and self.http_status == 424 and self.meta_http_status == 400
                    and (self.meta_code, self.meta_subcode) in V1_META_REJECTIONS.get(self.error_code, ()))

    def check_claim(self, claim):
        self.__post_init__()
        require((self.account_id,self.container_id,self.send_id,self.plan_hash) ==
                (claim.plan.account_id,claim.plan.container_id,claim.token,claim.plan.sha256),
                'PUBLICATION_RESULT_BINDING_MISMATCH')

    def data(self):
        data = {**asdict(self), 'send_id': str(self.send_id)}
        # Preserve the byte representation and fingerprint of existing receipts.
        for name in ('http_status', 'meta_http_status', 'meta_code', 'meta_subcode'):
            if data[name] is None:
                del data[name]
        return data


@dataclass(frozen=True, repr=False)
class RemotePublication:
    status: str
    account_id: str
    container_id: str

    def __post_init__(self):
        require(self.status in ('PUBLISHED', 'FINISHED', 'IN_PROGRESS', 'ERROR', 'EXPIRED'),
                'INVALID_PUBLICATION_RESULT')
        identifier(self.account_id)
        identifier(self.container_id)


class PreparedPublisher(Protocol):
    """Future LLM adapter: publish ONLY this saved account/container; never prepare again."""
    async def publish(self, claim: SendClaim) -> PublishReceipt: ...
    async def lookup(self, plan: PreparedPublication) -> RemotePublication: ...


class PublicationService:
    def __init__(self, repository, publisher: PreparedPublisher, *, timeout_seconds,
                 allowed_accounts, rejection_validator=None):
        require(type(timeout_seconds) in (int, float) and math.isfinite(timeout_seconds)
                and 0 < timeout_seconds <= 180, 'INVALID_PUBLICATION_CONFIGURATION')
        self.repository, self.publisher, self.timeout_seconds = repository, publisher, timeout_seconds
        require(type(allowed_accounts) is tuple and 1<=len(allowed_accounts)<=10
                and len(set(allowed_accounts))==len(allowed_accounts),'INVALID_PUBLICATION_CONFIGURATION')
        for account in allowed_accounts:identifier(account)
        self.allowed_accounts=frozenset(allowed_accounts)
        require(rejection_validator is None or callable(rejection_validator), 'INVALID_PUBLICATION_CONFIGURATION')
        self.rejection_validator = rejection_validator

    async def prepare(self, plan):
        require(type(plan) is PreparedPublication)
        plan.__post_init__()
        require(plan.account_id in self.allowed_accounts,'PUBLICATION_ACCOUNT_FORBIDDEN')
        return await self.repository.save(plan)

    async def _uncertain(self, claim):
        try:
            await self.repository.uncertain(claim)
        except Exception:
            pass  # Committed sending intent itself already prevents any resend.

    async def send(self, request_id):
        claim = await self.repository.claim(request_id,allowed_accounts=self.allowed_accounts)  # COMMIT before external I/O.
        if claim is None:
            return await self.repository.get(request_id)
        try:
            require(claim.plan.account_id in self.allowed_accounts,'PUBLICATION_ACCOUNT_FORBIDDEN')
            remaining = (claim.plan.expires_at - datetime.now(timezone.utc)).total_seconds()
            require(remaining > 0, 'PUBLICATION_EXPIRED')
            async with asyncio.timeout(min(self.timeout_seconds, remaining)):
                receipt = await self.publisher.publish(claim)
            require(type(receipt) is PublishReceipt, 'INVALID_PUBLICATION_RESULT')
            receipt.check_claim(claim)
            if receipt.outcome == 'rejected' and (receipt.http_status is None or self.rejection_validator is not None):
                # A non-v1 publisher still needs the caller's reviewed validator.
                require(self.rejection_validator is not None, 'UNVERIFIED_PUBLICATION_REJECTION')
                checked=self.rejection_validator(receipt)
                if asyncio.iscoroutine(checked):
                    checked.close()
                require(checked is True, 'UNVERIFIED_PUBLICATION_REJECTION')
            await self.repository.record_result(claim, receipt)
            # Repository atomically records evidence and the matching request
            # state. There must be no second success-state transaction here.
        except asyncio.CancelledError:
            await self._uncertain(claim)
            raise
        except PublicationError as error:
            await self._uncertain(claim)
            if error.code == PUBLISH_CONFIGURATION_ERROR:
                raise PublicationError(PUBLISH_CONFIGURATION_ERROR) from None
            raise PublicationError('PUBLICATION_RESULT_UNKNOWN') from None
        except Exception:
            await self._uncertain(claim)
            raise PublicationError('PUBLICATION_RESULT_UNKNOWN') from None
        return await self.repository.get(request_id)

    async def reconcile(self, request_id):
        saved = await self.repository.get(request_id)
        state = saved['state']
        if state in ('sending', 'unknown', 'published_id_unknown', *TERMINAL_PUBLICATION_ERRORS):
            if await self.repository.recover(request_id):
                return await self.repository.get(request_id)
            if state in TERMINAL_PUBLICATION_ERRORS:
                # Recovery may have found conflicting evidence committed by an earlier writer.
                saved = await self.repository.get(request_id)
        if saved['state'] not in ('sending', 'unknown'):
            return saved
        plan = PreparedPublication.from_data(saved['plan'])
        require(plan.account_id in self.allowed_accounts,'PUBLICATION_ACCOUNT_FORBIDDEN')
        try:
            async with asyncio.timeout(self.timeout_seconds):
                result = await self.publisher.lookup(plan)  # Same account/container, read-only operation.
            require(type(result) is RemotePublication, 'INVALID_PUBLICATION_RESULT')
            result.__post_init__()
            require((result.account_id,result.container_id)==(plan.account_id,plan.container_id),
                    'PUBLICATION_RESULT_BINDING_MISMATCH')
            await self.repository.reconcile(request_id, plan.sha256, result.status)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise PublicationError('PUBLICATION_RECONCILIATION_UNAVAILABLE') from None
        return await self.repository.get(request_id)
