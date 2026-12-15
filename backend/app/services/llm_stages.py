"""Legacy #54 compatibility consumer; closed #54 is NOT the upcoming LLM contract."""
import asyncio
import base64
from copy import deepcopy
from dataclasses import dataclass
import math
import inspect
import re

from app.services.ad_execution import ExecutionError
from app.services.llm_client import LLMGenerationResult, LLMClientError, _request_body, _remote_error, _known_field
from app.services.service_http import ServiceHTTP, ServiceHTTPError, budget


GENERATION_HTTP_STATUSES = (200, 400, 401, 500, 503)


def generation_auth_failure(response):
    """Only the generation service's 401 envelope proves the model did not run."""
    error = response.get('error')
    if (type(error) is dict and error.get('code') == 'UNAUTHORIZED'
            and type(error.get('message')) is str and error.get('fields') == []):
        return ExecutionError('LLM_AUTH_REJECTED')
    return ServiceHTTPError('SERVICE_HTTP_REJECTED', request_state='response_received', status=401)


def _stage_error(response,status,stage,menu_count):
    """Preserve only safe field paths of the legacy two-stage schema.

    New hero_appeal/visual_appeals names are not approved by this compatibility
    list. Revisit alongside the producer's new versioned contract.
    """
    base=_remote_error(response,status,menu_count) # validate envelope/code/status
    def allowed(field):
        if _known_field(field,menu_count):
            return True
        image='photo' if stage=='brief' else 'image'
        if field in (image,image+'.data',image+'.media_type'):
            return True
        if stage!='post':
            return False
        if field in ('appeal','experience','experience.when','experience.who','experience.feeling'):
            return True
        return re.fullmatch(r'experience\.(when|who|feeling)\[(0|[1-9][0-9]?)\]',field) is not None
    fields=tuple(dict.fromkeys(f for f in response['error']['fields'] if allowed(f))) if status==400 else ()
    return LLMClientError(base.kind,http_status=base.http_status,fields=fields,request_state=base.request_state)


@dataclass(frozen=True, repr=False)
class LLMContracts:
    """Approved package callbacks, not imports from the llm/app source tree.

    For this legacy compatibility consumer validate_request(stage, owned_payload)
    must apply the pinned old schema including grapheme/emoji rules. #54 was
    closed; the upcoming producer contract requires a separately agreed mapping.
    validate_response(stage, value)
    returns its validated envelope. Neither callback may perform model calls.
    """
    validate_request: object
    validate_response: object

    def __post_init__(self):
        if (not callable(self.validate_request) or not callable(self.validate_response)
                or inspect.iscoroutinefunction(self.validate_request) or inspect.iscoroutinefunction(self.validate_response)):
            raise ExecutionError('LLM_CONTRACT_REQUIRED')


class LLMStages:
    def __init__(self, http: ServiceHTTP, contracts: LLMContracts, *, credentials=None, preserve_meta=False):
        if type(http) is not ServiceHTTP or type(contracts) is not LLMContracts:
            raise ExecutionError('LLM_CONTRACT_REQUIRED')
        contracts.__post_init__()
        if credentials is not None and not callable(credentials):
            raise ExecutionError('INVALID_SERVICE_CREDENTIAL')
        self.http, self.contracts, self.credentials = http, contracts, credentials
        if type(preserve_meta) is not bool:
            raise ExecutionError('LLM_CONTRACT_REQUIRED')
        self.preserve_meta = preserve_meta

    async def call(self, stage, prepared, image, media_type, remaining, *, brief=None):
        async with asyncio.timeout(budget(remaining)):
            end = asyncio.get_running_loop().time()+remaining
            try:
                if stage not in ('brief', 'post') or type(image) is not bytes or not 0 < len(image) <= 5*1024*1024:
                    raise ValueError()
                actual = ('image/jpeg' if image.startswith(b'\xff\xd8\xff') else
                          'image/png' if image.startswith(b'\x89PNG\r\n\x1a\n') else
                          'image/webp' if len(image) >= 12 and image[:4] == b'RIFF' and image[8:12] == b'WEBP' else None)
                if actual != media_type or actual is None:
                    raise ValueError()
                # Reuse existing Backend field/byte allowlists; full validation
                # below is owned by LLM and cannot be replaced by this check.
                _request_body(prepared, self.http.settings.max_request_bytes)
                payload = deepcopy(prepared)
                payload['photo' if stage == 'brief' else 'image'] = {
                    'media_type': media_type, 'data': base64.b64encode(image).decode('ascii')}
                if stage == 'post':
                    if (type(brief) is not dict or brief.get('issues') != [] or type(brief.get('content')) is not dict):
                        raise ValueError()
                    payload.update(appeal=brief['content']['appeal'], experience=deepcopy(brief['content']['experience']))
                validated = self.contracts.validate_request(stage, deepcopy(payload))
                if validated is False or inspect.isawaitable(validated):
                    if inspect.iscoroutine(validated): validated.close()
                    raise ValueError()
            except Exception:
                raise ExecutionError('LLM_INPUT_REJECTED') from None
            try:
                credential = await self.credentials(stage, max(0, end-asyncio.get_running_loop().time())) if self.credentials else None
            except asyncio.CancelledError:
                raise
            except Exception:
                raise ExecutionError('LLM_AUTH_UNAVAILABLE') from None
            status, response = await self.http.request('POST', '/'+stage, payload=payload, credential=credential,
                remaining=max(0, end-asyncio.get_running_loop().time()), statuses=GENERATION_HTTP_STATUSES, return_status=True)
            if status == 401:
                raise generation_auth_failure(response)
            if status != 200:
                try:
                    error = _stage_error(response, status, stage, len(prepared['store']['menus']))
                except Exception:
                    raise ExecutionError('INVALID_LLM_ERROR_RESPONSE') from None
                raise error
            try:
                value = self.contracts.validate_response(stage, deepcopy(response))
                content, issues, meta = value['content'], value['issues'], value['meta']
                if self.preserve_meta and meta!=response.get('meta'):
                    raise ValueError()  # never silently normalize/drop the saved provenance
                if (type(content) is not dict or type(issues) is not list or type(meta) is not dict
                        or any(type(i) is not dict or any(type(i[k]) is not str for k in ('field', 'code', 'message')) for i in issues)
                        or type(meta['model']) is not str or type(meta['elapsed_seconds']) not in (int, float)
                        or not math.isfinite(meta['elapsed_seconds']) or meta['elapsed_seconds'] < 0
                        or any(type(meta[k]) is not int or meta[k] < 0 for k in ('input_tokens', 'output_tokens'))):
                    raise ValueError()
                return LLMGenerationResult(deepcopy(content),
                    tuple({k:i[k] for k in ('field', 'code', 'message')} for i in issues),
                    deepcopy(meta) if self.preserve_meta else
                    {k:meta[k] for k in ('model', 'elapsed_seconds', 'input_tokens', 'output_tokens')})
            except Exception:
                raise ExecutionError('INVALID_LLM_RESULT') from None
