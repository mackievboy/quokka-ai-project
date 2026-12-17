"""Per-operation bridge for the pinned native_return_v1 Image HTTP candidate.

No request is submitted at construction. An approved source, saved Brief and
current business projection are required; none may be inferred from HTTP output.
"""
import asyncio
from copy import deepcopy
from dataclasses import dataclass
import hashlib

from app.services.ad_execution import (Artifact, Binding, ExecutionError, RevisionBinding,
                                       StageLease, StageResult, snapshot_hash)
from app.services.execution_producer import PreparedExecution
from app.services.llm_ad_stages import LLMAdResult
from app.services.service_http import ServiceHTTP, budget, json_bytes
from app.services.v6z6_image_http import NativeHTTPRoute, V6ImageHTTP
from app.services.v6z6_native_status import NativeStatusGuard
from app.services.v6z6_validation import ImageLimits, _image_packages, receipt_bound_sns, prepare_v6_input


def checked_business(request, current, projected):
    """Compare Image's five printed fields with an independently read projection.

    The owner of the current reader decides formatting and the provenance of
    ``mark``. Backend does not fabricate a date, time, price label or mark.
    """
    try:
        if (type(request) is not dict or type(current) is not dict or type(projected) is not dict
                or set(projected) != {'mark', 'place', 'price', 'date', 'time'}
                or any(type(value) is not str or not value.strip() for value in projected.values())
                or type(request['job']) is not dict
                or type(request['job']['business']) is not dict
                or set(request['job']['business']) != set(projected)
                or request['job']['business'] != projected
                or type(request['prepared']) is not dict
                or json_bytes(request['prepared'], 32768, sort_keys=True) != json_bytes(current, 32768, sort_keys=True)
                or request['job']['product'] != current['today']['featured']['name']
                or request['job']['business']['mark'] != current['store']['name']
                or request['job']['business']['place'] != current['today']['place']
                or request['prepared']['today']['featured']['price'] != current['today']['featured']['price']
                or request['prepared']['today']['place'] != current['today']['place']
                or request['prepared']['today']['start_at'] != current['today']['start_at']
                or request['prepared']['today']['end_at'] != current['today']['end_at']):
            raise ValueError()
    except Exception:
        raise ExecutionError('V6_BUSINESS_INPUT_MISMATCH') from None


