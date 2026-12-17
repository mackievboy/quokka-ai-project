"""Admission-to-execution coordinator with fail-closed idempotency boundaries.

Bridges accepted `public.ad_jobs` rows to `V6ExecutionRepository.enqueue()`
without inventing unapproved upload tables or temporary SQL migrations.

Concurrency & idempotency contract (do NOT treat a post-commit SELECT FOR UPDATE
as an active lock):
Live SQL providers MUST implement at least one of:
  1. `durable_lease`: persist `(claim_token, claimed_by, lease_until)` before
     returning a claim and enforce `claim_token` on release.
  2. `same_transaction`: perform candidate selection, reservation, and enqueue
     inside one DB transaction boundary.
  3. `idempotent_contention`: tolerate concurrent discovery of the same
     `(job_id, revision)` via atomic idempotent `(job_id, revision)` cost
     reservation + deterministic `request_key` + full existing-registration
     verification on `REVISION_CONFLICT`.

Default providers are disabled and fail closed with zero DB/external calls.
"""
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import logging
import re
from typing import Literal, Protocol
from uuid import UUID, uuid4, uuid5

from app.schemas.ad_jobs import JobView
from app.services.ad_execution import (
    Budgets,
    EnginePin,
    ExecutionError,
    WorkflowPlan,
    digest,
    positive,
    snapshot_hash,
    validate_featured_description,
)
from app.services.source_assets import CompletedJobSource, prepare_job_input

LOGGER = logging.getLogger(__name__)

# Fixed namespace for deterministic per-(job_id, revision) enqueue & cost-reservation keys.
ADMISSION_REQUEST_NAMESPACE = UUID('6b54c2dc-2d2d-4c8f-9e42-4c1a8d5f72e1')

AssetUploadStatus = Literal['pending_upload', 'pending', 'ready', 'completed', 'failed', 'revoked']
READY_UPLOAD_STATUSES = frozenset({'ready', 'completed'})
ClaimMode = Literal['durable_lease', 'same_transaction', 'idempotent_contention']
ALLOWED_SOURCE_CONTENT_TYPES = frozenset({'image/jpeg'})
MAX_SOURCE_ASSET_BYTES = 10 * 1024 * 1024
_SAFE_LABEL_RE = re.compile(r'^[A-Za-z0-9._:-]{1,128}$')

# Exact fields aligned with PR #115 (owner_ad_job_sources + owner_source_assets) and remaining permit/policy contracts.
LIVE_SQL_HOOKUP_FIELDS: Mapping[str, tuple[str, ...]] = {
    'public.ad_jobs': (
        'id',
        'store_id',
        'created_by',
        'input_snapshot',
        'state',
        'version',
    ),
    'public.owner_ad_job_sources': (
        'job_id',
        'store_id',
        'source_asset_id',
        'created_by',
        'store_intro',
        'featured_description',
        'created_at',
    ),
    'public.owner_source_assets': (
        'id',
        'store_id',
        'object_key',
        'content_type',
        'byte_length',
        'sha256',
        'width',
        'height',
        'stored_at',
        'revoked_at',
        'state',
    ),
    'ad_execution.heads': (
        'job_id',
        'current_revision',
    ),
    'ad_execution.runs_and_workflows': (
        'job_id',
        'revision',
        'store_id',
        'request_key',
        'request_hash',
        'source_asset_id',
        'source_sha256',
        'total_seconds',
        'generation_seconds',
        'storage_seconds',
        'max_attempts',
        'image_job_id',
        'engine_version',
        'engine_package_sha256',
        'brief_seconds',
        'image_submit_seconds',
        'post_seconds',
        'prepared_input',
    ),
    'cost_reservation_policy_store_tbd': (
        'job_id',
        'revision',
        'approved',
        'cost_reservation_ref',
        'reservation_key',
        'valid_from',
        'expires_at',
        'max_executions',
        'used_executions',
        'budgets',
        'plan',
    ),
    'image_permit_and_factory_tbd': (
        'image_scope',
        'image_runtime_sha256',
        'image_approval_permit_ref',
        'image_approval_expires_at',
        'source_r2_read_credentials_issuer',
        'result_r2_write_credentials_issuer',
        'llm_service_token_provider',
        'image_service_token_provider',
        'current_input_reader_dsn',
    ),
}


