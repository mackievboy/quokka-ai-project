"""Private-file factory for one approved RC2 job. No import-time I/O or .env."""

import base64
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib
import importlib.util
import inspect
import json
import os
from pathlib import Path
import ssl
import sys
from uuid import UUID

from app.core.config import load_database_settings
from app.core.database import close_database, open_database
from app.schemas.ad_jobs import InputSnapshot
from app.services.ad_execution import Budgets, EnginePin, ExecutionError, RevisionBinding, StageResult, WorkflowPlan, snapshot_hash
from app.services.image_trial_repository import TrialExecutionRepository
from app.services.execution_producer import ImageValidation, PreparedExecution
from app.services.image_candidate import ImageCandidate, ImageTrialApproval, image_json_sha256
from app.services.image_client import ImageAccess, ImageRoute
from app.services.image_trial_runtime import DATABASE_COMMAND_SECONDS, DATABASE_TRANSACTION_SECONDS, ImageTrialRuntime
from app.services.image_trial_db_diagnostics import TrialDBDiagnostics
from app.services.llm_client import _json
from app.services.llm_stages import LLMContracts
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPSettings, json_bytes
from app.services.storage import R2PrivateStore, WriteCredentials

RUNTIME = "x051-demo-live-rc2"
RUNTIME_SHA256 = "3c92777e155ab8697b32104808e8072ac54b9951248ade3ed6ca8e7dc72d0dcc"
ENGINE = EnginePin("X-050-rc1", "5eea8af7e9a71d29cc059d9f039fe04aa37e6e53988f1d32b794d522b0f9371b")
VALIDATION_MANIFEST_SHA256 = "752cf50e4939aeb378a014914ccd8766de30e3eb5fd1d58d771a66d8b5d9f9be"
PROFILE_FIELDS = {
    "origin", "scope", "ca_file", "token_file", "token_expires_at",
    "database_url_file", "database_ca_file", "inputs_dir", "validation_root",
    "r2_endpoint", "r2_bucket", "r2_credentials_dir", "max_pixels",
    "budgets", "plan", "registration_key", "actor_id",
}


def read_file(path, limit):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("An absolute private file path is required.")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Private input exceeds its bound.")
    return raw


def read_object(path, limit=65536):
    value = _json(read_file(path, limit))
    if type(value) is not dict:
        raise ValueError("A private JSON object is required.")
    return value


def load_validation(root, store_id, scope):
    """Load the unmodified, checksum-pinned Image handoff, outside the source tree."""
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("An absolute validation root is required.")
    root = root.resolve(strict=True)
    manifest = read_file(root / "RC2_HANDOFF_SHA256SUMS", 32768)
    if hashlib.sha256(manifest).hexdigest() != VALIDATION_MANIFEST_SHA256:
        raise ValueError("Unapproved Image validation package.")
    verified = set()
    for line in manifest.decode("utf-8").splitlines():
        expected, name = line.split(maxsplit=1)
        source = (root / name.lstrip("*")).resolve(strict=True)
        if not source.is_relative_to(root) or source in verified:
            raise ValueError("Invalid validation manifest path.")
        if hashlib.sha256(read_file(source, 100 * 1024 * 1024)).hexdigest() != expected:
            raise ValueError("Image validation package has changed.")
        verified.add(source)
    required = root / "pipeline-c/engine-host/x051-ocr-service-rc2/readback_validation.py"
    if required.resolve(strict=True) not in verified:
        raise ValueError("The pinned readback validator is missing.")
    for name in ("validation", "engine_policy", "producer", "delivery_receipt"):
        existing = sys.modules.get(name)
        if existing is not None and Path(existing.__file__).resolve() not in verified:
            raise ValueError("An unrelated module shadows the Image validator.")
    spec = importlib.util.spec_from_file_location("_quokka_rc2_readback", required)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    callbacks = importlib.import_module("validation")
    for name in ("validation", "engine_policy", "producer", "delivery_receipt"):
        if Path(sys.modules[name].__file__).resolve() not in verified:
            raise ValueError("An unapproved module was loaded.")
    adapter = module.ReadbackValidation(store_id, scope)
    return (
        ImageValidation(adapter.bind_dispatch, callbacks.delivery_receipt, callbacks.verify_bytes, True),
        adapter.ready_validator,
    )


