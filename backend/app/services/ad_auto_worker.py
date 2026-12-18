"""Standalone automatic worker framework around per-binding ExecutionWorker steps.

Designed to run in a dedicated backend worker process — never inside FastAPI
HTTP request handlers or BackgroundTasks.

Per-binding v6z6 boundary:
- Production v6z6 execution requires `V6ExecutionRepository(target_binding=...)`
  and per-binding Image approval/permit verification.
- `BoundWorkerSupervisor` selects candidate runnable bindings, verifies each
  binding's approval, Image permit, execution window, and cost reservation
  BEFORE assembling a binding-scoped worker or claiming any DB stage, and
  executes at most one `worker.run_once()` step per call.
- Mixing another job's binding, `image_job_id`, `source_sha256`, engine pin,
  or permit fails closed (`BINDING_PERMIT_MISMATCH` / `BINDING_SCOPE_MISMATCH`)
  with zero DB claims and zero external calls.
"""
import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timezone
import inspect
import logging
import math
import re
import signal
from typing import Literal, Protocol
from uuid import UUID

from app.services.ad_auto_coordinator import AdmissionCoordinator, CoordinatorTickResult
from app.services.ad_execution import EnginePin, ExecutionError, RevisionBinding, digest, positive

LOGGER = logging.getLogger(__name__)
_SAFE_LABEL_RE = re.compile(r'^[A-Za-z0-9._:-]{1,128}$')
_SCOPE_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,31}$')
StageKind = Literal['brief', 'image', 'channel', 'post']


class StepWorker(Protocol):
    """Minimal single-step execution boundary (satisfied by BoundWorkerSupervisor)."""

    async def run_once(self) -> bool: ...


class ExecutionPolicyGate(Protocol):
    """Fail-closed runtime gate verifying active execution/cost authority."""

    async def allow_execution(self, now: datetime) -> bool: ...


class DisabledExecutionPolicyGate:
    """Default fail-closed gate: blocks all execution until explicit policy is wired."""

    async def allow_execution(self, now: datetime) -> bool:
        return False


def _require_aware_utc(value: datetime, code: str = 'INVALID_WORKER_CONFIG') -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ExecutionError(code)
    return value.astimezone(timezone.utc)


def _require_safe_label(value: str, code: str = 'INVALID_EXECUTION_POLICY') -> str:
    if type(value) is not str or _SAFE_LABEL_RE.fullmatch(value) is None:
        raise ExecutionError(code)
    return value


@dataclass(frozen=True, repr=False)
class WindowedExecutionPolicyGate:
    """Explicit execution/cost policy gate with approval flag, window, and step cap."""

    approved: bool
    cost_policy_id: str
    valid_from: datetime
    expires_at: datetime
    max_steps: int
    used_steps: int = 0

    def __post_init__(self):
        if type(self.approved) is not bool:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        _require_safe_label(self.cost_policy_id, 'INVALID_EXECUTION_POLICY')
        valid_from = _require_aware_utc(self.valid_from, 'INVALID_EXECUTION_POLICY')
        expires_at = _require_aware_utc(self.expires_at, 'INVALID_EXECUTION_POLICY')
        if valid_from >= expires_at:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        positive(self.max_steps, 1_000_000)
        if type(self.used_steps) is not int or self.used_steps < 0:
            raise ExecutionError('INVALID_EXECUTION_POLICY')

    async def allow_execution(self, now: datetime) -> bool:
        current = _require_aware_utc(now, 'INVALID_EXECUTION_POLICY')
        return (
            self.approved is True
            and _require_aware_utc(self.valid_from, 'INVALID_EXECUTION_POLICY')
            <= current
            < _require_aware_utc(self.expires_at, 'INVALID_EXECUTION_POLICY')
            and self.used_steps < self.max_steps
        )


