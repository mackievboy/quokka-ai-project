"""Synthetic regressions for permit handoff verification, 2-stage supervisor, and default-disabled v6z6 bound factory."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

TESTS_DIR = str(Path(__file__).resolve().parent)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import httpx

from app.schemas.ad_jobs import InputSnapshot, JobView
from app.services.ad_auto_worker import (
    BoundExecutionUnit,
    BoundWorkerSupervisor,
    RunnableBindingCandidate,
)
from app.services.ad_execution import (
    Budgets,
    EnginePin,
    ExecutionError,
    RevisionBinding,
    WorkflowPlan,
    snapshot_hash,
)
from app.services.ad_permit_handoff import (
    FileBindingPermitProvider,
    FilePermitReceiptLedger,
    ImageRuntimePins,
    PermitOutboxWriter,
    PermitWindow,
    owner_job_sha256,
    verify_permit_signals,
)
from app.services.auto_worker_v6z6 import (
    FEATURE_FLAG_ENV,
    PROFILE_PATH_ENV,
    ScopedNativeWorker,
    SQLRunnableBindingSelector,
    V6ImageReadyzChecker,
    V6PermittedBoundWorkerFactory,
    create_runtime,
)
from app.services.image_client import ImageAccess
from app.services.pipeline import ExecutionWorker
from app.services.service_http import ServiceCredential, ServiceHTTP, json_bytes
from app.services.source_assets import CompletedJobSource, original_key, prepare_job_input
from app.services.v6z6_current_input import SQLCurrentInputReader
from app.services.v6z6_image_http import RUNTIME
from app.services.v6z6_validation import ImageLimits, prepare_v6_input

from test_ad_auto_worker import (
    BUDGETS,
    FakeExecutionRepository,
    FakeProducer,
    FakeStorage,
    SOURCE_BYTES,
    SOURCE_SHA,
    make_snapshot,
)
from test_service_adapters import credential, settings as http_settings
from test_v6z6_validation import intake_manifest
from test_ad_auto_worker import run_ad_auto_worker


BASE_NOW = datetime(2026, 12, 17, 11, 0, 0, tzinfo=timezone.utc)
# Exact 3-way runtime SHA pins from backend-permit-handoff-20261217.zip VERIFICATION.md
HTTP_RUNTIME_SHA = 'daceae41e15af672f9360cc83c957b4797e974fd95d5443928886f041f0b4c5f'
WORKER_RUNTIME_SHA = '475c6e715d8ebb241df6b2004fe07ea65296aaa4c9117879c3b675518f786bf9'
INTAKE_RUNTIME_SHA = 'dfd508e6f6eaac1780ec7ff214e6e0e71452c898fa0ac4ba883a76dbcbb9003b'
RUNTIME_PINS = ImageRuntimePins(
    http_sha256=HTTP_RUNTIME_SHA,
    worker_sha256=WORKER_RUNTIME_SHA,
    intake_sha256=INTAKE_RUNTIME_SHA,
)
ENGINE = EnginePin('X-050-rc1', '5eea8af7e9a71d29cc059d9f039fe04aa37e6e53988f1d32b794d522b0f9371b')
PLAN = WorkflowPlan(engine=ENGINE, brief_seconds=60, image_submit_seconds=60, post_seconds=60)
SCOPE = 'demo-fixture'
POLICY_ID = UUID('00000000-0000-4000-8000-000000000002')
ACTOR_ID = UUID('00000000-0000-4000-8000-000000000003')


def _write_0600(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, 0o600)
    return path


def _build_permit_artifacts(
    binding: RevisionBinding,
    *,
    scope: str = SCOPE,
    policy_id: UUID = POLICY_ID,
    request_id: UUID | None = None,
    brief_sha256: str | None = None,
    owner_sha256: str | None = None,
    prepared_sha256: str | None = None,
    permit_expires_at: datetime | None = None,
    open_submit_until: datetime | None = None,
    intake_runtime_sha: str = INTAKE_RUNTIME_SHA,
    worker_runtime_sha: str = WORKER_RUNTIME_SHA,
    allow_purchased_credits: bool = True,
    open_status: str = 'open',
    issue_overrides: dict | None = None,
    intake_binding_overrides: dict | None = None,
    job_permit_overrides: dict | None = None,
) -> dict:
    req_id = request_id or uuid4()
    brief_sha = brief_sha256 or hashlib.sha256(b'{"content":{"appeal":"ok"},"issues":[]}').hexdigest()
    owner_sha = owner_sha256 or owner_job_sha256({'product': '예시 붕어빵', 'facts': '국내산 팥', 'year': 2026, 'state': 'ready', 'business': {'mark': '예시 푸드트럭', 'place': '예시 공원 입구', 'price': '3,000원', 'date': '12월 17일(목)', 'time': '09:00\u201321:00'}})
    prep_sha = prepared_sha256 or hashlib.sha256(b'{"store":{},"today":{}}').hexdigest()
    expires = permit_expires_at or (BASE_NOW + timedelta(minutes=20))
    open_until = open_submit_until or (BASE_NOW + timedelta(minutes=15))

    intake_binding = {
        'store_id': str(binding.store_id),
        'scope': scope,
        'backend_job_id': str(binding.job_id),
        'backend_revision': binding.revision,
        'image_job_id': str(binding.image_job_id),
        'image_revision': binding.image_revision,
        'source_asset_id': str(binding.source_asset_id),
        'source_sha256': binding.source_sha256,
        'snapshot_sha256': binding.snapshot_sha256,
        'engine_version': binding.engine.version,
        'engine_package_sha256': binding.engine.package_sha256,
    }
    if intake_binding_overrides:
        intake_binding.update(intake_binding_overrides)

    intake_obj = {
        'binding': intake_binding,
        'brief_body_sha256': brief_sha,
        'owner_sha256': owner_sha,
        'prepared_sha256': prep_sha,
        'request_sha256': prep_sha,
        'runtime_sha256': intake_runtime_sha,
    }
    intake_bytes = json_bytes(intake_obj, 65536, sort_keys=True)

    job_permit_obj = {
        'allow_purchased_credits': allow_purchased_credits,
        'brief_sha256': brief_sha,
        'expires_at': expires.isoformat(),
        'image_job_id': str(binding.image_job_id),
        'owner_sha256': owner_sha,
        'photo_sha256': binding.source_sha256,
        'runtime_sha256': worker_runtime_sha,
        'scope': scope,
        'store_id': str(binding.store_id),
    }
    if job_permit_overrides:
        job_permit_obj.update(job_permit_overrides)
    job_permit_bytes = json_bytes(job_permit_obj, 65536, sort_keys=True)

    issue_obj = {
        'status': 'issued',
        'request_id': str(req_id),
        'policy_id': str(policy_id),
        'backend_job_id': str(binding.job_id),
        'backend_revision': binding.revision,
        'image_job_id': str(binding.image_job_id),
        'image_revision': binding.image_revision,
        'brief_sha256': brief_sha,
        'reserved_millicredits': 10000,
        'permit_expires_at': expires.isoformat(),
        'intake_approval_sha256': hashlib.sha256(intake_bytes).hexdigest(),
        'job_permit_sha256': hashlib.sha256(job_permit_bytes).hexdigest(),
    }
    if issue_overrides:
        issue_obj.update(issue_overrides)
    issue_bytes = json_bytes(issue_obj, 65536, sort_keys=True)

    open_obj = {
        'status': open_status,
        'nonce': 'open-nonce-synthetic-0001',
        'submit_until': open_until.isoformat(),
        'scope': scope,
        'image_job_id': str(binding.image_job_id),
    }
    open_bytes = json_bytes(open_obj, 4096, sort_keys=True)

    return {
        'request_id': req_id,
        'brief_sha256': brief_sha,
        'owner_sha256': owner_sha,
        'prepared_sha256': prep_sha,
        'issue_bytes': issue_bytes,
        'intake_bytes': intake_bytes,
        'job_permit_bytes': job_permit_bytes,
        'open_bytes': open_bytes,
    }


class PermitHandoffVerificationTests(IsolatedAsyncioTestCase):
    def _binding(self) -> RevisionBinding:
        return RevisionBinding(
            store_id=uuid4(),
            job_id=uuid4(),
            revision=1,
            snapshot_sha256=hashlib.sha256(b'snap').hexdigest(),
            source_asset_id=uuid4(),
            source_sha256=SOURCE_SHA,
            image_job_id=uuid4(),
            image_revision=1,
            engine=ENGINE,
        )

    def test_verify_permit_signals_accepts_exact_contract_and_separates_three_runtime_shas(self):
        binding = self._binding()
        arts = _build_permit_artifacts(binding)
        bundle = verify_permit_signals(
            binding=binding,
            expected_scope=SCOPE,
            runtime_pins=RUNTIME_PINS,
            expected_policy_id=POLICY_ID,
            expected_brief_sha256=arts['brief_sha256'],
            expected_owner_sha256=arts['owner_sha256'],
            expected_prepared_sha256=arts['prepared_sha256'],
            issue_result_bytes=arts['issue_bytes'],
            intake_approval_bytes=arts['intake_bytes'],
            job_permit_bytes=arts['job_permit_bytes'],
            open_signal_bytes=arts['open_bytes'],
            now=BASE_NOW,
        )
        permit = bundle.to_binding_permit(valid_from=BASE_NOW - timedelta(minutes=1))
        self.assertEqual(permit.http_runtime_sha256, HTTP_RUNTIME_SHA)
        self.assertEqual(permit.worker_runtime_sha256, WORKER_RUNTIME_SHA)
        self.assertEqual(permit.intake_runtime_sha256, INTAKE_RUNTIME_SHA)
        self.assertTrue(permit.is_authorized(BASE_NOW))

        # Swapping HTTP SHA into job-permit.json (expects WORKER SHA) MUST fail!
        swapped_worker = _build_permit_artifacts(binding, worker_runtime_sha=HTTP_RUNTIME_SHA)
        with self.assertRaises(ExecutionError) as err_w:
            verify_permit_signals(
                binding=binding,
                expected_scope=SCOPE,
                runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID,
                expected_brief_sha256=swapped_worker['brief_sha256'],
                expected_owner_sha256=swapped_worker['owner_sha256'],
                expected_prepared_sha256=swapped_worker['prepared_sha256'],
                issue_result_bytes=swapped_worker['issue_bytes'],
                intake_approval_bytes=swapped_worker['intake_bytes'],
                job_permit_bytes=swapped_worker['job_permit_bytes'],
                open_signal_bytes=swapped_worker['open_bytes'],
                now=BASE_NOW,
            )
        self.assertEqual(err_w.exception.code, 'PERMIT_RUNTIME_SHA_MISMATCH')

        # Swapping WORKER SHA into intake-approval.json (expects INTAKE SHA) MUST fail!
        swapped_intake = _build_permit_artifacts(binding, intake_runtime_sha=WORKER_RUNTIME_SHA)
        with self.assertRaises(ExecutionError) as err_i:
            verify_permit_signals(
                binding=binding,
                expected_scope=SCOPE,
                runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID,
                expected_brief_sha256=swapped_intake['brief_sha256'],
                expected_owner_sha256=swapped_intake['owner_sha256'],
                expected_prepared_sha256=swapped_intake['prepared_sha256'],
                issue_result_bytes=swapped_intake['issue_bytes'],
                intake_approval_bytes=swapped_intake['intake_bytes'],
                job_permit_bytes=swapped_intake['job_permit_bytes'],
                open_signal_bytes=swapped_intake['open_bytes'],
                now=BASE_NOW,
            )
        self.assertEqual(err_i.exception.code, 'PERMIT_RUNTIME_SHA_MISMATCH')

    def test_mock_only_expiry_digest_and_binding_mismatches_rejected(self):
        binding = self._binding()

        # 1. mock_only / mock_received rejected
        for mock_payload in (
            {'mock_only': True, 'status': 'mock_received'},
            {'mock_only': True, 'status': 'issued'},
        ):
            arts = _build_permit_artifacts(binding, issue_overrides=mock_payload)
            with self.assertRaises(ExecutionError) as caught:
                verify_permit_signals(
                    binding=binding,
                    expected_scope=SCOPE,
                    runtime_pins=RUNTIME_PINS,
                    expected_policy_id=POLICY_ID,
                    expected_brief_sha256=arts['brief_sha256'],
                    expected_owner_sha256=arts['owner_sha256'],
                    expected_prepared_sha256=arts['prepared_sha256'],
                    issue_result_bytes=arts['issue_bytes'],
                    intake_approval_bytes=arts['intake_bytes'],
                    job_permit_bytes=arts['job_permit_bytes'],
                    open_signal_bytes=arts['open_bytes'],
                    now=BASE_NOW,
                )
            self.assertEqual(caught.exception.code, 'PERMIT_MOCK_RESPONSE_REJECTED')

        # 2. Expired permit or expired open.json
        for kw in (
            {'permit_expires_at': BASE_NOW - timedelta(seconds=1)},
            {'open_submit_until': BASE_NOW - timedelta(seconds=1)},
        ):
            arts = _build_permit_artifacts(binding, **kw)
            with self.assertRaises(ExecutionError) as caught:
                verify_permit_signals(
                    binding=binding,
                    expected_scope=SCOPE,
                    runtime_pins=RUNTIME_PINS,
                    expected_policy_id=POLICY_ID,
                    expected_brief_sha256=arts['brief_sha256'],
                    expected_owner_sha256=arts['owner_sha256'],
                    expected_prepared_sha256=arts['prepared_sha256'],
                    issue_result_bytes=arts['issue_bytes'],
                    intake_approval_bytes=arts['intake_bytes'],
                    job_permit_bytes=arts['job_permit_bytes'],
                    open_signal_bytes=arts['open_bytes'],
                    now=BASE_NOW,
                )
            self.assertEqual(caught.exception.code, 'PERMIT_EXPIRED')

        # 3. Closed open.json rejected
        closed_arts = _build_permit_artifacts(binding, open_status='closed')
        with self.assertRaises(ExecutionError) as err_closed:
            verify_permit_signals(
                binding=binding,
                expected_scope=SCOPE,
                runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID,
                expected_brief_sha256=closed_arts['brief_sha256'],
                expected_owner_sha256=closed_arts['owner_sha256'],
                expected_prepared_sha256=closed_arts['prepared_sha256'],
                issue_result_bytes=closed_arts['issue_bytes'],
                intake_approval_bytes=closed_arts['intake_bytes'],
                job_permit_bytes=closed_arts['job_permit_bytes'],
                open_signal_bytes=closed_arts['open_bytes'],
                now=BASE_NOW,
            )
        self.assertEqual(err_closed.exception.code, 'PERMIT_OPEN_SIGNAL_INVALID')

        # 4. Binding mismatch & allow_purchased_credits=False & raw digest tamper
        arts_bad_store = _build_permit_artifacts(binding, intake_binding_overrides={'store_id': str(uuid4())})
        with self.assertRaises(ExecutionError) as err_bind:
            verify_permit_signals(
                binding=binding,
                expected_scope=SCOPE,
                runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID,
                expected_brief_sha256=arts_bad_store['brief_sha256'],
                expected_owner_sha256=arts_bad_store['owner_sha256'],
                expected_prepared_sha256=arts_bad_store['prepared_sha256'],
                issue_result_bytes=arts_bad_store['issue_bytes'],
                intake_approval_bytes=arts_bad_store['intake_bytes'],
                job_permit_bytes=arts_bad_store['job_permit_bytes'],
                open_signal_bytes=arts_bad_store['open_bytes'],
                now=BASE_NOW,
            )
        self.assertEqual(err_bind.exception.code, 'BINDING_PERMIT_MISMATCH')

        arts_good = _build_permit_artifacts(binding)
        with self.assertRaises(ExecutionError) as err_tamper:
            verify_permit_signals(
                binding=binding,
                expected_scope=SCOPE,
                runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID,
                expected_brief_sha256=arts_good['brief_sha256'],
                expected_owner_sha256=arts_good['owner_sha256'],
                expected_prepared_sha256=arts_good['prepared_sha256'],
                issue_result_bytes=arts_good['issue_bytes'],
                intake_approval_bytes=arts_good['intake_bytes'] + b' ',
                job_permit_bytes=arts_good['job_permit_bytes'],
                open_signal_bytes=arts_good['open_bytes'],
                now=BASE_NOW,
            )
        self.assertEqual(err_tamper.exception.code, 'PERMIT_DIGEST_MISMATCH')

    def test_outbox_writer_supports_same_request_id_recovery_and_blocks_conflict(self):
        binding = self._binding()
        brief_bytes = b'{"content":{"appeal":"ok"},"issues":[]}'
        submission_bytes = b'{"binding":{}}'
        window = PermitWindow(
            backend_job_id=binding.job_id,
            backend_revision=1,
            image_job_id=binding.image_job_id,
            image_revision=1,
            brief_sha256=hashlib.sha256(brief_bytes).hexdigest(),
            submit_until=BASE_NOW + timedelta(minutes=5),
            db_expires_at=BASE_NOW + timedelta(minutes=15),
            r2_expires_at=BASE_NOW + timedelta(minutes=20),
            llm_expires_at=BASE_NOW + timedelta(minutes=30),
        )
        req_id, resv_id = uuid4(), uuid4()
        with tempfile.TemporaryDirectory() as tmp:
            writer = PermitOutboxWriter(Path(tmp).resolve())
            first = writer.publish_or_recover(
                request_id=req_id,
                policy_id=POLICY_ID,
                actor_id=ACTOR_ID,
                reservation_id=resv_id,
                reserved_millicredits=10000,
                submission_bytes=submission_bytes,
                brief_response_bytes=brief_bytes,
                window=window,
            )
            # Identical retry recovers idempotently
            recovered = writer.publish_or_recover(
                request_id=req_id,
                policy_id=POLICY_ID,
                actor_id=ACTOR_ID,
                reservation_id=resv_id,
                reserved_millicredits=10000,
                submission_bytes=submission_bytes,
                brief_response_bytes=brief_bytes,
                window=window,
            )
            self.assertEqual(first, recovered)
            marker = json.loads((Path(tmp) / str(binding.image_job_id) / 'handoff-complete.json').read_text())
            self.assertEqual(marker, {'schema_version': 1, 'files': first})

            # Different submission bytes under same image_job_id -> conflict!
            with self.assertRaises(ExecutionError) as caught:
                writer.publish_or_recover(
                    request_id=req_id,
                    policy_id=POLICY_ID,
                    actor_id=ACTOR_ID,
                    reservation_id=resv_id,
                    reserved_millicredits=10000,
                    submission_bytes=b'{"binding":{"changed":true}}',
                    brief_response_bytes=brief_bytes,
                    window=window,
                )
            self.assertEqual(caught.exception.code, 'PERMIT_REQUEST_CONFLICT')

    async def test_duplicate_response_and_conflicting_response_blocked_before_db_claim(self):
        binding = self._binding()
        arts = _build_permit_artifacts(binding)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            sig_dir = root / 'signals' / str(binding.image_job_id)
            _write_0600(sig_dir / 'issue-result.json', arts['issue_bytes'])
            _write_0600(sig_dir / 'intake-approval.json', arts['intake_bytes'])
            _write_0600(sig_dir / 'job-permit.json', arts['job_permit_bytes'])
            open_path = _write_0600(root / 'open.json', arts['open_bytes'])
            ledger = FilePermitReceiptLedger(root / 'receipts')

            class StaticFacts:
                async def resolve_permit_expectations(self, _binding):
                    return {
                        'scope': SCOPE,
                        'brief_sha256': arts['brief_sha256'],
                        'owner_sha256': arts['owner_sha256'],
                        'prepared_sha256': arts['prepared_sha256'],
                        'valid_from': BASE_NOW - timedelta(minutes=1),
                    }

            provider = FileBindingPermitProvider(
                signals_root=root / 'signals',
                open_signal_path=open_path,
                runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID,
                facts_resolver=StaticFacts(),
                receipt_ledger=ledger,
            )
            permit = await provider.get_permit(binding, BASE_NOW)
            self.assertIsNotNone(permit)

            # Record consumed -> same response now raises PERMIT_DUPLICATE_RESPONSE before DB claim!
            ledger.record_consumed(permit.request_id, binding.image_job_id, binding.revision, permit.issue_result_sha256)
            with self.assertRaises(ExecutionError) as dup_err:
                await provider.get_permit(binding, BASE_NOW)
            self.assertEqual(dup_err.exception.code, 'PERMIT_DUPLICATE_RESPONSE')

            # Different response SHA for same (request_id, image_job_id, revision) -> PERMIT_RESPONSE_CONFLICT
            with self.assertRaises(ExecutionError) as conflict_err:
                ledger.check_response(permit.request_id, binding.image_job_id, binding.revision, 'a' * 64)
            self.assertEqual(conflict_err.exception.code, 'PERMIT_RESPONSE_CONFLICT')


    async def test_server_scope_map_requires_the_jobs_own_open_signal(self):
        from app.services.image_store_scopes import ImageStoreScopes

        binding = self._binding()
        arts = _build_permit_artifacts(binding)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            sig_dir = root / 'signals' / str(binding.image_job_id)
            _write_0600(sig_dir / 'issue-result.json', arts['issue_bytes'])
            _write_0600(sig_dir / 'intake-approval.json', arts['intake_bytes'])
            _write_0600(sig_dir / 'job-permit.json', arts['job_permit_bytes'])
            _write_0600(root / 'open.json', arts['open_bytes'])

            class StaticFacts:
                scope = SCOPE

                async def resolve_permit_expectations(self, _binding):
                    return {
                        'scope': self.scope,
                        'brief_sha256': arts['brief_sha256'],
                        'owner_sha256': arts['owner_sha256'],
                        'prepared_sha256': arts['prepared_sha256'],
                        'valid_from': BASE_NOW - timedelta(minutes=1),
                    }

            facts = StaticFacts()
            provider = FileBindingPermitProvider(
                signals_root=root / 'signals', open_signal_path=None, runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID, facts_resolver=facts,
                receipt_ledger=FilePermitReceiptLedger(root / 'receipts'),
                store_scopes=ImageStoreScopes({str(binding.store_id): SCOPE}),
            )
            self.assertIsNone(await provider.get_permit(binding, BASE_NOW))
            _write_0600(sig_dir / 'open.json', arts['open_bytes'])
            self.assertIsNotNone(await provider.get_permit(binding, BASE_NOW))
            facts.scope = 'other-store'
            with self.assertRaises(ExecutionError) as error:
                await provider.get_permit(binding, BASE_NOW)
            self.assertEqual(error.exception.code, 'BINDING_SCOPE_MISMATCH')


class TwoStageSupervisorAndFactoryTests(IsolatedAsyncioTestCase):
    async def test_brief_precedes_permit_and_only_image_requires_open_readiness(self):
        store_id, job_id = uuid4(), uuid4()
        repo = FakeExecutionRepository(clock=lambda: BASE_NOW)
        repo.add_ad_job(store_id, job_id)
        await repo.enqueue(store_id, job_id, uuid4(), SOURCE_SHA, BUDGETS, uuid4(), plan=PLAN)
        binding = repo._revision_binding(job_id, 1)
        producer = FakeProducer()
        storage = FakeStorage()

        class StageAwareSelector:
            async def select_runnable_bindings(self, limit: int):
                wf = repo.workflows[(job_id, 1)]
                if wf['state'] == 'queued':
                    if wf['stage'] == 'brief':
                        return (RunnableBindingCandidate(binding, 'brief'),)
                    if wf['stage'] == 'image':
                        return (RunnableBindingCandidate(binding, 'image'),)
                    if wf['stage'] == 'post' and any(
                        a['channel'] == 'sns' and a['state'] == 'stored' for a in repo.attempts.values()
                    ):
                        return (RunnableBindingCandidate(binding, 'post'),)
                if wf['image_submitted'] and any(a['state'] == 'queued' for a in repo.attempts.values()):
                    return (RunnableBindingCandidate(binding, 'channel'),)
                return ()

        brief_opened: list[RevisionBinding] = []
        permitted_opened: list[RevisionBinding] = []

        class FakeBriefFactory:
            @asynccontextmanager
            async def open_brief_worker(self, target: RevisionBinding):
                brief_opened.append(target)
                w = ExecutionWorker(repo.scoped(target), producer, storage, clock=lambda: BASE_NOW)
                yield BoundExecutionUnit(target, w, target, target)

        class FakePermittedFactory:
            @asynccontextmanager
            async def open_bound_worker(self, target: RevisionBinding, permit):
                permitted_opened.append(target)
                w = ExecutionWorker(repo.scoped(target), producer, storage, clock=lambda: BASE_NOW)
                yield BoundExecutionUnit(target, w, target, permit.binding)

        readyz_state = {'admission': False, 'runtime_sha256': HTTP_RUNTIME_SHA}
        readyz_calls = 0

        async def image_transport(request: httpx.Request):
            nonlocal readyz_calls
            readyz_calls += 1
            self.assertEqual(request.url.path, f'/stores/{SCOPE}/readyz')
            self.assertEqual(request.headers['x-image-runtime-sha256'], HTTP_RUNTIME_SHA)
            return httpx.Response(
                200,
                headers={
                    'Cache-Control': 'no-store',
                    'X-Image-Store-Id': str(binding.store_id),
                    'X-Image-Engine-Version': ENGINE.version,
                    'X-Image-Engine-Sha256': ENGINE.package_sha256,
                    'X-Image-Execution-Mode': 'personal-live',
                    'x-image-runtime-revision': RUNTIME,
                    'x-image-runtime-sha256': readyz_state['runtime_sha256'],
                },
                json={
                    'status': 'ready',
                    'mode': 'personal-live',
                    'engine_version': ENGINE.version,
                    'runtime': RUNTIME,
                    'runtime_sha256': readyz_state['runtime_sha256'],
                    'generation_ready': True,
                    'launcher_ready': True,
                    'simulated_transport': False,
                    'new_generation_admission': readyz_state['admission'],
                },
            )

        async def image_creds(b, purpose, _rem):
            return ImageAccess(b.store_id, SCOPE, credential())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ledger = FilePermitReceiptLedger(root / 'receipts')
            arts = _build_permit_artifacts(binding)

            class Facts:
                async def resolve_permit_expectations(self, _b):
                    return {
                        'scope': SCOPE,
                        'brief_sha256': arts['brief_sha256'],
                        'owner_sha256': arts['owner_sha256'],
                        'prepared_sha256': arts['prepared_sha256'],
                        'valid_from': BASE_NOW - timedelta(minutes=1),
                    }

            permit_provider = FileBindingPermitProvider(
                signals_root=root / 'signals',
                open_signal_path=root / 'open.json',
                runtime_pins=RUNTIME_PINS,
                expected_policy_id=POLICY_ID,
                facts_resolver=Facts(),
                receipt_ledger=ledger,
            )

            async with ServiceHTTP(
                http_settings('https://image.example.invalid'),
                transport=httpx.MockTransport(image_transport),
            ) as image_http:
                readyz_checker = V6ImageReadyzChecker(image_http, image_creds, RUNTIME_PINS)
                supervisor = BoundWorkerSupervisor(
                    selector=StageAwareSelector(),
                    permit_provider=permit_provider,
                    worker_factory=FakePermittedFactory(),
                    brief_worker_factory=FakeBriefFactory(),
                    readyz_checker=readyz_checker,
                    clock=lambda: BASE_NOW,
                )

                # Step 1: Brief executes BEFORE any permit files exist! (0 readyz, 0 Image calls)
                self.assertTrue(await supervisor.run_once())
                self.assertEqual(brief_opened, [binding])
                self.assertEqual(permitted_opened, [])
                self.assertEqual(readyz_calls, 0)
                self.assertEqual(repo.workflows[(job_id, 1)]['stage'], 'image')
                self.assertEqual(producer.calls, [('brief', job_id)])

                # Step 2: Image stage without permit files -> 0 worker assembly, 0 DB claim, 0 Image calls!
                claims_before = repo.claim_stage_calls
                self.assertFalse(await supervisor.run_once())
                self.assertEqual(permitted_opened, [])
                self.assertEqual(repo.claim_stage_calls, claims_before)
                self.assertEqual(readyz_calls, 0)

                # Step 3: Place valid permit + open.json, but /readyz admission=False -> 0 worker assembly, 0 DB claim!
                sig_dir = root / 'signals' / str(binding.image_job_id)
                _write_0600(sig_dir / 'issue-result.json', arts['issue_bytes'])
                _write_0600(sig_dir / 'intake-approval.json', arts['intake_bytes'])
                _write_0600(sig_dir / 'job-permit.json', arts['job_permit_bytes'])
                _write_0600(root / 'open.json', arts['open_bytes'])
                self.assertFalse(await supervisor.run_once())
                self.assertEqual(readyz_calls, 1)
                self.assertEqual(permitted_opened, [])
                self.assertEqual(repo.claim_stage_calls, claims_before)

                # Step 4: /readyz has wrong HTTP runtime SHA even with admission=True -> still blocked!
                readyz_state['admission'] = True
                readyz_state['runtime_sha256'] = WORKER_RUNTIME_SHA  # wrong SHA for HTTP!
                self.assertFalse(await supervisor.run_once())
                self.assertEqual(permitted_opened, [])
                self.assertEqual(repo.claim_stage_calls, claims_before)

                # Step 5: Image is accepted once; closing admission must not block recovery.
                readyz_state['runtime_sha256'] = HTTP_RUNTIME_SHA
                self.assertTrue(await supervisor.run_once())
                readyz_state['admission'] = False
                for _ in range(3):
                    self.assertTrue(await supervisor.run_once())
                self.assertEqual(repo.heads[job_id]['confirmed_revision'], 1)
                self.assertEqual(len(permitted_opened), 4)
                self.assertEqual(readyz_calls, 3)

    async def test_store_intro_propagates_identically_through_prepare_v6_input_and_current_reader(self):
        store_id, job_id, asset_id = uuid4(), uuid4(), uuid4()
        snap = make_snapshot(store_id)
        intro_text = '매일 아침 반죽하는 수제 붕어빵'
        menu_desc = '국내산 팥을 듬뿍 넣은 대표 메뉴'
        completed = CompletedJobSource(
            store_id=store_id,
            job_id=job_id,
            source_asset_id=asset_id,
            source_sha256=SOURCE_SHA,
            content_type='image/jpeg',
            byte_length=len(SOURCE_BYTES),
            width=400,
            height=300,
            object_key=original_key(store_id, asset_id),
            store_intro=intro_text,
            featured_description=menu_desc,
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
        expected = prepare_job_input(job_view, completed)
        submission = {
            'prepared': expected,
            'job': {'facts': menu_desc},
        }
        self.assertEqual(prepare_v6_input(snap, submission), expected)
        self.assertEqual(prepare_v6_input(snap, submission)['store']['intro'], intro_text)
        # Without intro in submission, legacy output stays identical (no intro key added)
        legacy_sub = {'prepared': {'store': {'name': snap['store']['name']}, 'today': {'featured': {'name': 'x'}}}, 'job': {}}
        self.assertNotIn('intro', prepare_v6_input(snap, legacy_sub)['store'])

        # SQLCurrentInputReader forwards store_intro losslessly
        binding = RevisionBinding(store_id, job_id, 1, snapshot_hash(snap), asset_id, SOURCE_SHA, uuid4(), 1, ENGINE)

        class FakeConn:
            @asynccontextmanager
            async def transaction(self, readonly=True):
                yield self

            async def fetchrow(self, sql, *args):
                if 'FROM public.stores' in sql:
                    return {'name': snap['store']['name'], 'category_code': snap['store']['category_code'],
                            'category_name': snap['store']['category_name'], 'is_active': True}
                if 'FROM public.menus' in sql:
                    m = snap['menus'][0]
                    return {'name': m['name'], 'price': m['price'], 'currency': 'KRW',
                            'is_sold_out': False, 'is_selling': True}
                s = snap['session']
                return {
                    'start_at': datetime.fromisoformat(s['start_at']),
                    'end_at': datetime.fromisoformat(s['end_at']),
                    'early_end_at': None,
                    'status': 'confirmed',
                    'is_closed_all': False,
                    'region_code': s['region_code'],
                    'place_name': s['place_name'],
                    'latitude': s['latitude'],
                    'longitude': s['longitude'],
                }

        class FakePool:
            @asynccontextmanager
            async def acquire(self, timeout=None):
                yield FakeConn()

        reader = SQLCurrentInputReader(
            FakePool(), binding, snap, featured_description=menu_desc, store_intro=intro_text
        )
        current = await reader(binding, purpose='generate', remaining=5)
        self.assertEqual(current, expected)

    async def test_default_disabled_create_runtime_fails_closed_without_external_calls(self):
        with self.assertRaises(ExecutionError) as err1:
            create_runtime({})
        self.assertEqual(err1.exception.code, 'AUTO_WORKER_DISABLED')

        with self.assertRaises(ExecutionError) as err2:
            create_runtime({FEATURE_FLAG_ENV: 'false'})
        self.assertEqual(err2.exception.code, 'AUTO_WORKER_DISABLED')

        with self.assertRaises(ExecutionError) as err3:
            create_runtime({FEATURE_FLAG_ENV: 'true'})
        self.assertEqual(err3.exception.code, 'AUTO_WORKER_PROFILE_REQUIRED')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            profile = _write_0600(root / 'old-profile.json', b'{}')
            with self.assertRaises(ExecutionError) as invalid:
                create_runtime({FEATURE_FLAG_ENV: 'true', PROFILE_PATH_ENV: str(profile)})
            self.assertEqual(invalid.exception.code, 'AUTO_WORKER_PROFILE_REJECTED')

    async def test_cli_runs_scoped_worker_and_denies_closed_window(self):
        binding = _build_revision_binding_for_runtime()
        now = datetime.now(timezone.utc)
        prepared = {'store': {}, 'today': {}}
        photo_meta = dict(content_type='image/jpeg', byte_length=len(SOURCE_BYTES), width=4, height=3)
        source = CompletedJobSource(
            binding.store_id, binding.job_id, binding.source_asset_id, binding.source_sha256,
            'image/jpeg', len(SOURCE_BYTES), 4, 3, original_key(binding.store_id, binding.source_asset_id),
            None, None,
        )
        native = SimpleNamespace(binding=binding, photo_asset=photo_meta, photo=SOURCE_BYTES,
            store_intro=None, featured_description=None, request={'prepared': prepared},
            repository=SimpleNamespace(workflow_status=AsyncMock(return_value={
                'prepared_input': json.dumps({'_backend_llm_format': 'v6z6', 'request': prepared})})),
            image=ServiceHTTP(http_settings()), image_credentials=AsyncMock(),
            profile={'image': {'http_sha256': HTTP_RUNTIME_SHA, 'worker_sha256': WORKER_RUNTIME_SHA},
                     'intake_sha256': INTAKE_RUNTIME_SHA})

        @asynccontextmanager
        async def native_context(_path):
            yield native

        @asynccontextmanager
        async def storage_context():
            yield storage

        storage = SimpleNamespace(fetch=AsyncMock(return_value=SOURCE_BYTES))
        source_reader = SimpleNamespace(resolve_job_source=AsyncMock(return_value=source))
        pool = object()
        factory = 'app.services.auto_worker_v6z6:create_runtime'
        target = 'app.services.auto_worker_v6z6'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            window = dict(approved=True, policy_id=str(POLICY_ID), max_steps=2,
                          valid_from=(now-timedelta(minutes=5)).isoformat(),
                          expires_at=(now+timedelta(minutes=5)).isoformat())
            config = dict(native_profile_file=str(root/'native.json'), execution_window=window,
                          signals_root=str(root/'signals'), open_signal_file=str(root/'open.json'),
                          receipt_state_dir=str(root/'receipts'), permit_request_id=str(uuid4()),
                          permit_reservation_id=str(uuid4()))
            profile = _write_0600(root/'profile.json', json_bytes(config, 32768))
            env = {FEATURE_FLAG_ENV: 'true', PROFILE_PATH_ENV: str(profile)}
            with (patch.dict(os.environ, env),
                  patch(f'{target}.NativeRuntime', side_effect=native_context) as open_native,
                  patch(f'{target}._stdlib_binding', return_value=binding),
                  patch(f'{target}.load_source_reader_database', return_value=SimpleNamespace(connect_timeout=5)),
                  patch(f'{target}.open_database', new=AsyncMock(return_value=pool)),
                  patch(f'{target}.close_database', new=AsyncMock()) as close_database,
                  patch(f'{target}.JobSourceReader', return_value=source_reader),
                  patch(f'{target}.create_worker_read_storage', side_effect=storage_context),
                  patch.object(SQLRunnableBindingSelector, '__init__', return_value=None),
                  patch.object(SQLRunnableBindingSelector, 'select_runnable_bindings',
                               new=AsyncMock(return_value=(RunnableBindingCandidate(binding, 'image'),)))):
                run = run_ad_auto_worker.run_worker_process
                summary = await run(factory, cli_enabled=True, environ=env, max_cycles=1, install_signals=False)
                self.assertEqual((summary.cycles, summary.steps_executed, summary.step_errors), (1, 0, 0))
                storage.fetch.assert_awaited_once()
                native.image_credentials.assert_not_awaited()  # missing file permit never reaches readyz
                close_database.assert_awaited_once_with(pool, 5)
                window['approved'] = False
                _write_0600(profile, json_bytes(config, 32768))
                with self.assertRaises(ExecutionError) as denied:
                    await run(factory, cli_enabled=True, environ=env, max_cycles=1, install_signals=False)
                self.assertEqual(denied.exception.code, 'AUTO_WORKER_EXECUTION_WINDOW_CLOSED')
                open_native.assert_called_once()
                close_database.assert_awaited_once()

    async def test_scoped_worker_rejects_r2_bytes_before_lease(self):
        binding = _build_revision_binding_for_runtime()
        metadata = dict(content_type='image/jpeg', byte_length=len(SOURCE_BYTES), width=4, height=3)
        native = SimpleNamespace(binding=binding, photo_asset=metadata, photo=SOURCE_BYTES,
                                 store_intro=None, featured_description=None)
        source = CompletedJobSource(
            binding.store_id, binding.job_id, binding.source_asset_id, binding.source_sha256,
            'image/jpeg', len(SOURCE_BYTES), 4, 3, original_key(binding.store_id, binding.source_asset_id),
            None, None,
        )
        worker = ScopedNativeWorker(native, SimpleNamespace(resolve_job_source=AsyncMock(return_value=source)),
                                    SimpleNamespace(fetch=AsyncMock(return_value=b'wrong bytes')), uuid4(), uuid4(),
                                    SimpleNamespace(allow_execution=AsyncMock(return_value=True)))
        with self.assertRaises(ExecutionError) as mismatch:
            async with worker.open_brief_worker(binding):
                self.fail('mismatched bytes must never reach a lease')
        self.assertEqual(mismatch.exception.code, 'SOURCE_BINDING_REJECTED')

    async def test_permit_expectations_bind_the_exact_stored_brief_and_prepared_hash(self):
        binding = _build_revision_binding_for_runtime()
        prepared = {'today': {'featured': {'name': '메뉴'}}, 'store': {'name': '테스트'}}
        brief = b'{"brief":"stored"}'
        expected_brief = hashlib.sha256(brief).hexdigest()
        approval = {'brief_body_sha256': expected_brief}

        @asynccontextmanager
        async def transaction():
            yield SimpleNamespace(fetchval=AsyncMock(return_value=brief))

        native = SimpleNamespace(binding=binding, route=SimpleNamespace(scope=SCOPE),
            repository=SimpleNamespace(transaction=transaction), approval=lambda: approval,
            request={'prepared': prepared, 'job': {'facts': '테스트'}})
        request_id, reservation_id = uuid4(), uuid4()
        worker = ScopedNativeWorker(native, None, None, request_id, reservation_id, None)
        facts = await worker.resolve_permit_expectations(binding)
        self.assertEqual(facts['prepared_sha256'], hashlib.sha256(
            json_bytes(prepared, 32768, sort_keys=True)).hexdigest())
        self.assertEqual((facts['brief_sha256'], facts['request_id'], facts['reservation_id']),
                         (expected_brief, request_id, reservation_id))
        approval['brief_body_sha256'] = '0'*64
        with self.assertRaises(ExecutionError) as mismatch:
            await worker.resolve_permit_expectations(binding)
        self.assertEqual(mismatch.exception.code, 'V6_NATIVE_BRIEF_REQUIRED')


def _build_revision_binding_for_runtime():
    return RevisionBinding(uuid4(), uuid4(), 1, hashlib.sha256(b'snapshot').hexdigest(),
                           uuid4(), SOURCE_SHA, uuid4(), 1, ENGINE)
