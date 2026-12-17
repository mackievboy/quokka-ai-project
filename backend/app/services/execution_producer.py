"""Concrete #69 Producer: #54 stages and authenticated #68 Image operations.

No registry, wire schema, fixture, credentials, or model policy is invented here.
The server supplies durable approved source data and producer-owned validators.
"""
import asyncio
import base64
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import inspect
from uuid import UUID, uuid5

from app.schemas.ad_jobs import InputSnapshot
from app.services.ad_execution import (Artifact, Binding, ExecutionError, IMAGE_NAMES,
    Observation, StageLease, StageResult, image_artifacts, prepare_input, snapshot_hash,validated_brief_meta)
from app.services.image_candidate import ImageTrialApproval, image_json_sha256
from app.services.image_client import ImageClient
from app.services.llm_stages import LLMStages
from app.services.service_http import ServiceHTTPError, budget, json_bytes


@asynccontextmanager
async def window(seconds):
    end = asyncio.get_running_loop().time()+budget(seconds)
    async with asyncio.timeout(seconds):
        yield lambda: max(0, end-asyncio.get_running_loop().time())


@dataclass(frozen=True, repr=False)
class PreparedExecution:
    """Owned data from a trusted durable resolver, never an owner request body.

    A submission fingerprint must be committed before submit. expected_attempts
    comes from Backend state, not the status response. can_generate represents
    the resolver's current source/actor approval, separate from worker CAS.
    """
    record: dict
    photo_asset: dict
    photo_bytes: bytes
    can_generate: bool
    submission: dict | None = None
    submission_sha256: str | None = None
    validated_brief: dict | None = None
    expected_attempts: dict | None = None
    image_parent_job_id: UUID | None = None


@dataclass(frozen=True, repr=False)
class ImageValidation:
    bind_dispatch: object
    delivery_receipt: object
    verify_bytes: object
    legacy_snapshot_hash: bool

    def __post_init__(self):
        if (any(not callable(v) or inspect.iscoroutinefunction(v)
                for v in (self.bind_dispatch, self.delivery_receipt, self.verify_bytes))
                or type(self.legacy_snapshot_hash) is not bool):
            raise ExecutionError('IMAGE_CONTRACT_REQUIRED')