def registration_request_key(job_id: UUID, revision: int) -> UUID:
    """Derive a deterministic idempotency UUID for a (job_id, revision) registration."""
    if not isinstance(job_id, UUID):
        raise ExecutionError('INVALID_EXECUTION_INPUT')
    positive(revision, 2147483647)
    return uuid5(ADMISSION_REQUEST_NAMESPACE, f'{job_id}:{revision}')


def registration_fingerprint(
    source_asset_id: UUID,
    source_sha256: str,
    budgets: Budgets,
    plan: WorkflowPlan,
    *,
    expected_revision: int = 0,
    image_job_id: UUID | None = None,
    llm_format: str = 'v6z6',
    featured_description: str | None = None,
    store_intro: str | None = None,
) -> str:
    """Compute the canonical registration fingerprint matching ad_execution_sql.enqueue()."""
    if not isinstance(source_asset_id, UUID) or type(budgets) is not Budgets or type(plan) is not WorkflowPlan:
        raise ExecutionError('INVALID_EXECUTION_INPUT')
    if type(expected_revision) is not int or not 0 <= expected_revision < 2147483647:
        raise ExecutionError('INVALID_EXECUTION_INPUT')
    digest(source_sha256)
    validate_featured_description(featured_description)
    if store_intro is not None and (type(store_intro) is not str or not store_intro.strip() or len(store_intro) > 50):
        raise ExecutionError('AD_INPUT_REJECTED', ('store.intro',))
    request = {
        'source_asset_id': str(source_asset_id),
        'source_sha256': source_sha256,
        'budgets': asdict(budgets),
        'plan': asdict(plan),
        'expected_revision': expected_revision,
    }
    if image_job_id is not None:
        if not isinstance(image_job_id, UUID):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        request['image_job_id'] = str(image_job_id)
    if llm_format != 'legacy':
        request['llm_format'] = llm_format
    if featured_description is not None:
        request['featured_description'] = featured_description
    if store_intro is not None:
        request['store_intro'] = store_intro
    return snapshot_hash(request)


def _require_aware_utc(value: datetime, code: str = 'INVALID_EXECUTION_INPUT') -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ExecutionError(code)
    return value.astimezone(timezone.utc)


def _require_safe_label(value: str, code: str = 'INVALID_EXECUTION_INPUT') -> str:
    if type(value) is not str or _SAFE_LABEL_RE.fullmatch(value) is None:
        raise ExecutionError(code)
    return value


@dataclass(frozen=True, repr=False)
class AdmissionSourceAsset:
    """Metadata for an owner-uploaded source asset bound to an accepted ad job."""

    asset_id: UUID
    store_id: UUID
    purpose: str
    upload_status: AssetUploadStatus
    content_type: str
    source_sha256: str | None
    byte_length: int
    stored_at: datetime | None = None
    revoked_at: datetime | None = None
    deleted_at: datetime | None = None

    def is_ready_for_ad(self, expected_store_id: UUID) -> bool:
        if (
            not isinstance(self.asset_id, UUID)
            or not isinstance(self.store_id, UUID)
            or self.store_id != expected_store_id
            or self.purpose != 'ad_source'
            or self.upload_status not in READY_UPLOAD_STATUSES
            or self.content_type not in ALLOWED_SOURCE_CONTENT_TYPES
            or type(self.byte_length) is not int
            or not 0 < self.byte_length <= MAX_SOURCE_ASSET_BYTES
            or self.stored_at is None
            or not isinstance(self.stored_at, datetime)
            or self.stored_at.tzinfo is None
            or self.revoked_at is not None
            or self.deleted_at is not None
        ):
            return False
        try:
            digest(self.source_sha256)
        except ExecutionError:
            return False
        return True


@dataclass(frozen=True, repr=False)
class AcceptedAdJobCandidate:
    """Accepted job candidate eligible for admission-to-execution evaluation."""

    job_id: UUID
    store_id: UUID
    state: str
    expected_revision: int = 0
    source_asset: AdmissionSourceAsset | None = None
    featured_description: str | None = None
    store_intro: str | None = None
    image_job_id: UUID | None = None
    job_view: JobView | None = None
    completed_source: CompletedJobSource | None = None

    def __post_init__(self):
        if not isinstance(self.job_id, UUID) or not isinstance(self.store_id, UUID):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(self.state) is not str:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(self.expected_revision) is not int or not 0 <= self.expected_revision < 2147483647:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if self.image_job_id is not None and not isinstance(self.image_job_id, UUID):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if self.job_view is not None and type(self.job_view) is not JobView:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if self.completed_source is not None and type(self.completed_source) is not CompletedJobSource:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if self.completed_source is None:
            validate_featured_description(self.featured_description)

    @property
    def target_revision(self) -> int:
        return self.expected_revision + 1


