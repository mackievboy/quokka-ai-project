"""Default-disabled bound v6z6 auto-worker factory aligned with permit handoff contracts.

Entrypoint: `app.services.auto_worker_v6z6:create_runtime` (matches CLI allowlist).
Disabled by default: requires explicit `QUOKKA_AUTO_WORKER_ENABLED=true` AND an
explicit private profile path (`QUOKKA_AUTO_WORKER_PROFILE`). Performs zero DB,
LLM, Image, or R2 calls on import or while disabled.

Stage separation:
- `brief`: runs via `V6BriefBoundWorkerFactory` (`ExecutionWorker.run_brief_once()`)
  BEFORE Image permit issuance; Image bridge is strictly disabled during brief.
- `image` / `channel` / `post`: require verified `FileBindingPermitProvider`
  (issue-result, intake-approval, job-permit, open.json, 3-way HTTP/Worker/Intake
  runtime SHA checks, mock_only rejection, expiry check, duplicate-response guard)
  AND authenticated `V6ImageReadyzChecker` (`/readyz` HTTP runtime SHA + open
  admission check for `image`) BEFORE assembling the bound worker or claiming DB.
"""
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

from app.core.database import close_database, open_database
from app.core.management_database import SourceReaderDatabase
from app.services.ad_auto_coordinator import (
    AdmissionCoordinator,
    CoordinatorConfig,
)
from app.services.ad_auto_cost import SQLExecutionPolicyProvider
from app.services.ad_auto_sql import SQLAdmissionSourceProvider, SQLRegistrationInspector
from app.services.ad_auto_worker import (
    AutoWorkerConfig,
    AutoWorkerRunner,
    BindingPermit,
    BoundExecutionUnit,
    BoundWorkerSupervisor,
    RunnableBindingCandidate,
    StageKind,
    WindowedExecutionPolicyGate,
)
from app.services.ad_execution import Budgets, EnginePin, ExecutionError, RevisionBinding, WorkflowPlan, positive
from app.services.ad_execution_sql import WORKFLOW_CONTEXT, revision_binding
from app.services.ad_permit_handoff import (
    FileBindingPermitProvider,
    FilePermitReceiptLedger,
    ImageRuntimePins,
    PermitReceiptLedger,
)
from app.services.image_client import ImageAccess
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_producer import V6ImageBridge, assemble_worker
from app.services.llm_ad_stages import LLMAdStages
from app.services.pipeline import ExecutionWorker
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPError
from app.services.source_assets import JobSourceReader
from app.services.v6z6_current_input import SQLCurrentInputReader
from app.services.v6z6_image_http import NativeHTTPRoute, RUNTIME
from app.services.v6z6_native_config import (
    _database,
    _path,
    _private_bytes,
    _private_object,
    _service,
    audit_current_reader,
    project_business,
)
from app.services.v6z6_native_factory import assemble_native_worker
from app.services.v6z6_package_check import check_image_intake_contracts, check_llm_contracts
from app.services.v6z6_validation import ImageLimits, V6SourceResolver

FEATURE_FLAG_ENV = 'QUOKKA_AUTO_WORKER_ENABLED'
PROFILE_PATH_ENV = 'QUOKKA_AUTO_WORKER_PROFILE'

RUNNABLE_WORKFLOWS_SQL = (
    WORKFLOW_CONTEXT
    + " WHERE w.state = 'queued' AND w.revision = h.current_revision"
    + " AND COALESCE(w.prepared_input->>'_backend_llm_format', 'legacy') = 'v6z6'"
    + " AND NOT r.cancel_requested AND (r.deadline IS NULL OR r.deadline > clock_timestamp())"
    + " AND (w.stage <> 'post' OR EXISTS("
    + "   SELECT 1 FROM ad_execution.attempts a"
    + "   WHERE a.job_id = w.job_id AND a.revision = w.revision"
    + "     AND a.channel = 'sns' AND a.state = 'stored'))"
    + " ORDER BY w.updated_at, w.job_id LIMIT $1"
)

RUNNABLE_CHANNELS_SQL = (
    WORKFLOW_CONTEXT
    + " WHERE w.image_submitted AND w.state <> 'held' AND w.revision = h.current_revision"
    + " AND COALESCE(w.prepared_input->>'_backend_llm_format', 'legacy') = 'v6z6'"
    + " AND NOT r.cancel_requested AND (r.deadline IS NULL OR r.deadline > clock_timestamp())"
    + " AND EXISTS("
    + "   SELECT 1 FROM ad_execution.attempts a"
    + "   WHERE a.job_id = w.job_id AND a.revision = w.revision AND a.state = 'queued')"
    + " ORDER BY w.updated_at, w.job_id LIMIT $1"
)


