"""One authenticated GET; no executor, candidate registry, DB or job identifiers."""
import asyncio
import inspect
import re
from types import MappingProxyType

from app.services.ad_execution import ExecutionError
from app.services.image_client import ImageRoute
from app.services.service_http import ServiceCredential, ServiceHTTP, budget


async def check_image_ready(http, route, credential, *, runtime_revision,
                            runtime_sha256, ready_validator, timeout_seconds):
    """Image's RC2 readback callback needs only store/engine from binding.

    Supply the approved route for both callback contexts; do not manufacture a
    job/revision binding or invoke ImageClient's persistent candidate pin path.
    Return safe check booleans only, never the private readiness response.
    """
    if (type(http) is not ServiceHTTP or type(route) is not ImageRoute
            or route.mode != 'live' or type(credential) is not ServiceCredential
            or not callable(ready_validator) or inspect.iscoroutinefunction(ready_validator)
            or type(runtime_revision) is not str
            or re.fullmatch(r'[A-Za-z0-9._-]{1,80}', runtime_revision) is None
            or type(runtime_sha256) is not str
            or re.fullmatch(r'[0-9a-f]{64}', runtime_sha256) is None):
        raise ExecutionError('INVALID_IMAGE_READY_CHECK')
    route.__post_init__()
    seconds = budget(timeout_seconds)
    pins = {
        'X-Image-Store-Id': str(route.store_id),
        'X-Image-Engine-Version': route.engine.version,
        'X-Image-Engine-Sha256': route.engine.package_sha256,
        'X-Image-Execution-Mode': 'personal-live',
    }
    async with asyncio.timeout(seconds):
        value = await http.request('GET', '/readyz', remaining=seconds,
            credential=credential, pin_headers=pins,
            runtime_headers={'x-image-runtime-revision': runtime_revision,
                             'x-image-runtime-sha256': runtime_sha256})
        if (type(value) is not dict or value.get('status') != 'ready'
                or value.get('mode') != 'personal-live'
                or value.get('new_generation_admission') is not False
                or value.get('simulated_transport') is not False
                or value.get('engine_version') != route.engine.version):
            raise ExecutionError('IMAGE_READY_CHECK_REJECTED')
        try:
            # A copy prevents a callback from rewriting evidence already checked.
            result = ready_validator(route, MappingProxyType(value), route)
            if inspect.isawaitable(result):
                if inspect.iscoroutine(result): result.close()
                raise ValueError()
            if result is not True:
                raise ValueError()
        except Exception:
            raise ExecutionError('IMAGE_READY_CHECK_REJECTED') from None
    return dict(authenticated_get=True, binding_headers_verified=True,
                runtime_headers_verified=True, ready=True,
                admission_closed=True, simulated_transport=False,
                image_validator_passed=True)
