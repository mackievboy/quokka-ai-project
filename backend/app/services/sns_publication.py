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

    def __post_init__(self):
        require(type(self.index) is int and 0 <= self.index < 10)
        # Existing #72 labels, consumed only as an internal candidate.
        require(self.reason in ('image_rejected', 'container_error', 'container_wait_timeout'))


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
                    excluded_images=[asdict(v) for v in self.excluded_images],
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


@dataclass(frozen=True, repr=False)
class PublishReceipt:
    media_id: str

    def __post_init__(self):
        identifier(self.media_id)


@dataclass(frozen=True, repr=False)
class RemotePublication:
    status: str

    def __post_init__(self):
        require(self.status in ('PUBLISHED', 'FINISHED', 'IN_PROGRESS', 'ERROR', 'EXPIRED'),
                'INVALID_PUBLICATION_RESULT')


class PreparedPublisher(Protocol):
    """Future LLM adapter: publish ONLY this saved account/container; never prepare again."""
    async def publish(self, plan: PreparedPublication) -> PublishReceipt: ...
    async def lookup(self, plan: PreparedPublication) -> RemotePublication: ...


class PublicationService:
    def __init__(self, repository, publisher: PreparedPublisher, *, timeout_seconds):
        require(type(timeout_seconds) in (int, float) and math.isfinite(timeout_seconds)
                and 0 < timeout_seconds <= 120, 'INVALID_PUBLICATION_CONFIGURATION')
        self.repository, self.publisher, self.timeout_seconds = repository, publisher, timeout_seconds

    async def prepare(self, plan):
        require(type(plan) is PreparedPublication)
        plan.__post_init__()
        return await self.repository.save(plan)

    async def _uncertain(self, claim):
        try:
            await self.repository.uncertain(claim)
        except Exception:
            pass  # Committed sending intent itself already prevents any resend.

    async def send(self, request_id):
        claim = await self.repository.claim(request_id)  # COMMIT before external I/O.
        if claim is None:
            return await self.repository.get(request_id)
        try:
            remaining = (claim.plan.expires_at - datetime.now(timezone.utc)).total_seconds()
            require(remaining > 0, 'PUBLICATION_EXPIRED')
            async with asyncio.timeout(min(self.timeout_seconds, remaining)):
                receipt = await self.publisher.publish(claim.plan)
            require(type(receipt) is PublishReceipt, 'INVALID_PUBLICATION_RESULT')
            receipt.__post_init__()
            await self.repository.complete(claim, receipt.media_id)
        except asyncio.CancelledError:
            await self._uncertain(claim)
            raise
        except Exception:
            await self._uncertain(claim)
            raise PublicationError('PUBLICATION_RESULT_UNKNOWN') from None
        return await self.repository.get(request_id)

    async def reconcile(self, request_id):
        saved = await self.repository.get(request_id)
        if saved['state'] not in ('sending', 'unknown'):
            return saved
        plan = PreparedPublication.from_data(saved['plan'])
        try:
            async with asyncio.timeout(self.timeout_seconds):
                result = await self.publisher.lookup(plan)  # Same account/container, GET only.
            require(type(result) is RemotePublication, 'INVALID_PUBLICATION_RESULT')
            result.__post_init__()
            await self.repository.reconcile(request_id, plan.sha256, result.status)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise PublicationError('PUBLICATION_RECONCILIATION_UNAVAILABLE') from None
        return await self.repository.get(request_id)