def _stdlib_binding(row) -> RevisionBinding:
    rb = revision_binding(row)
    return RevisionBinding(
        UUID(str(rb.store_id)),
        UUID(str(rb.job_id)),
        rb.revision,
        rb.snapshot_sha256,
        UUID(str(rb.source_asset_id)),
        rb.source_sha256,
        UUID(str(rb.image_job_id)),
        rb.image_revision,
        rb.engine,
    )


class SQLRunnableBindingSelector:
    """Read-only selector returning stage-tagged v6z6 RevisionBindings without claiming leases."""

    def __init__(self, executor_repository: V6ExecutionRepository):
        if type(executor_repository) is not V6ExecutionRepository:
            raise ValueError('V6ExecutionRepository is required.')
        self.executor_repository = executor_repository

    async def select_runnable_bindings(self, limit: int) -> tuple[RunnableBindingCandidate, ...]:
        positive(limit, 50)
        candidates: list[RunnableBindingCandidate] = []
        seen: set[tuple[UUID, int, StageKind]] = set()
        async with self.executor_repository.transaction() as connection:
            wf_rows = await connection.fetch(RUNNABLE_WORKFLOWS_SQL, limit)
            for row in wf_rows:
                stage = row['stage']
                if stage not in ('brief', 'image', 'post'):
                    continue
                rb = _stdlib_binding(row)
                key = (rb.job_id, rb.revision, stage)
                if key not in seen:
                    seen.add(key)
                    candidates.append(RunnableBindingCandidate(rb, stage))
            if len(candidates) < limit:
                ch_rows = await connection.fetch(RUNNABLE_CHANNELS_SQL, limit - len(candidates))
                for row in ch_rows:
                    rb = _stdlib_binding(row)
                    key = (rb.job_id, rb.revision, 'channel')
                    if key not in seen:
                        seen.add(key)
                        candidates.append(RunnableBindingCandidate(rb, 'channel'))
        return tuple(candidates[:limit])


class V6ImageReadyzChecker:
    """Verifies authenticated Image /readyz (HTTP runtime SHA + admission state) before DB claim."""

    def __init__(
        self,
        image_http: ServiceHTTP,
        image_credentials: Callable[[RevisionBinding, str, float], Awaitable[ImageAccess]],
        runtime_pins: ImageRuntimePins,
        *,
        timeout_seconds: float = 10.0,
    ):
        if type(image_http) is not ServiceHTTP or not callable(image_credentials):
            raise ExecutionError('INVALID_V6_HTTP_CONFIGURATION')
        if type(runtime_pins) is not ImageRuntimePins:
            raise ExecutionError('INVALID_IMAGE_RUNTIME_PIN')
        self.image_http = image_http
        self.image_credentials = image_credentials
        self.runtime_pins = runtime_pins
        self.timeout_seconds = timeout_seconds

    async def check_ready(
        self,
        binding: RevisionBinding,
        permit: BindingPermit,
        *,
        stage_kind: StageKind,
        now: datetime,
    ) -> bool:
        if (
            type(binding) is not RevisionBinding
            or type(permit) is not BindingPermit
            or not permit.matches_binding(binding)
            or not permit.is_authorized(now)
            or not permit.scope
            or permit.http_runtime_sha256 != self.runtime_pins.http_sha256
            or permit.worker_runtime_sha256 != self.runtime_pins.worker_sha256
            or permit.intake_runtime_sha256 != self.runtime_pins.intake_sha256
        ):
            raise ExecutionError('BINDING_PERMIT_MISMATCH')

        access = await self.image_credentials(binding, 'readyz', self.timeout_seconds)
        if (
            type(access) is not ImageAccess
            or access.store_id != binding.store_id
            or access.scope != permit.scope
            or type(access.credential) is not ServiceCredential
        ):
            raise ExecutionError('IMAGE_SCOPE_MISMATCH')

        try:
            value = await self.image_http.request(
                'GET',
                f'/stores/{permit.scope}/readyz',
                remaining=self.timeout_seconds,
                credential=access.credential,
                pin_headers={
                    'X-Image-Store-Id': str(binding.store_id),
                    'X-Image-Engine-Version': binding.engine.version,
                    'X-Image-Engine-Sha256': binding.engine.package_sha256,
                    'X-Image-Execution-Mode': 'personal-live',
                },
                runtime_headers={
                    'x-image-runtime-revision': RUNTIME,
                    'x-image-runtime-sha256': self.runtime_pins.http_sha256,
                },
                send_runtime_headers=True,
                require_no_store=True,
                limit=4096,
            )
        except ServiceHTTPError:
            return False
        if (
            type(value) is not dict
            or value.get('status') != 'ready'
            or value.get('mode') != 'personal-live'
            or value.get('engine_version') != binding.engine.version
            or value.get('runtime') != RUNTIME
            or value.get('runtime_sha256') != self.runtime_pins.http_sha256
            or type(value.get('generation_ready')) is not bool
            or value.get('launcher_ready') is not True
            or value.get('simulated_transport') is not False
            or type(value.get('new_generation_admission')) is not bool
        ):
            return False
        # Submitting a new Image job requires live admission open!
        if stage_kind == 'image' and value.get('new_generation_admission') is not True:
            return False
        return True


