"""Synthetic-only regression tests for AdmissionCoordinator, BoundWorkerSupervisor, and AutoWorkerRunner.

Exercises the real ExecutionWorker.run_once() state machine against stateful
in-memory fakes with zero real DB, LLM, Image, or R2 network calls.
"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import signal
import sys
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from uuid import UUID, uuid4

from app.schemas.ad_jobs import InputSnapshot, JobView
from app.services.ad_auto_coordinator import (
    AcceptedAdJobCandidate,
    AdmissionClaim,
    AdmissionCoordinator,
    AdmissionSourceAsset,
    CoordinatorConfig,
    DisabledAdmissionSourceProvider,
    DisabledExecutionPolicyProvider,
    ExecutionPolicyGrant,
    ExistingRegistrationRecord,
    LIVE_SQL_HOOKUP_FIELDS,
    registration_fingerprint,
    registration_request_key,
)
from app.services.ad_auto_sql import SQLAdmissionSourceProvider, SQLRegistrationInspector
from app.services.ad_auto_worker import (
    AutoWorkerConfig,
    AutoWorkerRunner,
    BindingPermit,
    BoundExecutionUnit,
    BoundWorkerSupervisor,
    DisabledBindingPermitProvider,
    DisabledBindingSelector,
    DisabledBoundWorkerFactory,
    DisabledExecutionPolicyGate,
    WindowedExecutionPolicyGate,
)
from app.services.ad_execution import (
    Artifact,
    Binding,
    Budgets,
    EnginePin,
    ExecutionError,
    Lease,
    Observation,
    RevisionBinding,
    StageLease,
    StageResult,
    WorkflowPlan,
    prepare_input,
    snapshot_hash,
)
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.pipeline import ExecutionWorker
from app.services.source_assets import CompletedJobSource, JobSourceReader, original_key, prepare_job_input
from app.core.management_database import SourceReaderDatabase

SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / 'scripts')
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
import run_ad_auto_worker  # noqa: E402


BASE_NOW = datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)
SOURCE_BYTES = b'\xff\xd8\xff\xe0synthetic-raw-jpeg-bytes\xff\xd9'
SOURCE_SHA = hashlib.sha256(SOURCE_BYTES).hexdigest()
ALT_SOURCE_SHA = hashlib.sha256(b'\xff\xd8\xff\xe0other-jpeg-bytes\xff\xd9').hexdigest()
SNS_FINAL_BYTES = b'\x89PNG\r\n\x1a\nsynthetic-sns-final'
SNS_FINAL_SHA = hashlib.sha256(SNS_FINAL_BYTES).hexdigest()
APP_THUMB_BYTES = b'\xff\xd8\xff\xe0synthetic-thumb-512\xff\xd9'
APP_THUMB_SHA = hashlib.sha256(APP_THUMB_BYTES).hexdigest()
LANDING_BYTES = b'\x89PNG\r\n\x1a\nsynthetic-landing-png'
LANDING_SHA = hashlib.sha256(LANDING_BYTES).hexdigest()
ENGINE = EnginePin('x051-v6z6-http-rc1', hashlib.sha256(b'synthetic-engine-pin').hexdigest())
ALT_ENGINE = EnginePin('x051-v6z6-http-rc2', hashlib.sha256(b'other-engine-pin').hexdigest())
BUDGETS = Budgets(total_seconds=600, generation_seconds=180, storage_seconds=60, max_attempts=1)
ALT_BUDGETS = Budgets(total_seconds=900, generation_seconds=240, storage_seconds=60, max_attempts=1)
PLAN = WorkflowPlan(engine=ENGINE, brief_seconds=60, image_submit_seconds=60, post_seconds=60)
ALT_PLAN = WorkflowPlan(engine=ENGINE, brief_seconds=90, image_submit_seconds=60, post_seconds=60)

BRIEF_RESPONSE = {
    'content': {
        'keep': ['메뉴 외형 유지'],
        'visual': ['따뜻한 조명'],
        'appeal': '바삭한 겨울 야식',
        'experience': {'when': ['퇴근길'], 'who': ['직장인'], 'feeling': ['따뜻함']},
        'mood': '따뜻한 겨울',
    },
    'issues': [],
}
POST_RESPONSE = {
    'content': {
        'image_read': {'lettering': ['예시 트럭'], 'scene': '겨울 야시장', 'message': '따뜻한 간식', 'fact_check': []},
        'instagram_caption': '예시 SNS 긴 게시글 본문입니다.',
        'landing_intro': '예시 랜딩 소개 문구입니다.',
        'hashtags': ['#예시푸드트럭'],
    },
    'issues': [],
}


def make_snapshot(store_id: UUID) -> dict:
    menu_id = str(uuid4())
    session_id = str(uuid4())
    return {
        'schema_version': 1,
        'store': {'id': str(store_id), 'name': '예시 푸드트럭', 'category_code': 'snack', 'category_name': '분식'},
        'menus': [{'id': menu_id, 'name': '예시 붕어빵', 'price': 3000, 'currency': 'KRW', 'is_sold_out': False}],
        'session': {
            'id': session_id,
            'start_at': '2026-12-17T09:00:00+09:00',
            'end_at': '2026-12-17T21:00:00+09:00',
            'region_code': 'seoul-seongdong',
            'place_name': '예시 공원 입구',
            'latitude': 37.5443,
            'longitude': 127.0374,
        },
        'featured_menu_id': menu_id,
        'mood': '따뜻한 겨울',
        'promotion': '방문 시 따뜻한 차 증정',
    }


def make_ready_asset(
    store_id: UUID,
    *,
    asset_id: UUID | None = None,
    status='ready',
    purpose='ad_source',
    content_type='image/jpeg',
    sha=SOURCE_SHA,
):
    return AdmissionSourceAsset(
        asset_id=asset_id or uuid4(),
        store_id=store_id,
        purpose=purpose,
        upload_status=status,
        content_type=content_type,
        source_sha256=sha,
        byte_length=len(SOURCE_BYTES),
        stored_at=BASE_NOW - timedelta(minutes=5) if status in ('ready', 'completed') else None,
        revoked_at=BASE_NOW - timedelta(minutes=1) if status == 'revoked' else None,
        deleted_at=None,
    )


def make_permit_for(
    binding: RevisionBinding,
    *,
    now: datetime = BASE_NOW,
    approved: bool = True,
    valid_from: datetime | None = None,
    expires_at: datetime | None = None,
    cost_ref: str = 'cost-resv-synthetic-0001',
    permit_ref: str = 'img-permit-synthetic-0001',
    max_executions: int = 1,
    used_executions: int = 1,
    override_binding: RevisionBinding | None = None,
    override_image_job_id: UUID | None = None,
    override_source_sha256: str | None = None,
    override_engine: EnginePin | None = None,
) -> BindingPermit:
    actual_binding = override_binding or binding
    return BindingPermit(
        binding=actual_binding,
        store_id=actual_binding.store_id,
        job_id=actual_binding.job_id,
        revision=actual_binding.revision,
        image_job_id=override_image_job_id or actual_binding.image_job_id,
        source_sha256=override_source_sha256 or actual_binding.source_sha256,
        engine=override_engine or actual_binding.engine,
        approved=approved,
        image_permit_ref=permit_ref,
        cost_reservation_ref=cost_ref,
        valid_from=valid_from or (now - timedelta(minutes=10)),
        expires_at=expires_at or (now + timedelta(hours=1)),
        max_executions=max_executions,
        used_executions=used_executions,
    )


class DurableLeaseAdmissionSource:
    """In-memory durable lease provider persisting (claim_token, claimed_by, lease_until)."""

    def __init__(
        self,
        candidates: list[AcceptedAdJobCandidate],
        *,
        clock=None,
        lease_seconds: int = 30,
        claim_delay: float = 0.0,
    ):
        self.candidates = list(candidates)
        self.clock = clock or (lambda: BASE_NOW)
        self.lease_seconds = lease_seconds
        self.claim_delay = claim_delay
        self._lock = asyncio.Lock()
        self._active_leases: dict[UUID, tuple[UUID, datetime]] = {}
        self._registered: set[UUID] = set()
        self.claim_history: list[tuple[str, UUID]] = []
        self.release_history: list[tuple[UUID, str]] = []

    async def claim_accepted_batch(self, worker_id: str, limit: int) -> tuple[AdmissionClaim, ...]:
        if self.claim_delay > 0:
            await asyncio.sleep(self.claim_delay)
        now = self.clock()
        async with self._lock:
            claimed: list[AdmissionClaim] = []
            for candidate in self.candidates:
                if len(claimed) >= limit:
                    break
                if candidate.job_id in self._registered:
                    continue
                existing = self._active_leases.get(candidate.job_id)
                if existing is not None and now < existing[1]:
                    continue
                token = uuid4()
                lease_until = now + timedelta(seconds=self.lease_seconds)
                self._active_leases[candidate.job_id] = (token, lease_until)
                self.claim_history.append((worker_id, candidate.job_id))
                claimed.append(
                    AdmissionClaim(
                        candidate=candidate,
                        claim_token=token,
                        claimed_by=worker_id,
                        claim_mode='durable_lease',
                        lease_until=lease_until,
                    )
                )
            return tuple(claimed)

    async def release_claim(self, claim: AdmissionClaim, *, outcome: str) -> None:
        async with self._lock:
            active = self._active_leases.get(claim.candidate.job_id)
            if active is not None and active[0] == claim.claim_token:
                del self._active_leases[claim.candidate.job_id]
            if outcome in ('registered', 'already_registered'):
                self._registered.add(claim.candidate.job_id)
            self.release_history.append((claim.candidate.job_id, outcome))


class ContentionAdmissionSource:
    """Stateless source returning the same candidates to concurrent workers (idempotent_contention)."""

    def __init__(self, candidates: list[AcceptedAdJobCandidate], *, delay: float = 0.0):
        self.candidates = list(candidates)
        self.delay = delay
        self.releases: list[tuple[UUID, str]] = []

    async def claim_accepted_batch(self, worker_id: str, limit: int) -> tuple[AdmissionClaim, ...]:
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        return tuple(
            AdmissionClaim(
                candidate=c,
                claimed_by=worker_id,
                claim_mode='idempotent_contention',
            )
            for c in self.candidates[:limit]
        )

    async def release_claim(self, claim: AdmissionClaim, *, outcome: str) -> None:
        self.releases.append((claim.candidate.job_id, outcome))


class AtomicCostReservationPolicyProvider:
    """Atomic, idempotent per-(job_id, revision) cost reservation store."""

    def __init__(
        self,
        *,
        approved: bool = True,
        valid_from: datetime | None = None,
        expires_at: datetime | None = None,
        max_executions: int = 10,
        used_executions: int = 0,
        budgets: Budgets = BUDGETS,
        plan: WorkflowPlan = PLAN,
        return_none: bool = False,
        reserve_delay: float = 0.0,
    ):
        self.approved = approved
        self.valid_from = valid_from or (BASE_NOW - timedelta(minutes=10))
        self.expires_at = expires_at or (BASE_NOW + timedelta(hours=1))
        self.max_executions = max_executions
        self.used_executions = used_executions
        self.budgets = budgets
        self.plan = plan
        self.return_none = return_none
        self.reserve_delay = reserve_delay
        self._lock = asyncio.Lock()
        self.reservations: dict[tuple[UUID, int], tuple[UUID, str]] = {}
        self.new_reservation_count = 0
        self.replay_reservation_count = 0
        self.released_refs: list[tuple[str, str]] = []

    async def reserve_execution(
        self,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        *,
        reservation_key: UUID,
        now: datetime,
    ) -> ExecutionPolicyGrant | None:
        if self.return_none:
            return None
        if self.reserve_delay > 0:
            await asyncio.sleep(self.reserve_delay)
        async with self._lock:
            key = (candidate.job_id, target_revision)
            existing = self.reservations.get(key)
            if existing is not None:
                existing_key, existing_ref = existing
                if existing_key != reservation_key:
                    return None
                if not self.approved or not (self.valid_from <= now < self.expires_at):
                    return None
                self.replay_reservation_count += 1
                return ExecutionPolicyGrant(
                    approved=self.approved,
                    cost_reservation_ref=existing_ref,
                    valid_from=self.valid_from,
                    expires_at=self.expires_at,
                    max_executions=self.max_executions,
                    used_executions=self.used_executions,
                    budgets=self.budgets,
                    plan=self.plan,
                    job_id=candidate.job_id,
                    revision=target_revision,
                    reservation_replayed=True,
                )

            if not self.approved or not (self.valid_from <= now < self.expires_at):
                return None
            if self.used_executions >= self.max_executions:
                return None

            self.used_executions += 1
            self.new_reservation_count += 1
            ref = f'cost-resv-{self.new_reservation_count:04d}-{str(candidate.job_id)[:8]}'
            self.reservations[key] = (reservation_key, ref)
            return ExecutionPolicyGrant(
                approved=True,
                cost_reservation_ref=ref,
                valid_from=self.valid_from,
                expires_at=self.expires_at,
                max_executions=self.max_executions,
                used_executions=self.used_executions,
                budgets=self.budgets,
                plan=self.plan,
                job_id=candidate.job_id,
                revision=target_revision,
                reservation_replayed=False,
            )

    async def release_reservation(
        self,
        candidate: AcceptedAdJobCandidate,
        target_revision: int,
        cost_reservation_ref: str,
        *,
        reason: str,
    ) -> None:
        async with self._lock:
            key = (candidate.job_id, target_revision)
            existing = self.reservations.get(key)
            if existing is not None and existing[1] == cost_reservation_ref:
                del self.reservations[key]
                self.used_executions = max(0, self.used_executions - 1)
                self.released_refs.append((cost_reservation_ref, reason))


class FakeExecutionRepository:
    """Stateful in-memory repository supporting optional per-binding scoping (target_binding)."""

    def __init__(self, *, max_active: int = 4, max_pending: int = 20, clock=None, target_binding: RevisionBinding | None = None):
        self.max_active = max_active
        self.max_pending = max_pending
        self.clock = clock or (lambda: BASE_NOW)
        self.target_binding = target_binding
        self.ad_jobs: dict[UUID, dict] = {}
        self.heads: dict[UUID, dict] = {}
        self.runs: dict[tuple[UUID, int], dict] = {}
        self.runs_by_key: dict[tuple[UUID, UUID], tuple[int, str]] = {}
        self.workflows: dict[tuple[UUID, int], dict] = {}
        self.attempts: dict[UUID, dict] = {}
        self.enqueue_calls = 0
        self.enqueue_inserts = 0
        self.claim_stage_calls = 0
        self.claim_attempt_calls = 0
        self.unavailable = False
        self._lock = asyncio.Lock()

    def scoped(self, binding: RevisionBinding) -> 'ScopedFakeExecutionRepository':
        return ScopedFakeExecutionRepository(self, binding)

    def add_ad_job(self, store_id: UUID, job_id: UUID, snapshot: dict | None = None, *, state: str = 'accepted'):
        self.ad_jobs[job_id] = {
            'id': job_id,
            'store_id': store_id,
            'state': state,
            'input_snapshot': snapshot or make_snapshot(store_id),
        }

    def runnable_bindings(self) -> list[RevisionBinding]:
        result: list[RevisionBinding] = []
        seen: set[tuple[UUID, int]] = set()
        for (job_id, revision), wf in self.workflows.items():
            if wf['state'] == 'queued':
                if wf['stage'] != 'post' or any(
                    a['job_id'] == job_id and a['revision'] == revision and a['channel'] == 'sns' and a['state'] == 'stored'
                    for a in self.attempts.values()
                ):
                    seen.add((job_id, revision))
                    result.append(self._revision_binding(job_id, revision))
        for a in self.attempts.values():
            key = (a['job_id'], a['revision'])
            if a['state'] == 'queued' and key not in seen:
                wf = self.workflows[key]
                if wf['image_submitted'] and wf['state'] != 'held':
                    seen.add(key)
                    result.append(self._revision_binding(*key))
        return result

    def _active_count(self) -> int:
        active_w = sum(1 for w in self.workflows.values() if w['state'] in ('running', 'unknown'))
        active_a = sum(1 for a in self.attempts.values() if a['state'] in ('running', 'unknown'))
        return active_w + active_a

    def _pending_attempts(self) -> int:
        return sum(1 for a in self.attempts.values() if a['state'] in ('queued', 'running', 'unknown'))

    async def get_registration(self, job_id: UUID, revision: int) -> ExistingRegistrationRecord | None:
        run = self.runs.get((job_id, revision))
        wf = self.workflows.get((job_id, revision))
        if run is None or wf is None:
            return None
        return ExistingRegistrationRecord(
            job_id=job_id,
            store_id=run['store_id'],
            revision=revision,
            source_asset_id=run['source_asset_id'],
            source_sha256=run['source_sha256'],
            engine=wf['engine'],
            budgets=run['budgets'],
            plan=wf['plan'],
            request_key=run['request_key'],
            request_hash=run['request_hash'],
            featured_description=run['featured_description'],
            store_intro=run.get('store_intro'),
            image_job_id=wf['image_job_id'],
        )

    async def enqueue(
        self,
        store_id,
        job_id,
        source_asset_id,
        source_sha256,
        budgets,
        request_key,
        *,
        plan,
        expected_revision=0,
        image_job_id=None,
        featured_description=None,
        store_intro=None,
    ):
        async with self._lock:
            self.enqueue_calls += 1
            if self.unavailable:
                raise ExecutionError('EXECUTOR_UNAVAILABLE')
            job = self.ad_jobs.get(job_id)
            if job is None or job['store_id'] != store_id or job['state'] not in ('accepted', 'processing'):
                raise ExecutionError('JOB_NOT_AUTHORIZED')

            fingerprint = registration_fingerprint(
                source_asset_id,
                source_sha256,
                budgets,
                plan,
                expected_revision=expected_revision,
                image_job_id=image_job_id,
                llm_format='v6z6',
                featured_description=featured_description,
                store_intro=store_intro,
            )
            existing = self.runs_by_key.get((job_id, request_key))
            if existing is not None:
                revision, existing_hash = existing
                if existing_hash != fingerprint:
                    raise ExecutionError('IDEMPOTENCY_CONFLICT')
                return revision

            if self._pending_attempts() + 2 > self.max_pending:
                raise ExecutionError('QUEUE_FULL')

            head = self.heads.get(job_id)
            current_rev = head['current_revision'] if head else 0
            if current_rev != expected_revision:
                raise ExecutionError('REVISION_CONFLICT')

            revision = expected_revision + 1
            prepared = prepare_input(
                job['input_snapshot'],
                featured_description=featured_description,
                store_intro=store_intro,
            )
            self.heads[job_id] = {'job_id': job_id, 'store_id': store_id, 'current_revision': revision, 'confirmed_revision': None}
            self.runs[(job_id, revision)] = {
                'job_id': job_id,
                'revision': revision,
                'store_id': store_id,
                'request_key': request_key,
                'request_hash': fingerprint,
                'snapshot_sha256': snapshot_hash(job['input_snapshot']),
                'source_asset_id': source_asset_id,
                'source_sha256': source_sha256,
                'budgets': budgets,
                'featured_description': featured_description,
                'store_intro': store_intro,
                'deadline': None,
                'cancel_requested': False,
            }
            self.runs_by_key[(job_id, request_key)] = (revision, fingerprint)
            self.workflows[(job_id, revision)] = {
                'job_id': job_id,
                'revision': revision,
                'store_id': store_id,
                'image_job_id': image_job_id or uuid4(),
                'image_revision': 1,
                'engine': plan.engine,
                'plan': plan,
                'prepared_input': prepared,
                'stage': 'brief',
                'state': 'queued',
                'operation_id': uuid4(),
                'lease_token': None,
                'image_submitted': False,
                'brief_response': None,
                'post_response': None,
                'post_source_dispatch_id': None,
                'post_image_sha256': None,
                'hold_reason': None,
            }
            for channel in ('sns', 'landing'):
                dispatch_id = uuid4()
                self.attempts[dispatch_id] = {
                    'dispatch_id': dispatch_id,
                    'job_id': job_id,
                    'revision': revision,
                    'store_id': store_id,
                    'channel': channel,
                    'attempt': 1,
                    'state': 'queued',
                    'lease_token': None,
                    'observation': None,
                    'receipts': None,
                    'hold_reason': None,
                }
            self.enqueue_inserts += 1
            return revision

    def _revision_binding(self, job_id: UUID, revision: int) -> RevisionBinding:
        run = self.runs[(job_id, revision)]
        wf = self.workflows[(job_id, revision)]
        return RevisionBinding(
            run['store_id'],
            job_id,
            revision,
            run['snapshot_sha256'],
            run['source_asset_id'],
            run['source_sha256'],
            wf['image_job_id'],
            wf['image_revision'],
            wf['engine'],
        )

    def _channel_binding(self, attempt_row: dict) -> Binding:
        rb = self._revision_binding(attempt_row['job_id'], attempt_row['revision'])
        return Binding(
            rb.store_id,
            rb.job_id,
            rb.revision,
            attempt_row['channel'],
            attempt_row['attempt'],
            attempt_row['dispatch_id'],
            rb.snapshot_sha256,
            rb.source_asset_id,
            rb.source_sha256,
            rb.image_job_id,
            rb.image_revision,
            rb.engine,
        )

    async def claim_stage(self, *, trial_binding=None, allowed_stages=None):
        self.claim_stage_calls += 1
        scope = self.target_binding if self.target_binding is not None else trial_binding
        if self.unavailable:
            raise ExecutionError('EXECUTOR_UNAVAILABLE')
        if self._active_count() >= self.max_active:
            return None
        for (job_id, revision), wf in self.workflows.items():
            if wf['state'] != 'queued':
                continue
            if scope is not None and self._revision_binding(job_id, revision) != scope:
                continue
            if allowed_stages is not None and wf['stage'] not in allowed_stages:
                continue
            if wf['stage'] == 'post':
                sns_stored = [
                    a for a in self.attempts.values()
                    if a['job_id'] == job_id and a['revision'] == revision and a['channel'] == 'sns' and a['state'] == 'stored'
                ]
                if not sns_stored:
                    continue
                sns_attempt = sns_stored[0]
                sns_final = next(art for art in sns_attempt['observation'].artifacts if art.name == 'sns_final')
                wf['post_source_dispatch_id'] = sns_attempt['dispatch_id']
                wf['post_image_sha256'] = sns_final.sha256
                post_image = (self._channel_binding(sns_attempt), sns_final)
            else:
                post_image = None

            run = self.runs[(job_id, revision)]
            if run['deadline'] is None:
                run['deadline'] = self.clock() + timedelta(seconds=run['budgets'].total_seconds)
            wf['state'] = 'running'
            wf['lease_token'] = uuid4()
            stage_seconds = {'brief': wf['plan'].brief_seconds, 'image': wf['plan'].image_submit_seconds, 'post': wf['plan'].post_seconds}[wf['stage']]
            deadline = min(run['deadline'], self.clock() + timedelta(seconds=stage_seconds))
            return StageLease(
                self._revision_binding(job_id, revision),
                wf['stage'],
                wf['operation_id'],
                wf['lease_token'],
                deadline,
                wf['prepared_input'],
                wf['brief_response'],
                post_image=post_image,
            )
        return None

    async def authorize_stage(self, value: StageLease) -> bool:
        wf = self.workflows[(value.binding.job_id, value.binding.revision)]
        return wf['state'] == 'running' and wf['lease_token'] == value.token

    async def finish_stage(self, value: StageLease, result: StageResult):
        response, held = result.validated_response()
        wf = self.workflows[(value.binding.job_id, value.binding.revision)]
        if wf['state'] != 'running' or wf['lease_token'] != value.token:
            raise ExecutionError('STALE_STAGE_LEASE')
        wf['lease_token'] = None
        wf['operation_id'] = uuid4()
        if value.stage == 'brief':
            wf['brief_response'] = response
            wf['stage'] = 'image'
            wf['state'] = 'held' if held else 'queued'
        elif value.stage == 'image':
            wf['image_submitted'] = True
            wf['stage'] = 'post'
            wf['state'] = 'held' if held else 'queued'
        elif value.stage == 'post':
            wf['post_response'] = response
            wf['state'] = 'held' if held else 'succeeded'
        self._promote(value.binding.job_id, value.binding.revision)

    async def stage_uncertain(self, value: StageLease):
        wf = self.workflows[(value.binding.job_id, value.binding.revision)]
        if wf['state'] == 'running' and wf['lease_token'] == value.token:
            wf['state'] = 'unknown'
            wf['lease_token'] = None

    async def hold_stage(self, value: StageLease, reason):
        wf = self.workflows[(value.binding.job_id, value.binding.revision)]
        wf['state'] = 'held'
        wf['hold_reason'] = reason
        wf['lease_token'] = None

    async def reconcile_image_stage(self, job_id: UUID, revision: int):
        wf = self.workflows[(job_id, revision)]
        if wf['stage'] != 'image' or wf['state'] != 'unknown':
            raise ExecutionError('STAGE_NOT_RECONCILABLE')
        wf['state'] = 'running'
        wf['lease_token'] = uuid4()
        return StageLease(
            self._revision_binding(job_id, revision),
            'image',
            wf['operation_id'],
            wf['lease_token'],
            self.clock() + timedelta(seconds=wf['plan'].image_submit_seconds),
            wf['prepared_input'],
            wf['brief_response'],
        )

    async def claim(self, *, trial_binding=None):
        self.claim_attempt_calls += 1
        scope = self.target_binding if self.target_binding is not None else trial_binding
        if self.unavailable:
            raise ExecutionError('EXECUTOR_UNAVAILABLE')
        if self._active_count() >= self.max_active:
            return None
        for attempt_row in self.attempts.values():
            if attempt_row['state'] != 'queued':
                continue
            if scope is not None and self._revision_binding(attempt_row['job_id'], attempt_row['revision']) != scope:
                continue
            wf = self.workflows[(attempt_row['job_id'], attempt_row['revision'])]
            if not wf['image_submitted'] or wf['state'] == 'held':
                continue
            run = self.runs[(attempt_row['job_id'], attempt_row['revision'])]
            attempt_row['state'] = 'running'
            attempt_row['lease_token'] = uuid4()
            return Lease(
                self._channel_binding(attempt_row),
                attempt_row['lease_token'],
                self.clock() + timedelta(seconds=run['budgets'].generation_seconds + run['budgets'].storage_seconds),
                run['budgets'].storage_seconds,
                run['budgets'].generation_seconds,
                run['deadline'] or (self.clock() + timedelta(seconds=run['budgets'].total_seconds)),
                attempt_row['observation'],
                run['cancel_requested'],
            )
        return None

    async def observe(self, value: Lease, result: Observation):
        row = self.attempts[value.binding.dispatch_id]
        row['observation'] = result
        row['state'] = 'running' if result.outcome == 'rendered' else result.outcome

    async def may_store(self, value: Lease) -> bool:
        return True

    async def complete(self, value: Lease, receipts):
        row = self.attempts[value.binding.dispatch_id]
        row['receipts'] = receipts
        row['state'] = 'stored'
        row['lease_token'] = None
        self._promote(value.binding.job_id, value.binding.revision)

    async def uncertain(self, value: Lease):
        row = self.attempts[value.binding.dispatch_id]
        row['state'] = 'unknown'
        row['lease_token'] = None

    async def hold(self, value: Lease, *, reason=None):
        row = self.attempts[value.binding.dispatch_id]
        row['state'] = 'held'
        row['hold_reason'] = reason
        row['lease_token'] = None

    def _promote(self, job_id: UUID, revision: int):
        wf = self.workflows[(job_id, revision)]
        if wf['stage'] != 'post' or wf['state'] != 'succeeded' or wf['post_response'] is None:
            return
        channels = [a for a in self.attempts.values() if a['job_id'] == job_id and a['revision'] == revision]
        if channels and all(a['state'] == 'stored' for a in channels):
            self.heads[job_id]['confirmed_revision'] = revision


class ScopedFakeExecutionRepository:
    """View over FakeExecutionRepository pinned to a single target_binding (like V6ExecutionRepository)."""

    def __init__(self, inner: FakeExecutionRepository, target_binding: RevisionBinding):
        self._inner = inner
        self.target_binding = target_binding

    async def claim_stage(self, *, trial_binding=None, allowed_stages=None):
        if trial_binding is not None and trial_binding != self.target_binding:
            raise ExecutionError('INVALID_V6_TRIAL_BINDING')
        return await self._inner.claim_stage(trial_binding=self.target_binding, allowed_stages=allowed_stages)

    async def claim(self, *, trial_binding=None):
        if trial_binding is not None and trial_binding != self.target_binding:
            raise ExecutionError('INVALID_V6_TRIAL_BINDING')
        return await self._inner.claim(trial_binding=self.target_binding)

    async def authorize_stage(self, value: StageLease) -> bool:
        if value.binding != self.target_binding:
            raise ExecutionError('STALE_STAGE_LEASE')
        return await self._inner.authorize_stage(value)

    async def finish_stage(self, value: StageLease, result: StageResult):
        if value.binding != self.target_binding:
            raise ExecutionError('STALE_STAGE_LEASE')
        return await self._inner.finish_stage(value, result)

    async def stage_uncertain(self, value: StageLease):
        return await self._inner.stage_uncertain(value)

    async def hold_stage(self, value: StageLease, reason):
        return await self._inner.hold_stage(value, reason)

    async def observe(self, value: Lease, result: Observation):
        return await self._inner.observe(value, result)

    async def may_store(self, value: Lease) -> bool:
        return await self._inner.may_store(value)

    async def complete(self, value: Lease, receipts):
        return await self._inner.complete(value, receipts)

    async def uncertain(self, value: Lease):
        return await self._inner.uncertain(value)

    async def hold(self, value: Lease, *, reason=None):
        return await self._inner.hold(value, reason=reason)


class FakeProducer:
    """Synthetic Producer supporting normal full flow and controlled stage failures."""

    def __init__(
        self,
        *,
        fail_brief_jobs: set[UUID] | None = None,
        fail_image_submit_jobs: set[UUID] | None = None,
        fail_post_jobs: set[UUID] | None = None,
        secret_error_text: str | None = None,
    ):
        self.fail_brief_jobs = set(fail_brief_jobs or ())
        self.fail_image_submit_jobs = set(fail_image_submit_jobs or ())
        self.fail_post_jobs = set(fail_post_jobs or ())
        self.secret_error_text = secret_error_text or 'Bearer SECRET_TOKEN postgresql://user:pass@host/db'
        self.calls: list[tuple[str, UUID]] = []
        self.image_submit_ids: list[UUID] = []
        self.image_lookup_ids: list[UUID] = []

    async def brief(self, value: StageLease, remaining: float) -> StageResult:
        self.calls.append(('brief', value.binding.job_id))
        if value.binding.job_id in self.fail_brief_jobs:
            raise TimeoutError(self.secret_error_text)
        return StageResult(value.binding, 'brief', value.operation_id, BRIEF_RESPONSE)

    async def submit_image(self, value: StageLease, remaining: float) -> StageResult:
        self.calls.append(('submit_image', value.binding.job_id))
        self.image_submit_ids.append(value.binding.image_job_id)
        if value.binding.job_id in self.fail_image_submit_jobs:
            raise TimeoutError(self.secret_error_text)
        return StageResult(value.binding, 'image', value.operation_id, {'accepted': True})

    async def lookup_image(self, value: StageLease, remaining: float) -> StageResult:
        self.calls.append(('lookup_image', value.binding.job_id))
        self.image_lookup_ids.append(value.binding.image_job_id)
        return StageResult(value.binding, 'image', value.operation_id, {'accepted': True})

    async def post(self, value: StageLease, image: bytes, remaining: float) -> StageResult:
        self.calls.append(('post', value.binding.job_id))
        if value.binding.job_id in self.fail_post_jobs:
            raise TimeoutError(self.secret_error_text)
        return StageResult(value.binding, 'post', value.operation_id, POST_RESPONSE)

    async def lookup_channel(self, binding: Binding, remaining: float) -> Observation:
        self.calls.append((f'lookup_{binding.channel}', binding.job_id))
        if binding.channel == 'sns':
            artifacts = (
                Artifact('sns_final', 'image/png', len(SNS_FINAL_BYTES), SNS_FINAL_SHA),
                Artifact('app_thumbnail', 'image/jpeg', len(APP_THUMB_BYTES), APP_THUMB_SHA, 512, 512, SNS_FINAL_SHA),
            )
        else:
            artifacts = (Artifact('landing_image', 'image/png', len(LANDING_BYTES), LANDING_SHA),)
        return Observation(binding, 'rendered', uuid4(), artifacts)

    async def retry_channel(self, binding: Binding, remaining: float) -> Observation:
        self.calls.append((f'retry_{binding.channel}', binding.job_id))
        return await self.lookup_channel(binding, remaining)

    async def fetch(self, binding: Binding, artifact: Artifact, remaining: float) -> tuple[bytes, str]:
        self.calls.append((f'fetch_{artifact.name}', binding.job_id))
        mapping = {
            'sns_final': (SNS_FINAL_BYTES, 'image/png'),
            'app_thumbnail': (APP_THUMB_BYTES, 'image/jpeg'),
            'landing_image': (LANDING_BYTES, 'image/png'),
        }
        return mapping[artifact.name]


class FakeStorage:
    def __init__(self):
        self.stored_keys: list[str] = []

    async def ensure(self, binding: Binding, artifact: Artifact, body: bytes, remaining: float, *, write_deadline=None):
        key = artifact.object_key(binding)
        self.stored_keys.append(key)
        return {
            'object_key': key,
            'content_type': artifact.content_type,
            'byte_length': artifact.byte_length,
            'sha256': artifact.sha256,
            'verified_at': BASE_NOW.isoformat(),
        }


class FakeBindingSelector:
    def __init__(self, repo: FakeExecutionRepository):
        self.repo = repo

    async def select_runnable_bindings(self, limit: int) -> tuple[RevisionBinding, ...]:
        return tuple(self.repo.runnable_bindings()[:limit])


class FakeBindingPermitProvider:
    def __init__(self, permit_fn):
        self.permit_fn = permit_fn
        self.calls = 0

    async def get_permit(self, binding: RevisionBinding, now: datetime) -> BindingPermit | None:
        self.calls += 1
        return self.permit_fn(binding, now)


class FakeBoundWorkerFactory:
    def __init__(
        self,
        repo: FakeExecutionRepository,
        producer: FakeProducer,
        storage: FakeStorage,
        *,
        clock=None,
        override_target_binding: RevisionBinding | None = None,
    ):
        self.repo = repo
        self.producer = producer
        self.storage = storage
        self.clock = clock or (lambda: BASE_NOW)
        self.override_target_binding = override_target_binding
        self.opened_bindings: list[RevisionBinding] = []

    @asynccontextmanager
    async def open_bound_worker(self, binding: RevisionBinding, permit: BindingPermit):
        self.opened_bindings.append(binding)
        actual_target = self.override_target_binding or binding
        scoped_repo = self.repo.scoped(actual_target)
        worker = ExecutionWorker(scoped_repo, self.producer, self.storage, clock=self.clock)
        yield BoundExecutionUnit(
            binding=binding,
            worker=worker,
            target_binding=actual_target,
            permit_binding=permit.binding,
        )


def make_supervisor(
    repo: FakeExecutionRepository,
    producer: FakeProducer,
    storage: FakeStorage,
    *,
    permit_fn=None,
    clock=None,
    override_target_binding: RevisionBinding | None = None,
) -> tuple[BoundWorkerSupervisor, FakeBoundWorkerFactory]:
    actual_clock = clock or (lambda: BASE_NOW)
    factory = FakeBoundWorkerFactory(
        repo,
        producer,
        storage,
        clock=actual_clock,
        override_target_binding=override_target_binding,
    )
    supervisor = BoundWorkerSupervisor(
        selector=FakeBindingSelector(repo),
        permit_provider=FakeBindingPermitProvider(
            permit_fn or (lambda binding, now: make_permit_for(binding, now=now))
        ),
        worker_factory=factory,
        clock=actual_clock,
    )
    return supervisor, factory


class CoordinatorTests(IsolatedAsyncioTestCase):
    async def test_default_coordinator_and_providers_are_disabled_with_zero_calls(self):
        repo = FakeExecutionRepository()
        coordinator = AdmissionCoordinator(repo)
        self.assertIsInstance(coordinator.source_provider, DisabledAdmissionSourceProvider)
        self.assertIsInstance(coordinator.policy_provider, DisabledExecutionPolicyProvider)
        result = await coordinator.register_pending(now=BASE_NOW)
        self.assertTrue(result.disabled)
        self.assertEqual(repo.enqueue_calls, 0)
        self.assertIn('public.ad_jobs', LIVE_SQL_HOOKUP_FIELDS)
        self.assertIn('public.owner_source_assets', LIVE_SQL_HOOKUP_FIELDS)
        self.assertIn('public.owner_ad_job_sources', LIVE_SQL_HOOKUP_FIELDS)
        self.assertIn('cost_reservation_policy_store_tbd', LIVE_SQL_HOOKUP_FIELDS)
        self.assertIn('image_permit_and_factory_tbd', LIVE_SQL_HOOKUP_FIELDS)
        self.assertNotIn('source_asset_id', LIVE_SQL_HOOKUP_FIELDS['public.ad_jobs'])

    async def test_repeated_discovery_of_same_accepted_job_enqueues_once(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        policy = AtomicCostReservationPolicyProvider(max_executions=5)

        coordinator = AdmissionCoordinator(
            repo,
            source_provider=ContentionAdmissionSource([candidate]),
            policy_provider=policy,
            config=CoordinatorConfig(enabled=True, max_register_per_tick=2),
            clock=lambda: BASE_NOW,
        )
        first = await coordinator.register_pending()
        second = await coordinator.register_pending()
        third = await coordinator.register_pending()

        self.assertEqual(first.registered, 1)
        self.assertEqual(second.registered, 1)
        self.assertEqual(third.registered, 1)
        self.assertEqual(repo.enqueue_inserts, 1)
        self.assertEqual(len(repo.runs), 1)
        self.assertEqual(policy.new_reservation_count, 1)
        self.assertEqual(policy.used_executions, 1)
        self.assertEqual(registration_request_key(job_id, 1), registration_request_key(job_id, 1))

    async def test_two_concurrent_workers_only_one_claims_and_enqueues(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        shared_source = DurableLeaseAdmissionSource([candidate], claim_delay=0.01)
        policy = AtomicCostReservationPolicyProvider(max_executions=5)

        coord_a = AdmissionCoordinator(
            repo,
            source_provider=shared_source,
            policy_provider=policy,
            config=CoordinatorConfig(enabled=True, worker_id='worker-a'),
            clock=lambda: BASE_NOW,
        )
        coord_b = AdmissionCoordinator(
            repo,
            source_provider=shared_source,
            policy_provider=policy,
            config=CoordinatorConfig(enabled=True, worker_id='worker-b'),
            clock=lambda: BASE_NOW,
        )
        res_a, res_b = await asyncio.gather(coord_a.register_pending(), coord_b.register_pending())
        self.assertEqual(res_a.claimed + res_b.claimed, 1)
        self.assertEqual(res_a.registered + res_b.registered, 1)
        self.assertEqual(repo.enqueue_inserts, 1)
        self.assertEqual(policy.new_reservation_count, 1)
        self.assertEqual(len(shared_source.claim_history), 1)

    async def test_two_coordinators_concurrent_contention_reserve_and_enqueue_once(self):
        """Even without an exclusive source lease, concurrent coordinators reserve & enqueue once."""
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        # Both coordinators receive the exact same candidate concurrently (no row lock held).
        contention_source = ContentionAdmissionSource([candidate], delay=0.01)
        policy = AtomicCostReservationPolicyProvider(max_executions=1, reserve_delay=0.01)

        coord_a = AdmissionCoordinator(
            repo,
            source_provider=contention_source,
            policy_provider=policy,
            config=CoordinatorConfig(enabled=True, worker_id='worker-a'),
            clock=lambda: BASE_NOW,
        )
        coord_b = AdmissionCoordinator(
            repo,
            source_provider=contention_source,
            policy_provider=policy,
            config=CoordinatorConfig(enabled=True, worker_id='worker-b'),
            clock=lambda: BASE_NOW,
        )
        res_a, res_b = await asyncio.gather(coord_a.register_pending(), coord_b.register_pending())
        self.assertEqual(res_a.claimed + res_b.claimed, 2)
        self.assertEqual(repo.enqueue_inserts, 1)
        self.assertEqual(policy.new_reservation_count, 1)
        self.assertEqual(policy.replay_reservation_count, 1)
        self.assertEqual(policy.used_executions, 1)
        self.assertEqual(res_a.outcomes[0].cost_reservation_ref, res_b.outcomes[0].cost_reservation_ref)

        # Also verify atomic quota enforcement when 2 distinct jobs race for 1 remaining slot!
        job_x, job_y = uuid4(), uuid4()
        repo2 = FakeExecutionRepository()
        repo2.add_ad_job(store_id, job_x)
        repo2.add_ad_job(store_id, job_y)
        cand_x = AcceptedAdJobCandidate(job_id=job_x, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        cand_y = AcceptedAdJobCandidate(job_id=job_y, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        policy_one_slot = AtomicCostReservationPolicyProvider(max_executions=1, reserve_delay=0.01)

        c_x = AdmissionCoordinator(
            repo2,
            source_provider=ContentionAdmissionSource([cand_x]),
            policy_provider=policy_one_slot,
            config=CoordinatorConfig(enabled=True, worker_id='worker-x'),
            clock=lambda: BASE_NOW,
        )
        c_y = AdmissionCoordinator(
            repo2,
            source_provider=ContentionAdmissionSource([cand_y]),
            policy_provider=policy_one_slot,
            config=CoordinatorConfig(enabled=True, worker_id='worker-y'),
            clock=lambda: BASE_NOW,
        )
        rx, ry = await asyncio.gather(c_x.register_pending(), c_y.register_pending())
        self.assertEqual(rx.registered + ry.registered, 1)
        self.assertEqual(rx.skipped + ry.skipped, 1)
        self.assertEqual(policy_one_slot.used_executions, 1)
        self.assertEqual(repo2.enqueue_inserts, 1)

    async def test_unready_assets_missing_approval_or_exhausted_cost_limit_block_enqueue(self):
        store_id = uuid4()
        repo = FakeExecutionRepository()
        bad_cases = [
            ('missing_asset', None, AtomicCostReservationPolicyProvider()),
            ('pending_upload', make_ready_asset(store_id, status='pending_upload'), AtomicCostReservationPolicyProvider()),
            ('failed_asset', make_ready_asset(store_id, status='failed'), AtomicCostReservationPolicyProvider()),
            ('revoked_asset', make_ready_asset(store_id, status='revoked'), AtomicCostReservationPolicyProvider()),
            ('non_jpeg', make_ready_asset(store_id, content_type='image/png'), AtomicCostReservationPolicyProvider()),
            ('wrong_purpose', make_ready_asset(store_id, purpose='menu_image'), AtomicCostReservationPolicyProvider()),
            ('wrong_store', make_ready_asset(uuid4()), AtomicCostReservationPolicyProvider()),
            ('missing_sha256', make_ready_asset(store_id, sha=None), AtomicCostReservationPolicyProvider()),
            ('no_policy', make_ready_asset(store_id), AtomicCostReservationPolicyProvider(return_none=True)),
            ('unapproved_policy', make_ready_asset(store_id), AtomicCostReservationPolicyProvider(approved=False)),
            ('expired_policy', make_ready_asset(store_id), AtomicCostReservationPolicyProvider(valid_from=BASE_NOW - timedelta(hours=2), expires_at=BASE_NOW - timedelta(seconds=1))),
            ('not_yet_valid_policy', make_ready_asset(store_id), AtomicCostReservationPolicyProvider(valid_from=BASE_NOW + timedelta(seconds=1), expires_at=BASE_NOW + timedelta(hours=1))),
            ('quota_exhausted', make_ready_asset(store_id), AtomicCostReservationPolicyProvider(max_executions=3, used_executions=3)),
        ]
        for label, asset, policy in bad_cases:
            with self.subTest(case=label):
                job_id = uuid4()
                repo.add_ad_job(store_id, job_id)
                candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=asset)
                source = DurableLeaseAdmissionSource([candidate])
                coordinator = AdmissionCoordinator(
                    repo,
                    source_provider=source,
                    policy_provider=policy,
                    config=CoordinatorConfig(enabled=True),
                    clock=lambda: BASE_NOW,
                )
                result = await coordinator.register_pending()
                self.assertEqual(result.registered, 0)
                self.assertEqual(result.skipped, 1)
                self.assertEqual(repo.enqueue_calls, 0)

    async def test_queue_full_defers_batch_and_verified_replay_vs_conflict_distinction(self):
        store_id = uuid4()
        job1, job2 = uuid4(), uuid4()
        repo = FakeExecutionRepository(max_pending=2)
        repo.add_ad_job(store_id, job1)
        repo.add_ad_job(store_id, job2)
        c1 = AcceptedAdJobCandidate(job_id=job1, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        c2 = AcceptedAdJobCandidate(job_id=job2, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        policy = AtomicCostReservationPolicyProvider(max_executions=5)
        coordinator = AdmissionCoordinator(
            repo,
            source_provider=DurableLeaseAdmissionSource([c1, c2]),
            policy_provider=policy,
            config=CoordinatorConfig(enabled=True, max_register_per_tick=2),
            clock=lambda: BASE_NOW,
        )
        res = await coordinator.register_pending()
        self.assertEqual(res.registered, 1)
        self.assertEqual(res.deferred, 1)
        self.assertEqual(repo.enqueue_inserts, 1)
        # Deferred job2's reservation was released cleanly
        self.assertEqual(policy.used_executions, 1)

        # Exact identical registration on REVISION_CONFLICT -> verified already_registered
        job3 = uuid4()
        asset3 = make_ready_asset(store_id)
        req_key3 = registration_request_key(job3, 1)
        expected_hash3 = registration_fingerprint(asset3.asset_id, asset3.source_sha256, BUDGETS, PLAN, expected_revision=0)

        class ConflictTargetWithExactMatch:
            async def enqueue(self, *args, **kwargs):
                raise ExecutionError('REVISION_CONFLICT')

            async def get_registration(self, jid, rev):
                return ExistingRegistrationRecord(
                    job_id=jid,
                    store_id=store_id,
                    revision=rev,
                    source_asset_id=asset3.asset_id,
                    source_sha256=asset3.source_sha256,
                    engine=PLAN.engine,
                    budgets=BUDGETS,
                    plan=PLAN,
                    request_key=req_key3,
                    request_hash=expected_hash3,
                )

        c3 = AcceptedAdJobCandidate(job_id=job3, store_id=store_id, state='accepted', source_asset=asset3)
        coord3 = AdmissionCoordinator(
            ConflictTargetWithExactMatch(),
            source_provider=DurableLeaseAdmissionSource([c3]),
            policy_provider=AtomicCostReservationPolicyProvider(max_executions=5),
            config=CoordinatorConfig(enabled=True),
            clock=lambda: BASE_NOW,
        )
        res3 = await coord3.register_pending()
        self.assertEqual(res3.already_registered, 1)
        self.assertEqual(res3.conflicts, 0)

    async def test_revision_conflict_with_different_registration_fields_is_preserved_as_conflict(self):
        """REVISION_CONFLICT with any differing field MUST be preserved as conflict, never replay."""
        store_id = uuid4()
        mismatch_specs = [
            ('different_source_asset', lambda rec: replace(rec, source_asset_id=uuid4())),
            ('different_source_sha256', lambda rec: replace(rec, source_sha256=ALT_SOURCE_SHA)),
            ('different_engine_pin', lambda rec: replace(rec, engine=ALT_ENGINE, plan=replace(PLAN, engine=ALT_ENGINE))),
            ('different_budgets', lambda rec: replace(rec, budgets=ALT_BUDGETS)),
            ('different_plan', lambda rec: replace(rec, plan=ALT_PLAN)),
            ('different_request_key', lambda rec: replace(rec, request_key=uuid4())),
            ('different_request_hash', lambda rec: replace(rec, request_hash='f' * 64)),
            ('missing_inspector_record', lambda _rec: None),
        ]
        for label, mutate in mismatch_specs:
            with self.subTest(case=label):
                job_id = uuid4()
                asset = make_ready_asset(store_id)
                req_key = registration_request_key(job_id, 1)
                exact = ExistingRegistrationRecord(
                    job_id=job_id,
                    store_id=store_id,
                    revision=1,
                    source_asset_id=asset.asset_id,
                    source_sha256=asset.source_sha256,
                    engine=PLAN.engine,
                    budgets=BUDGETS,
                    plan=PLAN,
                    request_key=req_key,
                    request_hash=registration_fingerprint(asset.asset_id, asset.source_sha256, BUDGETS, PLAN),
                )
                stored_record = mutate(exact)

                class ConflictingTarget:
                    async def enqueue(self, *args, **kwargs):
                        raise ExecutionError('REVISION_CONFLICT')

                    async def get_registration(self, jid, rev):
                        return stored_record

                policy = AtomicCostReservationPolicyProvider(max_executions=5)
                candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=asset)
                coordinator = AdmissionCoordinator(
                    ConflictingTarget(),
                    source_provider=DurableLeaseAdmissionSource([candidate]),
                    policy_provider=policy,
                    config=CoordinatorConfig(enabled=True),
                    clock=lambda: BASE_NOW,
                )
                result = await coordinator.register_pending()
                self.assertEqual(result.conflicts, 1)
                self.assertEqual(result.already_registered, 0)
                self.assertEqual(result.registered, 0)
                self.assertEqual(result.outcomes[0].outcome, 'conflict')
                # Reservation released because registration failed with conflict
                self.assertEqual(policy.used_executions, 0)

    async def test_process_restart_reuses_same_cost_reservation_and_registration_key(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        asset = make_ready_asset(store_id)
        candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=asset)
        persisted_policy = AtomicCostReservationPolicyProvider(max_executions=1)

        # Process 1 reserves cost and registers (job_id, revision=1).
        coord_proc1 = AdmissionCoordinator(
            repo,
            source_provider=ContentionAdmissionSource([candidate]),
            policy_provider=persisted_policy,
            config=CoordinatorConfig(enabled=True, worker_id='proc-1'),
            clock=lambda: BASE_NOW,
        )
        res1 = await coord_proc1.register_pending()
        self.assertEqual(res1.registered, 1)
        ref1 = res1.outcomes[0].cost_reservation_ref
        key1 = repo.runs[(job_id, 1)]['request_key']

        # Process 2 restarts cleanly and re-discovers the same candidate before state transitions.
        coord_proc2 = AdmissionCoordinator(
            repo,
            source_provider=ContentionAdmissionSource([candidate]),
            policy_provider=persisted_policy,
            config=CoordinatorConfig(enabled=True, worker_id='proc-2'),
            clock=lambda: BASE_NOW,
        )
        res2 = await coord_proc2.register_pending()
        self.assertEqual(res2.registered, 1)
        self.assertEqual(res2.outcomes[0].cost_reservation_ref, ref1)
        self.assertEqual(repo.runs[(job_id, 1)]['request_key'], key1)
        self.assertEqual(repo.enqueue_inserts, 1)
        self.assertEqual(persisted_policy.new_reservation_count, 1)
        self.assertEqual(persisted_policy.replay_reservation_count, 1)
        self.assertEqual(persisted_policy.used_executions, 1)

    async def test_pr115_completed_source_uses_prepare_job_input_and_rejects_overlong_before_cost(self):
        store_id, job_id = uuid4(), uuid4()
        snap = make_snapshot(store_id)
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id, snap)
        asset_id = uuid4()
        completed_source = CompletedJobSource(
            store_id=store_id,
            job_id=job_id,
            source_asset_id=asset_id,
            source_sha256=SOURCE_SHA,
            content_type='image/jpeg',
            byte_length=len(SOURCE_BYTES),
            width=400,
            height=300,
            object_key=original_key(store_id, asset_id),
            store_intro='겨울 밤 따뜻한 붕어빵 트럭',
            featured_description='직접 구운 바삭한 팥 붕어빵',
        )
        job_view = JobView(
            id=str(job_id),
            store_id=str(store_id),
            state='accepted',
            version=0,
            input_snapshot=InputSnapshot.model_validate_json(json.dumps(snap)),
            created_at=BASE_NOW,
            updated_at=BASE_NOW,
        )
        expected_prepared = prepare_job_input(job_view, completed_source)
        asset = make_ready_asset(store_id, asset_id=asset_id, status='completed')
        candidate = AcceptedAdJobCandidate(
            job_id=job_id,
            store_id=store_id,
            state='accepted',
            source_asset=asset,
            featured_description=completed_source.featured_description,
            store_intro=completed_source.store_intro,
            job_view=job_view,
            completed_source=completed_source,
        )
        policy = AtomicCostReservationPolicyProvider(max_executions=3)
        coordinator = AdmissionCoordinator(
            repo,
            source_provider=ContentionAdmissionSource([candidate]),
            policy_provider=policy,
            config=CoordinatorConfig(enabled=True),
            clock=lambda: BASE_NOW,
        )
        res = await coordinator.register_pending()
        self.assertEqual(res.registered, 1)
        self.assertEqual(repo.workflows[(job_id, 1)]['prepared_input'], expected_prepared)
        self.assertEqual(repo.workflows[(job_id, 1)]['prepared_input']['store']['intro'], completed_source.store_intro)
        self.assertEqual(
            repo.workflows[(job_id, 1)]['prepared_input']['today']['featured']['description'],
            completed_source.featured_description,
        )

        # Overlong store_intro (>50) rejected via prepare_job_input BEFORE cost reservation (0 quota used)
        bad_job_id = uuid4()
        repo.add_ad_job(store_id, bad_job_id, snap)
        bad_source = replace(completed_source, job_id=bad_job_id, store_intro='가' * 51)
        bad_view = job_view.model_copy(update={'id': str(bad_job_id)})
        bad_candidate = AcceptedAdJobCandidate(
            job_id=bad_job_id,
            store_id=store_id,
            state='accepted',
            source_asset=asset,
            featured_description=bad_source.featured_description,
            store_intro=bad_source.store_intro,
            job_view=bad_view,
            completed_source=bad_source,
        )
        policy_bad = AtomicCostReservationPolicyProvider(max_executions=1)
        coord_bad = AdmissionCoordinator(
            repo,
            source_provider=ContentionAdmissionSource([bad_candidate]),
            policy_provider=policy_bad,
            config=CoordinatorConfig(enabled=True),
            clock=lambda: BASE_NOW,
        )
        res_bad = await coord_bad.register_pending()
        self.assertEqual(res_bad.rejected, 1)
        self.assertEqual(res_bad.outcomes[0].reason_code, 'AD_INPUT_REJECTED')
        self.assertEqual(policy_bad.new_reservation_count, 0)
        self.assertEqual(policy_bad.used_executions, 0)

    async def test_sql_admission_source_provider_enforces_separate_pools(self):
        shared_pool = object()
        exec_repo = V6ExecutionRepository(shared_pool)
        reader = JobSourceReader(SourceReaderDatabase(shared_pool))
        with self.assertRaises(ValueError):
            SQLAdmissionSourceProvider(exec_repo, reader)
        with self.assertRaises(ValueError):
            SQLRegistrationInspector(object())


class BoundWorkerSupervisorTests(IsolatedAsyncioTestCase):
    async def test_default_supervisor_is_disabled_and_fails_closed(self):
        supervisor = BoundWorkerSupervisor()
        self.assertIsInstance(supervisor.selector, DisabledBindingSelector)
        self.assertIsInstance(supervisor.permit_provider, DisabledBindingPermitProvider)
        self.assertIsInstance(supervisor.worker_factory, DisabledBoundWorkerFactory)
        self.assertFalse(await supervisor.run_once())

    async def test_cross_job_binding_image_id_and_permit_mixing_blocked_before_external_calls(self):
        store_id = uuid4()
        job_a, job_b = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_a)
        repo.add_ad_job(store_id, job_b)
        await repo.enqueue(store_id, job_a, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_a, 1), plan=PLAN)
        await repo.enqueue(store_id, job_b, uuid4(), ALT_SOURCE_SHA, BUDGETS, registration_request_key(job_b, 1), plan=PLAN)
        binding_a = repo._revision_binding(job_a, 1)
        binding_b = repo._revision_binding(job_b, 1)
        producer = FakeProducer()
        storage = FakeStorage()

        # 1. Job A selected, but permit belongs to Job B -> BINDING_PERMIT_MISMATCH before factory/DB/LLM
        sup1, fac1 = make_supervisor(repo, producer, storage, permit_fn=lambda _b, now: make_permit_for(binding_b, now=now))
        with self.assertRaises(ExecutionError) as err1:
            await sup1.run_once_for(binding_a)
        self.assertEqual(err1.exception.code, 'BINDING_PERMIT_MISMATCH')
        self.assertEqual(fac1.opened_bindings, [])
        self.assertEqual(repo.claim_stage_calls, 0)
        self.assertEqual(producer.calls, [])

        # 2. Permit mixes Job A binding with Job B's image_job_id -> rejected before factory/DB/LLM
        sup2, fac2 = make_supervisor(
            repo,
            producer,
            storage,
            permit_fn=lambda b, now: make_permit_for(b, now=now, override_image_job_id=binding_b.image_job_id),
        )
        with self.assertRaises(ExecutionError) as err2:
            await sup2.run_once_for(binding_a)
        self.assertEqual(err2.exception.code, 'BINDING_PERMIT_MISMATCH')
        self.assertEqual(fac2.opened_bindings, [])
        self.assertEqual(repo.claim_stage_calls, 0)
        self.assertEqual(producer.calls, [])

        # 3. Permit mixes Job A binding with wrong source_sha256 -> rejected before factory/DB/LLM
        sup3, fac3 = make_supervisor(
            repo,
            producer,
            storage,
            permit_fn=lambda b, now: make_permit_for(b, now=now, override_source_sha256=ALT_SOURCE_SHA),
        )
        with self.assertRaises(ExecutionError) as err3:
            await sup3.run_once_for(binding_a)
        self.assertEqual(err3.exception.code, 'BINDING_PERMIT_MISMATCH')
        self.assertEqual(fac3.opened_bindings, [])
        self.assertEqual(repo.claim_stage_calls, 0)
        self.assertEqual(producer.calls, [])

        # 4. Factory returns a worker whose repository.target_binding is Job B while running Job A -> BINDING_SCOPE_MISMATCH before DB claim!
        sup4, _ = make_supervisor(repo, producer, storage, override_target_binding=binding_b)
        with self.assertRaises(ExecutionError) as err4:
            await sup4.run_once_for(binding_a)
        self.assertEqual(err4.exception.code, 'BINDING_SCOPE_MISMATCH')
        self.assertEqual(repo.claim_stage_calls, 0)
        self.assertEqual(repo.claim_attempt_calls, 0)
        self.assertEqual(producer.calls, [])

    async def test_missing_or_expired_permit_makes_zero_worker_assembly_db_claim_llm_image_calls(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        await repo.enqueue(store_id, job_id, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_id, 1), plan=PLAN)
        producer = FakeProducer()
        storage = FakeStorage()

        deny_cases = [
            ('missing_permit', lambda _b, _now: None),
            ('unapproved_permit', lambda b, now: make_permit_for(b, now=now, approved=False)),
            ('expired_permit', lambda b, now: make_permit_for(b, now=now, valid_from=now - timedelta(hours=2), expires_at=now - timedelta(seconds=1))),
            ('future_permit', lambda b, now: make_permit_for(b, now=now, valid_from=now + timedelta(seconds=5), expires_at=now + timedelta(hours=1))),
            ('quota_exceeded_permit', lambda b, now: make_permit_for(b, now=now, max_executions=1, used_executions=2)),
        ]
        for label, permit_fn in deny_cases:
            with self.subTest(case=label):
                sup, factory = make_supervisor(repo, producer, storage, permit_fn=permit_fn)
                progressed = await sup.run_once()
                self.assertFalse(progressed)
                self.assertEqual(factory.opened_bindings, [])
                self.assertEqual(repo.claim_stage_calls, 0)
                self.assertEqual(repo.claim_attempt_calls, 0)
                self.assertEqual(producer.calls, [])

    async def test_bound_worker_supervisor_drives_two_independent_jobs_via_per_binding_workers(self):
        store_id = uuid4()
        job_a, job_b = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_a)
        repo.add_ad_job(store_id, job_b)
        await repo.enqueue(store_id, job_a, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_a, 1), plan=PLAN)
        await repo.enqueue(store_id, job_b, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_b, 1), plan=PLAN)
        producer = FakeProducer()
        storage = FakeStorage()
        supervisor, factory = make_supervisor(repo, producer, storage)

        runner = AutoWorkerRunner(
            supervisor,
            policy_gate=WindowedExecutionPolicyGate(
                approved=True,
                cost_policy_id='policy-synthetic-01',
                valid_from=BASE_NOW - timedelta(minutes=5),
                expires_at=BASE_NOW + timedelta(hours=1),
                max_steps=100,
            ),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=5, base_poll_seconds=0.1, error_backoff_seconds=0.1, max_backoff_seconds=0.4),
            clock=lambda: BASE_NOW,
            sleep=lambda _s: asyncio.sleep(0),
        )
        summary = await runner.run_forever(max_cycles=3, install_signals=False)
        self.assertEqual(summary.steps_executed, 10)  # 5 steps x 2 jobs
        self.assertEqual(repo.heads[job_a]['confirmed_revision'], 1)
        self.assertEqual(repo.heads[job_b]['confirmed_revision'], 1)
        # Every single step opened a strictly scoped per-binding worker!
        self.assertEqual({b.job_id for b in factory.opened_bindings}, {job_a, job_b})


class AutoWorkerTests(IsolatedAsyncioTestCase):
    def _active_gate(self, now: datetime = BASE_NOW, *, approved: bool = True, expired: bool = False):
        return WindowedExecutionPolicyGate(
            approved=approved,
            cost_policy_id='policy-synthetic-01',
            valid_from=now - timedelta(minutes=5),
            expires_at=(now - timedelta(seconds=1)) if expired else (now + timedelta(hours=1)),
            max_steps=100,
            used_steps=0,
        )

    async def test_default_feature_flag_and_missing_or_expired_policy_make_zero_external_calls(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        producer = FakeProducer()
        storage = FakeStorage()
        supervisor, _ = make_supervisor(repo, producer, storage)
        candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        coordinator = AdmissionCoordinator(
            repo,
            source_provider=DurableLeaseAdmissionSource([candidate]),
            policy_provider=AtomicCostReservationPolicyProvider(),
            config=CoordinatorConfig(enabled=True),
            clock=lambda: BASE_NOW,
        )

        # 1. Default AutoWorkerConfig(enabled=False)
        runner_disabled = AutoWorkerRunner(supervisor, coordinator=coordinator, policy_gate=self._active_gate())
        summary = await runner_disabled.run_forever(max_cycles=3, install_signals=False)
        self.assertTrue(summary.disabled)
        self.assertEqual(producer.calls, [])
        self.assertEqual(repo.enqueue_calls, 0)

        # 2. Enabled but default DisabledExecutionPolicyGate (missing policy)
        runner_no_policy = AutoWorkerRunner(supervisor, coordinator=coordinator, config=AutoWorkerConfig(enabled=True))
        self.assertIsInstance(runner_no_policy.policy_gate, DisabledExecutionPolicyGate)
        cycle = await runner_no_policy.run_cycle()
        self.assertTrue(cycle.policy_denied)
        self.assertEqual(producer.calls, [])
        self.assertEqual(repo.enqueue_calls, 0)

        # 3. Enabled but expired execution/cost policy
        runner_expired = AutoWorkerRunner(
            supervisor,
            coordinator=coordinator,
            policy_gate=self._active_gate(expired=True),
            config=AutoWorkerConfig(enabled=True),
            clock=lambda: BASE_NOW,
        )
        cycle_exp = await runner_expired.run_cycle()
        self.assertTrue(cycle_exp.policy_denied)
        self.assertEqual(producer.calls, [])
        self.assertEqual(repo.enqueue_calls, 0)

    async def test_full_mock_pipeline_auto_progresses_brief_image_storage_post_to_confirmed(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        producer = FakeProducer()
        storage = FakeStorage()
        supervisor, _ = make_supervisor(repo, producer, storage)
        candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        coordinator = AdmissionCoordinator(
            repo,
            source_provider=DurableLeaseAdmissionSource([candidate]),
            policy_provider=AtomicCostReservationPolicyProvider(),
            config=CoordinatorConfig(enabled=True),
            clock=lambda: BASE_NOW,
        )
        sleeps: list[float] = []

        async def fake_sleep(seconds: float):
            sleeps.append(seconds)

        runner = AutoWorkerRunner(
            supervisor,
            coordinator=coordinator,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=2, base_poll_seconds=0.5, max_backoff_seconds=4.0),
            clock=lambda: BASE_NOW,
            sleep=fake_sleep,
        )
        summary = await runner.run_forever(max_cycles=5, install_signals=False)
        self.assertEqual(summary.registered, 1)
        self.assertEqual(summary.steps_executed, 5)
        self.assertEqual(summary.step_errors, 0)
        self.assertEqual(repo.heads[job_id]['confirmed_revision'], 1)
        self.assertEqual(repo.workflows[(job_id, 1)]['stage'], 'post')
        self.assertEqual(repo.workflows[(job_id, 1)]['state'], 'succeeded')
        self.assertEqual(len(storage.stored_keys), 3)
        self.assertEqual(
            [op for op, _ in producer.calls],
            ['brief', 'submit_image', 'lookup_sns', 'fetch_sns_final', 'fetch_app_thumbnail',
             'fetch_sns_final', 'post', 'lookup_landing', 'fetch_landing_image'],
        )
        self.assertEqual(len(producer.image_submit_ids), 1)

    async def test_process_restart_resumes_from_db_state_without_repeating_completed_stages(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        producer = FakeProducer()
        storage = FakeStorage()
        candidate = AcceptedAdJobCandidate(job_id=job_id, store_id=store_id, state='accepted', source_asset=make_ready_asset(store_id))
        source = DurableLeaseAdmissionSource([candidate])
        coordinator = AdmissionCoordinator(
            repo,
            source_provider=source,
            policy_provider=AtomicCostReservationPolicyProvider(),
            config=CoordinatorConfig(enabled=True),
            clock=lambda: BASE_NOW,
        )

        # Worker process 1 runs only 1 step (brief), then stops.
        sup1, _ = make_supervisor(repo, producer, storage)
        runner1 = AutoWorkerRunner(
            sup1,
            coordinator=coordinator,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=1, max_total_steps=1),
            clock=lambda: BASE_NOW,
        )
        summary1 = await runner1.run_forever(max_cycles=5, install_signals=False)
        self.assertEqual(summary1.steps_executed, 1)
        self.assertEqual(repo.workflows[(job_id, 1)]['stage'], 'image')
        self.assertEqual(repo.workflows[(job_id, 1)]['state'], 'queued')

        # Worker process 2 restarts against the same persisted DB state and completes remaining 4 steps.
        sup2, _ = make_supervisor(repo, producer, storage)
        runner2 = AutoWorkerRunner(
            sup2,
            coordinator=coordinator,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=4),
            clock=lambda: BASE_NOW,
            sleep=lambda _s: asyncio.sleep(0),
        )
        summary2 = await runner2.run_forever(max_cycles=2, install_signals=False)
        self.assertEqual(summary2.steps_executed, 4)
        self.assertEqual(repo.heads[job_id]['confirmed_revision'], 1)
        self.assertEqual(sum(1 for op, _ in producer.calls if op == 'brief'), 1)
        self.assertEqual(sum(1 for op, _ in producer.calls if op == 'submit_image'), 1)

    async def test_lost_brief_and_post_replies_become_unknown_and_never_auto_retry(self):
        store_id, job_brief = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_brief)
        await repo.enqueue(store_id, job_brief, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_brief, 1), plan=PLAN)
        producer = FakeProducer(fail_brief_jobs={job_brief})
        sup, _ = make_supervisor(repo, producer, FakeStorage())
        runner = AutoWorkerRunner(
            sup,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=3, base_poll_seconds=0.1, error_backoff_seconds=0.1, max_backoff_seconds=0.4),
            clock=lambda: BASE_NOW,
            sleep=lambda _s: asyncio.sleep(0),
        )
        await runner.run_forever(max_cycles=4, install_signals=False)
        self.assertEqual(repo.workflows[(job_brief, 1)]['state'], 'unknown')
        self.assertEqual(producer.calls, [('brief', job_brief)])

        job_post = uuid4()
        repo2 = FakeExecutionRepository()
        repo2.add_ad_job(store_id, job_post)
        await repo2.enqueue(store_id, job_post, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_post, 1), plan=PLAN)
        producer2 = FakeProducer(fail_post_jobs={job_post})
        sup2, _ = make_supervisor(repo2, producer2, FakeStorage())
        runner2 = AutoWorkerRunner(
            sup2,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=5, base_poll_seconds=0.1, error_backoff_seconds=0.1, max_backoff_seconds=0.4),
            clock=lambda: BASE_NOW,
            sleep=lambda _s: asyncio.sleep(0),
        )
        await runner2.run_forever(max_cycles=4, install_signals=False)
        self.assertEqual(repo2.workflows[(job_post, 1)]['stage'], 'post')
        self.assertEqual(repo2.workflows[(job_post, 1)]['state'], 'unknown')
        self.assertEqual(sum(1 for op, _ in producer2.calls if op == 'post'), 1)

    async def test_lost_image_submit_never_resubmits_and_only_reconciles_same_image_job_id(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        fixed_image_job_id = uuid4()
        await repo.enqueue(
            store_id,
            job_id,
            uuid4(),
            SOURCE_SHA,
            BUDGETS,
            registration_request_key(job_id, 1),
            plan=PLAN,
            image_job_id=fixed_image_job_id,
        )
        producer = FakeProducer(fail_image_submit_jobs={job_id})
        storage = FakeStorage()
        sup, _ = make_supervisor(repo, producer, storage)
        runner = AutoWorkerRunner(
            sup,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=4, base_poll_seconds=0.1, error_backoff_seconds=0.1, max_backoff_seconds=0.4),
            clock=lambda: BASE_NOW,
            sleep=lambda _s: asyncio.sleep(0),
        )
        await runner.run_forever(max_cycles=4, install_signals=False)
        self.assertEqual(repo.workflows[(job_id, 1)]['stage'], 'image')
        self.assertEqual(repo.workflows[(job_id, 1)]['state'], 'unknown')
        self.assertEqual(producer.image_submit_ids, [fixed_image_job_id])
        self.assertEqual(producer.image_lookup_ids, [])

        reconcile_worker = ExecutionWorker(repo, producer, storage, clock=lambda: BASE_NOW)
        await reconcile_worker.reconcile_image(job_id, 1)
        self.assertEqual(producer.image_submit_ids, [fixed_image_job_id])
        self.assertEqual(producer.image_lookup_ids, [fixed_image_job_id])
        self.assertTrue(repo.workflows[(job_id, 1)]['image_submitted'])

        await runner.run_forever(max_cycles=2, install_signals=False)
        self.assertEqual(repo.heads[job_id]['confirmed_revision'], 1)

    async def test_single_job_error_does_not_stop_loop_and_processes_next_safe_job(self):
        store_id = uuid4()
        bad_job, good_job = uuid4(), uuid4()
        repo = FakeExecutionRepository(max_active=4)
        repo.add_ad_job(store_id, bad_job)
        repo.add_ad_job(store_id, good_job)
        await repo.enqueue(store_id, bad_job, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(bad_job, 1), plan=PLAN)
        await repo.enqueue(store_id, good_job, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(good_job, 1), plan=PLAN)

        producer = FakeProducer(fail_brief_jobs={bad_job})
        sup, _ = make_supervisor(repo, producer, FakeStorage())
        runner = AutoWorkerRunner(
            sup,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=6, base_poll_seconds=0.1, error_backoff_seconds=0.1, max_backoff_seconds=0.4),
            clock=lambda: BASE_NOW,
            sleep=lambda _s: asyncio.sleep(0),
        )
        summary = await runner.run_forever(max_cycles=3, install_signals=False)
        self.assertGreaterEqual(summary.step_errors, 1)
        self.assertEqual(repo.workflows[(bad_job, 1)]['state'], 'unknown')
        self.assertEqual(sum(1 for op, jid in producer.calls if jid == bad_job), 1)
        self.assertEqual(repo.heads[good_job]['confirmed_revision'], 1)

    async def test_idle_backoff_caps_at_maximum_and_graceful_shutdown_waits_for_inflight_step(self):
        repo = FakeExecutionRepository()
        sup, _ = make_supervisor(repo, FakeProducer(), FakeStorage())
        delays: list[float] = []

        async def record_sleep(seconds: float):
            delays.append(seconds)

        runner = AutoWorkerRunner(
            sup,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(
                enabled=True,
                base_poll_seconds=1.0,
                backoff_factor=2.0,
                max_backoff_seconds=5.0,
            ),
            clock=lambda: BASE_NOW,
            sleep=record_sleep,
        )
        await runner.run_forever(max_cycles=6, install_signals=False)
        self.assertEqual(delays, [1.0, 2.0, 4.0, 5.0, 5.0])

        step_started = asyncio.Event()
        allow_finish = asyncio.Event()
        step_count = 0

        class SlowStepWorker:
            async def run_once(self) -> bool:
                nonlocal step_count
                step_count += 1
                step_started.set()
                await allow_finish.wait()
                return True

        runner2 = AutoWorkerRunner(
            SlowStepWorker(),
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=5),
            clock=lambda: BASE_NOW,
        )
        task = asyncio.create_task(runner2.run_forever(install_signals=False))
        await step_started.wait()
        runner2.request_shutdown(signal.SIGTERM.name)
        self.assertFalse(task.done())
        allow_finish.set()
        summary = await task
        self.assertTrue(summary.stopped_gracefully)
        self.assertEqual(step_count, 1)
        self.assertEqual(summary.steps_executed, 1)

        runner3 = AutoWorkerRunner(
            sup,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, base_poll_seconds=60.0, max_backoff_seconds=60.0),
            clock=lambda: BASE_NOW,
        )
        task3 = asyncio.create_task(runner3.run_forever(install_signals=False))
        await asyncio.sleep(0.02)
        runner3.request_shutdown(signal.SIGINT.name)
        summary3 = await asyncio.wait_for(task3, timeout=1.0)
        self.assertTrue(summary3.stopped_gracefully)

    async def test_logs_never_expose_secrets_tokens_dsn_r2_creds_or_raw_inputs(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        secret_store_name = 'SENSITIVE_RAW_STORE_NAME_999'
        snap = make_snapshot(store_id)
        snap['store']['name'] = secret_store_name
        repo.add_ad_job(store_id, job_id, snap)
        await repo.enqueue(store_id, job_id, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_id, 1), plan=PLAN)

        secret_payload = (
            'Authorization: Bearer eyJhbGciOiFAKE_JWT '
            'postgresql://executor:SUPER_SECRET_PW@db.example/postgres '
            'AWS_SECRET_ACCESS_KEY=R2_SECRET_999 '
            f'{secret_store_name}'
        )
        producer = FakeProducer(fail_brief_jobs={job_id}, secret_error_text=secret_payload)
        sup, _ = make_supervisor(repo, producer, FakeStorage())
        runner = AutoWorkerRunner(
            sup,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(enabled=True, max_steps_per_cycle=1),
            clock=lambda: BASE_NOW,
        )
        with self.assertLogs('app.services', level=logging.INFO) as captured:
            await runner.run_cycle()
        joined = '\n'.join(captured.output)
        for forbidden in ('eyJhbGciOi', 'SUPER_SECRET_PW', 'postgresql://', 'R2_SECRET_999', secret_store_name, 'Bearer'):
            self.assertNotIn(forbidden, joined)

    async def test_cli_entrypoint_is_disabled_by_default_and_blocks_unapproved_factory(self):
        self.assertEqual(run_ad_auto_worker.main([], environ={}), 0)
        self.assertEqual(run_ad_auto_worker.main(['--enable-auto-worker'], environ={}), 0)
        with self.assertRaises(ExecutionError) as caught:
            await run_ad_auto_worker.run_worker_process(
                'os:system',
                cli_enabled=True,
                environ={run_ad_auto_worker.FEATURE_FLAG_ENV: 'true'},
                install_signals=False,
            )
        self.assertEqual(caught.exception.code, 'AUTO_WORKER_FACTORY_NOT_APPROVED')

        # Unbounded generic ExecutionWorker is rejected by CLI entrypoint (BoundWorkerSupervisor required!)
        repo = FakeExecutionRepository()
        generic_worker = ExecutionWorker(repo, FakeProducer(), FakeStorage(), clock=lambda: BASE_NOW)

        @asynccontextmanager
        async def generic_runtime():
            yield AutoWorkerRunner(
                generic_worker,
                policy_gate=self._active_gate(),
                config=AutoWorkerConfig(enabled=True, base_poll_seconds=0.01, error_backoff_seconds=0.02, max_backoff_seconds=0.05),
                clock=lambda: BASE_NOW,
                sleep=lambda _s: asyncio.sleep(0),
            )

        with self.assertRaises(ExecutionError) as caught_generic:
            await run_ad_auto_worker.run_worker_process(
                None,
                cli_enabled=True,
                environ={run_ad_auto_worker.FEATURE_FLAG_ENV: 'true'},
                max_cycles=1,
                install_signals=False,
                factory_override=generic_runtime,
            )
        self.assertEqual(caught_generic.exception.code, 'AUTO_WORKER_FACTORY_NOT_APPROVED')

        # BoundWorkerSupervisor runtime runs cleanly when both flags are enabled
        sup, _ = make_supervisor(repo, FakeProducer(), FakeStorage())

        @asynccontextmanager
        async def bound_runtime():
            yield AutoWorkerRunner(
                sup,
                policy_gate=self._active_gate(),
                config=AutoWorkerConfig(enabled=True, base_poll_seconds=0.01, error_backoff_seconds=0.02, max_backoff_seconds=0.05),
                clock=lambda: BASE_NOW,
                sleep=lambda _s: asyncio.sleep(0),
            )

        summary = await run_ad_auto_worker.run_worker_process(
            None,
            cli_enabled=True,
            environ={run_ad_auto_worker.FEATURE_FLAG_ENV: 'true'},
            max_cycles=1,
            install_signals=False,
            factory_override=bound_runtime,
        )
        self.assertFalse(summary.disabled)
        self.assertTrue(summary.stopped_gracefully)
        self.assertEqual(summary.cycles, 1)

    async def test_transient_db_outage_backs_off_then_recovers_cleanly(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository()
        repo.add_ad_job(store_id, job_id)
        await repo.enqueue(store_id, job_id, uuid4(), SOURCE_SHA, BUDGETS, registration_request_key(job_id, 1), plan=PLAN)
        repo.unavailable = True

        producer = FakeProducer()
        sup, _ = make_supervisor(repo, producer, FakeStorage())
        delays: list[float] = []

        async def sleep_and_recover(seconds: float):
            delays.append(seconds)
            if len(delays) == 2:
                repo.unavailable = False

        runner = AutoWorkerRunner(
            sup,
            policy_gate=self._active_gate(),
            config=AutoWorkerConfig(
                enabled=True,
                max_steps_per_cycle=5,
                base_poll_seconds=0.5,
                error_backoff_seconds=1.0,
                backoff_factor=2.0,
                max_backoff_seconds=4.0,
            ),
            clock=lambda: BASE_NOW,
            sleep=sleep_and_recover,
        )
        summary = await runner.run_forever(max_cycles=4, install_signals=False)
        self.assertEqual(delays[:2], [1.0, 2.0])
        self.assertEqual(summary.step_errors, 2)
        self.assertEqual(repo.heads[job_id]['confirmed_revision'], 1)
