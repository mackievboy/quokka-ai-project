"""Authenticated X-024 HTTP operations. No owner JWT or inferred store scope."""
import asyncio
from dataclasses import dataclass
import re
import inspect
from types import MappingProxyType
from uuid import UUID

from app.services.ad_execution import EnginePin, ExecutionError, RevisionBinding
from app.services.service_http import ServiceCredential, ServiceHTTP, budget
from app.services.image_candidate import ImageCandidate


@dataclass(frozen=True, repr=False)
class ImageRoute:
    store_id: UUID
    scope: str
    engine: EnginePin
    mode: str
    max_pixels: int

    def __post_init__(self):
        if (not isinstance(self.store_id, UUID) or type(self.scope) is not str
                or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', self.scope) is None
                or type(self.engine) is not EnginePin or self.mode not in ('live', 'archive')
                or type(self.max_pixels) is not int or not 0 < self.max_pixels <= 50_000_000):
            raise ExecutionError('INVALID_IMAGE_CONFIGURATION')


@dataclass(frozen=True, repr=False)
class ImageAccess:
    store_id: UUID
    scope: str
    credential: ServiceCredential


class ImageClient:
    """ready_validator(binding, response, route) must check engine pin and mode.

    The validator is provided by an approved Image integration package. Missing
    authentication or validators fails closed, including in archive mode.
    """
    def __init__(self, http, route, credentials, ready_validator, *, candidates=None, candidate_pins=None):
        routes = {route.store_id:route} if type(route) is ImageRoute else route
        if (type(http) is not ServiceHTTP or type(routes) is not dict or not routes
                or any(type(r) is not ImageRoute or key != r.store_id for key,r in routes.items())
                or len({r.mode for r in routes.values()}) != 1
                or not callable(credentials) or not callable(ready_validator) or inspect.iscoroutinefunction(ready_validator)):
            raise ExecutionError('INVALID_IMAGE_CONFIGURATION')
        for r in routes.values(): r.__post_init__()
        self.http, self.routes = http, MappingProxyType(dict(routes))
        self.credentials, self.ready_validator = credentials, ready_validator
        self.candidates = MappingProxyType({} if candidates is None else dict(candidates))
        self.candidate_pins = candidate_pins
        if candidates is not None:
            if (type(candidates) is not dict or not candidates or candidate_pins is None
                    or not callable(getattr(candidate_pins,'ensure',None))):
                raise ExecutionError('INVALID_IMAGE_CANDIDATE')
            for key,candidate in self.candidates.items():
                if type(candidate) is not ImageCandidate or key!=candidate.binding.image_job_id:
                    raise ExecutionError('INVALID_IMAGE_CANDIDATE')
                candidate.__post_init__()
                configured=self.routes.get(candidate.binding.store_id)
                if (configured is None or configured.mode!='live' or configured.scope!=candidate.scope
                        or configured.engine!=candidate.binding.engine or candidate.origin!=http.settings.base_url):
                    raise ExecutionError('INVALID_IMAGE_CANDIDATE')

    @property
    def candidate_enabled(self):
        return bool(self.candidates)

    def candidate(self,binding):
        if not self.candidate_enabled:return None
        if type(binding) is not RevisionBinding:
            raise ExecutionError('IMAGE_CANDIDATE_BINDING_REJECTED')
        candidate=self.candidates.get(binding.image_job_id)
        if candidate is None or candidate.binding!=binding:
            raise ExecutionError('IMAGE_CANDIDATE_BINDING_REJECTED')
        return candidate

    @property
    def mode(self):
        return next(iter(self.routes.values())).mode

    def binding(self, value):
        route = self.routes.get(value.store_id) if type(value) is RevisionBinding else None
        if route is None or value.engine != route.engine:
            raise ExecutionError('IMAGE_SCOPE_MISMATCH')
        self.candidate(value)
        return route

    def path(self, value):
        route = self.binding(value)
        return f'/stores/{route.scope}/internal/research/image-operations/v1/jobs/{value.image_job_id}'

    async def _request(self, binding, purpose, method, path, remaining, **kwargs):
        route = self.binding(binding)
        async with asyncio.timeout(budget(remaining)):
            end = asyncio.get_running_loop().time()+remaining
            candidate=self.candidate(binding)
            if candidate is not None:
                await self.candidate_pins.ensure(candidate)
            try:
                access = await self.credentials(binding, purpose, remaining)
            except asyncio.CancelledError:
                raise
            except Exception:
                raise ExecutionError('IMAGE_AUTH_UNAVAILABLE') from None
            if (type(access) is not ImageAccess or access.store_id != binding.store_id
                    or access.scope != route.scope or type(access.credential) is not ServiceCredential):
                raise ExecutionError('IMAGE_SCOPE_MISMATCH')
            pins = {
                'X-Image-Store-Id': str(route.store_id),
                'X-Image-Engine-Version': route.engine.version,
                'X-Image-Engine-Sha256': route.engine.package_sha256,
                'X-Image-Execution-Mode': 'personal-live' if route.mode == 'live' else 'archive',
            }
            return await self.http.request(method, path, credential=access.credential,
                pin_headers=pins, runtime_headers=candidate.headers if candidate else None,
                remaining=max(0, end-asyncio.get_running_loop().time()), **kwargs)

    async def ready(self, binding, remaining, *, require_admission=False):
        async with asyncio.timeout(budget(remaining)):
            response = await self._request(binding, 'readyz', 'GET', '/readyz', remaining)
            try:
                if self.candidate(binding) is not None:
                    admission=response.get('new_generation_admission')
                    if (response.get('mode')!='personal-live' or type(admission) is not bool
                            or (require_admission and not admission)):
                        raise ValueError()
                # A syntactically valid 200 is not sufficient evidence of the
                # configured mode/package. The required producer validator owns it.
                validated = self.ready_validator(binding, response, self.binding(binding))
                if validated is False or inspect.isawaitable(validated):
                    if inspect.iscoroutine(validated): validated.close()
                    raise ValueError()
            except Exception:
                raise ExecutionError('IMAGE_NOT_READY') from None
            return response

    async def status(self, binding, remaining):
        return await self._request(binding, 'reconcile', 'GET', self.path(binding), remaining)

    async def submit(self, binding, submission, remaining):
        return await self._request(binding, 'submit', 'POST', self.path(binding), remaining,
                                   payload=submission, statuses=(202,))

    async def retry(self, binding, channel, previous_attempt, retry_id, remaining):
        if self.candidate(binding) is not None:
            raise ExecutionError('IMAGE_CANDIDATE_RETRY_NOT_SUPPORTED')
        if (channel not in ('sns', 'landing') or type(previous_attempt) is not int
                or not 1 <= previous_attempt < 5 or not isinstance(retry_id, UUID)):
            raise ExecutionError('INVALID_IMAGE_RETRY')
        return await self._request(binding, 'retry', 'POST', self.path(binding)+f'/channels/{channel}/retry', remaining,
            payload={'previous_attempt': previous_attempt, 'retry_id': str(retry_id)}, statuses=(202,))

    async def asset(self, binding, name, content_type, length, remaining):
        from app.services.ad_execution import IMAGE_NAMES
        if name not in IMAGE_NAMES:
            raise ExecutionError('INVALID_IMAGE_ASSET')
        return await self._request(binding, 'asset', 'GET', self.path(binding)+'/assets/'+name, remaining,
                                   content_type=content_type, limit=length, expected_length=length, decode_json=False)

    async def content_handoff(self,binding,remaining):
        return await self._request(binding,'content-handoff','GET',self.path(binding)+'/content-handoff',remaining)