@dataclass(frozen=True, repr=False)
class BindingPermit:
    """Verified per-binding approval, Image permit, execution window, and cost reservation."""

    binding: RevisionBinding
    store_id: UUID
    job_id: UUID
    revision: int
    image_job_id: UUID
    source_sha256: str
    engine: EnginePin
    approved: bool
    image_permit_ref: str
    cost_reservation_ref: str
    valid_from: datetime
    expires_at: datetime
    max_executions: int = 1
    used_executions: int = 1
    scope: str | None = None
    http_runtime_sha256: str | None = None
    worker_runtime_sha256: str | None = None
    intake_runtime_sha256: str | None = None
    brief_sha256: str | None = None
    owner_sha256: str | None = None
    request_id: UUID | None = None
    policy_id: UUID | None = None
    reservation_id: UUID | None = None
    reserved_millicredits: int | None = None
    intake_approval_sha256: str | None = None
    job_permit_sha256: str | None = None
    issue_result_sha256: str | None = None
    open_nonce: str | None = None
    submit_until: datetime | None = None
    allow_purchased_credits: bool = True
    image_revision: int = 1

    def __post_init__(self):
        if type(self.binding) is not RevisionBinding:
            raise ExecutionError('BINDING_PERMIT_MISMATCH')
        self.binding.__post_init__()
        for identifier in (self.store_id, self.job_id, self.image_job_id):
            if not isinstance(identifier, UUID):
                raise ExecutionError('BINDING_PERMIT_MISMATCH')
        positive(self.revision, 2147483647)
        positive(self.image_revision, 2147483647)
        digest(self.source_sha256)
        if type(self.engine) is not EnginePin:
            raise ExecutionError('BINDING_PERMIT_MISMATCH')
        if type(self.approved) is not bool or type(self.allow_purchased_credits) is not bool:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        _require_safe_label(self.image_permit_ref, 'INVALID_EXECUTION_POLICY')
        _require_safe_label(self.cost_reservation_ref, 'INVALID_EXECUTION_POLICY')
        valid_from = _require_aware_utc(self.valid_from, 'INVALID_EXECUTION_POLICY')
        expires_at = _require_aware_utc(self.expires_at, 'INVALID_EXECUTION_POLICY')
        if valid_from >= expires_at:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        positive(self.max_executions, 1_000_000)
        if type(self.used_executions) is not int or self.used_executions < 0:
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        if self.scope is not None and (type(self.scope) is not str or _SCOPE_RE.fullmatch(self.scope) is None):
            raise ExecutionError('BINDING_PERMIT_MISMATCH')
        for sha_field in (
            self.http_runtime_sha256,
            self.worker_runtime_sha256,
            self.intake_runtime_sha256,
            self.brief_sha256,
            self.owner_sha256,
            self.intake_approval_sha256,
            self.job_permit_sha256,
            self.issue_result_sha256,
        ):
            if sha_field is not None:
                digest(sha_field)
        for opt_id in (self.request_id, self.policy_id, self.reservation_id):
            if opt_id is not None and not isinstance(opt_id, UUID):
                raise ExecutionError('INVALID_EXECUTION_POLICY')
        if self.reserved_millicredits is not None and (
            type(self.reserved_millicredits) is not int
            or not 1 <= self.reserved_millicredits <= 9_007_199_254_740_991
        ):
            raise ExecutionError('INVALID_EXECUTION_POLICY')
        if self.open_nonce is not None:
            _require_safe_label(self.open_nonce, 'INVALID_EXECUTION_POLICY')
        if self.submit_until is not None:
            _require_aware_utc(self.submit_until, 'INVALID_EXECUTION_POLICY')

    def matches_binding(self, expected: RevisionBinding) -> bool:
        if type(expected) is not RevisionBinding:
            return False
        return (
            self.binding == expected
            and self.store_id == expected.store_id
            and self.job_id == expected.job_id
            and self.revision == expected.revision
            and self.image_job_id == expected.image_job_id
            and self.image_revision == expected.image_revision
            and self.source_sha256 == expected.source_sha256
            and self.engine == expected.engine
        )

    def is_authorized(self, now: datetime, *, require_submission: bool = True) -> bool:
        current = _require_aware_utc(now, 'INVALID_EXECUTION_POLICY')
        if require_submission and self.submit_until is not None and current >= _require_aware_utc(self.submit_until, 'INVALID_EXECUTION_POLICY'):
            return False
        return (
            self.approved is True
            and self.allow_purchased_credits is True
            and _require_aware_utc(self.valid_from, 'INVALID_EXECUTION_POLICY')
            <= current
            < _require_aware_utc(self.expires_at, 'INVALID_EXECUTION_POLICY')
            and self.used_executions <= self.max_executions
        )


