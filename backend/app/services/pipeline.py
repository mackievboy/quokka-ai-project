"""Revision stages are shared; channel execution never creates an Image job."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from typing import Protocol

from app.services.ad_execution import (Artifact, Binding, CHANNEL_HOLD_REASONS, ExecutionError,
    Observation, StageInputRejected, StageLease, StageResult)


class Producer(Protocol):
    """Adapters validate #54/#68. Provenance is NEVER added to LLM request JSON.

    brief/post are synchronous model operations without remote lookup.
    submit_image creates ONE persisted image_job_id shared by both channels.
    lookup_image/lookup_channel/fetch are reads; retry_channel uses the same
    Image job and the stable dispatch ID as a remote retry idempotency key.
    """
    async def brief(self, value: StageLease, remaining: float) -> StageResult: ...
    async def submit_image(self, value: StageLease, remaining: float) -> StageResult: ...
    async def lookup_image(self, value: StageLease, remaining: float) -> StageResult: ...
    async def post(self, value: StageLease, image: bytes, remaining: float) -> StageResult: ...
    async def lookup_channel(self, binding: Binding, remaining: float) -> Observation: ...
    async def retry_channel(self, binding: Binding, remaining: float) -> Observation: ...
    async def fetch(self, binding: Binding, artifact: Artifact, remaining: float) -> tuple[bytes, str]: ...


class ExecutionWorker:
    def __init__(self, repository, producer: Producer | None, storage, *, clock=None):
        if getattr(producer, 'mode', None) == 'archive':
            raise ExecutionError('ARCHIVE_EXECUTION_DISABLED')
        self.repository, self.producer, self.storage = repository, producer, storage
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def remaining(self, value):
        return max(0, (value.deadline-self.clock()).total_seconds())

    async def run_once(self):
        stage = await self.repository.claim_stage()
        if stage is not None:
            await self._stage(stage)
            return True
        value = await self.repository.claim()
        if value is None:
            return False
        await self._execute(value, reconcile=False)
        return True

    async def run_brief_once(self):
        """Atomically claim and execute at most one brief stage; never claim image/post/dispatches."""
        stage = await self.repository.claim_stage(allowed_stages=('brief',))
        if stage is None:
            return False
        if stage.stage != 'brief':
            raise ExecutionError('INVALID_STAGE')
        await self._stage(stage)
        return True

    async def run_image_trial_once(self, approval, frozen_brief):
        """Advance one approved Image trial; never call either LLM endpoint."""
        await self.producer.bind_image_trial(approval)
        binding = approval.candidate.binding
        if self.clock() < approval.expires_at:
            frozen = deepcopy(frozen_brief)
            approval.verify_brief(frozen)
            stage = await self.repository.claim_stage(trial_binding=binding)
            if stage is not None:
                await self._stage(stage, trial=approval, frozen_brief=frozen)
                return True
        value = await self.repository.claim(trial_binding=binding)
        if value is None:
            return False
        await self._execute(value, reconcile=False)
        return True

    async def reconcile_image(self, job_id, revision):
        value = await self.repository.reconcile_image_stage(job_id, revision)
        await self._stage(value, reconcile=True)

    async def reconcile_trial_image(self, approval):
        await self.producer.bind_image_trial(approval)
        binding = approval.candidate.binding
        value = await self.repository.reconcile_image_stage(
            binding.job_id, binding.revision, trial_binding=binding,
        )
        await self._stage(value, reconcile=True, trial=approval)

    async def _stage(self, value, *, reconcile=False, trial=None, frozen_brief=None):
        result_received = False
        post_started = False
        try:
            async with asyncio.timeout(self.remaining(value)):
                if not reconcile and not await self.repository.authorize_stage(value):
                    return
                if trial is not None:
                    if value.stage == 'brief' and not reconcile:
                        result = await self.producer.frozen_trial_brief(
                            value, trial, frozen_brief, self.remaining(value),
                        )
                    elif value.stage == 'image':
                        operation = self.producer.lookup_image if reconcile else self.producer.submit_image
                        result = await operation(value, self.remaining(value), trial=trial)
                    else:
                        raise ExecutionError('INVALID_IMAGE_TRIAL')
                elif value.stage == 'brief':
                    result = await self.producer.brief(value, self.remaining(value))
                elif value.stage == 'image':
                    operation = self.producer.lookup_image if reconcile else self.producer.submit_image
                    result = await operation(value, self.remaining(value))
                elif value.stage == 'post':
                    source, artifact = value.post_image
                    # Known local input rejection: no Post request has been sent.
                    if artifact.byte_length > 5*1024*1024 or artifact.content_type not in ('image/png', 'image/jpeg', 'image/webp'):
                        await self.repository.hold_stage(value,'POST_IMAGE_NOT_ELIGIBLE')
                        return
                    body, mime = await self.producer.fetch(source, artifact, self.remaining(value))
                    try:
                        artifact.verify(body, mime)
                    except ExecutionError as error:
                        if error.code!='ARTIFACT_INTEGRITY_MISMATCH': raise
                        await self.repository.hold_stage(value,error.code)
                        return
                    if not await self.repository.authorize_stage(value):
                        return
                    post_started = True
                    result = await self.producer.post(value, body, self.remaining(value))
                else:
                    raise ExecutionError('INVALID_STAGE')
                result_received = True
                await self.repository.finish_stage(value, result)
        except asyncio.CancelledError:
            await self._stage_unknown(value)
            raise
        except ExecutionError as error:
            if (type(error) is StageInputRejected and error.matches(value)
                    and not reconcile and not result_received):
                # Only a bound, producer-issued pre-send rejection releases this
                # workflow lease. Other channels/unknown work are unchanged.
                await self.repository.hold_stage(value, None)
                return
            if (error.code == 'LLM_AUTH_REJECTED' and not result_received
                    and (value.stage == 'brief' or post_started)):
                # Stop this revision without exposing an internal credential failure in the owner DTO.
                await self.repository.hold_stage(value, None)
                raise
            if value.stage=='post' and not post_started and error.code in (
                    'POST_IMAGE_NOT_ELIGIBLE','ARTIFACT_INTEGRITY_MISMATCH'):
                await self.repository.hold_stage(value,error.code)
                return
            # The model returned, but its bounded result is unusable. A lost reply
            # or a misbound response still has unknown execution and is NOT held.
            if result_received and value.stage in ('brief','post') and error.code in (
                    'INVALID_LLM_RESULT','LLM_RESULT_TOO_LARGE','BRIEF_NOT_POST_COMPATIBLE'):
                await self.repository.hold_stage(value,error.code)
                return
            await self._stage_unknown(value)
            raise ExecutionError('EXECUTION_NEEDS_RECONCILIATION') from None
        except Exception:
            await self._stage_unknown(value)
            raise ExecutionError('EXECUTION_NEEDS_RECONCILIATION') from None

    async def _stage_unknown(self, value):
        try:
            await self.repository.stage_uncertain(value)
        except ExecutionError:
            pass  # expiry is swept; LLM is never automatically re-claimed

    async def reconcile(self, dispatch_id, *, storage_only=False):
        value = await self.repository.reconcile_claim(dispatch_id)
        return await self._execute(value, reconcile=True, storage_only=storage_only)

    async def reconcile_trial_channel(self, approval, dispatch_id):
        await self.producer.bind_image_trial(approval)
        value = await self.repository.reconcile_claim(
            dispatch_id, trial_binding=approval.candidate.binding,
        )
        await self._execute(value, reconcile=True)

    async def _execute(self, value, *, reconcile, storage_only=False):
        rendered_saved = value.observation is not None and value.observation.outcome=='rendered'
        verify_existing = reconcile and rendered_saved
        try:
            async with asyncio.timeout(self.remaining(value)):
                result = value.observation
                if result is not None and result.outcome != 'rendered':
                    result = None
                if result is None:
                    if storage_only:
                        raise ExecutionError('STORAGE_MANIFEST_REQUIRED')
                    if value.binding.attempt>1 and not reconcile and not await self.repository.may_retry_dispatch(value):
                        await self.repository.hold(value)
                        return
                    budget = min(value.generation_seconds, self.remaining(value))
                    async with asyncio.timeout(budget):
                        operation = (self.producer.retry_channel if value.binding.attempt > 1 and not reconcile
                                     else self.producer.lookup_channel)
                        result = await operation(value.binding, budget)
                    if type(result) is not Observation or result.binding != value.binding:
                        raise ExecutionError('MISBOUND_OBSERVATION')
                    await self.repository.observe(value, result)
                    rendered_saved = result.outcome=='rendered'
                if result.outcome != 'rendered':
                    return
                if result.binding != value.binding:
                    raise ExecutionError('MISBOUND_OBSERVATION')
                if not await self.repository.may_store(value):
                    await self.repository.hold(value)
                    return False
                receipts = []
                async with asyncio.timeout(min(value.storage_seconds, self.remaining(value))):
                    for artifact in result.artifacts:
                        if not await self.repository.may_store(value):
                            await self.repository.hold(value)
                            return False
                        if verify_existing:
                            receipt = await self.storage.verify_existing(value.binding, artifact, self.remaining(value))
                        else:
                            body, mime = await self.producer.fetch(value.binding, artifact, self.remaining(value))
                            artifact.verify(body, mime)
                            receipt = await self.storage.ensure(value.binding, artifact, body, self.remaining(value),
                                write_deadline=value.execution_deadline)
                        receipts.append(receipt)
                if verify_existing and not await self.repository.may_store(value):
                    await self.repository.hold(value)
                    return False
                await self.repository.complete(value, receipts)
                return True
        except asyncio.CancelledError:
            await self._unknown(value)
            raise
        except ExecutionError as error:
            # A committed terminal manifest proves generation ended. Deterministic
            # byte/MIME/hash rejection blocks this result, not every other store.
            # Do not release capacity if observing that terminal result failed.
            if rendered_saved and error.code in CHANNEL_HOLD_REASONS:
                await self.repository.hold(value,reason=error.code)
                return False
            await self._unknown(value)
            if storage_only and error.code in ('STORAGE_MANIFEST_REQUIRED', 'STORAGE_NOT_OBSERVED'):
                raise
            raise ExecutionError('EXECUTION_NEEDS_RECONCILIATION') from None
        except Exception:
            await self._unknown(value)
            raise ExecutionError('EXECUTION_NEEDS_RECONCILIATION') from None

    async def _unknown(self, value):
        try:
            await self.repository.uncertain(value)
        except ExecutionError:
            pass
