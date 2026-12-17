"""Acquire exact-object R2 credentials just in time for one native job revision."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import re

from app.services.ad_execution import ExecutionError, IMAGE_NAMES, artifact_object_key
from app.services.service_http import budget
from app.services.storage import WriteCredentials


ISSUE_PATH = '/internal/r2/ad-job-credentials'
RESULTS_BUCKET = 'quokka-dev-ad-results'
EXPIRY_MARGIN = timedelta(seconds=5)
MAX_LIFETIME = timedelta(seconds=120) + EXPIRY_MARGIN  # Allow clock skew relative to the issuer.
RESPONSE_FIELDS = {'object_keys', 'bucket', 'r2_endpoint', 'access_key_id',
                   'secret_access_key', 'session_token', 'expires_at'}


class R2JobCredentials:
    def __init__(self, http, bearer, repository, binding, endpoint, bucket, *, clock=None):
        if bucket != RESULTS_BUCKET or type(endpoint) is not str:
            raise ExecutionError('INVALID_STORAGE_CONFIGURATION')
        self.http, self.bearer, self.repository = http, bearer, repository
        self.binding, self.endpoint, self.bucket = binding, endpoint.rstrip('/'), bucket
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lock = asyncio.Lock()
        self.keys = frozenset()
        self.session = None

    async def __call__(self, key, remaining):
        try:
            async with asyncio.timeout(budget(remaining)):
                deadline = asyncio.get_running_loop().time() + remaining
                async with self.lock:
                    if self.session is None or self.session.expires_at - self.clock() <= EXPIRY_MARGIN:
                        await self._refresh(key, deadline)
                    if key not in self.keys:
                        raise ExecutionError('INVALID_STORAGE_CREDENTIALS')
                    return replace(self.session, object_key=key)
        except TimeoutError:
            raise ExecutionError('R2_JOB_CREDENTIALS_UNAVAILABLE') from None

    async def _refresh(self, key, deadline):
        dispatches = await self.repository.initial_storage_dispatches()
        keys = []
        for filename, name in IMAGE_NAMES.items():
            channel = 'landing' if filename.startswith('landing') else 'sns'
            keys.append(artifact_object_key(self.binding.store_id, self.binding.job_id,
                self.binding.revision, channel, 1, dispatches[channel], name, filename.rsplit('.', 1)[1]))
        if key not in keys or len(set(keys)) != 8:
            raise ExecutionError('INVALID_STORAGE_CREDENTIALS')
        request = {'store_id': str(self.binding.store_id), 'job_id': str(self.binding.job_id),
            'revision': self.binding.revision, 'dispatch_ids': {k: str(v) for k, v in dispatches.items()},
            'object_keys': keys}
        bearer = await self.bearer()
        response = await self.http.request('POST', ISSUE_PATH, payload=request, credential=bearer,
            remaining=deadline - asyncio.get_running_loop().time(), require_no_store=True)
        session = self._validated_session(response, keys, key)
        self.keys = frozenset(keys)
        self.session = session

    def _validated_session(self, response, keys, key):
        try:
            if (set(response) != RESPONSE_FIELDS or response['bucket'] != self.bucket
                    or response['r2_endpoint'] != self.endpoint
                    or type(response['object_keys']) is not list
                    or sorted(response['object_keys']) != sorted(keys)):
                raise ValueError()
            expiry = datetime.fromisoformat(response['expires_at'])
            if not EXPIRY_MARGIN < expiry - self.clock() <= MAX_LIFETIME:
                raise ValueError()
            access, secret, token = (response[name] for name in
                ('access_key_id', 'secret_access_key', 'session_token'))
            if (re.fullmatch(r'[A-Za-z0-9_+/=-]{1,128}', access) is None
                    or re.fullmatch(r'[0-9a-f]{64}', secret) is None
                    or re.fullmatch(r'[A-Za-z0-9+/=]{1,8192}', token) is None):
                raise ValueError()
        except (TypeError, ValueError, OverflowError):
            raise ExecutionError('INVALID_STORAGE_CREDENTIALS') from None
        return WriteCredentials(key, access, secret, token, expiry)