@dataclass(frozen=True, repr=False)
class RunnableBindingCandidate:
    """Runnable binding with its current workflow stage kind (brief vs image/channel/post)."""

    binding: RevisionBinding
    stage_kind: StageKind

    def __post_init__(self):
        if type(self.binding) is not RevisionBinding or self.stage_kind not in ('brief', 'image', 'channel', 'post'):
            raise ExecutionError('BINDING_SCOPE_MISMATCH')


@dataclass(frozen=True, repr=False)
class BoundExecutionUnit:
    """Single-binding ExecutionWorker scoped strictly to one verified RevisionBinding."""

    binding: RevisionBinding
    worker: StepWorker
    target_binding: RevisionBinding
    permit_binding: RevisionBinding

    def verify_scope(self, expected: RevisionBinding) -> None:
        if (
            type(expected) is not RevisionBinding
            or self.binding != expected
            or self.target_binding != expected
            or self.permit_binding != expected
            or not callable(getattr(self.worker, 'run_once', None))
        ):
            raise ExecutionError('BINDING_SCOPE_MISMATCH')
        repository = getattr(self.worker, 'repository', None)
        if repository is not None and hasattr(repository, 'target_binding'):
            if getattr(repository, 'target_binding') != expected:
                raise ExecutionError('BINDING_SCOPE_MISMATCH')


class BindingSelector(Protocol):
    """Lists runnable RevisionBindings (or stage-tagged candidates) without claiming a DB stage lease."""

    async def select_runnable_bindings(
        self, limit: int
    ) -> Sequence[RevisionBinding | RunnableBindingCandidate]: ...


class BindingPermitProvider(Protocol):
    """Loads per-binding approval, Image permit, window, and cost reservation."""

    async def get_permit(self, binding: RevisionBinding, now: datetime) -> BindingPermit | None: ...


class BriefWorkerFactory(Protocol):
    """Assembles a brief-only binding-scoped ExecutionWorker before Image permit issuance."""

    def open_brief_worker(
        self, binding: RevisionBinding
    ) -> AbstractAsyncContextManager[BoundExecutionUnit]: ...


class ImageReadyzChecker(Protocol):
    """Verifies authenticated Image /readyz (HTTP runtime SHA + admission state) before DB claim."""

    async def check_ready(
        self, binding: RevisionBinding, permit: BindingPermit, *, stage_kind: StageKind, now: datetime
    ) -> bool: ...


class BoundWorkerFactory(Protocol):
    """Assembles a binding-scoped ExecutionWorker only after permit verification."""

    def open_bound_worker(
        self, binding: RevisionBinding, permit: BindingPermit
    ) -> AbstractAsyncContextManager[BoundExecutionUnit]: ...


class DisabledBindingSelector:
    """Default fail-closed binding selector."""

    async def select_runnable_bindings(self, limit: int) -> tuple[RevisionBinding, ...]:
        return ()


class DisabledBindingPermitProvider:
    """Default fail-closed permit provider."""

    async def get_permit(self, binding: RevisionBinding, now: datetime) -> BindingPermit | None:
        return None


class DisabledBoundWorkerFactory:
    """Default fail-closed factory; refuses to assemble any live worker."""

    def open_bound_worker(
        self, binding: RevisionBinding, permit: BindingPermit
    ) -> AbstractAsyncContextManager[BoundExecutionUnit]:
        raise ExecutionError('BOUND_WORKER_FACTORY_DISABLED')


