"""Separate x051-readyz-only-rc1 consumer; no jobs, DB or generation readiness."""
import asyncio
from copy import deepcopy
from dataclasses import dataclass
import inspect
import re
from uuid import UUID

from app.services.ad_execution import ExecutionError
from app.services.service_http import ServiceCredential, ServiceHTTP, budget


ENGINE_VERSION = 'X-050-rc1'
ENGINE_SHA256 = '5eea8af7e9a71d29cc059d9f039fe04aa37e6e53988f1d32b794d522b0f9371b'
RUNTIME_REVISION = 'x051-readyz-only-rc1'
RUNTIME_SHA256 = '10d1f1b9599830c431c90b1214816f4e7b6a69181446e62c53d54989029a0b44'
PACKAGE_SHA256 = '724b2450a05ff3448c526638650f8b43837b4afea14dba361cb5cb4b244a2c37'


@dataclass(frozen=True, repr=False)
class ReadinessOnlyRoute:
    store_id: UUID
    scope: str
    engine_version: str
    engine_sha256: str
    runtime_revision: str
    runtime_sha256: str

    def __post_init__(self):
        if (not isinstance(self.store_id, UUID) or type(self.scope) is not str
                or re.fullmatch(r'[a-z0-9][a-z0-9-]{0,31}', self.scope) is None
                or (self.engine_version, self.engine_sha256, self.runtime_revision, self.runtime_sha256)
                    != (ENGINE_VERSION, ENGINE_SHA256, RUNTIME_REVISION, RUNTIME_SHA256)):
            raise ExecutionError('INVALID_READINESS_ONLY_PROFILE')

    def pins(self):
        return {'X-Image-Store-Id': str(self.store_id), 'X-Image-Engine-Version': self.engine_version,
                'X-Image-Engine-Sha256': self.engine_sha256, 'X-Image-Execution-Mode': 'readiness-only'}

    def runtime(self):
        return {'x-image-runtime-revision': self.runtime_revision, 'x-image-runtime-sha256': self.runtime_sha256}


def _expected():
    return dict(status='ready', mode='readiness-only', engine_version=ENGINE_VERSION,
                new_generation_admission=False, generation_ready=False, simulated_transport=False)


class _SingleGET:
    """Only the reviewed Image helper's one approved request can reach HTTP."""
    def __init__(self, http, route, credential, seconds, end):
        self.http, self.route, self.credential = http, route, credential
        self.seconds, self.end, self.calls, self.observed = seconds, end, 0, None

    async def request(self, method, path, **kwargs):
        if (self.calls or method != 'GET' or path != f'/stores/{self.route.scope}/readyz'
                or set(kwargs) != {'remaining', 'credential', 'pin_headers', 'runtime_headers'}
                or kwargs['credential'] is not self.credential
                or kwargs['pin_headers'] != self.route.pins() or kwargs['runtime_headers'] != self.route.runtime()
                or budget(kwargs['remaining']) > self.seconds):
            raise ExecutionError('READINESS_ONLY_REQUEST_REJECTED')
        self.calls += 1
        value = await self.http.request('GET', path, credential=self.credential,
            pin_headers=self.route.pins(), runtime_headers=self.route.runtime(),
            remaining=min(kwargs['remaining'], max(0, self.end-asyncio.get_running_loop().time())))
        self.observed = deepcopy(value)
        return value


async def check_readiness_only(http, route, credential, *, checker, timeout_seconds):
    """Invoke approved Image readiness_contract.check_readiness exactly once.

    Success means authenticated read-only binding, never generation readiness.
    Only safe booleans leave this function. Source importing belongs to the
    separately checksum-verified CLI package loader.
    """
    if (type(http) is not ServiceHTTP or type(route) is not ReadinessOnlyRoute
            or type(credential) is not ServiceCredential or not inspect.iscoroutinefunction(checker)):
        raise ExecutionError('INVALID_READINESS_ONLY_CHECK')
    route.__post_init__()
    seconds = min(budget(timeout_seconds), http.settings.timeout_seconds)
    end = asyncio.get_running_loop().time()+seconds
    probe = _SingleGET(http, route, credential, seconds, end)
    try:
        # Expiry rejection also precedes execution of producer code.
        credential.remaining(http.clock())
        async with asyncio.timeout(seconds):
            value = await checker(probe, store_id=str(route.store_id), scope=route.scope,
                engine_version=route.engine_version, engine_sha256=route.engine_sha256,
                runtime_sha256=route.runtime_sha256, credential=credential, timeout_seconds=seconds)
            expected = _expected()
            if (probe.calls != 1 or type(value) is not dict or value != expected or probe.observed != expected
                    or any(value[k] is not False or probe.observed[k] is not False for k in (
                        'new_generation_admission', 'generation_ready', 'simulated_transport'))
                    or asyncio.get_running_loop().time() >= end):
                raise ExecutionError('READINESS_ONLY_RESPONSE_REJECTED')
    except ExecutionError:
        raise
    except TimeoutError:
        raise ExecutionError('READINESS_ONLY_TIMEOUT') from None
    except Exception:
        raise ExecutionError('READINESS_ONLY_RESPONSE_REJECTED') from None
    return dict(authenticated_get=True, single_scoped_get=True, binding_headers_verified=True,
                runtime_headers_verified=True, image_contract_verified=True, readiness_only=True,
                admission_closed=True, generation_ready=False, simulated_transport=False)