@dataclass(frozen=True, repr=False)
class NativeImageBridge:
    http: ServiceHTTP
    route: NativeHTTPRoute
    credentials: object
    source: object
    current_input: object
    business_projection: object
    saved_brief: object
    limits: ImageLimits

    def __post_init__(self):
        if (type(self.http) is not ServiceHTTP or type(self.route) is not NativeHTTPRoute
                or type(self.limits) is not ImageLimits
                or any(not callable(value) for value in (self.credentials, self.source,
                    self.current_input, self.business_projection, self.saved_brief))):
            raise ExecutionError('V6_IMAGE_BRIDGE_REQUIRED')
        self.route.__post_init__()
        self.limits.__post_init__()
        _image_packages()

    async def _context(self, binding, remaining, *, purpose, brief=None):
        if type(binding) is not RevisionBinding or binding != self.route.binding:
            raise ExecutionError('IMAGE_SCOPE_MISMATCH')
        seconds = budget(remaining)
        end = asyncio.get_running_loop().time() + seconds
        async with asyncio.timeout(seconds):
            resolved = await self.source(binding, purpose=purpose, remaining=seconds)
            if type(resolved) is not PreparedExecution or type(resolved.submission) is not dict:
                raise ExecutionError('V6_NATIVE_SOURCE_REQUIRED')
            request = deepcopy(resolved.submission)
            if (set(request) != {'binding', 'snapshot', 'prepared', 'job', 'photo_base64'}
                    or request['binding'] != self.route.input_binding
                    or snapshot_hash(request['snapshot']) != binding.snapshot_sha256
                    or json_bytes(request['prepared'], 32768, sort_keys=True)
                        != json_bytes(prepare_v6_input(resolved.record['input_snapshot'], request),
                                      32768, sort_keys=True)
                    or type(resolved.expected_attempts) is not dict
                    or resolved.expected_attempts != {'sns': 1, 'landing': 1}):
                raise ExecutionError('V6_NATIVE_SOURCE_REQUIRED')
            saved = await self.saved_brief(binding, max(0, end-asyncio.get_running_loop().time()))
            if brief is not None and saved != brief:
                raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
            brief = saved
            if (type(brief) is not LLMAdResult or brief.stage != 'brief' or brief.binding != binding
                    or brief.held or type(brief.body) is not bytes
                    or brief.prepared_sha256 != hashlib.sha256(
                        json_bytes(request['prepared'], 32768, sort_keys=True)).hexdigest()):
                raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
            if purpose == 'generate':
                current = await self.current_input(binding, purpose='generate',
                    remaining=max(0, end-asyncio.get_running_loop().time()))
                projected = await self.business_projection(binding, deepcopy(current),
                    max(0, end-asyncio.get_running_loop().time()))
                checked_business(request, current, projected)
            guard = NativeStatusGuard(self.route, request, brief.body, resolved.expected_attempts)
            verify_bytes, _ = _image_packages()
            client = V6ImageHTTP(self.http, self.route, self.credentials, guard.validate, verify_bytes)
            return client, guard, request, brief

    async def submit(self, value, brief, remaining):
        if type(value) is not StageLease or value.stage != 'image':
            raise ExecutionError('INVALID_STAGE')
        client, _, request, saved = await self._context(value.binding, remaining, purpose='generate', brief=brief)
        if request['prepared'] != value.prepared_input or saved != brief:
            raise ExecutionError('V6_NATIVE_SOURCE_REQUIRED')
        await client.submit(value.binding, request, brief, remaining)
        status = await client.lookup(value.binding, remaining)
        if status['status'] not in ('accepted', 'running', 'rendered', 'partial'):
            raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
        return StageResult(value.binding, 'image', value.operation_id, {'accepted': True})

    async def lookup(self, value, brief, remaining):
        if type(value) is not StageLease or value.stage != 'image':
            raise ExecutionError('INVALID_STAGE')
        client, _, request, saved = await self._context(value.binding, remaining, purpose='read', brief=brief)
        if request['prepared'] != value.prepared_input or saved != brief:
            raise ExecutionError('V6_NATIVE_SOURCE_REQUIRED')
        status = await client.lookup(value.binding, remaining)
        if status['status'] not in ('accepted', 'running', 'rendered', 'partial'):
            raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
        return StageResult(value.binding, 'image', value.operation_id, {'accepted': True})

    async def lookup_channel(self, binding, remaining):
        if type(binding) is not Binding or binding.attempt != 1:
            raise ExecutionError('IMAGE_RETRY_UNSUPPORTED')
        client, guard, _, _ = await self._context(binding.revision_binding(), remaining, purpose='read')
        return guard.observation(binding, await client.lookup(binding.revision_binding(), remaining))

    async def retry_channel(self, binding, remaining):
        # This HTTP candidate has no retry endpoint. Never turn a retry into POST.
        raise ExecutionError('IMAGE_RETRY_UNSUPPORTED')

    async def fetch(self, binding, artifact, remaining):
        if type(binding) is not Binding or type(artifact) is not Artifact:
            raise ExecutionError('INVALID_IMAGE_ASSET')
        client, guard, _, _ = await self._context(binding.revision_binding(), remaining, purpose='read')
        status = await client.lookup(binding.revision_binding(), remaining)
        observed = guard.observation(binding, status)
        if observed.outcome != 'rendered' or artifact not in observed.artifacts:
            raise ExecutionError('INVALID_IMAGE_ASSET')
        return await client.asset(binding.revision_binding(), artifact, remaining)

    async def sns_image(self, binding, artifact, body, remaining):
        if (type(binding) is not Binding or binding.channel != 'sns' or binding.attempt != 1
                or type(artifact) is not Artifact or artifact.name != 'sns_final'):
            raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE')
        client, guard, _, _ = await self._context(binding.revision_binding(), remaining, purpose='generate')
        status = await client.lookup(binding.revision_binding(), remaining)
        observed = guard.observation(binding, status)
        if observed.outcome != 'rendered' or artifact not in observed.artifacts:
            raise ExecutionError('POST_IMAGE_NOT_ELIGIBLE')
        artifact.verify(body, artifact.content_type)
        channel = status['content']['channels']['sns']
        return receipt_bound_sns(binding, artifact, body,
            {'sns_copy': channel['copy'], 'sns_concept': channel['concept']},
            status['receipt'], owner_sha256=guard.receipt_owner_sha256, limits=self.limits)

    def callbacks(self, *, image_approved):
        from app.services.llm_ad_producer import V6ImageBridge
        if image_approved is not True:
            raise ExecutionError('V6_IMAGE_APPROVAL_REQUIRED')
        return V6ImageBridge(self.submit, self.lookup, self.lookup_channel,
                             self.retry_channel, self.fetch, self.sns_image, generation_ready=True)
