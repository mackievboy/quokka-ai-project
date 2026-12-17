"""Opt-in v6z6 consumer for #80; never installed into the legacy #69 worker.

Producer schemas, hard grapheme/emoji rules and the actual Image decoder remain
in approved callbacks. No llm/ai_image source import, model, DB or API activation.
"""
import asyncio
import base64
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import inspect
import math
import re

from app.services.ad_execution import Artifact, Binding, ExecutionError, RevisionBinding
from app.services.llm_client import LLMClientError, _json, _known_field, _remote_error, _request_body
from app.services.llm_issue_policy import IssueDecision, classify_issues
from app.services.llm_stages import GENERATION_HTTP_STATUSES, generation_auth_failure
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPError, budget, json_bytes


BRIEF_VERSION = 'v6z6'
CONTRACTS_VERSION = '0.1.0'
BRIEF_CALL_TIMEOUT_SECONDS = 90
POST_CALL_TIMEOUT_SECONDS = 200


def _sync(callback, *args):
    value = callback(*args)
    if inspect.isawaitable(value):
        if inspect.iscoroutine(value):
            value.close()
        raise ValueError()
    return value


@dataclass(frozen=True, repr=False)
class LLMAdContracts:
    """Server-approved v6z6 package, all callbacks synchronous and side-effect free.

    validate_request(stage, payload) -> strict True, applying producer schema.
    validate_response(stage, request, response) -> strict True, applying producer
    schema AND checking Brief facts against the frozen request (not model facts).
    post_limits(request, response) -> bool, applying mandatory output constraints
    independently of issues: nonempty text, hard upper bounds, short emoji cap,
    hashtag format/length/emoji/duplicates. Stylistic minimums are not hard caps.
    verify_image(binding, artifact, bytes) -> strict True, using Image's real
    decoder, pixel and provenance checks for the confirmed SNS artifact.
    """
    validate_request: object
    validate_response: object
    post_limits: object
    verify_image: object

    def __post_init__(self):
        if any(not callable(v) or inspect.iscoroutinefunction(v) for v in (
                self.validate_request, self.validate_response, self.post_limits, self.verify_image)):
            raise ExecutionError('LLM_CONTRACT_REQUIRED')


@dataclass(frozen=True, repr=False)
class SNSPostImage:
    binding: Binding
    artifact: Artifact
    body: bytes
    engine: dict


@dataclass(frozen=True, repr=False)
class LLMAdResult:
    """Private owned envelope and provenance for a future durable coordinator.

    Retain all fields including original issues/meta. It is NOT a legacy
    StageResult, persistence receipt, remote termination proof or approval.
    """
    stage: str
    binding: RevisionBinding
    prepared_sha256: str
    request_sha256: str
    body: bytes
    decision: IssueDecision
    sns_binding: Binding | None = None
    artifact_sha256: str | None = None

    @property
    def response(self):
        return _json(self.body)

    @property
    def held(self):
        return self.decision.held


def _error(response, status, stage, menu_count):
    base = _remote_error(response, status, menu_count)
    def allowed(field):
        if _known_field(field, menu_count):
            return True
        if stage == 'brief':
            return field == 'store.intro'
        if field in ('brief', 'engine', 'engine.sns_copy', 'engine.sns_concept',
                     'image', 'image.data', 'image.media_type'):
            return True
        # #80 only validates these PostBriefInput fields. Do not echo arbitrary
        # extra keys, URLs or unbounded indexes from provider validation errors.
        if field in ('brief.product', 'brief.hero_appeal', 'brief.mood', 'brief.mood.ko',
                     'brief.how_to_eat', 'brief.how_to_eat.text', 'brief.how_to_eat.basis'):
            return True
        if field in ('brief.unique_features', 'brief.owner_appeals', 'brief.food_appeals', 'brief.owner_notes'):
            return True
        return re.fullmatch(r'brief\.(unique_features|owner_appeals|food_appeals)\[(0|[1-9][0-9]?)\](\.text)?'
                           r'|brief\.owner_notes\[(0|[1-9][0-9]?)\](\.(kind|text))?', field) is not None
    fields = tuple(dict.fromkeys(f for f in response['error']['fields'] if allowed(f))) if status == 400 else ()
    return LLMClientError(base.kind, http_status=base.http_status, fields=fields, request_state=base.request_state)


