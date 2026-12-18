"""Default-disabled bound v6z6 auto-worker factory aligned with permit handoff contracts.

Entrypoint: `app.services.auto_worker_v6z6:create_runtime` (matches CLI allowlist).
Disabled by default: requires explicit `QUOKKA_AUTO_WORKER_ENABLED=true` AND an
explicit private profile path (`QUOKKA_AUTO_WORKER_PROFILE`). Performs zero DB,
LLM, Image, or R2 calls on import or while disabled.

Stage separation:
- `brief`: runs via `ExecutionWorker.run_brief_once()`
  BEFORE Image permit issuance; Image bridge is strictly disabled during brief.
- `image` / `channel` / `post`: require verified `FileBindingPermitProvider`
  (issue-result, intake-approval, job-permit, open.json, 3-way HTTP/Worker/Intake
  runtime SHA checks, mock_only rejection, expiry check, duplicate-response guard)
  The image stage additionally requires authenticated `/readyz` with open admission.
  Channel/Post recovery validates binding, pins and the collection permit without
  asking the new-generation readiness endpoint to reopen admission.
"""
import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

from app.core.database import close_database, open_database
from app.core.management_database import SourceReaderDatabase, load_source_reader_database
from app.owner_source_storage import create_worker_read_storage
from app.security.store_access import OwnerError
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
from app.services.ad_execution import ExecutionError, RevisionBinding, positive
from app.services.ad_execution_sql import WORKFLOW_CONTEXT, revision_binding
from app.services.ad_permit_handoff import (
    FileBindingPermitProvider,
    FilePermitReceiptLedger,
    ImageRuntimePins,
    PermitReceiptLedger,
)
from app.services.image_candidate import image_json_sha256
from app.services.image_client import ImageAccess
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_producer import V6ImageBridge, assemble_worker
from app.services.llm_ad_stages import LLMAdStages
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPError, json_bytes
from app.services.source_assets import JobSourceReader, SourceArtifact
from app.services.v6z6_image_http import NativeHTTPRoute, RUNTIME
from app.services.v6z6_native_config import NativeRuntime, _path, _private_object
from app.services.v6z6_native_factory import assemble_native_worker
from app.services.v6z6_package_check import check_image_intake_contracts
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
    + " AND ($2::uuid IS NULL OR (w.job_id = $2 AND w.revision = $3::integer))"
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
    + " AND ($2::uuid IS NULL OR (w.job_id = $2 AND w.revision = $3::integer))"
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
        target = self.executor_repository.target_binding
        job_id, revision = (target.job_id, target.revision) if target else (None, None)
        async with self.executor_repository.transaction() as connection:
            wf_rows = await connection.fetch(RUNNABLE_WORKFLOWS_SQL, limit, job_id, revision)
            for row in wf_rows:
                stage = row['stage']
                if stage not in ('brief', 'image', 'post'):
                    continue
                rb = _stdlib_binding(row)
                if target is not None and rb != target:
                    raise ExecutionError("BINDING_SCOPE_MISMATCH")
                key = (rb.job_id, rb.revision, stage)
                if key not in seen:
                    seen.add(key)
                    candidates.append(RunnableBindingCandidate(rb, stage))
            if len(candidates) < limit:
                ch_rows = await connection.fetch(RUNNABLE_CHANNELS_SQL, limit - len(candidates), job_id, revision)
                for row in ch_rows:
                    rb = _stdlib_binding(row)
                    if target is not None and rb != target:
                        raise ExecutionError("BINDING_SCOPE_MISMATCH")
                    key = (rb.job_id, rb.revision, 'channel')
                    if key not in seen:
                        seen.add(key)
                        candidates.append(RunnableBindingCandidate(rb, 'channel'))
        return tuple(candidates[:limit])