@dataclass(frozen=True, repr=False)
class AdmissionClaim:
    """Candidate lease or contention handle returned by AdmissionSourceProvider.

    `durable_lease` requires a non-null `lease_until` persisted in DB alongside
    `claim_token` so coordination does not rely on a released DB row lock.
    `idempotent_contention` explicitly indicates no exclusive lock is held;
    safety then depends on atomic `(job_id, revision)` cost reservation and
    deterministic enqueue + full fingerprint verification.
    """

    candidate: AcceptedAdJobCandidate
    claim_token: UUID = field(default_factory=uuid4)
    claimed_by: str = 'ad-auto-worker'
    claim_mode: ClaimMode = 'idempotent_contention'
    lease_until: datetime | None = None

    def __post_init__(self):
        if type(self.candidate) is not AcceptedAdJobCandidate or not isinstance(self.claim_token, UUID):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        _require_safe_label(self.claimed_by)
        if self.claim_mode not in ('durable_lease', 'same_transaction', 'idempotent_contention'):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if self.claim_mode == 'durable_lease':
            if self.lease_until is None:
                raise ExecutionError('INVALID_EXECUTION_INPUT')
            _require_aware_utc(self.lease_until)
        elif self.lease_until is not None:
            _require_aware_utc(self.lease_until)

    def is_lease_valid(self, now: datetime) -> bool:
        if self.claim_mode != 'durable_lease':
            return True
        assert self.lease_until is not None
        return _require_aware_utc(now) < _require_aware_utc(self.lease_until)


@dataclass(frozen=True, repr=False)
class ExecutionPolicyGrant:
    """Atomic, idempotent per-(job_id, revision) approval and cost reservation grant."""

    approved: bool
    cost_reservation_ref: str
    valid_from: datetime
    expires_at: datetime
    max_executions: int
    used_executions: int
    budgets: Budgets
    plan: WorkflowPlan
    job_id: UUID | None = None
    revision: int | None = None
    reservation_replayed: bool = False

    def __post_init__(self):
        if type(self.approved) is not bool or type(self.reservation_replayed) is not bool:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        _require_safe_label(self.cost_reservation_ref, 'INVALID_EXECUTION_POLICY')
        valid_from = _require_aware_utc(self.valid_from, 'INVALID_EXECUTION_POLICY')
        expires_at = _require_aware_utc(self.expires_at, 'INVALID_EXECUTION_POLICY')
        if valid_from >= expires_at:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        if type(self.max_executions) is not int or self.max_executions < 1:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        if type(self.used_executions) is not int or self.used_executions < 0:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        if type(self.budgets) is not Budgets or type(self.plan) is not WorkflowPlan:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        if self.job_id is not None and not isinstance(self.job_id, UUID):
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        if self.revision is not None:
            positive(self.revision, 2147483647)

    def matches_reservation(self, candidate: AcceptedAdJobCandidate, target_revision: int, now: datetime) -> bool:
        current = _require_aware_utc(now, 'INVALID_EXECUTION_POLICY')
        valid_from = _require_aware_utc(self.valid_from, 'INVALID_EXECUTION_POLICY')
        expires_at = _require_aware_utc(self.expires_at, 'INVALID_EXECUTION_POLICY')
        if self.job_id is not None and self.job_id != candidate.job_id:
            return False
        if self.revision is not None and self.revision != target_revision:
            return False
        # After atomic reservation (used_executions incremented for this reservation),
        # used_executions may equal max_executions; exceeding max_executions is always invalid.
        return (
            self.approved is True
            and valid_from <= current < expires_at
            and self.used_executions <= self.max_executions
        )


