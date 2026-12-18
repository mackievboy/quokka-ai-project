"""File-based permit handoff, 3-way Image runtime SHA verification, and duplicate-response guard.

Implements the `backend-permit-handoff-20261217` contract without performing
any live SFTP, permit issuance, cost approval, or model call.

Key invariants:
- Strictly separates the 3 Image runtime SHA-256 pins:
    1. `http_sha256`   -> HTTP `x051-v6z6-http-rc1` (`/readyz` & `x-image-runtime-sha256`)
    2. `worker_sha256` -> Worker `x051-v6z6-worker-rc2` (`job-permit.json` & Image status)
    3. `intake_sha256` -> Intake `x051-v6z6-intake-rc2` (`intake-approval.json`)
- Rejects `mock_only=true` / `status='mock_received'` responses fail-closed.
- Verifies raw file SHA-256 of `intake-approval.json` and `job-permit.json`
  against `issue-result.json`, plus `open.json` active nonce & submit window.
- Prevents duplicate consumption of `(request_id, image_job_id, revision, response_sha256)`
  and detects conflicting re-use of an existing `request_id` or `image_job_id`.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Protocol
from uuid import UUID

from app.services.ad_auto_worker import BindingPermit
from app.services.ad_execution import EnginePin, ExecutionError, RevisionBinding, digest, positive
from app.services.image_candidate import image_json_sha256
from app.services.image_store_scopes import ImageStoreScopes
from app.services.service_http import json_bytes

MAX_PERMIT_JSON_BYTES = 65536
MAX_SUBMISSION_BYTES = 16 * 1024 * 1024
MAX_MILLICREDITS = 9_007_199_254_740_991
_SCOPE_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,31}$')
_SAFE_NONCE_RE = re.compile(r'^[A-Za-z0-9._:-]{8,128}$')

ISSUE_REQUEST_KEYS = frozenset({
    'schema_version',
    'request_id',
    'policy_id',
    'actor_id',
    'submission_sha256',
    'brief_sha256',
    'reservation_id',
    'reserved_millicredits',
})
HANDOFF_COMPLETE_FILES = frozenset({
    'issue-request.json',
    'submission.json',
    'brief-response.json',
    'window.json',
})
WINDOW_KEYS = frozenset({
    'backend_job_id',
    'backend_revision',
    'image_job_id',
    'image_revision',
    'brief_sha256',
    'submit_until',
    'db_expires_at',
    'r2_expires_at',
    'llm_expires_at',
})
ISSUE_RESULT_KEYS = frozenset({
    'status',
    'request_id',
    'policy_id',
    'backend_job_id',
    'backend_revision',
    'image_job_id',
    'image_revision',
    'brief_sha256',
    'reserved_millicredits',
    'permit_expires_at',
    'intake_approval_sha256',
    'job_permit_sha256',
})
INTAKE_APPROVAL_KEYS = frozenset({
    'binding',
    'brief_body_sha256',
    'owner_sha256',
    'prepared_sha256',
    'request_sha256',
    'runtime_sha256',
})
INTAKE_BINDING_KEYS = frozenset({
    'store_id',
    'scope',
    'backend_job_id',
    'backend_revision',
    'image_job_id',
    'image_revision',
    'source_asset_id',
    'source_sha256',
    'snapshot_sha256',
    'engine_version',
    'engine_package_sha256',
})
JOB_PERMIT_KEYS = frozenset({
    'allow_purchased_credits',
    'brief_sha256',
    'expires_at',
    'image_job_id',
    'owner_sha256',
    'photo_sha256',
    'runtime_sha256',
    'scope',
    'store_id',
})


def _canonical_uuid(value: object, code: str = 'PERMIT_PAYLOAD_INVALID') -> UUID:
    if type(value) is not str:
        raise ExecutionError(code)
    try:
        parsed = UUID(value)
    except ValueError:
        raise ExecutionError(code) from None
    if str(parsed) != value:
        raise ExecutionError(code)
    return parsed


def _aware_utc(value: object, code: str = 'PERMIT_PAYLOAD_INVALID') -> datetime:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise ExecutionError(code) from None
    elif isinstance(value, datetime):
        parsed = value
    else:
        raise ExecutionError(code)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ExecutionError(code)
    return parsed.astimezone(timezone.utc)


def _check_digest(value: object, code: str = 'PERMIT_PAYLOAD_INVALID') -> str:
    try:
        return digest(value)
    except ExecutionError:
        raise ExecutionError(code) from None


def _check_scope(value: object, code: str = 'PERMIT_PAYLOAD_INVALID') -> str:
    if type(value) is not str or _SCOPE_RE.fullmatch(value) is None:
        raise ExecutionError(code)
    return value


def _strict_json_object(raw: bytes, *, code: str = 'PERMIT_PAYLOAD_INVALID') -> dict:
    def no_duplicates(pairs):
        out = {}
        for key, val in pairs:
            if key in out:
                raise ValueError('duplicate key')
            out[key] = val
        return out

    def reject_nonfinite(_token):
        raise ValueError('non-finite number')

    try:
        parsed = json.loads(
            raw.decode('utf-8'),
            object_pairs_hook=no_duplicates,
            parse_constant=reject_nonfinite,
        )
    except Exception:
        raise ExecutionError(code) from None
    if type(parsed) is not dict:
        raise ExecutionError(code)
    return parsed


def _read_private_regular_bytes(path: Path, limit: int, *, require_owner_only: bool = True) -> bytes:
    if not path.is_absolute() or path.is_symlink():
        raise ExecutionError('PERMIT_FILE_REJECTED')
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError()
        if require_owner_only and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError()
        if info.st_size <= 0 or info.st_size > limit:
            raise ValueError()
        data = path.read_bytes()
        if not 0 < len(data) <= limit:
            raise ValueError()
        return data
    except FileNotFoundError:
        raise
    except ExecutionError:
        raise
    except Exception:
        raise ExecutionError('PERMIT_FILE_REJECTED') from None


def _atomic_write_private(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f'.{path.name}.tmp.{os.getpid()}.{hashlib.sha256(payload).hexdigest()[:8]}'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


@dataclass(frozen=True, repr=False)
class ImageRuntimePins:
    """Explicit 3-way Image runtime SHA-256 pins (HTTP, Worker, Intake)."""

    http_sha256: str
    worker_sha256: str
    intake_sha256: str

    def __post_init__(self):
        _check_digest(self.http_sha256, 'INVALID_IMAGE_RUNTIME_PIN')
        _check_digest(self.worker_sha256, 'INVALID_IMAGE_RUNTIME_PIN')
        _check_digest(self.intake_sha256, 'INVALID_IMAGE_RUNTIME_PIN')


@dataclass(frozen=True, repr=False)
class PermitWindow:
    backend_job_id: UUID
    backend_revision: int
    image_job_id: UUID
    image_revision: int
    brief_sha256: str
    submit_until: datetime
    db_expires_at: datetime
    r2_expires_at: datetime
    llm_expires_at: datetime

    def __post_init__(self):
        if not isinstance(self.backend_job_id, UUID) or not isinstance(self.image_job_id, UUID):
            raise ExecutionError('PERMIT_WINDOW_INVALID')
        if self.backend_revision != 1 or self.image_revision != 1:
            raise ExecutionError('PERMIT_WINDOW_INVALID')
        _check_digest(self.brief_sha256, 'PERMIT_WINDOW_INVALID')
        for ts in (self.submit_until, self.db_expires_at, self.r2_expires_at, self.llm_expires_at):
            _aware_utc(ts, 'PERMIT_WINDOW_INVALID')

    def to_json_bytes(self) -> bytes:
        return json_bytes(
            {
                'backend_job_id': str(self.backend_job_id),
                'backend_revision': self.backend_revision,
                'image_job_id': str(self.image_job_id),
                'image_revision': self.image_revision,
                'brief_sha256': self.brief_sha256,
                'submit_until': self.submit_until.isoformat(),
                'db_expires_at': self.db_expires_at.isoformat(),
                'r2_expires_at': self.r2_expires_at.isoformat(),
                'llm_expires_at': self.llm_expires_at.isoformat(),
            },
            MAX_PERMIT_JSON_BYTES,
        )


@dataclass(frozen=True, repr=False)
class PermitOpenSignal:
    nonce: str
    submit_until: datetime
    scope: str | None = None
    image_job_id: UUID | None = None

    def __post_init__(self):
        if type(self.nonce) is not str or _SAFE_NONCE_RE.fullmatch(self.nonce) is None:
            raise ExecutionError('PERMIT_OPEN_SIGNAL_INVALID')
        _aware_utc(self.submit_until, 'PERMIT_OPEN_SIGNAL_INVALID')
        if self.scope is not None:
            _check_scope(self.scope, 'PERMIT_OPEN_SIGNAL_INVALID')
        if self.image_job_id is not None and not isinstance(self.image_job_id, UUID):
            raise ExecutionError('PERMIT_OPEN_SIGNAL_INVALID')


def parse_open_signal(raw: bytes, *, expected_scope: str, expected_image_job_id: UUID) -> PermitOpenSignal:
    data = _strict_json_object(raw, code='PERMIT_OPEN_SIGNAL_INVALID')
    if data.get('mock_only') is True or data.get('status') in ('closed', 'mock_received'):
        raise ExecutionError('PERMIT_OPEN_SIGNAL_INVALID')
    if 'status' in data and data['status'] != 'open':
        raise ExecutionError('PERMIT_OPEN_SIGNAL_INVALID')
    allowed = {'status', 'nonce', 'submit_until', 'expires_at', 'scope', 'image_job_id', 'schema_version'}
    if not set(data) <= allowed or 'nonce' not in data:
        raise ExecutionError('PERMIT_OPEN_SIGNAL_INVALID')
    if 'schema_version' in data and data['schema_version'] != 1:
        raise ExecutionError('PERMIT_OPEN_SIGNAL_INVALID')
    deadline_raw = data.get('submit_until', data.get('expires_at'))
    if deadline_raw is None:
        raise ExecutionError('PERMIT_OPEN_SIGNAL_INVALID')
    scope = _check_scope(data['scope'], 'PERMIT_OPEN_SIGNAL_INVALID') if 'scope' in data else None
    if scope is not None and scope != expected_scope:
        raise ExecutionError('BINDING_PERMIT_MISMATCH')
    image_job_id = (
        _canonical_uuid(data['image_job_id'], 'PERMIT_OPEN_SIGNAL_INVALID')
        if 'image_job_id' in data
        else None
    )
    if image_job_id is not None and image_job_id != expected_image_job_id:
        raise ExecutionError('BINDING_PERMIT_MISMATCH')
    return PermitOpenSignal(
        nonce=data['nonce'],
        submit_until=_aware_utc(deadline_raw, 'PERMIT_OPEN_SIGNAL_INVALID'),
        scope=scope,
        image_job_id=image_job_id,
    )


@dataclass(frozen=True, repr=False)
class VerifiedPermitBundle:
    """Verified bundle of issue-result, intake-approval, job-permit, and open signal."""

    binding: RevisionBinding
    scope: str
    runtime_pins: ImageRuntimePins
    request_id: UUID
    policy_id: UUID
    reservation_id: UUID | None
    reserved_millicredits: int
    brief_sha256: str
    owner_sha256: str
    prepared_sha256: str
    permit_expires_at: datetime
    intake_approval_sha256: str
    job_permit_sha256: str
    issue_result_sha256: str
    open_signal: PermitOpenSignal

    def to_binding_permit(self, *, valid_from: datetime) -> BindingPermit:
        effective_expiry = self.permit_expires_at
        return BindingPermit(
            binding=self.binding,
            store_id=self.binding.store_id,
            job_id=self.binding.job_id,
            revision=self.binding.revision,
            image_job_id=self.binding.image_job_id,
            source_sha256=self.binding.source_sha256,
            engine=self.binding.engine,
            approved=True,
            image_permit_ref=f'permit:{self.request_id}',
            cost_reservation_ref=f'resv:{self.reservation_id or self.request_id}',
            valid_from=_aware_utc(valid_from, 'INVALID_EXECUTION_POLICY'),
            expires_at=effective_expiry,
            max_executions=1,
            used_executions=1,
            scope=self.scope,
            http_runtime_sha256=self.runtime_pins.http_sha256,
            worker_runtime_sha256=self.runtime_pins.worker_sha256,
            intake_runtime_sha256=self.runtime_pins.intake_sha256,
            brief_sha256=self.brief_sha256,
            owner_sha256=self.owner_sha256,
            request_id=self.request_id,
            policy_id=self.policy_id,
            reservation_id=self.reservation_id,
            reserved_millicredits=self.reserved_millicredits,
            intake_approval_sha256=self.intake_approval_sha256,
            job_permit_sha256=self.job_permit_sha256,
            issue_result_sha256=self.issue_result_sha256,
            open_nonce=self.open_signal.nonce,
            submit_until=self.open_signal.submit_until,
            allow_purchased_credits=True,
            image_revision=self.binding.image_revision,
        )


def verify_permit_signals(
    *,
    binding: RevisionBinding,
    expected_scope: str,
    runtime_pins: ImageRuntimePins,
    expected_policy_id: UUID,
    expected_brief_sha256: str,
    expected_owner_sha256: str,
    expected_prepared_sha256: str,
    issue_result_bytes: bytes,
    intake_approval_bytes: bytes,
    job_permit_bytes: bytes,
    open_signal_bytes: bytes,
    now: datetime,
    expected_request_id: UUID | None = None,
    expected_reservation_id: UUID | None = None,
    require_submission_open: bool = True,
) -> VerifiedPermitBundle:
    """Strictly verify all 4 permit-handoff artifacts against binding & 3 runtime SHAs."""
    if type(binding) is not RevisionBinding or binding.revision != 1 or binding.image_revision != 1:
        raise ExecutionError('BINDING_PERMIT_MISMATCH')
    if type(runtime_pins) is not ImageRuntimePins or not isinstance(expected_policy_id, UUID):
        raise ExecutionError('INVALID_IMAGE_RUNTIME_PIN')
    _check_scope(expected_scope, 'BINDING_PERMIT_MISMATCH')
    _check_digest(expected_brief_sha256, 'BINDING_PERMIT_MISMATCH')
    _check_digest(expected_owner_sha256, 'BINDING_PERMIT_MISMATCH')
    _check_digest(expected_prepared_sha256, 'BINDING_PERMIT_MISMATCH')
    current_time = _aware_utc(now, 'INVALID_EXECUTION_POLICY')

    # 1. issue-result.json — explicitly reject mock_only / mock_received first!
    issue_result = _strict_json_object(issue_result_bytes, code='PERMIT_PAYLOAD_INVALID')
    if issue_result.get('mock_only') is True or issue_result.get('status') == 'mock_received':
        raise ExecutionError('PERMIT_MOCK_RESPONSE_REJECTED')
    if set(issue_result) != ISSUE_RESULT_KEYS or issue_result.get('status') != 'issued':
        raise ExecutionError('PERMIT_PAYLOAD_INVALID')

    request_id = _canonical_uuid(issue_result['request_id'], 'PERMIT_PAYLOAD_INVALID')
    policy_id = _canonical_uuid(issue_result['policy_id'], 'PERMIT_PAYLOAD_INVALID')
    backend_job_id = _canonical_uuid(issue_result['backend_job_id'], 'BINDING_PERMIT_MISMATCH')
    image_job_id = _canonical_uuid(issue_result['image_job_id'], 'BINDING_PERMIT_MISMATCH')
    reserved_mc = issue_result['reserved_millicredits']
    if type(reserved_mc) is not int or not 1 <= reserved_mc <= MAX_MILLICREDITS:
        raise ExecutionError('PERMIT_PAYLOAD_INVALID')
    if (
        issue_result['backend_revision'] != 1
        or issue_result['image_revision'] != 1
        or backend_job_id != binding.job_id
        or image_job_id != binding.image_job_id
        or policy_id != expected_policy_id
        or issue_result['brief_sha256'] != expected_brief_sha256
    ):
        raise ExecutionError('BINDING_PERMIT_MISMATCH')
    if expected_request_id is not None and request_id != expected_request_id:
        raise ExecutionError('BINDING_PERMIT_MISMATCH')

    permit_expires_at = _aware_utc(issue_result['permit_expires_at'], 'PERMIT_PAYLOAD_INVALID')
    intake_sha = _check_digest(issue_result['intake_approval_sha256'], 'PERMIT_PAYLOAD_INVALID')
    permit_sha = _check_digest(issue_result['job_permit_sha256'], 'PERMIT_PAYLOAD_INVALID')

    # 2. Verify raw bytes SHA-256 of intake-approval.json & job-permit.json
    if hashlib.sha256(intake_approval_bytes).hexdigest() != intake_sha:
        raise ExecutionError('PERMIT_DIGEST_MISMATCH')
    if hashlib.sha256(job_permit_bytes).hexdigest() != permit_sha:
        raise ExecutionError('PERMIT_DIGEST_MISMATCH')

    # 3. Verify intake-approval.json (uses intake_sha256!)
    intake = _strict_json_object(intake_approval_bytes, code='PERMIT_PAYLOAD_INVALID')
    if set(intake) != INTAKE_APPROVAL_KEYS or type(intake.get('binding')) is not dict:
        raise ExecutionError('PERMIT_PAYLOAD_INVALID')
    if intake['runtime_sha256'] != runtime_pins.intake_sha256:
        raise ExecutionError('PERMIT_RUNTIME_SHA_MISMATCH')
    expected_binding_obj = {
        'store_id': str(binding.store_id),
        'scope': expected_scope,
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
    if set(intake['binding']) != INTAKE_BINDING_KEYS or intake['binding'] != expected_binding_obj:
        raise ExecutionError('BINDING_PERMIT_MISMATCH')
    if (
        intake['brief_body_sha256'] != expected_brief_sha256
        or intake['owner_sha256'] != expected_owner_sha256
        or intake['prepared_sha256'] != expected_prepared_sha256
        or intake['request_sha256'] != expected_prepared_sha256
    ):
        raise ExecutionError('BINDING_PERMIT_MISMATCH')

    # 4. Verify job-permit.json (uses worker_sha256!)
    job_permit = _strict_json_object(job_permit_bytes, code='PERMIT_PAYLOAD_INVALID')
    if set(job_permit) != JOB_PERMIT_KEYS:
        raise ExecutionError('PERMIT_PAYLOAD_INVALID')
    if job_permit['runtime_sha256'] != runtime_pins.worker_sha256:
        raise ExecutionError('PERMIT_RUNTIME_SHA_MISMATCH')
    if (
        job_permit['allow_purchased_credits'] is not True
        or _canonical_uuid(job_permit['store_id'], 'BINDING_PERMIT_MISMATCH') != binding.store_id
        or _canonical_uuid(job_permit['image_job_id'], 'BINDING_PERMIT_MISMATCH') != binding.image_job_id
        or job_permit['scope'] != expected_scope
        or job_permit['photo_sha256'] != binding.source_sha256
        or job_permit['owner_sha256'] != expected_owner_sha256
        or job_permit['brief_sha256'] != expected_brief_sha256
    ):
        raise ExecutionError('BINDING_PERMIT_MISMATCH')
    job_permit_expires = _aware_utc(job_permit['expires_at'], 'PERMIT_PAYLOAD_INVALID')
    if job_permit_expires != permit_expires_at:
        raise ExecutionError('BINDING_PERMIT_MISMATCH')

    # 5. Verify open.json active window & nonce
    open_signal = parse_open_signal(
        open_signal_bytes,
        expected_scope=expected_scope,
        expected_image_job_id=binding.image_job_id,
    )

    # 6. Check expiry against current UTC time
    if type(require_submission_open) is not bool:
        raise ExecutionError('INVALID_EXECUTION_POLICY')
    if current_time >= permit_expires_at or (require_submission_open and current_time >= open_signal.submit_until):
        raise ExecutionError('PERMIT_EXPIRED')

    return VerifiedPermitBundle(
        binding=binding,
        scope=expected_scope,
        runtime_pins=runtime_pins,
        request_id=request_id,
        policy_id=policy_id,
        reservation_id=expected_reservation_id,
        reserved_millicredits=reserved_mc,
        brief_sha256=expected_brief_sha256,
        owner_sha256=expected_owner_sha256,
        prepared_sha256=expected_prepared_sha256,
        permit_expires_at=permit_expires_at,
        intake_approval_sha256=intake_sha,
        job_permit_sha256=permit_sha,
        issue_result_sha256=hashlib.sha256(issue_result_bytes).hexdigest(),
        open_signal=open_signal,
    )


class PermitOutboxWriter:
    """Publishes the 4 permit request files + handoff-complete.json with idempotent recovery."""

    def __init__(self, outbox_root: Path):
        if not isinstance(outbox_root, Path) or not outbox_root.is_absolute():
            raise ValueError('Absolute outbox_root path is required.')
        self.outbox_root = outbox_root

    def publish_or_recover(
        self,
        *,
        request_id: UUID,
        policy_id: UUID,
        actor_id: UUID,
        reservation_id: UUID,
        reserved_millicredits: int,
        submission_bytes: bytes,
        brief_response_bytes: bytes,
        window: PermitWindow,
    ) -> dict[str, str]:
        for identifier in (request_id, policy_id, actor_id, reservation_id):
            if not isinstance(identifier, UUID):
                raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(reserved_millicredits) is not int or not 1 <= reserved_millicredits <= MAX_MILLICREDITS:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(submission_bytes) is not bytes or not 0 < len(submission_bytes) <= MAX_SUBMISSION_BYTES:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(brief_response_bytes) is not bytes or not 0 < len(brief_response_bytes) <= MAX_PERMIT_JSON_BYTES:
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        if type(window) is not PermitWindow:
            raise ExecutionError('PERMIT_WINDOW_INVALID')

        brief_sha = hashlib.sha256(brief_response_bytes).hexdigest()
        if window.brief_sha256 != brief_sha:
            raise ExecutionError('PERMIT_WINDOW_INVALID')
        submission_sha = hashlib.sha256(submission_bytes).hexdigest()

        issue_request_bytes = json_bytes(
            {
                'schema_version': 1,
                'request_id': str(request_id),
                'policy_id': str(policy_id),
                'actor_id': str(actor_id),
                'submission_sha256': submission_sha,
                'brief_sha256': brief_sha,
                'reservation_id': str(reservation_id),
                'reserved_millicredits': reserved_millicredits,
            },
            MAX_PERMIT_JSON_BYTES,
        )
        window_bytes = window.to_json_bytes()
        files_payload = {
            'issue-request.json': issue_request_bytes,
            'submission.json': submission_bytes,
            'brief-response.json': brief_response_bytes,
            'window.json': window_bytes,
        }
        digests = {name: hashlib.sha256(raw).hexdigest() for name, raw in files_payload.items()}
        marker_bytes = json_bytes({'schema_version': 1, 'files': digests}, MAX_PERMIT_JSON_BYTES)

        job_dir = self.outbox_root / str(window.image_job_id)
        if job_dir.exists():
            # Same-request-ID recovery: existing bytes MUST match identically; any mismatch is a conflict!
            for name, expected in (*files_payload.items(), ('handoff-complete.json', marker_bytes)):
                target = job_dir / name
                if target.exists():
                    existing = _read_private_regular_bytes(target, MAX_SUBMISSION_BYTES, require_owner_only=False)
                    if existing != expected:
                        raise ExecutionError('PERMIT_REQUEST_CONFLICT')

        for name, raw in files_payload.items():
            target = job_dir / name
            if not target.exists():
                _atomic_write_private(target, raw)
        marker_path = job_dir / 'handoff-complete.json'
        if not marker_path.exists():
            _atomic_write_private(marker_path, marker_bytes)
        return digests


class PermitReceiptLedger(Protocol):
    """Tracks consumed (request_id, image_job_id, revision, response_sha256) tuples."""

    def check_response(
        self, request_id: UUID, image_job_id: UUID, revision: int, response_sha256: str
    ) -> None: ...

    def record_consumed(
        self, request_id: UUID, image_job_id: UUID, revision: int, response_sha256: str
    ) -> None: ...


class FilePermitReceiptLedger:
    """Durable file ledger blocking duplicate or conflicting issue-result responses."""

    def __init__(self, state_dir: Path):
        if not isinstance(state_dir, Path) or not state_dir.is_absolute():
            raise ValueError('Absolute state_dir path is required.')
        self.state_dir = state_dir

    def _entry_path(self, request_id: UUID, image_job_id: UUID, revision: int) -> Path:
        positive(revision, 2147483647)
        key = hashlib.sha256(f'{request_id}:{image_job_id}:{revision}'.encode()).hexdigest()
        return self.state_dir / f'{key}.json'

    def check_response(
        self, request_id: UUID, image_job_id: UUID, revision: int, response_sha256: str
    ) -> None:
        _check_digest(response_sha256, 'PERMIT_PAYLOAD_INVALID')
        path = self._entry_path(request_id, image_job_id, revision)
        if not path.exists():
            return
        raw = _read_private_regular_bytes(path, 4096, require_owner_only=False)
        data = _strict_json_object(raw, code='PERMIT_RECEIPT_LEDGER_CORRUPT')
        stored_sha = data.get('response_sha256')
        if stored_sha == response_sha256:
            raise ExecutionError('PERMIT_DUPLICATE_RESPONSE')
        raise ExecutionError('PERMIT_RESPONSE_CONFLICT')

    def record_consumed(
        self, request_id: UUID, image_job_id: UUID, revision: int, response_sha256: str
    ) -> None:
        _check_digest(response_sha256, 'PERMIT_PAYLOAD_INVALID')
        path = self._entry_path(request_id, image_job_id, revision)
        if path.exists():
            self.check_response(request_id, image_job_id, revision, response_sha256)
            return
        payload = json_bytes(
            {
                'request_id': str(request_id),
                'image_job_id': str(image_job_id),
                'revision': revision,
                'response_sha256': response_sha256,
            },
            4096,
        )
        _atomic_write_private(path, payload)


class BindingFactsResolver(Protocol):
    """Resolves verified binding metadata needed to check permit artifacts."""

    async def resolve_permit_expectations(self, binding: RevisionBinding) -> dict: ...


class FileBindingPermitProvider:
    """BindingPermitProvider reading per-job permit signals and open.json from private files."""

    def __init__(
        self,
        *,
        signals_root: Path,
        open_signal_path: Path | None,
        runtime_pins: ImageRuntimePins,
        expected_policy_id: UUID,
        facts_resolver: BindingFactsResolver,
        receipt_ledger: PermitReceiptLedger,
        require_owner_only: bool = True,
        store_scopes: ImageStoreScopes | None = None,
    ):
        if (
            not isinstance(signals_root, Path)
            or not signals_root.is_absolute()
            or (open_signal_path is None and store_scopes is None)
            or (open_signal_path is not None
                and (not isinstance(open_signal_path, Path) or not open_signal_path.is_absolute()))
            or (store_scopes is not None and not isinstance(store_scopes, ImageStoreScopes))
            or type(runtime_pins) is not ImageRuntimePins
            or not isinstance(expected_policy_id, UUID)
        ):
            raise ValueError('Explicit absolute paths, runtime pins, and policy_id are required.')
        self.signals_root = signals_root
        self.open_signal_path = open_signal_path
        self.runtime_pins = runtime_pins
        self.expected_policy_id = expected_policy_id
        self.facts_resolver = facts_resolver
        self.receipt_ledger = receipt_ledger
        self.require_owner_only = require_owner_only
        self.store_scopes = store_scopes

    async def get_permit(self, binding: RevisionBinding, now: datetime) -> BindingPermit | None:
        if type(binding) is not RevisionBinding:
            raise ExecutionError('BINDING_PERMIT_MISMATCH')
        configured_scope = None
        if self.store_scopes is not None:
            configured_scope = self.store_scopes.for_store(binding.store_id)
            if configured_scope is None:
                raise ExecutionError('BINDING_SCOPE_MISMATCH')
        signal_dir = self.signals_root / str(binding.image_job_id)
        open_path = self.open_signal_path if self.open_signal_path is not None else signal_dir / 'open.json'
        issue_path = signal_dir / 'issue-result.json'
        intake_path = signal_dir / 'intake-approval.json'
        permit_path = signal_dir / 'job-permit.json'
        if not (
            issue_path.exists()
            and intake_path.exists()
            and permit_path.exists()
            and open_path.exists()
        ):
            return None

        issue_bytes = _read_private_regular_bytes(issue_path, MAX_PERMIT_JSON_BYTES, require_owner_only=self.require_owner_only)
        intake_bytes = _read_private_regular_bytes(intake_path, MAX_PERMIT_JSON_BYTES, require_owner_only=self.require_owner_only)
        permit_bytes = _read_private_regular_bytes(permit_path, MAX_PERMIT_JSON_BYTES, require_owner_only=self.require_owner_only)
        open_bytes = _read_private_regular_bytes(open_path, MAX_PERMIT_JSON_BYTES, require_owner_only=self.require_owner_only)

        facts = await self.facts_resolver.resolve_permit_expectations(binding)
        if configured_scope is not None and facts['scope'] != configured_scope:
            raise ExecutionError('BINDING_SCOPE_MISMATCH')
        bundle = verify_permit_signals(
            binding=binding,
            expected_scope=facts['scope'],
            runtime_pins=self.runtime_pins,
            expected_policy_id=self.expected_policy_id,
            expected_brief_sha256=facts['brief_sha256'],
            expected_owner_sha256=facts['owner_sha256'],
            expected_prepared_sha256=facts['prepared_sha256'],
            issue_result_bytes=issue_bytes,
            intake_approval_bytes=intake_bytes,
            job_permit_bytes=permit_bytes,
            open_signal_bytes=open_bytes,
            now=now,
            expected_request_id=facts.get('request_id'),
            expected_reservation_id=facts.get('reservation_id'),
            require_submission_open=False,
        )
        # Fail closed on duplicate or conflicting issue-result before DB claim or external calls!
        self.receipt_ledger.check_response(
            bundle.request_id,
            binding.image_job_id,
            binding.revision,
            bundle.issue_result_sha256,
        )
        valid_from = facts.get('valid_from') or _aware_utc(now, 'INVALID_EXECUTION_POLICY')
        return bundle.to_binding_permit(valid_from=valid_from)


def owner_job_sha256(job_object: dict) -> str:
    return image_json_sha256(job_object)