class V6ImageReadyzChecker:
    """Check the collection permit for reads; require live readiness only for submission."""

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
            stage_kind not in ('image', 'channel', 'post')
            or type(binding) is not RevisionBinding
            or type(permit) is not BindingPermit
            or not permit.matches_binding(binding)
            or not permit.is_authorized(now, require_submission=stage_kind == 'image')
            or not permit.scope
            or permit.http_runtime_sha256 != self.runtime_pins.http_sha256
            or permit.worker_runtime_sha256 != self.runtime_pins.worker_sha256
            or permit.intake_runtime_sha256 != self.runtime_pins.intake_sha256
        ):
            raise ExecutionError('BINDING_PERMIT_MISMATCH')

        if stage_kind != 'image':
            return True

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

        async def permitted_credentials(target, purpose, remaining):
            access = await self.image_credentials(target, purpose, remaining)
            if (target != binding or not permit.is_authorized(
                    datetime.now(timezone.utc), require_submission=purpose == 'submit')):
                raise ExecutionError('BINDING_PERMIT_REQUIRED')
            return access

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
                permitted_credentials,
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


class ScopedNativeWorker:
    """Check the registered source before running a step on the approved binding."""

    def __init__(self, native, source_reader, storage, request_id, reservation_id, gate):
        self.native = native
        self.source_reader = source_reader
        self.storage = storage
        self.request_id = request_id
        self.reservation_id = reservation_id
        self.gate = gate

    async def verify_source(self, binding):
        if binding != self.native.binding:
            raise ExecutionError('BINDING_SCOPE_MISMATCH')
        try:
            async with asyncio.timeout(10):
                source = await self.source_reader.resolve_job_source(binding.store_id, binding.job_id)
                metadata = self.native.photo_asset
                if (source.source_asset_id != binding.source_asset_id
                        or source.source_sha256 != binding.source_sha256
                        or source.store_intro != self.native.store_intro
                        or source.featured_description != self.native.featured_description
                        or (source.content_type, source.byte_length, source.width, source.height)
                        != (metadata['content_type'], metadata['byte_length'], metadata['width'], metadata['height'])):
                    raise ExecutionError('SOURCE_BINDING_REJECTED')
                artifact = SourceArtifact(binding.store_id, source.source_asset_id,
                                          source.content_type, source.byte_length, source.source_sha256)
                body = await self.storage.fetch((binding.store_id, source.source_asset_id), artifact, 5)
                current = await self.source_reader.resolve_job_source(binding.store_id, binding.job_id)
                if body != self.native.photo or current != source:
                    raise ExecutionError('SOURCE_BINDING_REJECTED')
        except (OwnerError, TimeoutError):
            raise ExecutionError('SOURCE_BINDING_REJECTED') from None

    async def resolve_permit_expectations(self, binding):
        if binding != self.native.binding:
            raise ExecutionError('BINDING_SCOPE_MISMATCH')
        approval = self.native.approval()
        async with self.native.repository.transaction() as connection:
            body = await connection.fetchval(
                "SELECT l.response_body FROM ad_execution.llm_stage_results l "
                "JOIN ad_execution.workflows w USING(job_id,revision) "
                "WHERE l.job_id=$1 AND l.revision=$2 AND w.image_job_id=$3 AND l.stage='brief'",
                binding.job_id, binding.revision, binding.image_job_id)
        if body is None:
            raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
        brief_sha = hashlib.sha256(bytes(body)).hexdigest()
        if brief_sha != approval.get('brief_body_sha256', approval.get('brief_sha256')):
            raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
        return dict(scope=self.native.route.scope, brief_sha256=brief_sha,
                    owner_sha256=image_json_sha256(self.native.request['job']),
                    prepared_sha256=hashlib.sha256(
                        json_bytes(self.native.request['prepared'], 32768, sort_keys=True)).hexdigest(),
                    request_id=self.request_id, reservation_id=self.reservation_id)

    @asynccontextmanager
    async def open_brief_worker(self, binding):
        await self.verify_source(binding)
        if not await self.gate.allow_execution(datetime.now(timezone.utc)):
            raise ExecutionError('AUTO_WORKER_EXECUTION_WINDOW_CLOSED')
        previous = self.native._require_image_approval
        self.native._require_image_approval = False
        try:
            yield BoundExecutionUnit(binding, self.native.worker, binding, binding)
        finally:
            self.native._require_image_approval = previous

    @asynccontextmanager
    async def open_bound_worker(self, binding, permit):
        self.native.approval()
        await self.verify_source(binding)
        now = datetime.now(timezone.utc)
        if not permit.is_authorized(now, require_submission=False) or not await self.gate.allow_execution(now):
            raise ExecutionError('BINDING_PERMIT_REQUIRED')
        previous = self.native._image_operation_guard
        self.native._image_operation_guard = lambda purpose: permit.is_authorized(
            datetime.now(timezone.utc), require_submission=purpose == 'submit')
        try:
            yield BoundExecutionUnit(binding, self.native.worker, binding, permit.binding)
        finally:
            self.native._image_operation_guard = previous