class ExecutionProducer:
    def __init__(self, llm, image, resolve, validation, *, clock=None):
        if (type(llm) is not LLMStages or type(image) is not ImageClient or not callable(resolve)
                or type(validation) is not ImageValidation):
            raise ExecutionError('INVALID_PRODUCER_CONFIGURATION')
        validation.__post_init__()
        self.llm, self.image, self.resolve, self.validation = llm, image, resolve, validation
        if image.candidate_enabled and not llm.preserve_meta:
            raise ExecutionError('IMAGE_CANDIDATE_BRIEF_META_REQUIRED')
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def mode(self):
        return self.image.mode

    def _generating(self):
        # The existing DB has no persisted fixture/live discriminator. Never
        # let archive output reach its operational confirmed_revision path.
        if self.mode != 'live':
            raise ExecutionError('ARCHIVE_EXECUTION_DISABLED')

    async def _load(self, binding, remaining, *, generate=False):
        self.image.binding(binding)
        try:
            c = await self.resolve(binding, purpose='generate' if generate else 'read', remaining=remaining)
            if type(c) is not PreparedExecution:
                raise ValueError()
            c = deepcopy(c)
            record, photo = c.record, c.photo_asset
            snapshot = record['input_snapshot']
            encoded = json_bytes(snapshot, 32768)
            InputSnapshot.model_validate_json(encoded)
            if (record['id'] != str(binding.job_id) or record['store_id'] != str(binding.store_id)
                    or snapshot['store']['id'] != str(binding.store_id)
                    or photo['id'] != str(binding.source_asset_id) or photo['store_id'] != str(binding.store_id)
                    or photo.get('content_type') not in ('image/png', 'image/jpeg')
                    or snapshot_hash(snapshot) != binding.snapshot_sha256 or photo['sha256'] != binding.source_sha256
                    or type(c.photo_bytes) is not bytes or not 0 < len(c.photo_bytes) <= 10*1024*1024
                    or len(c.photo_bytes) != photo['byte_length']
                    or hashlib.sha256(c.photo_bytes).hexdigest() != binding.source_sha256
                    or type(c.can_generate) is not bool or (generate and not c.can_generate)):
                raise ValueError()
            self._pixels(photo, binding)
            verified = self.validation.verify_bytes(photo, c.photo_bytes,
                content_type=photo['content_type'], content_length=len(c.photo_bytes))
            if verified is False or inspect.isawaitable(verified):
                if inspect.iscoroutine(verified): verified.close()
                raise ValueError()
            return c
        except asyncio.CancelledError:
            raise
        except Exception:
            raise ExecutionError('SOURCE_BINDING_REJECTED') from None

    def _pixels(self, asset, binding):
        if asset.get('content_type') in ('image/png', 'image/jpeg', 'image/webp'):
            if (any(type(asset.get(k)) is not int or asset[k] <= 0 for k in ('width', 'height'))
                    or asset['width']*asset['height'] > self.image.binding(binding).max_pixels):
                raise ExecutionError('IMAGE_PIXEL_LIMIT_EXCEEDED')

    async def _refresh(self, binding, previous, remaining):
        latest = await self._load(binding, remaining, generate=True)
        if (latest.submission_sha256 != previous.submission_sha256
                or latest.image_parent_job_id != previous.image_parent_job_id):
            raise ExecutionError('SOURCE_BINDING_REJECTED')
        return latest

    def _dispatch(self, binding, c, *, brief=None, parent=None):
        try:
            submission, proof = c.submission, c.validated_brief
            if (type(submission) is not dict or set(submission) != {'job', 'photo_base64', 'photo_sha256'}
                    or hashlib.sha256(json_bytes(submission, 16*1024*1024, sort_keys=True)).hexdigest() != c.submission_sha256
                    or submission['photo_sha256'] != binding.source_sha256
                    or type(submission['photo_base64']) is not str
                    or len(submission['photo_base64']) > 4*((10*1024*1024+2)//3)
                    or base64.b64decode(submission['photo_base64'], validate=True) != c.photo_bytes
                    or type(proof) is not dict or proof.get('issues') != []
                    or proof.get('source_sha256') != binding.source_sha256
                    or proof.get('input_snapshot_sha256') != binding.snapshot_sha256
                    or proof.get('content') != submission['job']['design_brief']):
                raise ValueError()
            if brief is not None and (brief.get('issues') != [] or brief.get('content') != proof['content']):
                raise ValueError()
            if parent is not None and parent != c.image_parent_job_id:
                raise ValueError()
            legacy = json.dumps(c.record['input_snapshot'], ensure_ascii=False, sort_keys=True, allow_nan=False).encode('utf-8')
            legacy_proof = deepcopy(proof)
            if self.validation.legacy_snapshot_hash:
                legacy_proof['input_snapshot_sha256'] = hashlib.sha256(legacy).hexdigest()
            dispatch = self.validation.bind_dispatch(deepcopy(c.record), photo_asset=deepcopy(c.photo_asset),
                submission=deepcopy(submission), job_id=str(binding.image_job_id), revision=binding.image_revision,
                parent=str(c.image_parent_job_id) if c.image_parent_job_id else None,
                validated_brief=legacy_proof, allow_archive_fixture=self.mode == 'archive')
            expected = (str(binding.store_id), str(binding.job_id), str(binding.source_asset_id),
                        binding.source_sha256, str(binding.image_job_id), binding.image_revision)
            if (dispatch.backend_store_id, dispatch.backend_job_id, dispatch.photo_asset_id,
                    dispatch.source_sha256, dispatch.image_job_id, dispatch.image_revision) != expected:
                raise ValueError()
            expected_owner = image_json_sha256(submission['job'])
            if dispatch.owner_sha256 != expected_owner:
                raise ValueError()
            if (dispatch.image_parent_job_id != (str(c.image_parent_job_id) if c.image_parent_job_id else None)
                    or dispatch.input_snapshot_sha256 != legacy_proof['input_snapshot_sha256']):
                raise ValueError()
            return dispatch
        except Exception:
            raise ExecutionError('IMAGE_SUBMISSION_BINDING_REJECTED') from None

    def _receipt(self, binding, c, status, *, attempts=None):
        try:
            expected = deepcopy(c.expected_attempts if attempts is None else attempts)
            if (type(expected) is not dict or set(expected) != {'sns', 'landing'}
                    or any(type(a) is not int or not 1 <= a <= 5 for a in expected.values())):
                raise ValueError()
            candidate=self.image.candidate(binding)
            if candidate is not None and expected!=dict(candidate.attempts):
                raise ValueError()
            receipt = self.validation.delivery_receipt(self._dispatch(binding, c), status, expected)
            for asset in receipt['assets'].values():
                self._pixels(asset, binding)
            return receipt
        except Exception:
            raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED') from None

    async def preflight(self, binding, remaining):
        """Read-only source/Brief binding and authenticated readyz; no submit/LLM/R2."""
        async with window(remaining) as left:
            c = await self._load(binding, left())
            self._dispatch(binding, c)
            await self.image.ready(binding, left())
            return {'ready': True, 'mode': self.mode, 'source_verified': True, 'submission_bound': True}

    def _stage(self, value, expected):
        self._generating()
        if type(value) is not StageLease or value.stage != expected:
            raise ExecutionError('INVALID_STAGE')
        if expected in ('brief', 'image') and (value.binding.image_revision != 1 or value.image_parent_job_id is not None):
            # Plain job POST is not Image's parent/revisions editing endpoint.
            # Do not silently regenerate a revision with the wrong operation.
            raise ExecutionError('IMAGE_REVISION_NOT_SUPPORTED')

    def _llm_result(self,value,result):
        response={'content':deepcopy(result.content),'issues':list(result.issues)}
        if value.stage=='brief' and self.image.candidate(value.binding) is not None:
            response['meta']=validated_brief_meta(result.meta)
        return StageResult(value.binding,value.stage,value.operation_id,response)

    def _submission(self,value,c):
        if self.image.candidate(value.binding) is None:
            return c.submission
        brief=value.brief_response
        if (type(brief) is not dict or set(brief)!={'content','issues','meta'} or brief['issues']!=[]
                or brief['content']!=c.submission['job']['design_brief']):
            raise ExecutionError('IMAGE_CANDIDATE_BRIEF_REJECTED')
        validated_brief_meta(brief['meta'])
        saved,held=StageResult(value.binding,'brief',value.operation_id,deepcopy(brief)).validated_response()
        if held or saved!=brief:
            raise ExecutionError('IMAGE_CANDIDATE_BRIEF_REJECTED')
        # The original three-key submission and its persisted hash stay intact.
        # Only the candidate wire copy receives the saved, fully validated Brief.
        return {**deepcopy(c.submission),'brief_response':deepcopy(brief)}

    async def brief(self, value, remaining):
        self._stage(value, 'brief')
        async with window(remaining) as left:
            c = await self._load(value.binding, left(), generate=True)
            if value.prepared_input != prepare_input(c.record['input_snapshot']):
                raise ExecutionError('SOURCE_BINDING_REJECTED')
            await self.image.ready(value.binding, left(),require_admission=True)
            c = await self._refresh(value.binding, c, left())
            result = await self.llm.call('brief', value.prepared_input, c.photo_bytes,
                                         c.photo_asset['content_type'], left())
            return self._llm_result(value, result)

    def _trial_candidate(self, approval, binding):
        if type(approval) is not ImageTrialApproval or self.image.candidate(binding) != approval.candidate:
            raise ExecutionError('IMAGE_TRIAL_CANDIDATE_MISMATCH')

    async def bind_image_trial(self, approval):
        self._generating()
        if type(approval) is not ImageTrialApproval:
            raise ExecutionError('INVALID_IMAGE_TRIAL')
        self._trial_candidate(approval, approval.candidate.binding)
        await self.image.candidate_pins.ensure(approval.candidate)

    def _trial_inputs(self, value, resolved, approval, frozen_brief, *, submitting):
        self._trial_candidate(approval, value.binding)
        if submitting and self.clock() >= approval.expires_at:
            raise ExecutionError('IMAGE_TRIAL_APPROVAL_EXPIRED')
        approval.verify_brief(frozen_brief)
        dispatch = self._dispatch(value.binding, resolved, brief=frozen_brief)
        if dispatch.owner_sha256 != approval.owner_sha256:
            raise ExecutionError('IMAGE_TRIAL_OWNER_MISMATCH')

    async def frozen_trial_brief(self, value, approval, frozen_brief, remaining):
        self._stage(value, 'brief')
        async with window(remaining) as left:
            resolved = await self._load(value.binding, left(), generate=True)
            if value.prepared_input != prepare_input(resolved.record['input_snapshot']):
                raise ExecutionError('SOURCE_BINDING_REJECTED')
            result = StageResult(value.binding, 'brief', value.operation_id, deepcopy(frozen_brief))
            saved, held = result.validated_response()
            try:
                verified = self.llm.contracts.validate_response('brief', deepcopy(saved))
                if inspect.iscoroutine(verified):
                    verified.close()
                if held or saved != frozen_brief or verified != saved:
                    raise ValueError()
            except Exception:
                raise ExecutionError('IMAGE_TRIAL_BRIEF_MISMATCH') from None
            self._trial_inputs(value, resolved, approval, saved, submitting=True)
            return result

    async def submit_image(self, value, remaining, *, trial=None):
        self._stage(value, 'image')
        async with window(remaining) as left:
            if type(value.brief_response) is not dict:
                raise ExecutionError('IMAGE_SUBMISSION_BINDING_REJECTED')
            c = await self._load(value.binding, left(), generate=True)
            if c.image_parent_job_id != value.image_parent_job_id:
                raise ExecutionError('IMAGE_SUBMISSION_BINDING_REJECTED')
            if trial is None:
                self._dispatch(value.binding, c, brief=value.brief_response)
            else:
                self._trial_inputs(value, c, trial, value.brief_response, submitting=True)
            self._submission(value,c)  # reject incomplete/changed Brief before even readyz
            await self.image.ready(value.binding, left(),require_admission=True)
            c = await self._refresh(value.binding, c, left())
            if trial is None:
                self._dispatch(value.binding, c, brief=value.brief_response)
            else:
                self._trial_inputs(value, c, trial, value.brief_response, submitting=True)
            reply = await self.image.submit(value.binding, self._submission(value,c), left())
            if 'job_id' in reply and reply['job_id'] != str(value.binding.image_job_id):
                raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
            # A 202 alone is not binding evidence. Read the SAME persisted ID.
            status = await self.image.status(value.binding, left())
            self._receipt(value.binding, c, status)
            return StageResult(value.binding, value.stage, value.operation_id, {'accepted': True})

    async def lookup_image(self, value, remaining, *, trial=None):
        if type(value) is not StageLease or value.stage != 'image':
            raise ExecutionError('INVALID_STAGE')
        async with window(remaining) as left:
            if type(value.brief_response) is not dict:
                raise ExecutionError('IMAGE_SUBMISSION_BINDING_REJECTED')
            c = await self._load(value.binding, left())
            if c.image_parent_job_id != value.image_parent_job_id:
                raise ExecutionError('IMAGE_SUBMISSION_BINDING_REJECTED')
            if trial is None:
                self._dispatch(value.binding, c, brief=value.brief_response)
            else:
                self._trial_inputs(value, c, trial, value.brief_response, submitting=False)
            await self.image.ready(value.binding, left())
            status = await self.image.status(value.binding, left())
            self._receipt(value.binding, c, status)
            return StageResult(value.binding, value.stage, value.operation_id, {'accepted': True})

    async def post(self, value, image, remaining):
        self._stage(value, 'post')
        async with window(remaining) as left:
            c = await self._load(value.binding, left(), generate=True)
            if value.prepared_input != prepare_input(c.record['input_snapshot']) or value.post_image is None:
                raise ExecutionError('SOURCE_BINDING_REJECTED')
            if type(value.brief_response) is not dict:
                raise ExecutionError('SOURCE_BINDING_REJECTED')
            self._dispatch(value.binding, c, brief=value.brief_response)
            source, artifact = value.post_image
            if (type(source) is not Binding or source.channel != 'sns' or source.revision_binding() != value.binding
                    or type(artifact) is not Artifact or artifact.name != 'sns_final'
                    or artifact.byte_length > 5*1024*1024
                    or artifact.content_type not in ('image/png', 'image/jpeg')):
                raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE')
            artifact.verify(image, artifact.content_type)
            try:
                self._pixels(asdict(artifact), value.binding)
                verified = self.validation.verify_bytes(asdict(artifact), image,
                    content_type=artifact.content_type, content_length=len(image))
                if verified is False or inspect.isawaitable(verified):
                    if inspect.iscoroutine(verified): verified.close()
                    raise ValueError()
            except Exception:
                raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH') from None
            result = await self.llm.call('post', value.prepared_input, image, artifact.content_type,
                                         left(), brief=value.brief_response)
            return self._llm_result(value, result)

    def _observation(self, binding, receipt, status):
        report = receipt['channels'][binding.channel]
        if report['attempt'] != binding.attempt:
            raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
        state = report['status']
        # The supplied Image receipt validates binding/attempt/manifest, but its
        # legacy failed/retry_safe flags are not remote terminal evidence.
        outcome = {'rendered': 'rendered', 'hold': 'held'}.get(state, 'unknown')
        files = {name:asset for name,asset in receipt['assets'].items()
                 if (binding.channel == 'landing') == name.startswith('landing')}
        artifacts = image_artifacts(binding.channel, files) if outcome == 'rendered' else ()
        evidence = uuid5(binding.dispatch_id, hashlib.sha256(json_bytes(status, 1024*1024, sort_keys=True)).hexdigest())
        # This local identity only deduplicates a nonterminal/rendered/held
        # observation; it never authorizes retry or fabricates terminal time.
        return Observation(binding, outcome, evidence, artifacts)

    async def lookup_channel(self, binding, remaining):
        async with window(remaining) as left:
            c = await self._load(binding.revision_binding(), left())
            await self.image.ready(binding.revision_binding(), left())
            status = await self.image.status(binding.revision_binding(), left())
            return self._observation(binding, self._receipt(binding.revision_binding(), c, status), status)

    async def retry_channel(self, binding, remaining):
        self._generating()
        if type(binding) is Binding and self.image.candidate(binding.revision_binding()) is not None:
            raise ExecutionError('IMAGE_CANDIDATE_RETRY_NOT_SUPPORTED')
        if type(binding) is not Binding or binding.attempt <= 1:
            raise ExecutionError('INVALID_IMAGE_RETRY')
        budget(remaining)
        # No approved remote terminal-evidence contract is supplied by #68 or
        # quokka-image-validation 0.1.0rc1. Fail before any network/generation,
        # even if a legacy report says failed/retry_safe. The low-level HTTP
        # retry operation remains available only for a future approved adapter.
        raise ExecutionError('TERMINAL_EVIDENCE_REQUIRED')

    async def fetch(self, binding, artifact, remaining):
        async with window(remaining) as left:
            revision = binding.revision_binding()
            c = await self._load(revision, left())
            await self.image.ready(revision, left())
            status = await self.image.status(revision, left())
            receipt = self._receipt(revision, c, status)
            observation = self._observation(binding, receipt, status)
            if artifact not in observation.artifacts:
                raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
            name = next(name for name, logical in IMAGE_NAMES.items() if logical == artifact.name)
            try:
                body = await self.image.asset(revision, name, artifact.content_type, artifact.byte_length, left())
            except ServiceHTTPError as error:
                if error.code in ('SERVICE_RESPONSE_INVALID', 'SERVICE_RESPONSE_TOO_LARGE'):
                    raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH') from None
                raise
            artifact.verify(body, artifact.content_type)
            try:
                verified = self.validation.verify_bytes(receipt['assets'][name], body,
                    content_type=artifact.content_type, content_length=len(body))
                if verified is False or inspect.isawaitable(verified):
                    if inspect.iscoroutine(verified): verified.close()
                    raise ValueError()
            except Exception:
                raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH') from None
            return body, artifact.content_type