def _closed_image_bridge() -> V6ImageBridge:
    async def _blocked(*_args, **_kwargs):
        raise ExecutionError('V6_IMAGE_GENERATION_NOT_READY')

    return V6ImageBridge(_blocked, _blocked, _blocked, _blocked, _blocked, _blocked, generation_ready=True)


class V6BriefBoundWorkerFactory:
    """Assembles a binding-scoped brief-only worker before Image permit issuance."""

    def __init__(
        self,
        *,
        make_scoped_repository: Callable[[RevisionBinding], V6ExecutionRepository],
        llm_http: ServiceHTTP,
        llm_credentials: Callable,
        source_resolver_factory: Callable[[RevisionBinding], Callable],
        current_input_factory: Callable[[RevisionBinding], Callable],
        limits: ImageLimits,
        storage: object,
        llm_adapter_factory: Callable | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.make_scoped_repository = make_scoped_repository
        self.llm_http = llm_http
        self.llm_credentials = llm_credentials
        self.source_resolver_factory = source_resolver_factory
        self.current_input_factory = current_input_factory
        self.limits = limits
        self.storage = storage
        self.llm_adapter_factory = llm_adapter_factory
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @asynccontextmanager
    async def open_brief_worker(self, binding: RevisionBinding):
        if type(binding) is not RevisionBinding or binding.revision != 1:
            raise ExecutionError('INVALID_V6_TRIAL_BINDING')
        scoped_repo = self.make_scoped_repository(binding)
        if type(scoped_repo) is not V6ExecutionRepository or scoped_repo.target_binding != binding:
            raise ExecutionError('BINDING_SCOPE_MISMATCH')
        guard = V6SourceResolver(
            binding,
            self.source_resolver_factory(binding),
            self.current_input_factory(binding),
            self.limits,
        )
        if self.llm_adapter_factory is not None:
            llm = self.llm_adapter_factory(binding)
        else:
            def no_post(*_args):
                raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE')

            llm = LLMAdStages.from_official_wheel(
                self.llm_http, credentials=self.llm_credentials, verify_image=no_post
            )
        worker = assemble_worker(
            scoped_repo, llm, guard, _closed_image_bridge(), self.storage, require_receipt=True
        )
        yield BoundExecutionUnit(
            binding=binding,
            worker=worker,
            target_binding=binding,
            permit_binding=binding,
        )


class V6PermittedBoundWorkerFactory:
    """Assembles a binding-scoped full worker ONLY after permit + 3-way runtime SHA verification."""

    def __init__(
        self,
        *,
        make_scoped_repository: Callable[[RevisionBinding], V6ExecutionRepository],
        llm_http: ServiceHTTP,
        llm_credentials: Callable,
        image_http: ServiceHTTP,
        image_credentials: Callable,
        source_resolver_factory: Callable[[RevisionBinding, BindingPermit], Callable],
        current_input_factory: Callable[[RevisionBinding, BindingPermit], Callable],
        saved_brief_factory: Callable[[RevisionBinding, BindingPermit], Callable],
        business_projection: Callable,
        storage: object,
        runtime_pins: ImageRuntimePins,
        intake_manifest: bytes,
        limits: ImageLimits,
        receipt_ledger: PermitReceiptLedger | None = None,
        worker_assembler: Callable | None = None,
        remaining_seconds: float = 10.0,
    ):
        if type(runtime_pins) is not ImageRuntimePins:
            raise ExecutionError('INVALID_IMAGE_RUNTIME_PIN')
        check_image_intake_contracts(intake_manifest, runtime_pins.intake_sha256)
        self.make_scoped_repository = make_scoped_repository
        self.llm_http = llm_http
        self.llm_credentials = llm_credentials
        self.image_http = image_http
        self.image_credentials = image_credentials
        self.source_resolver_factory = source_resolver_factory
        self.current_input_factory = current_input_factory
        self.saved_brief_factory = saved_brief_factory
        self.business_projection = business_projection
        self.storage = storage
        self.runtime_pins = runtime_pins
        self.intake_manifest = intake_manifest
        self.limits = limits
        self.receipt_ledger = receipt_ledger
        self.worker_assembler = worker_assembler
        self.remaining_seconds = remaining_seconds

    @asynccontextmanager
    async def open_bound_worker(self, binding: RevisionBinding, permit: BindingPermit):
        if (
            type(binding) is not RevisionBinding
            or type(permit) is not BindingPermit
            or not permit.matches_binding(binding)
            or permit.approved is not True
            or permit.allow_purchased_credits is not True
            or not permit.scope
            or permit.http_runtime_sha256 != self.runtime_pins.http_sha256
            or permit.worker_runtime_sha256 != self.runtime_pins.worker_sha256
            or permit.intake_runtime_sha256 != self.runtime_pins.intake_sha256
        ):
            raise ExecutionError('BINDING_PERMIT_MISMATCH')

        scoped_repo = self.make_scoped_repository(binding)
        if type(scoped_repo) is not V6ExecutionRepository or scoped_repo.target_binding != binding:
            raise ExecutionError('BINDING_SCOPE_MISMATCH')

        route = NativeHTTPRoute(
            binding,
            permit.scope,
            self.runtime_pins.http_sha256,
            self.runtime_pins.worker_sha256,
        )
        source_reader = self.source_resolver_factory(binding, permit)
        current_reader = self.current_input_factory(binding, permit)
        saved_brief = self.saved_brief_factory(binding, permit)

        if self.worker_assembler is not None:
            worker = await self.worker_assembler(
                scoped_repo, route, permit, source_reader, current_reader, saved_brief
            )
        else:
            worker = await assemble_native_worker(
                scoped_repo,
                self.llm_http,
                self.llm_credentials,
                self.image_http,
                route,
                self.image_credentials,
                source_reader,
                current_reader,
                self.business_projection,
                saved_brief,
                self.storage,
                limits=self.limits,
                remaining=self.remaining_seconds,
                intake_manifest=self.intake_manifest,
                intake_sha256=self.runtime_pins.intake_sha256,
                image_approved=True,
            )

        yield BoundExecutionUnit(
            binding=binding,
            worker=worker,
            target_binding=binding,
            permit_binding=permit.binding,
        )


def create_runtime(environ=None):
    """Approved CLI entrypoint; fails closed by default unless explicitly enabled."""
    source = os.environ if environ is None else environ
    if source.get(FEATURE_FLAG_ENV, '').strip().lower() != 'true':
        raise ExecutionError('AUTO_WORKER_DISABLED')
    profile_path = source.get(PROFILE_PATH_ENV, '').strip()
    if not profile_path:
        raise ExecutionError('AUTO_WORKER_PROFILE_REQUIRED')
    return _DefaultDisabledAutoWorkerRuntime(profile_path)


class _DefaultDisabledAutoWorkerRuntime:
    """Validates private profile boundaries while remaining fail-closed until live issuers are wired."""

    def __init__(self, profile_path: str):
        profile = _private_object(profile_path, 32768)
        required = {
            'executor_dsn_file',
            'executor_ca_file',
            'source_dsn_file',
            'source_ca_file',
            'current_dsn_file',
            'current_ca_file',
            'current_read_login',
            'cost_dsn_file',
            'cost_ca_file',
            'policy_id',
            'intake_manifest_file',
            'signals_root',
            'open_signal_file',
            'receipt_state_dir',
            'runtime_pins',
            'llm',
            'image',
            'r2',
            'limits',
        }
        if not required <= set(profile):
            raise ExecutionError('AUTO_WORKER_PROFILE_REJECTED')
        pins_obj = profile['runtime_pins']
        if type(pins_obj) is not dict or set(pins_obj) != {'http_sha256', 'worker_sha256', 'intake_sha256'}:
            raise ExecutionError('AUTO_WORKER_PROFILE_REJECTED')
        self.runtime_pins = ImageRuntimePins(**pins_obj)
        intake_bytes = _private_bytes(_path(profile['intake_manifest_file']), 32768)
        check_image_intake_contracts(intake_bytes, self.runtime_pins.intake_sha256)
        self.profile = profile

    async def __aenter__(self):
        # Live R2 per-object credential issuer & store->scope resolver must be explicitly supplied
        # once Infra/Image deployment contracts are activated; never open shared DB or call models here.
        raise ExecutionError('AUTO_WORKER_LIVE_FACTORY_NOT_ACTIVATED')

    async def __aexit__(self, exc_type, exc, tb):
        return False
