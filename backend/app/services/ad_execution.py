"""Internal execution candidate. These types are not an Image/LLM wire schema."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import re
from typing import Literal
from uuid import UUID, uuid5

Channel = Literal['sns', 'landing']
MIME_EXTENSIONS = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp',
                   'image/svg+xml': 'svg', 'application/json': 'json'}


class ExecutionError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__('Advertisement execution could not be completed.')


def positive(value, maximum):
    if type(value) is not int or not 0 < value <= maximum:
        raise ExecutionError('INVALID_EXECUTION_INPUT')
    return value


def digest(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ExecutionError('INVALID_EXECUTION_INPUT')
    return value


def snapshot_hash(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


@dataclass(frozen=True, repr=False)
class Budgets:
    """Explicit development values; no production SLO or implicit defaults."""
    total_seconds: int
    generation_seconds: int
    storage_seconds: int
    max_attempts: int

    def __post_init__(self):
        positive(self.total_seconds, 86400)
        positive(self.generation_seconds, self.total_seconds)
        positive(self.storage_seconds, self.total_seconds)
        positive(self.max_attempts, 5)


@dataclass(frozen=True, repr=False)
class Binding:
    store_id: UUID
    job_id: UUID
    revision: int
    channel: Channel
    attempt: int
    dispatch_id: UUID
    snapshot_sha256: str
    source_asset_id: UUID
    source_sha256: str

    def __post_init__(self):
        if any(not isinstance(v, UUID) for v in (self.store_id, self.job_id, self.dispatch_id, self.source_asset_id)):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        positive(self.revision, 2147483647)
        positive(self.attempt, 5)
        if self.channel not in ('sns', 'landing'):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        digest(self.snapshot_sha256)
        digest(self.source_sha256)


@dataclass(frozen=True, repr=False)
class Artifact:
    name: str
    content_type: str
    byte_length: int
    sha256: str

    def __post_init__(self):
        if type(self.name) is not str or re.fullmatch('[a-z][a-z0-9_-]{0,47}', self.name) is None:
            raise ExecutionError('INVALID_ARTIFACT')
        if self.content_type not in MIME_EXTENSIONS:
            raise ExecutionError('INVALID_ARTIFACT')
        positive(self.byte_length, 32 * 1024 * 1024)
        digest(self.sha256)

    def object_key(self, binding):
        asset_id = uuid5(binding.dispatch_id, self.name)
        return (f'stores/{binding.store_id}/ad-jobs/{binding.job_id}/revisions/{binding.revision}/'
                f'{binding.channel}/{binding.attempt}/{asset_id}.{MIME_EXTENSIONS[self.content_type]}')

    def verify(self, body, content_type):
        if (type(body) is not bytes or content_type != self.content_type or len(body) != self.byte_length
                or hashlib.sha256(body).hexdigest() != self.sha256):
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')


@dataclass(frozen=True, repr=False)
class Observation:
    """Adapter-validated, terminal evidence. Unknown/absent is never retry-safe."""
    binding: Binding
    outcome: Literal['rendered', 'failed', 'unknown', 'held', 'cancelled']
    evidence_id: UUID
    artifacts: tuple[Artifact, ...] = ()
    retry_safe: bool = False

    def __post_init__(self):
        if type(self.binding) is not Binding or not isinstance(self.evidence_id, UUID):
            raise ExecutionError('INVALID_OBSERVATION')
        if self.outcome not in ('rendered', 'failed', 'unknown', 'held', 'cancelled'):
            raise ExecutionError('INVALID_OBSERVATION')
        if type(self.retry_safe) is not bool or (self.retry_safe and self.outcome != 'failed'):
            raise ExecutionError('INVALID_OBSERVATION')
        if (type(self.artifacts) is not tuple or any(type(a) is not Artifact for a in self.artifacts)
                or len(self.artifacts) > 8 or len({a.name for a in self.artifacts}) != len(self.artifacts)
                or bool(self.artifacts) != (self.outcome == 'rendered')):
            raise ExecutionError('INVALID_OBSERVATION')


@dataclass(frozen=True, repr=False)
class Lease:
    binding: Binding
    token: UUID
    deadline: datetime
    storage_seconds: int
    generation_seconds: int
    execution_deadline: datetime
    observation: Observation | None = None
    cancel_requested: bool = False


def observation_json(value):
    from dataclasses import asdict
    return json.dumps(asdict(value), default=str, sort_keys=True, separators=(',', ':'))


def parse_observation(value):
    try:
        data = json.loads(value) if isinstance(value, str) else value
        raw = dict(data['binding'])
        for key in ('store_id', 'job_id', 'dispatch_id', 'source_asset_id'):
            raw[key] = UUID(raw[key])
        return Observation(Binding(**raw), data['outcome'], UUID(data['evidence_id']),
            tuple(Artifact(**a) for a in data['artifacts']), data['retry_safe'])
    except (KeyError, TypeError, ValueError):
        raise ExecutionError('INVALID_OBSERVATION') from None