class BoundWorkerSupervisor:
    """Selects a runnable binding, verifies its permit/readiness, and runs one bound worker step.

    Two-stage permit boundary:
    - `brief` stage (when `brief_worker_factory` is supplied and candidate is tagged `'brief'`):
      runs `worker.run_brief_once()` BEFORE Image permit issuance (never claims image/channel/post).
    - `image` / `channel` / `post` stages:
      require verified `BindingPermit` (issue-result, intake-approval, job-permit, open.json,
      separate HTTP/Worker/Intake runtime SHAs, duplicate-response guard) AND optional
      `readyz_checker` verification BEFORE assembling the worker or claiming any DB stage.
    """

    def __init__(
        self,
        *,
        selector: BindingSelector | None = None,
        permit_provider: BindingPermitProvider | None = None,
        worker_factory: BoundWorkerFactory | None = None,
        brief_worker_factory: BriefWorkerFactory | None = None,
        readyz_checker: ImageReadyzChecker | None = None,
        max_candidates_per_step: int = 4,
        clock: Callable[[], datetime] | None = None,
    ):
        positive(max_candidates_per_step, 50)
        self.selector = selector or DisabledBindingSelector()
        self.permit_provider = permit_provider or DisabledBindingPermitProvider()
        self.worker_factory = worker_factory or DisabledBoundWorkerFactory()
        self.brief_worker_factory = brief_worker_factory
        self.readyz_checker = readyz_checker
        self.max_candidates_per_step = max_candidates_per_step
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.permit_denials = 0
        self.scope_rejections = 0
        self.readyz_denials = 0

    def _validate_permit(self, binding: RevisionBinding, permit: BindingPermit | None, now: datetime, *, stage_kind: StageKind = 'image') -> bool:
        if permit is None:
            self.permit_denials += 1
            return False
        if type(permit) is not BindingPermit or not permit.matches_binding(binding):
            self.scope_rejections += 1
            raise ExecutionError('BINDING_PERMIT_MISMATCH')
        if not permit.is_authorized(now, require_submission=stage_kind == 'image'):
            self.permit_denials += 1
            return False
        return True

    async def _check_readyz(
        self, binding: RevisionBinding, permit: BindingPermit, *, stage_kind: StageKind, now: datetime
    ) -> bool:
        if self.readyz_checker is None:
            return True
        ready = await self.readyz_checker.check_ready(
            binding, permit, stage_kind=stage_kind, now=now
        )
        if ready is not True:
            self.readyz_denials += 1
            return False
        return True

    async def run_brief_once_for(self, binding: RevisionBinding) -> bool:
        """Execute at most one brief-only step before Image permit issuance."""
        if type(binding) is not RevisionBinding:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if self.brief_worker_factory is None:
            raise ExecutionError('BOUND_WORKER_FACTORY_DISABLED')
        async with self.brief_worker_factory.open_brief_worker(binding) as unit:
            if type(unit) is not BoundExecutionUnit:
                self.scope_rejections += 1
                raise ExecutionError('BINDING_SCOPE_MISMATCH')
            unit.verify_scope(binding)
            run_brief = getattr(unit.worker, 'run_brief_once', None)
            if not callable(run_brief):
                self.scope_rejections += 1
                raise ExecutionError('BINDING_SCOPE_MISMATCH')
            return bool(await run_brief())

    async def run_once_for(self, binding: RevisionBinding, *, stage_kind: StageKind = 'image') -> bool:
        """Verify permit + readyz strictly for one binding, assemble its bound worker, and run 1 step."""
        if type(binding) is not RevisionBinding:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        now = _require_aware_utc(self.clock(), 'INVALID_EXECUTION_POLICY')
        permit = await self.permit_provider.get_permit(binding, now)
        if not self._validate_permit(binding, permit, now):
            raise ExecutionError('BINDING_PERMIT_REQUIRED')
        assert permit is not None
        if not await self._check_readyz(binding, permit, stage_kind=stage_kind, now=now):
            raise ExecutionError('IMAGE_NOT_READY')
        async with self.worker_factory.open_bound_worker(binding, permit) as unit:
            if type(unit) is not BoundExecutionUnit:
                self.scope_rejections += 1
                raise ExecutionError('BINDING_SCOPE_MISMATCH')
            unit.verify_scope(binding)
            return bool(await unit.worker.run_once())

    async def run_once(self) -> bool:
        """Select runnable bindings, run brief pre-permit or image/channel/post post-permit."""
        now = _require_aware_utc(self.clock(), 'INVALID_EXECUTION_POLICY')
        candidates = tuple(await self.selector.select_runnable_bindings(self.max_candidates_per_step))[
            : self.max_candidates_per_step
        ]
        for entry in candidates:
            if type(entry) is RunnableBindingCandidate:
                binding = entry.binding
                stage_kind: StageKind = entry.stage_kind
            elif type(entry) is RevisionBinding:
                binding = entry
                stage_kind = 'image'
            else:
                self.scope_rejections += 1
                raise ExecutionError('BINDING_SCOPE_MISMATCH')

            if stage_kind == 'brief' and self.brief_worker_factory is not None:
                if await self.run_brief_once_for(binding):
                    return True
                continue

            permit = await self.permit_provider.get_permit(binding, now)
            if not self._validate_permit(binding, permit, now, stage_kind=stage_kind):
                LOGGER.info(
                    'Bound-worker supervisor skipped unauthorized binding: job_id=%s revision=%s',
                    binding.job_id,
                    binding.revision,
                )
                continue
            assert permit is not None
            if not await self._check_readyz(binding, permit, stage_kind=stage_kind, now=now):
                LOGGER.info(
                    'Bound-worker supervisor skipped non-ready binding: job_id=%s revision=%s stage=%s',
                    binding.job_id,
                    binding.revision,
                    stage_kind,
                )
                continue
            async with self.worker_factory.open_bound_worker(binding, permit) as unit:
                if type(unit) is not BoundExecutionUnit:
                    self.scope_rejections += 1
                    raise ExecutionError('BINDING_SCOPE_MISMATCH')
                unit.verify_scope(binding)
                progressed = bool(await unit.worker.run_once())
                if progressed:
                    return True
        return False


