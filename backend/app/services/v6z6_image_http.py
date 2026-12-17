"""Opt-in consumer of the supplied native HTTP candidate; no activation/DB writes."""
import asyncio
import base64
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import inspect
import re

from app.services.ad_execution import Artifact, ExecutionError, IMAGE_NAMES, RevisionBinding, digest, snapshot_hash
from app.services.image_client import ImageAccess
from app.services.llm_ad_stages import LLMAdResult
from app.services.service_http import ServiceCredential, ServiceHTTP, budget, json_bytes


RUNTIME = 'x051-v6z6-http-rc1'
PROFILE = 'native_return_v1'


@dataclass(frozen=True, repr=False)
class NativeHTTPRoute:
    binding: RevisionBinding
    scope: str
    runtime_sha256: str
    worker_sha256: str

    def __post_init__(self):
        if (type(self.binding) is not RevisionBinding or self.binding.revision != 1
                or self.binding.image_revision != 1 or type(self.scope) is not str
                or re.fullmatch(r'[a-z0-9][a-z0-9-]{0,31}', self.scope) is None):
            raise ExecutionError('INVALID_V6_HTTP_ROUTE')
        self.binding.__post_init__()
        digest(self.runtime_sha256)
        digest(self.worker_sha256)

    @property
    def input_binding(self):
        b = self.binding
        return dict(store_id=str(b.store_id), backend_job_id=str(b.job_id), backend_revision=b.revision,
            source_asset_id=str(b.source_asset_id), source_sha256=b.source_sha256,
            snapshot_sha256=b.snapshot_sha256, image_job_id=str(b.image_job_id), image_revision=b.image_revision,
            engine_version=b.engine.version, engine_package_sha256=b.engine.package_sha256, scope=self.scope)


