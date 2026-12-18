"""Submission closes independently of same-binding collection and Post validation."""
from datetime import timedelta
from dataclasses import replace
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app.services.ad_auto_worker import BoundExecutionUnit, BoundWorkerSupervisor, RunnableBindingCandidate
from app.services.ad_execution import ExecutionError
from app.services.ad_permit_handoff import verify_permit_signals
from app.services.v6z6_native_config import NativeRuntime
from app.services.auto_worker_v6z6 import V6ImageReadyzChecker
from app.services.image_client import ImageAccess
from app.services.service_http import ServiceHTTP
import httpx
from test_service_adapters import credential, settings
import test_ad_permit_factory as fixtures
from test_ad_permit_factory import (
    BASE_NOW, POLICY_ID, RUNTIME_PINS, SCOPE,
    _build_permit_artifacts,
)


class SubmissionCollectionTests(IsolatedAsyncioTestCase):
    def designated_supervisor(self, permit, now, http):
        from contextlib import asynccontextmanager
        worker = SimpleNamespace(run_once=AsyncMock(return_value=True))
        auth = AsyncMock()
        opened = []

        class Factory:
            @asynccontextmanager
            async def open_bound_worker(self, target, grant):
                opened.append(target)
                yield BoundExecutionUnit(target, worker, target, grant.binding)

        supervisor = BoundWorkerSupervisor(
            permit_provider=SimpleNamespace(get_permit=AsyncMock(return_value=permit)),
            worker_factory=Factory(), readyz_checker=V6ImageReadyzChecker(http, auth, RUNTIME_PINS),
            clock=lambda: now)
        return supervisor, worker, auth, opened

    def bundle(self, *, now, recovery=False):
        binding = fixtures.PermitHandoffVerificationTests()._binding()
        artifacts = _build_permit_artifacts(binding)
        return verify_permit_signals(
            binding=binding, expected_scope=SCOPE, runtime_pins=RUNTIME_PINS,
            expected_policy_id=POLICY_ID,
            expected_brief_sha256=artifacts['brief_sha256'],
            expected_owner_sha256=artifacts['owner_sha256'],
            expected_prepared_sha256=artifacts['prepared_sha256'],
            issue_result_bytes=artifacts['issue_bytes'],
            intake_approval_bytes=artifacts['intake_bytes'],
            job_permit_bytes=artifacts['job_permit_bytes'],
            open_signal_bytes=artifacts['open_bytes'], now=now,
            require_submission_open=not recovery,
        )

    async def test_submission_cutoff_is_exclusive_and_collection_uses_permit_expiry(self):
        bundle = self.bundle(now=BASE_NOW)
        permit = bundle.to_binding_permit(valid_from=BASE_NOW)
        cutoff = BASE_NOW + timedelta(minutes=15)
        self.assertTrue(permit.is_authorized(cutoff - timedelta(microseconds=1)))
        self.assertFalse(permit.is_authorized(cutoff))
        self.assertTrue(permit.is_authorized(cutoff, require_submission=False))
        self.assertFalse(permit.is_authorized(BASE_NOW + timedelta(minutes=20), require_submission=False))

    async def test_recovery_verifies_same_bundle_after_submit_closes_without_extending_permit(self):
        cutoff = BASE_NOW + timedelta(minutes=15)
        with self.assertRaises(ExecutionError) as caught:
            self.bundle(now=cutoff)
        self.assertEqual(caught.exception.code, 'PERMIT_EXPIRED')
        bundle = self.bundle(now=cutoff, recovery=True)
        self.assertEqual(bundle.permit_expires_at, BASE_NOW + timedelta(minutes=20))
        with self.assertRaises(ExecutionError):
            self.bundle(now=BASE_NOW + timedelta(minutes=20), recovery=True)

    async def test_submit_rechecks_deadline_after_credential_await_but_reads_continue(self):
        permit = self.bundle(now=BASE_NOW).to_binding_permit(valid_from=BASE_NOW)
        clock = [BASE_NOW]
        native = object.__new__(NativeRuntime)
        native.binding = permit.binding
        native.route = SimpleNamespace(scope=SCOPE)
        native.profile = {'image': {}}
        native._image_operation_guard = lambda purpose: permit.is_authorized(
            clock[0], require_submission=purpose == 'submit')

        async def slow_credential(_spec):
            clock[0] = BASE_NOW + timedelta(minutes=16)
            return object()

        with patch('app.services.v6z6_native_config._service_credential', side_effect=slow_credential):
            with self.assertRaises(ExecutionError) as caught:
                await native.image_access(permit.binding, 'submit', 5)
            self.assertEqual(caught.exception.code, 'BINDING_PERMIT_REQUIRED')
            self.assertEqual((await native.image_access(permit.binding, 'asset', 5)).scope, SCOPE)
            clock[0] = BASE_NOW + timedelta(minutes=20)
            with patch('app.services.v6z6_native_config._service_credential', new=AsyncMock(return_value=object())):
                with self.assertRaises(ExecutionError):
                    await native.image_access(permit.binding, 'asset', 5)

    async def test_real_readyz_checker_collects_after_cutoff_without_auth_or_readiness_http(self):
        now = BASE_NOW + timedelta(minutes=16)
        permit = self.bundle(now=now, recovery=True).to_binding_permit(valid_from=BASE_NOW)
        calls = []

        def closed(request):
            calls.append(request)
            return httpx.Response(503)

        async with ServiceHTTP(settings(), transport=httpx.MockTransport(closed)) as http:
            auth = AsyncMock()
            checker = V6ImageReadyzChecker(http, auth, RUNTIME_PINS)
            for stage in ('channel', 'post'):
                self.assertTrue(await checker.check_ready(permit.binding, permit, stage_kind=stage, now=now))
            with self.assertRaises(ExecutionError):
                await checker.check_ready(permit.binding, permit, stage_kind='image', now=now)
            auth.assert_not_awaited()
            self.assertEqual(calls, [])

    async def test_designated_channel_and_post_collect_after_cutoff_without_readyz(self):
        now = BASE_NOW + timedelta(minutes=16)
        permit = self.bundle(now=now, recovery=True).to_binding_permit(valid_from=BASE_NOW)
        requests = []

        def closed(request):
            requests.append(request)
            return httpx.Response(503)

        async with ServiceHTTP(settings(), transport=httpx.MockTransport(closed)) as http:
            for stage in ('channel', 'post'):
                with self.subTest(stage=stage):
                    supervisor, worker, auth, opened = self.designated_supervisor(permit, now, http)
                    self.assertTrue(await supervisor.run_once_for(permit.binding, stage_kind=stage))
                    self.assertEqual(opened, [permit.binding])
                    worker.run_once.assert_awaited_once_with()
                    auth.assert_not_awaited()
            self.assertEqual(requests, [])

    async def test_designated_default_and_explicit_image_stay_closed_after_cutoff(self):
        now = BASE_NOW + timedelta(minutes=16)
        permit = self.bundle(now=now, recovery=True).to_binding_permit(valid_from=BASE_NOW)
        async with ServiceHTTP(settings()) as http:
            for kwargs in ({}, {'stage_kind': 'image'}):
                supervisor, worker, auth, opened = self.designated_supervisor(permit, now, http)
                with self.subTest(kwargs=kwargs), self.assertRaises(ExecutionError) as caught:
                    await supervisor.run_once_for(permit.binding, **kwargs)
                self.assertEqual(caught.exception.code, 'BINDING_PERMIT_REQUIRED')
                self.assertEqual(opened, [])
                worker.run_once.assert_not_awaited()
                auth.assert_not_awaited()

    async def test_designated_collection_rejects_expired_permit_and_foreign_binding(self):
        from uuid import uuid4
        now = BASE_NOW + timedelta(minutes=16)
        permit = self.bundle(now=now, recovery=True).to_binding_permit(valid_from=BASE_NOW)
        async with ServiceHTTP(settings()) as http:
            for binding, grant in ((permit.binding, replace(permit, expires_at=now)),
                                   (replace(permit.binding, image_job_id=uuid4()), permit)):
                for stage in ('channel', 'post'):
                    supervisor, worker, auth, opened = self.designated_supervisor(grant, now, http)
                    with self.subTest(stage=stage), self.assertRaises(ExecutionError):
                        await supervisor.run_once_for(binding, stage_kind=stage)
                    self.assertEqual(opened, [])
                    worker.run_once.assert_not_awaited()
                    auth.assert_not_awaited()

    async def test_collection_still_rejects_expired_permit_binding_and_runtime_pin_changes(self):
        now = BASE_NOW + timedelta(minutes=16)
        permit = self.bundle(now=now, recovery=True).to_binding_permit(valid_from=BASE_NOW)
        from uuid import uuid4
        cases = [
            (permit.binding, replace(permit, expires_at=now), now),
            (replace(permit.binding, image_job_id=uuid4()), permit, now),
            (permit.binding, replace(permit, http_runtime_sha256='f'*64), now),
        ]
        async with ServiceHTTP(settings()) as http:
            auth = AsyncMock()
            checker = V6ImageReadyzChecker(http, auth, RUNTIME_PINS)
            for binding, grant, clock in cases:
                for stage in ('channel', 'post'):
                    with self.subTest(stage=stage), self.assertRaises(ExecutionError):
                        await checker.check_ready(binding, grant, stage_kind=stage, now=clock)
            auth.assert_not_awaited()

    async def test_new_submission_keeps_authenticated_readiness_and_open_admission_checks(self):
        permit = self.bundle(now=BASE_NOW).to_binding_permit(valid_from=BASE_NOW)
        binding = permit.binding
        admission = [False]
        calls = []

        def ready(request):
            calls.append(request)
            return httpx.Response(200, headers={
                'Cache-Control': 'no-store', 'X-Image-Store-Id': str(binding.store_id),
                'X-Image-Engine-Version': binding.engine.version,
                'X-Image-Engine-Sha256': binding.engine.package_sha256,
                'X-Image-Execution-Mode': 'personal-live',
                'X-Image-Runtime-Revision': fixtures.RUNTIME,
                'X-Image-Runtime-Sha256': RUNTIME_PINS.http_sha256,
            }, json=dict(status='ready', mode='personal-live', engine_version=binding.engine.version,
                runtime=fixtures.RUNTIME, runtime_sha256=RUNTIME_PINS.http_sha256,
                generation_ready=True, launcher_ready=True, simulated_transport=False,
                new_generation_admission=admission[0]))

        async with ServiceHTTP(settings(), transport=httpx.MockTransport(ready)) as http:
            auth = AsyncMock(return_value=ImageAccess(binding.store_id, SCOPE, credential()))
            checker = V6ImageReadyzChecker(http, auth, RUNTIME_PINS)
            self.assertFalse(await checker.check_ready(binding, permit, stage_kind='image', now=BASE_NOW))
            admission[0] = True
            self.assertTrue(await checker.check_ready(binding, permit, stage_kind='image', now=BASE_NOW))
            self.assertEqual(auth.await_count, 2)
            self.assertEqual([r.method for r in calls], ['GET', 'GET'])

    async def test_supervisor_blocks_image_before_readyz_or_claim_but_allows_channel_and_post(self):
        now = BASE_NOW + timedelta(minutes=16)
        bundle = self.bundle(now=now, recovery=True)
        permit = bundle.to_binding_permit(valid_from=BASE_NOW)
        binding = bundle.binding
        for stage in ('image', 'channel', 'post'):
            with self.subTest(stage=stage):
                selector = SimpleNamespace(select_runnable_bindings=AsyncMock(
                    return_value=[RunnableBindingCandidate(binding, stage)]))
                provider = SimpleNamespace(get_permit=AsyncMock(return_value=permit))
                checker = SimpleNamespace(check_ready=AsyncMock(return_value=True))
                worker = SimpleNamespace(run_once=AsyncMock(return_value=True))

                class Factory:
                    opened = 0

                    def open_bound_worker(self, target, grant):
                        from contextlib import asynccontextmanager

                        @asynccontextmanager
                        async def opened():
                            self.opened += 1
                            yield BoundExecutionUnit(target, worker, target, grant.binding)
                        return opened()

                factory = Factory()
                supervisor = BoundWorkerSupervisor(selector=selector, permit_provider=provider,
                    worker_factory=factory, readyz_checker=checker, clock=lambda: now)
                self.assertEqual(await supervisor.run_once(), stage != 'image')
                self.assertEqual(factory.opened, int(stage != 'image'))
                self.assertEqual(checker.check_ready.await_count, int(stage != 'image'))
                self.assertEqual(worker.run_once.await_count, int(stage != 'image'))
