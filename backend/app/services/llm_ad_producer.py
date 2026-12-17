"""v6z6 worker assembly. Image wire/decoder are supplied by an approved bridge."""
from dataclasses import dataclass, replace
import hashlib

from app.services.ad_execution import ExecutionError, StageInputRejected, StageLease, StageResult, snapshot_hash
from app.services.execution_producer import PreparedExecution
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_results import V6StageResult
from app.services.llm_ad_stages import LLMAdStages, SNSPostImage
from app.services.pipeline import ExecutionWorker
from app.services.v6z6_validation import CurrentInputChanged, ReceiptBoundSNS, SNSReceiptRejected, prepare_v6_input


@dataclass(frozen=True, repr=False)
class V6ImageBridge:
    """Trusted deployment callbacks, NOT a newly defined Image HTTP contract.

    submit/lookup receive (lease, full_saved_brief, remaining); both enforce
    approved runtime pins, read authority and the original/stored input binding.
    submit additionally checks current generation authority and equality of
    job.business with the frozen request. lookup only reads the same Image ID;
    business changes or disallowed new generation must not hide its evidence.
    sns_image resolves the current verified SNS receipt and returns ReceiptBoundSNS
    with actual engine copy. Low-level tests may inject SNSPostImage explicitly;
    verified deployment assembly requires a receipt-bound result after generation.
    No legacy design_brief conversion.
    """
    submit: object
    lookup: object
    lookup_channel: object
    retry_channel: object
    fetch: object
    sns_image: object
    generation_ready: bool = False

    def __post_init__(self):
        if type(self.generation_ready) is not bool or any(not callable(v) for v in (
                self.submit,self.lookup,self.lookup_channel,self.retry_channel,self.fetch,self.sns_image)):
            raise ExecutionError('V6_IMAGE_BRIDGE_REQUIRED')