@dataclass(frozen=True, repr=False)
class ExistingRegistrationRecord:
    """Persisted registration metadata used to verify REVISION_CONFLICT replay vs conflict."""

    job_id: UUID
    store_id: UUID
    revision: int
    source_asset_id: UUID
    source_sha256: str
    engine: EnginePin
    budgets: Budgets
    plan: WorkflowPlan
    request_key: UUID
    request_hash: str
    featured_description: str | None = None
    store_intro: str | None = None
    image_job_id: UUID | None = None

    def __post_init__(self):
        for identifier in (self.job_id, self.store_id, self.source_asset_id, self.request_key):
            if not isinstance(identifier, UUID):
                raise ExecutionError('INVALID_EXECUTION_INPUT')
        positive(self.revision, 2147483647)
        digest(self.source_sha256)
        digest(self.request_hash)
        if type(self.engine) is not EnginePin or type(self.budgets) is not Budgets or type(self.plan) is not WorkflowPlan:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if self.image_job_id is not None and not isinstance(self.image_job_id, UUID):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        validate_featured_description(self.featured_description)
        if self.store_intro is not None and (type(self.store_intro) is not str or not self.store_intro.strip() or len(self.store_intro) > 50):
            raise ExecutionError('AD_INPUT_REJECTED', ('store.intro',))

    def matches_registration(
        self,
        *,
        job_id: UUID,
        store_id: UUID,
        revision: int,
        source_asset_id: UUID,
        source_sha256: str,
        budgets: Budgets,
        plan: WorkflowPlan,
        request_key: UUID,
        request_hash: str,
        featured_description: str | None = None,
        store_intro: str | None = None,
        image_job_id: UUID | None = None,
    ) -> bool:
        if (
            self.job_id != job_id
            or self.store_id != store_id
            or self.revision != revision
            or self.source_asset_id != source_asset_id
            or self.source_sha256 != source_sha256
            or self.engine != plan.engine
            or self.budgets != budgets
            or self.plan != plan
            or self.request_key != request_key
            or self.request_hash != request_hash
            or self.featured_description != featured_description
            or self.store_intro != store_intro
        ):
            return False
        if image_job_id is not None and self.image_job_id != image_job_id:
            return False
        return True


class AdmissionSourceProvider(Protocol):
    """Supplies candidate claims backed by durable lease or explicit idempotent contention."""

    async def claim_accepted_batch(self, worker_id: str, limit: int) -> Sequence[AdmissionClaim]: ...

    async def release_claim(self, claim: AdmissionClaim, *, outcome: str) -> None: ...


class ExecutionPolicyProvider(Protocol):
    """Atomically reserves execution/cost quota idempotently per (job_id, revision).

    Concurrent workers checking `used_executions < max_executions` and incrementing
    `used_executions` MUST perform check+decrement atomically in the backing store
    keyed by `(job_id, revision)` so the same pair reserves at most once and
    concurrent distinct jobs never exceed `max_executions`.
    """

    async def reserve_execution(
        self,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        *,
        reservation_key: UUID,
        now: datetime,
    ) -> ExecutionPolicyGrant | None: ...

    async def release_reservation(
        self,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        cost_reservation_ref: str,
        *,
        reason: str,
    ) -> None: ...


class RegistrationInspector(Protocol):
    """Reads persisted registration fields to distinguish exact replay from conflict."""

    async def get_registration(
        self, job_id: UUID, revision: int
    ) -> ExistingRegistrationRecord | None: ...


class ExecutionEnqueueTarget(Protocol):
    """Target matching V6ExecutionRepository.enqueue()."""

    async def enqueue(
        self,
        store_id: UUID,
        job_id: UUID,
        source_asset_id: UUID,
        source_sha256: str,
        budgets: Budgets,
        request_key: UUID,
        *,
        plan: WorkflowPlan,
        expected_revision: int = 0,
        image_job_id: UUID | None = None,
        featured_description: str | None = None,
        store_intro: str | None = None,
    ) -> int: ...


class DisabledAdmissionSourceProvider:
    """Default fail-closed source provider; performs zero DB or external calls."""

    async def claim_accepted_batch(self, worker_id: str, limit: int) -> tuple[AdmissionClaim, ...]:
        return ()

    async def release_claim(self, claim: AdmissionClaim, *, outcome: str) -> None:
        return None


class DisabledExecutionPolicyProvider:
    """Default fail-closed cost/approval reservation provider; blocks all registrations."""

    async def reserve_execution(
        self,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        *,
        reservation_key: UUID,
        now: datetime,
    ) -> ExecutionPolicyGrant | None:
        return None

    async def release_reservation(
        self,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        cost_reservation_ref: str,
        *,
        reason: str,
    ) -> None:
        return None


