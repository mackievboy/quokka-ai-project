"""Server-approved opt-in Image candidate pins, persisted before private HTTP.

No engine/schema approval is inferred from an HTTP response or an owner input.
"""
from dataclasses import asdict,dataclass
from datetime import datetime
import hashlib
import json
import re
from uuid import UUID

from app.services.ad_execution import ExecutionError,RevisionBinding,digest
from app.services.service_http import json_bytes,ServiceHTTPSettings


@dataclass(frozen=True,repr=False)
class ImageCandidate:
    binding: RevisionBinding
    origin: str
    scope: str
    runtime_revision: str
    runtime_sha256: str
    # This candidate supports no editing or retry, even after a restart.
    attempts: tuple = (('sns',1),('landing',1))

    def __post_init__(self):
        if (type(self.binding) is not RevisionBinding or self.binding.revision!=1
                or self.binding.image_revision!=1 or type(self.origin) is not str
                or type(self.scope) is not str or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}',self.scope) is None
                or type(self.runtime_revision) is not str or re.fullmatch(r'[A-Za-z0-9._-]{1,80}',self.runtime_revision) is None
                or type(self.runtime_sha256) is not str or re.fullmatch(r'[0-9a-f]{64}',self.runtime_sha256) is None
                or self.attempts!=(('sns',1),('landing',1))
                or any(type(v) is not int for _,v in self.attempts)):
            raise ExecutionError('INVALID_IMAGE_CANDIDATE')
        self.binding.__post_init__()
        ServiceHTTPSettings(self.origin,1,1,1,1,1)

    def data(self):
        def convert(value):
            if isinstance(value,UUID):return str(value)
            if type(value) is dict:return {k:convert(v) for k,v in value.items()}
            if type(value) in (list,tuple):return [convert(v) for v in value]
            return value
        return convert(asdict(self))

    @property
    def sha256(self):
        return hashlib.sha256(json_bytes(self.data(),32768,sort_keys=True)).hexdigest()

    @property
    def headers(self):
        return {'x-image-runtime-revision':self.runtime_revision,'x-image-runtime-sha256':self.runtime_sha256}


def image_json_sha256(value):
    # Preserve the approved Image host's sorted, non-compact JSON serialization.
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


@dataclass(frozen=True, repr=False)
class ImageTrialApproval:
    """Operator-supplied approval for one fixed Image generation."""

    candidate: ImageCandidate
    owner_sha256: str
    brief_sha256: str
    expires_at: datetime

    def __post_init__(self):
        if (type(self.candidate) is not ImageCandidate or not isinstance(self.expires_at, datetime)
                or self.expires_at.utcoffset() is None):
            raise ExecutionError('INVALID_IMAGE_TRIAL')
        self.candidate.__post_init__()
        digest(self.owner_sha256)
        digest(self.brief_sha256)

    def verify_brief(self, response):
        try:
            if (type(response) is not dict or set(response) != {'content', 'issues', 'meta'}
                    or response['issues'] != [] or image_json_sha256(response) != self.brief_sha256):
                raise ValueError()
        except (TypeError, ValueError, OverflowError):
            raise ExecutionError('IMAGE_TRIAL_BRIEF_MISMATCH') from None


class ImageCandidatePins:
    """Uses the existing audited executor pool; missing migration fails closed."""
    def __init__(self,repository):
        self.repository=repository

    async def ensure(self,candidate):
        from app.services.ad_execution_sql import WORKFLOW_CONTEXT,revision_binding
        if type(candidate) is not ImageCandidate:
            raise ExecutionError('INVALID_IMAGE_CANDIDATE')
        candidate.__post_init__()
        b=candidate.binding
        async with self.repository.transaction() as c:
            row=await c.fetchrow(WORKFLOW_CONTEXT+' WHERE w.job_id=$1 AND w.revision=$2',b.job_id,b.revision)
            if row is None or revision_binding(row)!=b or row['image_parent_job_id'] is not None:
                raise ExecutionError('IMAGE_CANDIDATE_BINDING_REJECTED')
            await c.execute('INSERT INTO ad_execution.image_runtime_pins(job_id,revision,pin_hash,pin) '
                'VALUES($1,$2,$3,$4::jsonb) ON CONFLICT(job_id,revision) DO NOTHING',
                b.job_id,b.revision,candidate.sha256,json_bytes(candidate.data(),32768,sort_keys=True).decode())
            saved=await c.fetchrow('SELECT pin_hash,pin FROM ad_execution.image_runtime_pins WHERE job_id=$1 AND revision=$2',b.job_id,b.revision)
            if saved is None or saved['pin_hash']!=candidate.sha256 or json.loads(saved['pin'])!=candidate.data():
                raise ExecutionError('IMAGE_CANDIDATE_PIN_CONFLICT')
