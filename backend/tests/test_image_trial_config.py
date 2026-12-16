"""Synthetic private-file assembly and command wiring. No live credentials or services."""

from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import ssl
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from app.services.ad_execution import Budgets, ExecutionError, WorkflowPlan, snapshot_hash
from app.services.execution_producer import ImageValidation
from app.services.image_candidate import image_json_sha256
from app.services import image_trial_config as config, image_trial_runtime as runtime
from test_service_adapters import BINDING, BRIEF, PHOTO, SNAPSHOT, context


class TrialConfigTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = context()
        self.binding = replace(BINDING.revision_binding(), engine=config.ENGINE)
        self.brief = {
            **deepcopy(BRIEF),
            "meta": dict(model="synthetic", elapsed_seconds=0.1, input_tokens=1, output_tokens=2),
        }
        self.source = replace(self.source, validated_brief={
            **deepcopy(self.brief), "source_sha256": self.binding.source_sha256,
            "input_snapshot_sha256": self.binding.snapshot_sha256,
        })
        self.expires = datetime.now(timezone.utc) + timedelta(minutes=10)
        self.validation = ImageValidation(lambda *a, **k: None, lambda *a: None, lambda *a, **k: True, True)
        self.write("registration.json", {
            "store_id": str(self.binding.store_id), "job_id": str(self.binding.job_id), "revision": 1,
            "image_job_id": str(self.binding.image_job_id), "image_revision": 1,
            "source_asset_id": str(self.binding.source_asset_id), "source_sha256": self.binding.source_sha256,
            "snapshot_sha256": self.binding.snapshot_sha256, "engine_version": config.ENGINE.version,
            "engine_package_sha256": config.ENGINE.package_sha256, "operation_id": str(uuid4()),
        })
        self.write("snapshot.json", deepcopy(SNAPSHOT))
        self.write("submission.json", self.source.submission)
        self.write("brief-response.json", self.brief)
        self.approval = {
            "store_id": str(self.binding.store_id), "scope": "synthetic-scope",
            "image_job_id": str(self.binding.image_job_id), "expires_at": self.expires.isoformat(),
            "runtime_sha256": config.RUNTIME_SHA256, "photo_sha256": self.binding.source_sha256,
            "owner_sha256": image_json_sha256(self.source.submission["job"]),
            "brief_sha256": image_json_sha256(self.brief), "allow_purchased_credits": True,
        }
        self.write("image-approval.json", self.approval)
        self.write("photo-asset.json", self.source.photo_asset)
        (self.folder / "database-uri").write_text(
            "postgresql://quokka_ad_executor_login:synthetic@db.example.invalid/postgres", encoding="utf-8"
        )
        (self.folder / "image-token").write_text("SYNTHETIC_TOKEN", encoding="ascii")
        self.actor = uuid4()
        self.profile = {
            "origin": "https://image.example.invalid", "scope": "synthetic-scope",
            "ca_file": str(self.folder / "ca.crt"), "token_file": str(self.folder / "image-token"),
            "token_expires_at": self.expires.isoformat(),
            "database_url_file": str(self.folder / "database-uri"),
            "database_ca_file": str(self.folder / "database-ca.crt"),
            "inputs_dir": str(self.folder), "validation_root": str(self.folder / "validation"),
            "r2_endpoint": "https://" + "a" * 32 + ".r2.cloudflarestorage.com",
            "r2_bucket": "synthetic-results", "r2_credentials_dir": str(self.folder / "credentials"),
            "max_pixels": 1000000, "actor_id": str(self.actor), "registration_key": str(uuid4()),
            "budgets": dict(total_seconds=300, generation_seconds=100, storage_seconds=50, max_attempts=1),
            "plan": dict(brief_seconds=10, image_submit_seconds=50, post_seconds=50),
        }
        self.profile_path = self.folder / "profile.json"
        self.tls = ssl.create_default_context()

    def write(self, name, value):
        (self.folder / name).write_text(json.dumps(value), encoding="utf-8")

    def build(self):
        self.write("profile.json", self.profile)
        with (
            patch.object(config, "load_validation", return_value=(self.validation, lambda *a: True)),
            patch.object(config.ssl, "create_default_context", return_value=self.tls),
        ):
            return config.build_runtime(self.profile_path)

    async def test_factory_binds_credential_and_frozen_input_and_blocks_llm(self):
        value = self.build()
        self.assertEqual(value.approval.candidate.binding, self.binding)
        self.assertEqual(value.database.user, "quokka_ad_executor_login")
        self.assertEqual(value.database.command_timeout, 10)
        access = await value.image_credentials(self.binding, "submit", 1)
        self.assertEqual((access.store_id, access.scope), (self.binding.store_id, "synthetic-scope"))
        with self.assertRaises(ExecutionError):
            await value.image_credentials(replace(self.binding, job_id=uuid4()), "submit", 1)
        self.assertEqual(value.llm_contracts.validate_response("brief", self.brief), self.brief)
        with self.assertRaises(ExecutionError):
            value.llm_contracts.validate_request("brief", {})
        with self.assertRaises(ExecutionError):
            value.llm_contracts.validate_response("post", {})
        with self.assertRaises(ExecutionError):
            value.llm_contracts.validate_response("brief", {**self.brief, "issues": [{}]})

    def test_changed_source_scope_snapshot_and_unapproved_trial_fail_before_db(self):
        changes = [
            ("image-approval.json", {**self.approval, "allow_purchased_credits": False}),
            ("image-approval.json", {**self.approval, "scope": "another-scope"}),
            ("image-approval.json", {**self.approval, "image_job_id": str(uuid4())}),
            ("submission.json", {**self.source.submission, "photo_sha256": "0" * 64}),
            ("snapshot.json", {**SNAPSHOT, "promotion": "changed"}),
        ]
        for name, changed in changes:
            with self.subTest(file=name):
                original = (self.folder / name).read_text()
                self.write(name, changed)
                try:
                    with self.assertRaises((ValueError, ExecutionError)):
                        self.build()
                finally:
                    (self.folder / name).write_text(original, encoding="utf-8")

    async def test_resolver_checks_live_owner_permission_and_snapshot(self):
        value = self.build()
        connection = AsyncMock()
        connection.fetchrow.return_value = {
            "created_by": self.actor, "state": "accepted", "input_snapshot": json.dumps(SNAPSHOT),
        }

        @asynccontextmanager
        async def transaction():
            yield connection

        repository = SimpleNamespace(transaction=transaction)
        with (
            patch.object(config, "open_database", new_callable=AsyncMock),
            patch.object(config, "close_database", new_callable=AsyncMock) as close,
            patch.object(config, "TrialExecutionRepository", return_value=repository),
        ):
            source = await value.resolve(self.binding, purpose="generate", remaining=2)
            self.assertEqual(source.record["input_snapshot"], SNAPSHOT)
            self.assertEqual(source.photo_bytes, PHOTO)
            connection.fetchrow.return_value = None
            with self.assertRaises(ExecutionError):
                await value.resolve(self.binding, purpose="generate", remaining=2)
            self.assertEqual(close.await_count, 2)

    async def test_storage_credentials_require_the_exact_object_key(self):
        value = self.build()
        folder = self.folder / "credentials"
        folder.mkdir()
        key = f"stores/{self.binding.store_id}/ad-jobs/{self.binding.job_id}/revisions/1/sns/1/{uuid4()}.png"
        credentials = dict(object_key=key, access_key_id="SYNTHETIC", secret_access_key="SYNTHETIC",
                           session_token="SYNTHETIC", expires_at=self.expires.isoformat())
        path = folder / (hashlib.sha256(key.encode()).hexdigest() + ".json")
        path.write_text(json.dumps(credentials), encoding="utf-8")
        observed = await value.storage.credentials(key, 1)
        self.assertEqual(observed.object_key, key)
        with self.assertRaises(ExecutionError):
            await value.storage.credentials("stores/other/asset.png", 1)

    def test_unpinned_validation_manifest_is_rejected_before_import(self):
        validation = self.folder / "validation"
        validation.mkdir()
        (validation / "RC2_HANDOFF_SHA256SUMS").write_text("unapproved", encoding="utf-8")
        with self.assertRaises(ValueError):
            config.load_validation(validation, self.binding.store_id, "synthetic")

    async def test_register_and_preflight_never_claim_a_queue_or_send_a_post(self):
        for operation in ("register", "preflight"):
            with self.subTest(operation=operation):
                value = self.build()
                producer = AsyncMock()
                producer._dispatch = unittest.mock.Mock()
                repository = AsyncMock()
                repository.enqueue.return_value = 1
                with (
                    patch.object(runtime, "open_database", new_callable=AsyncMock),
                    patch.object(runtime, "close_database", new_callable=AsyncMock),
                    patch.object(runtime, "TrialExecutionRepository", return_value=repository),
                    patch.object(runtime, "ExecutionProducer", return_value=producer),
                    patch.object(runtime, "check_image_ready", new_callable=AsyncMock) as ready,
                    patch.object(runtime, "ImageCandidatePins") as pins,
                ):
                    pins.return_value.ensure = AsyncMock()
                    observed = await runtime.run_trial(value, operation)
                    self.assertEqual(observed, "registered" if operation == "register" else "ready")
                    repository.claim_stage.assert_not_awaited()
                    repository.claim.assert_not_awaited()
                    if operation == "register":
                        self.assertEqual(repository.enqueue.await_args.kwargs["image_job_id"], self.binding.image_job_id)
                        ready.assert_not_awaited()
                    else:
                        repository.enqueue.assert_not_awaited()
                        ready.assert_awaited_once()

    def test_missing_profile_has_no_environment_fallback(self):
        with patch.dict(config.os.environ, {}, clear=True):
            with self.assertRaises(ExecutionError):
                config.create_runtime()

    def test_multiple_attempts_or_invalid_pixel_and_total_bounds_are_rejected(self):
        for change in (
            {"max_pixels": True},
            {"max_pixels": 0},
            {"budgets": {**self.profile["budgets"], "max_attempts": 2}},
            {"budgets": {**self.profile["budgets"], "total_seconds": 160}},
        ):
            with self.subTest(change=change):
                original = deepcopy(self.profile)
                self.profile.update(change)
                try:
                    with self.assertRaises(ValueError):
                        self.build()
                finally:
                    self.profile = original