def build_runtime(profile_path):
    profile = read_object(profile_path, 16384)
    if set(profile) != PROFILE_FIELDS:
        raise ValueError("Invalid RC2 profile fields.")
    if type(profile["max_pixels"]) is not int or profile["max_pixels"] <= 0:
        raise ValueError("A positive decoded pixel bound is required.")
    budgets = Budgets(**profile["budgets"])
    plan = WorkflowPlan(ENGINE, **profile["plan"])
    if (budgets.max_attempts != 1
            or plan.brief_seconds + plan.image_submit_seconds + plan.post_seconds
            + budgets.storage_seconds >= budgets.total_seconds):
        raise ValueError("One attempt and a complete trial budget are required.")
    for name in ("inputs_dir", "validation_root", "r2_credentials_dir", "ca_file", "database_ca_file"):
        if not Path(profile[name]).is_absolute():
            raise ValueError("Private paths must be absolute.")
    folder = Path(profile["inputs_dir"])
    registration = read_object(folder / "registration.json")
    snapshot = read_object(folder / "snapshot.json")
    submission = read_object(folder / "submission.json", 16 * 1024 * 1024)
    frozen = read_object(folder / "brief-response.json")
    approved = read_object(folder / "image-approval.json")
    photo_asset = read_object(folder / "photo-asset.json")
    InputSnapshot.model_validate_json(json_bytes(snapshot, 32768))
    binding = RevisionBinding(
        UUID(registration["store_id"]), UUID(registration["job_id"]), registration["revision"],
        registration["snapshot_sha256"], UUID(registration["source_asset_id"]), registration["source_sha256"],
        UUID(registration["image_job_id"]), registration["image_revision"],
        EnginePin(registration["engine_version"], registration["engine_package_sha256"]),
    )
    if binding.engine != ENGINE or snapshot_hash(snapshot) != binding.snapshot_sha256:
        raise ValueError("The registered source or engine does not match.")
    candidate = ImageCandidate(binding, profile["origin"], profile["scope"], RUNTIME, RUNTIME_SHA256)
    approval = ImageTrialApproval(
        candidate, approved["owner_sha256"], approved["brief_sha256"],
        datetime.fromisoformat(approved["expires_at"]),
    )
    if (approved["allow_purchased_credits"] is not True
            or approved["store_id"] != str(binding.store_id)
            or approved["scope"] != candidate.scope
            or approved["image_job_id"] != str(binding.image_job_id)
            or approved["runtime_sha256"] != RUNTIME_SHA256
            or approved["photo_sha256"] != binding.source_sha256):
        raise ValueError("The Image approval does not match this trial.")
    approval.verify_brief(frozen)
    saved, held = StageResult(binding, "brief", UUID(registration["operation_id"]), frozen).validated_response()
    if held or saved != frozen or set(submission) != {"job", "photo_base64", "photo_sha256"}:
        raise ValueError("The frozen Brief or submission is invalid.")
    if (submission["job"]["design_brief"] != frozen["content"]
            or image_json_sha256(submission["job"]) != approval.owner_sha256):
        raise ValueError("The approved Brief and owner input do not match.")
    photo = base64.b64decode(submission["photo_base64"], validate=True)
    if (not 0 < len(photo) <= 10 * 1024 * 1024
            or hashlib.sha256(photo).hexdigest() != binding.source_sha256
            or submission["photo_sha256"] != binding.source_sha256
            or photo_asset["id"] != str(binding.source_asset_id)
            or photo_asset["store_id"] != str(binding.store_id)
            or photo_asset["sha256"] != binding.source_sha256
            or photo_asset["byte_length"] != len(photo)):
        raise ValueError("The approved original does not match.")
    validation, ready_validator = load_validation(profile["validation_root"], binding.store_id, candidate.scope)
    if (photo_asset["content_type"] not in ("image/png", "image/jpeg")
            or any(type(photo_asset[name]) is not int or photo_asset[name] <= 0 for name in ("width", "height"))
            or photo_asset["width"] * photo_asset["height"] > profile["max_pixels"]):
        raise ValueError("The approved source dimensions are invalid.")
    verified = validation.verify_bytes(
        photo_asset, photo, content_type=photo_asset["content_type"], content_length=len(photo)
    )
    if verified is False or inspect.isawaitable(verified):
        if inspect.iscoroutine(verified):
            verified.close()
        raise ValueError("The original Image verification failed.")
    url = read_file(profile["database_url_file"], 16384).decode("utf-8").strip()
    database = load_database_settings(env_file=None, environ={
        "DATABASE_URL": url, "DATABASE_SSL_ROOT_CERT": profile["database_ca_file"],
        "DATABASE_POOL_MAX_SIZE": "1",
        "DATABASE_COMMAND_TIMEOUT_SECONDS": str(DATABASE_COMMAND_SECONDS),
    })
    if database.user.split(".", 1)[0] != "quokka_ad_executor_login":
        raise ValueError("The limited executor login is required.")
    actor = UUID(profile["actor_id"])
    prepared = PreparedExecution(
        record={"id": str(binding.job_id), "store_id": str(binding.store_id), "input_snapshot": snapshot},
        photo_asset=photo_asset, photo_bytes=photo, can_generate=True, submission=submission,
        submission_sha256=hashlib.sha256(json_bytes(submission, 16 * 1024 * 1024, sort_keys=True)).hexdigest(),
        validated_brief={**frozen, "source_sha256": binding.source_sha256,
                         "input_snapshot_sha256": binding.snapshot_sha256},
        expected_attempts={"sns": 1, "landing": 1},
    )

    async def resolve(requested, *, purpose, remaining):
        if requested != binding or purpose not in ("read", "generate"):
            raise ExecutionError("SOURCE_BINDING_REJECTED")
        trace = TrialDBDiagnostics("source", binding.job_id, binding.revision,
                                   command_timeout_seconds=database.command_timeout)
        with trace.span("connect", connect_timeout_seconds=database.connect_timeout,
                        command_timeout_seconds=database.command_timeout):
            pool = await open_database(database)
        try:
            async with TrialExecutionRepository(pool, trace, db_timeout=min(DATABASE_TRANSACTION_SECONDS, remaining)).transaction() as connection:
                row = await connection.fetchrow(
                    """
                    SELECT j.input_snapshot, j.created_by, j.state
                    FROM public.ad_jobs j
                    JOIN public.store_memberships m ON m.store_id = j.store_id AND m.user_id = j.created_by
                    JOIN public.stores s ON s.id = j.store_id
                    WHERE j.id = $1 AND j.store_id = $2 AND m.revoked_at IS NULL AND s.deleted_at IS NULL
                    """,
                    binding.job_id, binding.store_id,
                )
                if (row is None or row["created_by"] != actor
                        or json.loads(row["input_snapshot"]) != snapshot
                        or row["state"] not in ("accepted", "processing")):
                    raise ExecutionError("SOURCE_BINDING_REJECTED")
            return deepcopy(prepared)
        finally:
            with trace.span("close"):
                await close_database(pool, database.connect_timeout)

    async def image_credentials(requested, purpose, remaining):
        if requested != binding:
            raise ExecutionError("IMAGE_SCOPE_MISMATCH")
        token = read_file(profile["token_file"], 8194).decode("ascii").rstrip("\r\n")
        credential = ServiceCredential(token, datetime.fromisoformat(profile["token_expires_at"]))
        credential.remaining(datetime.now(timezone.utc))
        return ImageAccess(binding.store_id, candidate.scope, credential)

    async def storage_credentials(key, remaining):
        prefix = f"stores/{binding.store_id}/ad-jobs/{binding.job_id}/revisions/{binding.revision}/"
        if not key.startswith(prefix):
            raise ExecutionError("INVALID_STORAGE_CREDENTIALS")
        name = hashlib.sha256(key.encode("utf-8")).hexdigest() + ".json"
        value = read_object(Path(profile["r2_credentials_dir"]) / name, 32768)
        return WriteCredentials(
            value["object_key"], value["access_key_id"], value["secret_access_key"],
            value["session_token"], datetime.fromisoformat(value["expires_at"]),
        )

    def reject_llm_request(*args):
        raise ExecutionError("INVALID_IMAGE_TRIAL")

    def validate_frozen(stage, response):
        if stage != "brief":
            raise ExecutionError("INVALID_IMAGE_TRIAL")
        approval.verify_brief(response)
        return response

    settings = ServiceHTTPSettings(
        candidate.origin, 30, 2, 16 * 1024 * 1024, 32 * 1024 * 1024, 2,
        ssl.create_default_context(cafile=profile["ca_file"]),
    )
    return ImageTrialRuntime(
        approval, database, ServiceHTTP(settings),
        ImageRoute(binding.store_id, candidate.scope, ENGINE, "live", profile["max_pixels"]),
        image_credentials, ready_validator, resolve, validation,
        LLMContracts(reject_llm_request, validate_frozen),
        R2PrivateStore(profile["r2_endpoint"], profile["r2_bucket"], storage_credentials, max_bytes=32 * 1024 * 1024),
        frozen_brief=frozen, registration=(budgets, plan, UUID(profile["registration_key"])),
    )


def create_runtime():
    """Entrypoint for image_trial_runtime --factory app.services.image_trial_config:create_runtime."""
    path = os.environ.get("QUOKKA_RC2_TRIAL_PROFILE")
    if not path:
        raise ExecutionError("INVALID_IMAGE_TRIAL_RUNTIME")
    return build_runtime(path)