_AUTO_PROFILE_FIELDS = {
    'native_profile_file', 'execution_window', 'signals_root', 'open_signal_file',
    'receipt_state_dir', 'permit_request_id', 'permit_reservation_id',
}


def create_runtime(environ=None):
    """Build the opt-in worker for one already registered, approved native binding."""
    source = os.environ if environ is None else environ
    if source.get(FEATURE_FLAG_ENV, '').strip().lower() != 'true':
        raise ExecutionError('AUTO_WORKER_DISABLED')
    profile_path = source.get(PROFILE_PATH_ENV, '').strip()
    if not profile_path:
        raise ExecutionError('AUTO_WORKER_PROFILE_REQUIRED')
    profile = _private_object(profile_path, 32768)
    if set(profile) != _AUTO_PROFILE_FIELDS:
        raise ExecutionError('AUTO_WORKER_PROFILE_REJECTED')
    try:
        window = profile['execution_window']
        if type(window) is not dict or set(window) != {
                'approved', 'policy_id', 'valid_from', 'expires_at', 'max_steps'}:
            raise ValueError()
        policy_id = UUID(window['policy_id'])
        gate = WindowedExecutionPolicyGate(
            window['approved'], str(policy_id), datetime.fromisoformat(window['valid_from']),
            datetime.fromisoformat(window['expires_at']), window['max_steps'])
        request_id = UUID(profile['permit_request_id'])
        reservation_id = UUID(profile['permit_reservation_id'])
        signals_root = Path(_path(profile['signals_root']))
        open_signal = Path(_path(profile['open_signal_file']))
        ledger = FilePermitReceiptLedger(Path(_path(profile['receipt_state_dir'])))
        native_path = _path(profile['native_profile_file'])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ExecutionError('AUTO_WORKER_PROFILE_REJECTED') from None

    @asynccontextmanager
    async def open_runtime():
        if not await gate.allow_execution(datetime.now(timezone.utc)):
            raise ExecutionError('AUTO_WORKER_EXECUTION_WINDOW_CLOSED')
        settings = load_source_reader_database(source)
        async with AsyncExitStack() as resources:
            native = await resources.enter_async_context(NativeRuntime(str(native_path)))
            row = await native.repository.workflow_status(native.binding.job_id, native.binding.revision)
            if row is None or _stdlib_binding(row) != native.binding:
                raise ExecutionError('BINDING_SCOPE_MISMATCH')
            prepared = json.loads(row['prepared_input'])
            expected = {'_backend_llm_format': 'v6z6', 'request': native.request['prepared']}
            if json_bytes(prepared, 32768, sort_keys=True) != json_bytes(expected, 32768, sort_keys=True):
                raise ExecutionError('SOURCE_BINDING_REJECTED')
            source_pool = await open_database(settings)
            resources.push_async_callback(close_database, source_pool, settings.connect_timeout)
            source_reader = JobSourceReader(SourceReaderDatabase(source_pool))
            storage = await resources.enter_async_context(create_worker_read_storage())
            worker = ScopedNativeWorker(native, source_reader, storage, request_id, reservation_id, gate)
            await worker.verify_source(native.binding)
            image = native.profile['image']
            pins = ImageRuntimePins(image['http_sha256'], image['worker_sha256'], native.profile['intake_sha256'])
            permit_provider = FileBindingPermitProvider(
                signals_root=signals_root, open_signal_path=open_signal, runtime_pins=pins,
                expected_policy_id=policy_id, facts_resolver=worker, receipt_ledger=ledger)
            supervisor = BoundWorkerSupervisor(
                selector=SQLRunnableBindingSelector(native.repository), permit_provider=permit_provider,
                worker_factory=worker, brief_worker_factory=worker,
                readyz_checker=V6ImageReadyzChecker(native.image, native.image_credentials, pins))
            yield AutoWorkerRunner(supervisor, policy_gate=gate, config=AutoWorkerConfig(
                enabled=True, max_steps_per_cycle=1, max_total_steps=gate.max_steps))

    return open_runtime()