@dataclass(frozen=True, repr=False)
class AutoWorkerConfig:
    """Bounded worker loop settings. Feature flag is disabled by default."""

    enabled: bool = False
    max_steps_per_cycle: int = 4
    base_poll_seconds: float = 1.0
    max_backoff_seconds: float = 30.0
    backoff_factor: float = 2.0
    error_backoff_seconds: float = 2.0
    max_total_steps: int | None = None

    def __post_init__(self):
        if type(self.enabled) is not bool:
            raise ExecutionError('INVALID_WORKER_CONFIG')
        positive(self.max_steps_per_cycle, 50)
        for value, upper in (
            (self.base_poll_seconds, 60.0),
            (self.max_backoff_seconds, 300.0),
            (self.error_backoff_seconds, 300.0),
        ):
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= upper:
                raise ExecutionError('INVALID_WORKER_CONFIG')
        if self.max_backoff_seconds < self.base_poll_seconds:
            raise ExecutionError('INVALID_WORKER_CONFIG')
        if self.max_backoff_seconds < self.error_backoff_seconds:
            raise ExecutionError('INVALID_WORKER_CONFIG')
        if (
            type(self.backoff_factor) not in (int, float)
            or not math.isfinite(self.backoff_factor)
            or not 1.0 <= self.backoff_factor <= 4.0
        ):
            raise ExecutionError('INVALID_WORKER_CONFIG')
        if self.max_total_steps is not None:
            positive(self.max_total_steps, 1_000_000)


@dataclass(frozen=True, repr=False)
class WorkerCycleResult:
    disabled: bool = False
    policy_denied: bool = False
    stopped: bool = False
    coordinator: CoordinatorTickResult | None = None
    steps_executed: int = 0
    step_errors: int = 0
    error_codes: tuple[str, ...] = ()
    idle: bool = True


@dataclass(frozen=True, repr=False)
class WorkerRunSummary:
    disabled: bool = False
    cycles: int = 0
    steps_executed: int = 0
    registered: int = 0
    step_errors: int = 0
    policy_denials: int = 0
    stopped_gracefully: bool = False