class LLMAdStages:
    @classmethod
    def from_official_wheel(cls, http, *, credentials, verify_image):
        """Assemble the opt-in adapter with the pinned producer package."""
        try:
            from quokka_llm_contracts import (
                BRIEF_VERSION as package_brief_version,
                VERSION as package_version,
                post_limits,
                validate_request,
                validate_response,
            )
        except ImportError:
            raise ExecutionError('LLM_CONTRACT_REQUIRED') from None

        if (package_version, package_brief_version) != (CONTRACTS_VERSION, BRIEF_VERSION):
            raise ExecutionError('LLM_CONTRACT_REQUIRED')

        contracts = LLMAdContracts(
            validate_request=validate_request,
            validate_response=validate_response,
            post_limits=post_limits,
            verify_image=verify_image,
        )
        return cls(http, contracts, credentials=credentials)

    def __init__(self, http, contracts, *, credentials):
        if type(http) is not ServiceHTTP or type(contracts) is not LLMAdContracts:
            raise ExecutionError('LLM_CONTRACT_REQUIRED')
        contracts.__post_init__()
        if not callable(credentials):
            raise ExecutionError('INVALID_SERVICE_CREDENTIAL')
        self.http, self.contracts, self.credentials = http, contracts, credentials

    def _prepared(self, prepared):
        # Bound/copy before awaiting credentials. #80 intro is Brief-only.
        raw = json_bytes(prepared, self.http.settings.max_request_bytes, sort_keys=True)
        owned = _json(raw)
        base = deepcopy(owned)
        if type(base.get('store')) is not dict:
            raise ValueError()
        intro = base['store'].pop('intro', None)
        if intro is not None and type(intro) is not str:
            raise ValueError()
        _request_body(base, self.http.settings.max_request_bytes)
        return owned, base, hashlib.sha256(raw).hexdigest()

    def _response(self, stage, request, response):
        if type(response) is not dict:
            raise ValueError()
        if _sync(self.contracts.validate_response, stage, deepcopy(request), deepcopy(response)) is not True:
            raise ValueError()
        meta = response['meta']
        if stage == 'brief':
            if type(response.get('brief')) is not dict or response['brief'].get('brief_version') != BRIEF_VERSION:
                raise ValueError()
            metas = [meta]
        else:
            if type(meta) is not list or [v.get('step') if type(v) is dict else None for v in meta] != ['generate', 'edit', 'judge']:
                raise ValueError()
            metas = meta
        for item in metas:
            if (type(item) is not dict or type(item.get('model')) is not str or not item['model'].strip()
                    or type(item.get('elapsed_seconds')) not in (int, float)
                    or not math.isfinite(item['elapsed_seconds']) or item['elapsed_seconds'] < 0
                    or any(type(item.get(k)) is not int or item[k] < 0 for k in ('input_tokens', 'output_tokens'))):
                raise ValueError()
        required = True if stage == 'brief' else _sync(self.contracts.post_limits, deepcopy(request), deepcopy(response))
        if type(required) is not bool:
            raise ValueError()
        return classify_issues(stage, response, required_checks_passed=required)

    def _image(self, image, binding):
        if (type(image) is not SNSPostImage or type(image.binding) is not Binding
                or type(image.artifact) is not Artifact or type(image.body) is not bytes):
            raise ValueError()
        image.binding.__post_init__()
        image.artifact.__post_init__()
        artifact, body = image.artifact, image.body
        if (image.binding.channel != 'sns' or image.binding.revision_binding() != binding
                or artifact.name != 'sns_final' or not 0 < len(body) <= 5*1024*1024
                or len(body) != artifact.byte_length or hashlib.sha256(body).hexdigest() != artifact.sha256
                or type(image.engine) is not dict or set(image.engine) != {'sns_copy', 'sns_concept'}
                or any(type(image.engine[k]) is not str or not image.engine[k].strip() for k in image.engine)):
            raise ValueError()
        actual = ('image/jpeg' if body.startswith(b'\xff\xd8\xff') else
                  'image/png' if body.startswith(b'\x89PNG\r\n\x1a\n') else
                  'image/webp' if len(body) >= 12 and body[:4] == b'RIFF' and body[8:12] == b'WEBP' else None)
        if actual != artifact.content_type or actual is None:
            raise ValueError()
        if _sync(self.contracts.verify_image, deepcopy(image.binding), deepcopy(artifact), body) is not True:
            raise ValueError()
        return {'media_type': actual, 'data': base64.b64encode(body).decode('ascii')}

    async def call(self, stage, binding, prepared, remaining, *, brief=None, image=None):
        """Bound to one frozen revision; no new deadline/call-ID wire is invented.

        Caller must check current authority, durably save returned provenance,
        and handle timeout/cancellation as unconfirmed remote execution. This
        adapter neither retries nor connects to Image/worker/public routes.
        """
        stage_timeout = BRIEF_CALL_TIMEOUT_SECONDS if stage == 'brief' else POST_CALL_TIMEOUT_SECONDS
        seconds = min(budget(remaining), self.http.settings.timeout_seconds, stage_timeout)
        end = asyncio.get_running_loop().time() + seconds
        state = 'not_sent'
        try:
            async with asyncio.timeout(seconds):
                try:
                    if stage not in ('brief', 'post') or type(binding) is not RevisionBinding:
                        raise ValueError()
                    binding.__post_init__()
                    binding.engine.__post_init__()
                    owned, base, prepared_hash = self._prepared(prepared)
                    if stage == 'brief':
                        if brief is not None or image is not None:
                            raise ValueError()
                        payload = owned
                    else:
                        if (type(brief) is not LLMAdResult or brief.stage != 'brief' or brief.binding != binding
                                or brief.prepared_sha256 != prepared_hash):
                            raise ValueError()
                        envelope = brief.response
                        if self._response('brief', owned, envelope).held:
                            raise ValueError()
                        payload = {**base, 'brief': envelope['brief'], 'engine': deepcopy(image.engine)
                                   if type(image) is SNSPostImage else None, 'image': self._image(image, binding)}
                    if _sync(self.contracts.validate_request, stage, deepcopy(payload)) is not True:
                        raise ValueError()
                    request_hash = hashlib.sha256(json_bytes(payload, self.http.settings.max_request_bytes, sort_keys=True)).hexdigest()
                except Exception:
                    raise ExecutionError('LLM_INPUT_REJECTED') from None
                try:
                    credential = await self.credentials(stage, max(0, end-asyncio.get_running_loop().time()))
                    if type(credential) is not ServiceCredential:
                        raise ValueError()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    raise ExecutionError('LLM_AUTH_UNAVAILABLE') from None
                state = 'unknown'
                status, response = await self.http.request('POST', '/'+stage, payload=payload, credential=credential,
                    remaining=max(0, end-asyncio.get_running_loop().time()), statuses=GENERATION_HTTP_STATUSES, return_status=True)
                state = 'response_received'
                if status == 401:
                    raise generation_auth_failure(response)
                if status != 200:
                    try:
                        error = _error(response, status, stage, len(base['store']['menus']))
                    except Exception:
                        raise ExecutionError('INVALID_LLM_ERROR_RESPONSE') from None
                    raise error
                try:
                    decision = self._response(stage, payload, response)
                    body = json_bytes(response, self.http.settings.max_response_bytes)
                except Exception:
                    raise ExecutionError('INVALID_LLM_RESULT') from None
                if asyncio.get_running_loop().time() >= end:
                    raise ServiceHTTPError('SERVICE_RESULT_UNKNOWN', request_state=state)
                return LLMAdResult(stage, deepcopy(binding), prepared_hash, request_hash, body, decision,
                    deepcopy(image.binding) if image is not None else None,
                    image.artifact.sha256 if image is not None else None)
        except TimeoutError:
            raise ServiceHTTPError('SERVICE_RESULT_UNKNOWN', request_state=state) from None