class V6ImageHTTP:
    """Transport binding only; approved caller supplies receipt/byte validators.

    validate_status(binding, response) must verify saved input/Brief/owner hashes,
    native receipt, current attempts, worker pin and copy provenance. It cannot
    infer authorization from response data. Tokens are supplied per operation;
    separate credential callbacks do not create server-side read-only roles.
    """
    def __init__(self, http, route, credentials, validate_status, verify_bytes):
        if (type(http) is not ServiceHTTP or type(route) is not NativeHTTPRoute
                or not callable(credentials) or any(not callable(v) or inspect.iscoroutinefunction(v)
                    for v in (validate_status, verify_bytes))):
            raise ExecutionError('INVALID_V6_HTTP_CONFIGURATION')
        route.__post_init__()
        self.http, self.route = http, route
        self.credentials, self.validate_status, self.verify_bytes = credentials, validate_status, verify_bytes

    def bound(self, binding):
        if type(binding) is not RevisionBinding or binding != self.route.binding:
            raise ExecutionError('IMAGE_SCOPE_MISMATCH')

    @property
    def path(self):
        return f'/stores/{self.route.scope}/internal/research/image-operations/v1/jobs/{self.route.binding.image_job_id}'

    async def _request(self, binding, purpose, method, path, remaining, **kwargs):
        self.bound(binding)
        seconds = budget(remaining)
        end = asyncio.get_running_loop().time() + seconds
        async with asyncio.timeout(seconds):
            access = await self.credentials(binding, purpose, seconds)
            if (type(access) is not ImageAccess or access.store_id != binding.store_id
                    or access.scope != self.route.scope or type(access.credential) is not ServiceCredential):
                raise ExecutionError('IMAGE_SCOPE_MISMATCH')
            return await self.http.request(method, path, remaining=max(0, end-asyncio.get_running_loop().time()),
                credential=access.credential, pin_headers={
                    'X-Image-Store-Id': str(binding.store_id), 'X-Image-Engine-Version': binding.engine.version,
                    'X-Image-Engine-Sha256': binding.engine.package_sha256, 'X-Image-Execution-Mode': 'personal-live'},
                runtime_headers={'x-image-runtime-revision': RUNTIME,
                    'x-image-runtime-sha256': self.route.runtime_sha256}, send_runtime_headers=True,
                require_no_store=True, **kwargs)

    async def ready(self, binding, remaining, *, admission=False):
        if type(admission) is not bool:
            raise ExecutionError('INVALID_V6_HTTP_CONFIGURATION')
        value = await self._request(binding, 'readyz', 'GET', f'/stores/{self.route.scope}/readyz', remaining, limit=4096)
        if (type(value) is not dict or value.get('status') != 'ready' or value.get('mode') != 'personal-live'
                or value.get('engine_version') != binding.engine.version or value.get('runtime') != RUNTIME
                or value.get('runtime_sha256') != self.route.runtime_sha256
                or type(value.get('generation_ready')) is not bool or value.get('launcher_ready') is not True
                or value.get('simulated_transport') is not False or value.get('new_generation_admission') is not admission):
            raise ExecutionError('IMAGE_NOT_READY')
        # generation_ready=false is the candidate's startup diagnostic, not
        # permission to execute. A trial still requires out-of-band approval.
        return value

    async def submit(self, binding, request, brief, remaining):
        self.bound(binding)
        try:
            if (type(brief) is not LLMAdResult or brief.stage != 'brief' or brief.binding != binding or brief.held
                    or type(brief.body) is not bytes or not 0 < len(brief.body) <= 65536
                    or type(request) is not dict
                    or set(request) != {'binding', 'snapshot', 'prepared', 'job', 'photo_base64'}
                    or json_bytes(request['binding'], 16384, sort_keys=True)
                        != json_bytes(self.route.input_binding, 16384, sort_keys=True)
                    or snapshot_hash(request['snapshot']) != binding.snapshot_sha256
                    or type(request['job']) is not dict
                    or set(request['job']) != {'product', 'facts', 'year', 'state', 'business'}
                    or type(request['job']['business']) is not dict
                    or set(request['job']['business']) != {'mark', 'place', 'price', 'date', 'time'}
                    or type(request['photo_base64']) is not str):
                raise ValueError()
            prepared_sha = hashlib.sha256(json_bytes(request['prepared'], 32768, sort_keys=True)).hexdigest()
            if brief.prepared_sha256 != prepared_sha or brief.request_sha256 != prepared_sha:
                raise ValueError()
            if len(request['photo_base64']) > 4*((10*1024*1024+2)//3):
                raise ValueError()
            photo = base64.b64decode(request['photo_base64'], validate=True)
            if not photo or hashlib.sha256(photo).hexdigest() != binding.source_sha256:
                raise ValueError()
            payload = {'request': deepcopy(request), 'brief_body_base64': base64.b64encode(brief.body).decode('ascii')}
            json_bytes(payload, self.http.settings.max_request_bytes)
        except Exception:
            raise ExecutionError('V6_HTTP_INPUT_REJECTED') from None
        seconds = budget(remaining)
        end = asyncio.get_running_loop().time() + seconds
        async with asyncio.timeout(seconds):
            await self.ready(binding, seconds, admission=True)
            value = await self._request(binding, 'submit', 'POST', self.path,
                max(0, end-asyncio.get_running_loop().time()), payload=payload, statuses=(202,), limit=4096)
        if (type(value) is not dict or value.get('status') != 'accepted'
                or value.get('image_job_id') != str(binding.image_job_id)
                or type(value.get('image_revision')) is not int or value['image_revision'] != binding.image_revision):
            raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
        return value

    async def lookup(self, binding, remaining):
        value = await self._request(binding, 'reconcile', 'GET', self.path, remaining, limit=128*1024)
        if (type(value) is not dict or value.get('image_job_id') != str(binding.image_job_id)
                or type(value.get('image_revision')) is not int or value['image_revision'] != binding.image_revision
                or value.get('retry_safe') is not False):
            raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
        if value.get('receipt') is not None:
            if (value.get('rendition') != PROFILE or value.get('runtime_sha256') != self.route.worker_sha256
                    or value.get('simulated_transport') is not False):
                raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED')
        try:
            result = self.validate_status(binding, deepcopy(value))
            if result is not True:
                if inspect.iscoroutine(result): result.close()
                raise ValueError()
        except Exception:
            raise ExecutionError('IMAGE_RESULT_BINDING_REJECTED') from None
        return value

    async def asset(self, binding, artifact, remaining):
        self.bound(binding)
        if type(artifact) is not Artifact:
            raise ExecutionError('INVALID_IMAGE_ASSET')
        artifact.__post_init__()
        names = {logical: physical for physical, logical in IMAGE_NAMES.items()}
        if artifact.name not in names:
            raise ExecutionError('INVALID_IMAGE_ASSET')
        raw = await self._request(binding, 'asset', 'GET', self.path+'/assets/'+names[artifact.name], remaining,
            content_type=artifact.content_type, limit=artifact.byte_length, expected_length=artifact.byte_length,
            expected_etag='"'+artifact.sha256+'"', decode_json=False)
        artifact.verify(raw, artifact.content_type)
        try:
            metadata = dict(content_type=artifact.content_type, byte_length=artifact.byte_length,
                sha256=artifact.sha256, width=artifact.width, height=artifact.height)
            checked = self.verify_bytes(metadata, raw, content_type=artifact.content_type, content_length=len(raw))
            if (checked is not None and checked is not True) or inspect.isawaitable(checked):
                if inspect.iscoroutine(checked): checked.close()
                raise ValueError()
        except Exception:
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH') from None
        return raw, artifact.content_type