class AutoWorkerRunner:
    """Runs bounded poll cycles over AdmissionCoordinator + BoundWorkerSupervisor/StepWorker."""

    def __init__(
        self,
        worker: StepWorker,
        *,
        coordinator: AdmissionCoordinator | None = None,
        policy_gate: ExecutionPolicyGate | Callable[[datetime], Awaitable[bool] | bool] | None = None,
        config: AutoWorkerConfig | None = None,
        clock: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ):
        self.worker = worker
        self.coordinator = coordinator
        self.policy_gate = policy_gate if policy_gate is not None else DisabledExecutionPolicyGate()
        self.config = config or AutoWorkerConfig()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._sleep = sleep
        self._stop_event = asyncio.Event()
        self._idle_streak = 0
        self._error_streak = 0
        self._total_steps = 0

    @property
    def shutdown_requested(self) -> bool:
        return self._stop_event.is_set()

    def request_shutdown(self, reason: str = 'signal') -> None:
        if not self._stop_event.is_set():
            LOGGER.info('Auto-worker shutdown requested: reason=%s', reason)
            self._stop_event.set()

    async def _policy_allowed(self, now: datetime) -> bool:
        try:
            gate = self.policy_gate
            if hasattr(gate, 'allow_execution'):
                result = gate.allow_execution(now)
            elif callable(gate):
                result = gate(now)
            else:
                return False
            if inspect.isawaitable(result):
                result = await result
            return result is True
        except Exception:
            LOGGER.warning('Auto-worker execution policy evaluation failed; fail closed.')
            return False

    def next_idle_delay(self) -> float:
        exponent = max(0, self._idle_streak - 1)
        delay = self.config.base_poll_seconds * (self.config.backoff_factor ** exponent)
        return min(self.config.max_backoff_seconds, float(delay))

    def next_error_delay(self) -> float:
        exponent = max(0, self._error_streak - 1)
        delay = self.config.error_backoff_seconds * (self.config.backoff_factor ** exponent)
        return min(self.config.max_backoff_seconds, float(delay))

    async def _wait_backoff(self, seconds: float) -> None:
        if self._stop_event.is_set() or seconds <= 0:
            return
        if self._sleep is not None:
            sleep_task = asyncio.create_task(self._sleep(seconds))
            stop_task = asyncio.create_task(self._stop_event.wait())
            done, pending = await asyncio.wait(
                (sleep_task, stop_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                if task is sleep_task and not task.cancelled():
                    task.result()
            return
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except TimeoutError:
            pass

    async def run_cycle(self) -> WorkerCycleResult:
        if not self.config.enabled:
            return WorkerCycleResult(disabled=True, idle=True)
        if self._stop_event.is_set():
            return WorkerCycleResult(stopped=True, idle=True)

        now = _require_aware_utc(self.clock())
        if not await self._policy_allowed(now):
            return WorkerCycleResult(policy_denied=True, idle=True)

        coordinator_result: CoordinatorTickResult | None = None
        error_codes: list[str] = []
        step_errors = 0

        if self.coordinator is not None and not self._stop_event.is_set():
            try:
                coordinator_result = await self.coordinator.register_pending(now=now)
            except asyncio.CancelledError:
                raise
            except ExecutionError as error:
                step_errors += 1
                error_codes.append(error.code)
                LOGGER.warning('Auto-worker coordinator error: code=%s', error.code)
                if error.code == 'EXECUTOR_UNAVAILABLE':
                    return WorkerCycleResult(
                        coordinator=coordinator_result,
                        steps_executed=0,
                        step_errors=step_errors,
                        error_codes=tuple(error_codes),
                        idle=True,
                    )
            except Exception:
                step_errors += 1
                error_codes.append('COORDINATOR_ERROR')
                LOGGER.warning('Auto-worker coordinator encountered an unexpected error.')

        steps_executed = 0
        for _ in range(self.config.max_steps_per_cycle):
            if self._stop_event.is_set():
                break
            if self.config.max_total_steps is not None and self._total_steps >= self.config.max_total_steps:
                break
            step_now = _require_aware_utc(self.clock())
            if not await self._policy_allowed(step_now):
                return WorkerCycleResult(
                    policy_denied=True,
                    coordinator=coordinator_result,
                    steps_executed=steps_executed,
                    step_errors=step_errors,
                    error_codes=tuple(error_codes),
                    idle=(steps_executed == 0),
                )
            try:
                progressed = await self.worker.run_once()
            except asyncio.CancelledError:
                raise
            except ExecutionError as error:
                step_errors += 1
                error_codes.append(error.code)
                LOGGER.warning('Auto-worker step isolated error: code=%s', error.code)
                if error.code == 'EXECUTOR_UNAVAILABLE':
                    break
                continue
            except Exception:
                step_errors += 1
                error_codes.append('WORKER_STEP_ERROR')
                LOGGER.warning('Auto-worker step isolated unexpected error.')
                continue

            if not progressed:
                break
            steps_executed += 1
            self._total_steps += 1

        registered = coordinator_result.registered if coordinator_result else 0
        idle = (steps_executed == 0 and registered == 0)
        return WorkerCycleResult(
            coordinator=coordinator_result,
            steps_executed=steps_executed,
            step_errors=step_errors,
            error_codes=tuple(error_codes),
            idle=idle,
        )

    def _install_signal_handlers(self, loop: asyncio.AbstractEventLoop) -> list[int]:
        installed: list[int] = []
        for signum in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(signum, self.request_shutdown, signum.name)
                installed.append(signum)
            except (NotImplementedError, RuntimeError, ValueError):
                pass
        return installed

    def _remove_signal_handlers(self, loop: asyncio.AbstractEventLoop, installed: list[int]) -> None:
        for signum in installed:
            try:
                loop.remove_signal_handler(signum)
            except (NotImplementedError, RuntimeError, ValueError):
                pass

    async def run_forever(
        self,
        *,
        max_cycles: int | None = None,
        install_signals: bool = True,
    ) -> WorkerRunSummary:
        if not self.config.enabled:
            LOGGER.info('Auto-worker disabled by feature flag; exiting without external calls.')
            return WorkerRunSummary(disabled=True, stopped_gracefully=True)

        if max_cycles is not None:
            positive(max_cycles, 1_000_000)

        loop = asyncio.get_running_loop()
        installed = self._install_signal_handlers(loop) if install_signals else []
        cycles = steps_executed = registered = step_errors = policy_denials = 0
        try:
            while not self._stop_event.is_set():
                if max_cycles is not None and cycles >= max_cycles:
                    break
                if self.config.max_total_steps is not None and self._total_steps >= self.config.max_total_steps:
                    break

                cycle = await self.run_cycle()
                cycles += 1
                steps_executed += cycle.steps_executed
                step_errors += cycle.step_errors
                if cycle.coordinator is not None:
                    registered += cycle.coordinator.registered
                if cycle.policy_denied:
                    policy_denials += 1

                if self._stop_event.is_set():
                    break
                if max_cycles is not None and cycles >= max_cycles:
                    break
                if self.config.max_total_steps is not None and self._total_steps >= self.config.max_total_steps:
                    break

                if cycle.steps_executed > 0 or (cycle.coordinator and cycle.coordinator.registered > 0):
                    self._idle_streak = 0
                    self._error_streak = 0
                    continue

                if cycle.step_errors > 0:
                    self._error_streak += 1
                    self._idle_streak = 0
                    await self._wait_backoff(self.next_error_delay())
                else:
                    self._idle_streak += 1
                    self._error_streak = 0
                    await self._wait_backoff(self.next_idle_delay())
        finally:
            self._remove_signal_handlers(loop, installed)

        return WorkerRunSummary(
            disabled=False,
            cycles=cycles,
            steps_executed=steps_executed,
            registered=registered,
            step_errors=step_errors,
            policy_denials=policy_denials,
            stopped_gracefully=True,
        )