@dataclass(frozen=True, repr=False)
class CoordinatorConfig:
    """Bounded configuration for admission-to-execution registration. Disabled by default."""

    enabled: bool = False
    max_register_per_tick: int = 1
    worker_id: str = 'ad-auto-worker'
    llm_format: Literal['v6z6', 'legacy'] = 'v6z6'

    def __post_init__(self):
        if type(self.enabled) is not bool:
            raise ExecutionError('INVALID_COORDINATOR_CONFIG')
        positive(self.max_register_per_tick, 10)
        _require_safe_label(self.worker_id, 'INVALID_COORDINATOR_CONFIG')
        if self.llm_format not in ('v6z6', 'legacy'):
            raise ExecutionError('INVALID_COORDINATOR_CONFIG')


@dataclass(frozen=True, repr=False)
class RegistrationOutcome:
    job_id: UUID
    revision: int
    outcome: Literal[
        'registered',
        'already_registered',
        'conflict',
        'skipped_state',
        'skipped_lease_expired',
        'skipped_asset_not_ready',
        'skipped_policy',
        'deferred_queue_full',
        'rejected',
    ]
    reason_code: str | None = None
    cost_reservation_ref: str | None = None


@dataclass(frozen=True, repr=False)
class CoordinatorTickResult:
    disabled: bool = False
    claimed: int = 0
    registered: int = 0
    already_registered: int = 0
    conflicts: int = 0
    skipped: int = 0
    deferred: int = 0
    rejected: int = 0
    outcomes: tuple[RegistrationOutcome, ...] = ()


