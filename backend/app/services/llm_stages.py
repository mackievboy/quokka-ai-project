"""#54 /brief and /post consumer; producer-owned schema validation is required."""
import asyncio
import base64
from copy import deepcopy
from dataclasses import dataclass
import math
import inspect

from app.services.ad_execution import ExecutionError
from app.services.llm_client import LLMGenerationResult, _request_body, _remote_error
from app.services.service_http import ServiceHTTP, budget


@dataclass(frozen=True, repr=False)
class LLMContracts:
    """Approved package callbacks, not imports from the llm/app source tree.

    validate_request(stage, owned_payload) must apply #54's complete request
    schema including grapheme/emoji rules. validate_response(stage, value)
    returns its validated envelope. Neither callback may perform model calls.
    """
    validate_request: object
    validate_response: object

    def __post_init__(self):
        if (not callable(self.validate_request) or not callable(self.validate_response)
                or inspect.iscoroutinefunction(self.validate_request) or inspect.iscoroutinefunction(self.validate_response)):
            raise ExecutionError('LLM_CONTRACT_REQUIRED')


class LLMStages:
    def __init__(self, http: ServiceHTTP, contracts: LLMContracts, *, credentials=None):
        if type(http) is not ServiceHTTP or type(contracts) is not LLMContracts:
            raise ExecutionError('LLM_CONTRACT_REQUIRED')
        contracts.__post_init__()
        if credentials is not None and not callable(credentials):
            raise ExecutionError('INVALID_SERVICE_CREDENTIAL')
        self.http, self.contracts, self.credentials = http, contracts, credentials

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
                remaining=max(0, end-asyncio.get_running_loop().time()), statuses=(200, 400, 500, 503), return_status=True)
            if status != 200:
                try:
                    error = _remote_error(response, status, len(prepared['store']['menus']))
                except Exception:
                    raise ExecutionError('INVALID_LLM_ERROR_RESPONSE') from None
                raise error
            try:
                value = self.contracts.validate_response(stage, deepcopy(response))
                content, issues, meta = value['content'], value['issues'], value['meta']
                if (type(content) is not dict or type(issues) is not list or type(meta) is not dict
                        or any(type(i) is not dict or any(type(i[k]) is not str for k in ('field', 'code', 'message')) for i in issues)
                        or type(meta['model']) is not str or type(meta['elapsed_seconds']) not in (int, float)
                        or not math.isfinite(meta['elapsed_seconds']) or meta['elapsed_seconds'] < 0
                        or any(type(meta[k]) is not int or meta[k] < 0 for k in ('input_tokens', 'output_tokens'))):
                    raise ValueError()
                return LLMGenerationResult(deepcopy(content),
                    tuple({k:i[k] for k in ('field', 'code', 'message')} for i in issues),
                    {k:meta[k] for k in ('model', 'elapsed_seconds', 'input_tokens', 'output_tokens')})
            except Exception:
                raise ExecutionError('INVALID_LLM_RESULT') from None