class V6ExecutionProducer:
    mode = 'live'

    def __init__(self, llm, repository, resolve, image, *, require_receipt=False):
        if (type(llm) is not LLMAdStages or type(repository) is not V6ExecutionRepository
                or not callable(resolve) or type(image) is not V6ImageBridge
                or type(require_receipt) is not bool):
            raise ExecutionError('INVALID_V6_PRODUCER')
        image.__post_init__()
        if not image.generation_ready:
            raise ExecutionError('V6_IMAGE_GENERATION_NOT_READY')
        self.llm,self.repository,self.resolve,self.image = llm,repository,resolve,image
        self.require_receipt = require_receipt

    async def _source(self, value, remaining, *, purpose='generate'):
        if type(value) is not StageLease or purpose not in ('read','generate'):
            raise ExecutionError('INVALID_STAGE')
        try:
            source = await self.resolve(value.binding,purpose=purpose,remaining=remaining)
        except CurrentInputChanged:
            if purpose == 'generate':
                raise StageInputRejected(value) from None
            raise
        try:
            if (type(source) is not PreparedExecution or type(source.can_generate) is not bool
                    or (purpose=='generate' and not source.can_generate)):
                raise ValueError()
            record,photo = source.record,source.photo_asset
            snapshot = record['input_snapshot']
            if (record['id'] != str(value.binding.job_id) or record['store_id'] != str(value.binding.store_id)
                    or snapshot_hash(snapshot) != value.binding.snapshot_sha256
                    or snapshot['store']['id'] != str(value.binding.store_id)
                    or prepare_v6_input(snapshot, source.submission) != value.prepared_input
                    or photo['id'] != str(value.binding.source_asset_id)
                    or photo['store_id'] != str(value.binding.store_id)
                    or photo['sha256'] != value.binding.source_sha256
                    or type(source.photo_bytes) is not bytes or not 0 < len(source.photo_bytes) <= 10*1024*1024
                    or len(source.photo_bytes) != photo['byte_length']
                    or hashlib.sha256(source.photo_bytes).hexdigest() != value.binding.source_sha256):
                raise ValueError()
        except Exception:
            raise ExecutionError('SOURCE_BINDING_REJECTED') from None
        return source

    async def brief(self, value, remaining):
        await self._source(value,remaining)
        result = await self._call_llm(value,'brief',remaining)
        return V6StageResult(value.operation_id,result)

    async def _call_llm(self, value, stage, remaining, *, adapter=None, **kwargs):
        try:
            llm = self.llm if adapter is None else adapter
            return await llm.call(stage,value.binding,value.prepared_input,remaining,**kwargs)
        except ExecutionError as error:
            # LLMAdStages emits this exact local error before credentials/HTTP.
            # Do not infer not-sent from provider errors or transport subclasses.
            if type(error) is ExecutionError and error.code == 'LLM_INPUT_REJECTED':
                raise StageInputRejected(value) from None
            raise

    async def _brief(self, value, remaining, *, purpose='generate'):
        await self._source(value,remaining,purpose=purpose)
        result = await self.repository.saved_result(value,'brief')
        if self.llm._response('brief',value.prepared_input,result.response).held:
            raise ExecutionError('V6_BRIEF_HELD')
        return result

    async def submit_image(self, value, remaining):
        brief = await self._brief(value,remaining)
        # The factory must supply the actual approved v6z6 bridge. This module
        # deliberately cannot turn an old RC2 ImageClient into that bridge.
        return await self.image.submit(value,brief,remaining)

    async def lookup_image(self, value, remaining):
        brief = await self._brief(value,remaining,purpose='read')
        return await self.image.lookup(value,brief,remaining)

    async def post(self, value, body, remaining):
        brief = await self._brief(value,remaining)
        binding,artifact = value.post_image
        try:
            received = await self.image.sns_image(binding,artifact,body,remaining)
        except SNSReceiptRejected:
            # Only this typed local validation result proves that no Post was
            # sent. Transport/generic failures still retain unknown ownership.
            raise StageInputRejected(value) from None
        llm = self.llm
        if type(received) is ReceiptBoundSNS:
            received.__post_init__()
            image = received.image
            # A fresh adapter owns this operation's receipt verifier. The shared
            # HTTP pool and credentials are reused; no global callback is changed.
            llm = LLMAdStages(self.llm.http,
                replace(self.llm.contracts,verify_image=received.verify_image),credentials=self.llm.credentials)
        elif self.require_receipt:
            raise StageInputRejected(value)
        else:
            image = received
        if type(image) is not SNSPostImage or (image.binding,image.artifact,image.body) != (binding,artifact,body):
            raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE')
        result = await self._call_llm(value,'post',remaining,adapter=llm,brief=brief,image=image)
        return V6StageResult(value.operation_id,result)

    async def lookup_channel(self, binding, remaining):
        return await self.image.lookup_channel(binding,remaining)

    async def retry_channel(self, binding, remaining):
        return await self.image.retry_channel(binding,remaining)

    async def fetch(self, binding, artifact, remaining):
        return await self.image.fetch(binding,artifact,remaining)


def assemble_worker(repository, llm, resolve, image, storage, *, require_receipt=False):
    """No settings reads, model calls, DB connections or default activation."""
    producer = V6ExecutionProducer(llm,repository,resolve,image,require_receipt=require_receipt)
    return ExecutionWorker(repository,producer,storage)


async def assemble_verified_worker(repository, llm_http, credentials, resolve, current_input,
                                   image, storage, *, limits, remaining,
                                   image_intake_manifest, image_intake_sha256):
    """Single-job assembly after an approved Image bridge is supplied.

    Checks packages/LLM version before any DB claim. The Image bridge and its
    current receipt resolver are trusted deployment inputs;
    this function cannot approve or manufacture the missing Image HTTP handoff.
    The caller owns transport/storage lifetimes and DB configuration.
    """
    from app.services.v6z6_package_check import check_image_intake_contracts, check_llm_contracts
    from app.services.v6z6_validation import V6SourceResolver

    if (type(repository) is not V6ExecutionRepository or repository.target_binding is None
            or type(image) is not V6ImageBridge or not image.generation_ready):
        raise ExecutionError('V6_APPROVED_SINGLE_JOB_BRIDGE_REQUIRED')
    image.__post_init__()
    guard = V6SourceResolver(repository.target_binding, resolve, current_input, limits)
    def no_unbound_post(*args):
        raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE')
    llm = LLMAdStages.from_official_wheel(llm_http, credentials=credentials, verify_image=no_unbound_post)
    check_image_intake_contracts(image_intake_manifest, image_intake_sha256)
    await check_llm_contracts(llm_http, remaining)
    return assemble_worker(repository, llm, guard, image, storage,require_receipt=True)