class AdmissionCoordinator:
    """Coordinates accepted ad jobs into V6ExecutionRepository.enqueue() safely."""

    def __init__(
        self,
        enqueue_target: ExecutionEnqueueTarget,
        *,
        source_provider: AdmissionSourceProvider | None = None,
        policy_provider: ExecutionPolicyProvider | None = None,
        registration_inspector: RegistrationInspector | None = None,
        config: CoordinatorConfig | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.enqueue_target = enqueue_target
        self.source_provider = source_provider or DisabledAdmissionSourceProvider()
        self.policy_provider = policy_provider or DisabledExecutionPolicyProvider()
        self.registration_inspector = registration_inspector
        self.config = config or CoordinatorConfig()
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _inspector(self) -> RegistrationInspector | None:
        if self.registration_inspector is not None:
            return self.registration_inspector
        if callable(getattr(self.enqueue_target, 'get_registration', None)):
            return self.enqueue_target  # type: ignore[return-value]
        return None

    async def register_pending(self, *, now: datetime | None = None) -> CoordinatorTickResult:
        if not self.config.enabled:
            return CoordinatorTickResult(disabled=True)

        current_time = _require_aware_utc(now if now is not None else self.clock())
        claims = tuple(
            await self.source_provider.claim_accepted_batch(
                self.config.worker_id,
                self.config.max_register_per_tick,
            )
        )[: self.config.max_register_per_tick]

        if not claims:
            return CoordinatorTickResult()

        outcomes: list[RegistrationOutcome] = []
        registered = already_registered = conflicts = skipped = deferred = rejected = 0
        stop_batch = False

        for claim in claims:
            if stop_batch:
                await self.source_provider.release_claim(claim, outcome='deferred_queue_full')
                continue
            outcome = await self._process_claim(claim, current_time)
            outcomes.append(outcome)
            if outcome.outcome == 'registered':
                registered += 1
            elif outcome.outcome == 'already_registered':
                already_registered += 1
            elif outcome.outcome == 'conflict':
                conflicts += 1
            elif outcome.outcome in (
                'skipped_state',
                'skipped_lease_expired',
                'skipped_asset_not_ready',
                'skipped_policy',
            ):
                skipped += 1
            elif outcome.outcome == 'deferred_queue_full':
                deferred += 1
                stop_batch = True
            else:
                rejected += 1

        return CoordinatorTickResult(
            disabled=False,
            claimed=len(claims),
            registered=registered,
            already_registered=already_registered,
            conflicts=conflicts,
            skipped=skipped,
            deferred=deferred,
            rejected=rejected,
            outcomes=tuple(outcomes),
        )

    async def _release_reservation_safely(
        self,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        grant: ExecutionPolicyGrant,
        *,
        reason: str,
    ) -> None:
        if grant.reservation_replayed:
            return
        releaser = getattr(self.policy_provider, 'release_reservation', None)
        if callable(releaser):
            await releaser(candidate, target_revision, grant.cost_reservation_ref, reason=reason)

    async def _verify_conflict_is_exact_replay(
        self,
        *,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        asset: AdmissionSourceAsset,
        grant: ExecutionPolicyGrant,
        request_key: UUID,
        expected_hash: str,
    ) -> bool:
        inspector = self._inspector()
        if inspector is None:
            return False
        existing = await inspector.get_registration(candidate.job_id, target_revision)
        if type(existing) is not ExistingRegistrationRecord:
            return False
        return existing.matches_registration(
            job_id=candidate.job_id,
            store_id=candidate.store_id,
            revision=target_revision,
            source_asset_id=asset.asset_id,
            source_sha256=asset.source_sha256 or '',
            budgets=grant.budgets,
            plan=grant.plan,
            request_key=request_key,
            request_hash=expected_hash,
            featured_description=candidate.featured_description,
            store_intro=candidate.store_intro,
            image_job_id=candidate.image_job_id,
        )

    async def _process_claim(
        self, claim: AdmissionClaim, now: datetime
    ) -> RegistrationOutcome:
        if type(claim) is not AdmissionClaim:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        candidate = claim.candidate
        target_revision = candidate.target_revision
        outcome_name: str = 'rejected'
        try:
            if not claim.is_lease_valid(now):
                outcome_name = 'skipped_lease_expired'
                return RegistrationOutcome(
                    candidate.job_id,
                    target_revision,
                    'skipped_lease_expired',
                    'ADMISSION_CLAIM_EXPIRED',
                )

            if candidate.state != 'accepted':
                outcome_name = 'skipped_state'
                return RegistrationOutcome(
                    candidate.job_id, target_revision, 'skipped_state', 'JOB_NOT_ACCEPTED'
                )

            asset = candidate.source_asset
            if asset is None or not asset.is_ready_for_ad(candidate.store_id):
                outcome_name = 'skipped_asset_not_ready'
                return RegistrationOutcome(
                    candidate.job_id,
                    target_revision,
                    'skipped_asset_not_ready',
                    'SOURCE_ASSET_NOT_READY',
                )

            effective_featured = candidate.featured_description
            effective_intro = candidate.store_intro
            if candidate.completed_source is not None:
                source = candidate.completed_source
                if (
                    source.job_id != candidate.job_id
                    or source.store_id != candidate.store_id
                    or source.source_asset_id != asset.asset_id
                    or source.source_sha256 != asset.source_sha256
                ):
                    outcome_name = 'rejected'
                    return RegistrationOutcome(
                        candidate.job_id,
                        target_revision,
                        'rejected',
                        'SOURCE_BINDING_REJECTED',
                    )
                if candidate.job_view is None:
                    outcome_name = 'rejected'
                    return RegistrationOutcome(
                        candidate.job_id,
                        target_revision,
                        'rejected',
                        'SOURCE_BINDING_REJECTED',
                    )
                try:
                    # Validate losslessly through PR #115's prepare_job_input before reserving cost.
                    prepare_job_input(candidate.job_view, source)
                except ExecutionError as error:
                    outcome_name = 'rejected'
                    LOGGER.warning(
                        'Auto-coordinator rejected candidate input: code=%s job_id=%s revision=%s',
                        error.code,
                        candidate.job_id,
                        target_revision,
                    )
                    return RegistrationOutcome(
                        candidate.job_id,
                        target_revision,
                        'rejected',
                        error.code,
                    )
                effective_featured = source.featured_description
                effective_intro = source.store_intro

            request_key = registration_request_key(candidate.job_id, target_revision)
            grant = await self.policy_provider.reserve_execution(
                candidate,
                target_revision,
                reservation_key=request_key,
                now=now,
            )
            if type(grant) is not ExecutionPolicyGrant or not grant.matches_reservation(
                candidate, target_revision, now
            ):
                outcome_name = 'skipped_policy'
                return RegistrationOutcome(
                    candidate.job_id,
                    target_revision,
                    'skipped_policy',
                    'EXECUTION_POLICY_DENIED',
                )

            expected_hash = registration_fingerprint(
                asset.asset_id,
                asset.source_sha256,
                grant.budgets,
                grant.plan,
                expected_revision=candidate.expected_revision,
                image_job_id=candidate.image_job_id,
                llm_format=self.config.llm_format,
                featured_description=effective_featured,
                store_intro=effective_intro,
            )
            enqueue_kwargs = dict(
                plan=grant.plan,
                expected_revision=candidate.expected_revision,
                image_job_id=candidate.image_job_id,
                featured_description=effective_featured,
            )
            if effective_intro is not None:
                enqueue_kwargs['store_intro'] = effective_intro
            try:
                enqueued_revision = await self.enqueue_target.enqueue(
                    candidate.store_id,
                    candidate.job_id,
                    asset.asset_id,
                    asset.source_sha256,
                    grant.budgets,
                    request_key,
                    **enqueue_kwargs,
                )
            except ExecutionError as error:
                if error.code == 'REVISION_CONFLICT':
                    if await self._verify_conflict_is_exact_replay(
                        candidate=candidate,
                        target_revision=target_revision,
                        asset=asset,
                        grant=grant,
                        request_key=request_key,
                        expected_hash=expected_hash,
                    ):
                        outcome_name = 'already_registered'
                        LOGGER.info(
                            'Auto-coordinator verified idempotent replay: job_id=%s revision=%s',
                            candidate.job_id,
                            target_revision,
                        )
                        return RegistrationOutcome(
                            candidate.job_id,
                            target_revision,
                            'already_registered',
                            'VERIFIED_REPLAY',
                            grant.cost_reservation_ref,
                        )
                    await self._release_reservation_safely(
                        candidate, target_revision, grant, reason='REGISTRATION_CONFLICT'
                    )
                    outcome_name = 'conflict'
                    LOGGER.warning(
                        'Auto-coordinator preserved registration conflict: code=%s job_id=%s revision=%s',
                        error.code,
                        candidate.job_id,
                        target_revision,
                    )
                    return RegistrationOutcome(
                        candidate.job_id,
                        target_revision,
                        'conflict',
                        'REGISTRATION_CONFLICT',
                    )
                if error.code == 'IDEMPOTENCY_CONFLICT':
                    await self._release_reservation_safely(
                        candidate, target_revision, grant, reason='IDEMPOTENCY_CONFLICT'
                    )
                    outcome_name = 'conflict'
                    LOGGER.warning(
                        'Auto-coordinator preserved idempotency conflict: job_id=%s revision=%s',
                        candidate.job_id,
                        target_revision,
                    )
                    return RegistrationOutcome(
                        candidate.job_id,
                        target_revision,
                        'conflict',
                        error.code,
                    )
                if error.code == 'QUEUE_FULL':
                    await self._release_reservation_safely(
                        candidate, target_revision, grant, reason='QUEUE_FULL'
                    )
                    outcome_name = 'deferred_queue_full'
                    LOGGER.info(
                        'Auto-coordinator deferred registration: code=%s job_id=%s',
                        error.code,
                        candidate.job_id,
                    )
                    return RegistrationOutcome(
                        candidate.job_id,
                        target_revision,
                        'deferred_queue_full',
                        error.code,
                    )
                if error.code == 'EXECUTOR_UNAVAILABLE':
                    # Commit outcome is uncertain; never release the reservation blindly.
                    raise
                await self._release_reservation_safely(
                    candidate, target_revision, grant, reason=error.code
                )
                outcome_name = 'rejected'
                LOGGER.warning(
                    'Auto-coordinator rejected candidate: code=%s job_id=%s revision=%s',
                    error.code,
                    candidate.job_id,
                    target_revision,
                )
                return RegistrationOutcome(
                    candidate.job_id,
                    target_revision,
                    'rejected',
                    error.code,
                )

            if enqueued_revision != target_revision:
                outcome_name = 'conflict'
                return RegistrationOutcome(
                    candidate.job_id,
                    enqueued_revision,
                    'conflict',
                    'REVISION_MISMATCH',
                )

            outcome_name = 'registered'
            LOGGER.info(
                'Auto-coordinator registered execution: job_id=%s revision=%s',
                candidate.job_id,
                enqueued_revision,
            )
            return RegistrationOutcome(
                candidate.job_id,
                enqueued_revision,
                'registered',
                cost_reservation_ref=grant.cost_reservation_ref,
            )
        finally:
            await self.source_provider.release_claim(claim, outcome=outcome_name)
