"""Private-file, single-binding v6z6 runtime. No import-time I/O or defaults.

The profile names approved files and origins; it contains no secrets itself.
Existing database roles and RLS remain authoritative. Missing grants fail closed.
"""
import asyncio
import base64
from contextlib import AsyncExitStack
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import ssl
import stat
from uuid import UUID
from zoneinfo import ZoneInfo

from app.core.config import load_database_settings
from app.core.database import open_database, close_database
from app.core.dsn_file import read_dsn_file
from app.schemas.ad_jobs import InputSnapshot
from app.services.ad_execution import (Budgets, EnginePin, ExecutionError, RevisionBinding,
    StageLease, WorkflowPlan, prepare_input, snapshot_hash)
from app.services.ad_execution_sql import revision_binding
from app.services.execution_producer import PreparedExecution
from app.services.image_candidate import image_json_sha256
from app.services.image_client import ImageAccess
from app.services.image_trial_config import read_file, read_object
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_results import decode_result
from app.services.pipeline import ExecutionWorker
from app.services.r2_job_credentials import R2JobCredentials, RESULTS_BUCKET
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPSettings, json_bytes
from app.services.storage import R2PrivateStore, WriteCredentials
from app.services.v6z6_current_input import SQLCurrentInputReader
from app.services.v6z6_image_http import NativeHTTPRoute, RUNTIME
from app.services.v6z6_native_factory import assemble_native_worker
from app.services.v6z6_native_bridge import checked_business
from app.services.v6z6_package_check import check_image_intake_contracts, check_llm_contracts
from app.services.v6z6_validation import (
    ImageLimits, V6SourceResolver, approved_featured_description, approved_store_intro, prepare_v6_input,
)


PROFILE_FIELDS = {'actor_id', 'binding_file', 'snapshot_file', 'submission_file',
    'photo_asset_file', 'approval_file', 'executor_dsn_file', 'executor_ca_file',
    'current_dsn_file', 'current_ca_file', 'current_read_login', 'intake_manifest_file',
    'intake_sha256', 'llm', 'image', 'r2', 'limits', 'registration'}
SERVICE_FIELDS = {'origin', 'ca_file', 'token_file', 'token_expires_at'}
IMAGE_FIELDS = SERVICE_FIELDS | {'scope', 'http_sha256', 'worker_sha256'}
R2_FIELDS = {'endpoint', 'bucket'}


def _private_object(path, limit=65536):
    file = Path(path)
    if not file.is_absolute() or file.is_symlink():
        raise ExecutionError('V6_PRIVATE_FILE_REJECTED')
    try:
        info = file.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError()
        return read_object(file, limit)
    except Exception:
        raise ExecutionError('V6_PRIVATE_FILE_REJECTED') from None


def _private_bytes(path, limit):
    file = Path(path)
    if not file.is_absolute() or file.is_symlink():
        raise ExecutionError('V6_PRIVATE_FILE_REJECTED')
    try:
        info = file.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError()
        return read_file(file, limit)
    except Exception:
        raise ExecutionError('V6_PRIVATE_FILE_REJECTED') from None


def _path(value):
    if type(value) is not str or not Path(value).is_absolute():
        raise ExecutionError('V6_PRIVATE_PROFILE_REJECTED')
    return value


def _service(spec, *, timeout, max_request_bytes=16 * 1024 * 1024, max_response_bytes=32 * 1024 * 1024):
    expiry = datetime.fromisoformat(spec['token_expires_at'])
    if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
        raise ExecutionError('V6_SERVICE_CREDENTIAL_EXPIRED')
    context = ssl.create_default_context(cafile=_path(spec['ca_file']))
    return ServiceHTTP(ServiceHTTPSettings(spec['origin'], timeout, 2,
        max_request_bytes, max_response_bytes, 2, context))


async def _service_credential(spec):
    raw = await asyncio.to_thread(_private_bytes, _path(spec['token_file']), 8194)
    credential = ServiceCredential(raw.decode('ascii').rstrip('\r\n'),
        datetime.fromisoformat(spec['token_expires_at']))
    credential.remaining(datetime.now(timezone.utc))
    return credential


def _database(dsn_file, ca_file, *, expected=None):
    url = read_dsn_file(_path(dsn_file))
    settings = load_database_settings(env_file=None, environ={
        'DATABASE_URL': url, 'DATABASE_SSL_ROOT_CERT': _path(ca_file),
        'DATABASE_POOL_MAX_SIZE': '1', 'DATABASE_COMMAND_TIMEOUT_SECONDS': '10'})
    if expected is not None and settings.user.split('.', 1)[0] != expected:
        raise ExecutionError('V6_DATABASE_ROLE_REJECTED')
    return settings


def _binding(data):
    return RevisionBinding(UUID(data['store_id']), UUID(data['job_id']), data['revision'],
        data['snapshot_sha256'], UUID(data['source_asset_id']), data['source_sha256'],
        UUID(data['image_job_id']), data['image_revision'],
        EnginePin(data['engine_version'], data['engine_package_sha256']))


KOREAN_WEEKDAYS = ('월', '화', '수', '목', '금', '토', '일')


def project_business(current):
    """Derive the approved ko-KR print shape from freshly read menu/session data."""
    try:
        today = current['today']
        price = today['featured']['price']
        start = datetime.fromisoformat(today['start_at'])
        end = datetime.fromisoformat(today['end_at'])
        if (type(price) is not int or not 0 <= price <= 1_000_000
                or start.utcoffset() is None or end.utcoffset() is None
                or start >= end or type(current['store']['name']) is not str
                or type(today['place']) is not str or not today['place'].strip()):
            raise ValueError()
        start, end = start.astimezone(ZoneInfo('Asia/Seoul')), end.astimezone(ZoneInfo('Asia/Seoul'))
        return {'mark': current['store']['name'], 'place': today['place'],
                'price': f'{price:,}원',
                'date': f'{start.month}월 {start.day}일({KOREAN_WEEKDAYS[start.weekday()]})',
                'time': f'{start:%H:%M}\u2013{end:%H:%M}'}
    except Exception:
        raise ExecutionError('V6_BUSINESS_INPUT_MISMATCH') from None


async def audit_current_reader(pool, expected):
    """Check existing read authority; never grant, alter role or bypass RLS."""
    columns = {
        'public.stores': ('id', 'name', 'category_code', 'deleted_at'),
        'public.store_categories': ('code', 'name', 'is_active'),
        'public.menus': ('id', 'store_id', 'name', 'price', 'currency', 'is_sold_out',
                         'is_selling', 'deleted_at'),
        'public.business_sessions': ('id', 'store_id', 'start_at', 'end_at',
            'early_end_at', 'status', 'is_closed_all', 'region_code', 'place_name',
            'latitude', 'longitude', 'deleted_at'),
    }
    try:
        async with pool.acquire(timeout=5) as connection:
            async with connection.transaction(readonly=True):
                role = await connection.fetchrow(
                    'SELECT current_user AS login,session_user AS session_login,'
                    "current_setting('row_security') AS row_security,"
                    'r.rolsuper,r.rolbypassrls,r.rolcreaterole,r.rolcreatedb '
                    'FROM pg_roles r WHERE r.rolname=current_user')
                if (role is None or role['login'] != expected or role['session_login'] != expected
                        or role['row_security'] != 'on'
                        or any(role[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb'))):
                    raise ValueError()
                for table, names in columns.items():
                    relation = await connection.fetchrow(
                        'SELECT c.relkind::text AS relkind,c.relrowsecurity,c.relforcerowsecurity '
                        'FROM pg_class c WHERE c.oid=$1::regclass', table)
                    if (relation is None or relation['relkind'] != 'r'
                            or relation['relrowsecurity'] is not True
                            or relation['relforcerowsecurity'] is not True):
                        raise ValueError()
                    if await connection.fetchval('SELECT has_table_privilege(current_user,$1,'
                            "'INSERT,UPDATE,DELETE,TRUNCATE')", table):
                        raise ValueError()
                    for name in names:
                        if await connection.fetchval('SELECT has_column_privilege(current_user,$1,$2,'
                                "'SELECT')", table, name) is not True:
                            raise ValueError()
    except Exception:
        raise ExecutionError('V6_CURRENT_READER_UNAVAILABLE') from None


class NativeRuntime:
    def __init__(self, profile_path, *, storage_recovery=False):
        profile = _private_object(profile_path, 16384)
        if (set(profile) != PROFILE_FIELDS or type(profile['llm']) is not dict
                or set(profile['llm']) != SERVICE_FIELDS or type(profile['image']) is not dict
                or set(profile['image']) != IMAGE_FIELDS or type(profile['r2']) is not dict
                or type(profile['limits']) is not dict
                or set(profile['limits']) != {'max_width', 'max_height', 'max_pixels'}):
            raise ExecutionError('V6_PRIVATE_PROFILE_REJECTED')
        r2 = profile['r2']
        if set(r2) == R2_FIELDS | {'issuer'}:
            if (type(r2['issuer']) is not dict or set(r2['issuer']) != SERVICE_FIELDS
                    or r2['bucket'] != RESULTS_BUCKET):
                raise ExecutionError('V6_PRIVATE_PROFILE_REJECTED')
        elif set(r2) != R2_FIELDS | {'credentials_dir'}:
            raise ExecutionError('V6_PRIVATE_PROFILE_REJECTED')
        self.profile = profile
        self.binding = _binding(_private_object(profile['binding_file']))
        self.binding.__post_init__()
        self.executor_settings = _database(profile['executor_dsn_file'], profile['executor_ca_file'],
                                           expected='quokka_ad_executor_login')
        self.storage_recovery = storage_recovery
        self.worker = self.repository = None
        self.stack = None
        if self.storage_recovery:
            return

        self.route = NativeHTTPRoute(self.binding, profile['image']['scope'],
            profile['image']['http_sha256'], profile['image']['worker_sha256'])
        self.snapshot = _private_object(profile['snapshot_file'], 32768)
        InputSnapshot.model_validate_json(json_bytes(self.snapshot, 32768))
        if snapshot_hash(self.snapshot) != self.binding.snapshot_sha256:
            raise ExecutionError('V6_NATIVE_SOURCE_REQUIRED')
        self.request = _private_object(profile['submission_file'], 16 * 1024 * 1024)
        self.featured_description = approved_featured_description(self.request)
        self.store_intro = approved_store_intro(self.request)
        if (self.request.get('binding') != self.route.input_binding
                or self.request.get('snapshot') != self.snapshot
                or self.request.get('prepared') != prepare_v6_input(self.snapshot, self.request)):
            raise ExecutionError('V6_NATIVE_SOURCE_REQUIRED')
        self.photo_asset = _private_object(profile['photo_asset_file'])
        photo = base64.b64decode(self.request['photo_base64'], validate=True)
        if (not 0 < len(photo) <= 10 * 1024 * 1024
                or hashlib.sha256(photo).hexdigest() != self.binding.source_sha256
                or self.photo_asset.get('id') != str(self.binding.source_asset_id)
                or self.photo_asset.get('store_id') != str(self.binding.store_id)
                or self.photo_asset.get('sha256') != self.binding.source_sha256
                or self.photo_asset.get('byte_length') != len(photo)):
            raise ExecutionError('V6_NATIVE_SOURCE_REQUIRED')
        self.photo = photo
        self.actor = UUID(profile['actor_id'])
        self.limits = ImageLimits(**profile['limits'])
        self.intake = _private_bytes(_path(profile['intake_manifest_file']), 32768)
        check_image_intake_contracts(self.intake, profile['intake_sha256'])
        self.current_settings = _database(profile['current_dsn_file'], profile['current_ca_file'],
                                          expected=profile['current_read_login'])
        if self.current_settings.user == self.executor_settings.user:
            raise ExecutionError('V6_DATABASE_ROLE_REJECTED')
        self.llm_credentials = None
        self._require_image_approval = True
        self._image_operation_guard = None

    async def image_access(self, binding, purpose, remaining):
        if binding != self.binding or purpose not in ('readyz', 'submit', 'reconcile', 'asset'):
            raise ExecutionError('IMAGE_SCOPE_MISMATCH')
        credential = await _service_credential(self.profile['image'])
        if self._image_operation_guard is not None and not self._image_operation_guard(purpose):
            raise ExecutionError('BINDING_PERMIT_REQUIRED')
        return ImageAccess(self.binding.store_id, self.route.scope, credential)

    def approval(self):
        value = _private_object(self.profile['approval_file'])
        expected = {'store_id': str(self.binding.store_id), 'image_job_id': str(self.binding.image_job_id),
            'scope': self.route.scope, 'runtime_sha256': self.route.runtime_sha256,
            'photo_sha256': self.binding.source_sha256,
            'owner_sha256': image_json_sha256(self.request['job'])}
        try:
            expiry = datetime.fromisoformat(value['expires_at'])
            if (any(value.get(k) != v for k, v in expected.items())
                    or value.get('allow_purchased_credits') is not True
                    or expiry.tzinfo is None or expiry <= datetime.now(timezone.utc)):
                raise ValueError()
        except Exception:
            raise ExecutionError('V6_IMAGE_APPROVAL_REQUIRED') from None
        return value

    async def _open_storage(self, stack):
        r2 = self.profile['r2']
        if 'issuer' in r2:
            issuer = await stack.enter_async_context(_service(r2['issuer'], timeout=5,
                max_request_bytes=4096, max_response_bytes=16384))

            async def issuer_bearer():
                return await _service_credential(r2['issuer'])

            credentials = R2JobCredentials(issuer, issuer_bearer, self.repository,
                self.binding, r2['endpoint'], r2['bucket'])
        else:
            async def credentials(key, remaining):
                prefix = (f'stores/{self.binding.store_id}/ad-jobs/{self.binding.job_id}/'
                          f'revisions/{self.binding.revision}/')
                if not key.startswith(prefix):
                    raise ExecutionError('INVALID_STORAGE_CREDENTIALS')
                name = hashlib.sha256(key.encode()).hexdigest() + '.json'
                value = await asyncio.to_thread(_private_object,
                    str(Path(_path(r2['credentials_dir'])) / name), 32768)
                return WriteCredentials(value['object_key'], value['access_key_id'],
                    value['secret_access_key'], value['session_token'], datetime.fromisoformat(value['expires_at']))

        return await stack.enter_async_context(R2PrivateStore(
            r2['endpoint'], r2['bucket'], credentials, max_bytes=32 * 1024 * 1024))

    async def __aenter__(self):
        stack = AsyncExitStack()
        self.stack = stack
        try:
            executor = await open_database(self.executor_settings)
            stack.push_async_callback(close_database, executor, self.executor_settings.connect_timeout)
            self.repository = V6ExecutionRepository(executor, db_timeout=10, target_binding=self.binding)
            if self.storage_recovery:
                self.storage = await self._open_storage(stack)
                self.worker = ExecutionWorker(self.repository, None, self.storage)
                return self

            current_pool = await open_database(self.current_settings)
            stack.push_async_callback(close_database, current_pool, self.current_settings.connect_timeout)
            await audit_current_reader(current_pool, self.profile['current_read_login'])
            self.current = SQLCurrentInputReader(
                current_pool, self.binding, self.snapshot,
                featured_description=self.featured_description, store_intro=self.store_intro)
            self.llm = await stack.enter_async_context(_service(self.profile['llm'], timeout=240))
            self.image = await stack.enter_async_context(_service(self.profile['image'], timeout=30))

            async def llm_credentials(stage, remaining):
                if stage not in ('brief', 'post'):
                    raise ExecutionError('LLM_AUTH_REJECTED')
                return await _service_credential(self.profile['llm'])

            async def image_credentials(binding, purpose, remaining):
                return await self.image_access(binding, purpose, remaining)

            self.storage = await self._open_storage(stack)

            async def source_reader(binding, *, purpose, remaining):
                if binding != self.binding or purpose not in ('read', 'generate'):
                    raise ExecutionError('SOURCE_BINDING_REJECTED')
                if purpose == 'generate' and self._require_image_approval:
                    self.approval()
                async with self.repository.transaction() as connection:
                    row = await connection.fetchrow(
                        'SELECT j.input_snapshot,j.created_by,j.state FROM public.ad_jobs j '
                        'JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by '
                        'JOIN public.stores s ON s.id=j.store_id '
                        'WHERE j.id=$1 AND j.store_id=$2 AND m.revoked_at IS NULL AND s.deleted_at IS NULL',
                        binding.job_id, binding.store_id)
                if (row is None or row['created_by'] != self.actor
                        or json.loads(row['input_snapshot']) != self.snapshot
                        or row['state'] not in ('accepted', 'processing')):
                    raise ExecutionError('SOURCE_BINDING_REJECTED')
                return PreparedExecution(dict(id=str(binding.job_id),store_id=str(binding.store_id),
                    input_snapshot=deepcopy(self.snapshot)), deepcopy(self.photo_asset), self.photo,
                    True, submission=deepcopy(self.request), expected_attempts={'sns': 1, 'landing': 1})

            async def saved_brief(binding, remaining):
                if binding != self.binding:
                    raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
                async with self.repository.transaction() as connection:
                    row = await connection.fetchrow(
                        'SELECT l.operation_id,l.record,l.response_body,w.prepared_input,w.brief_response '
                        'FROM ad_execution.llm_stage_results l JOIN ad_execution.workflows w '
                        'USING(job_id,revision) WHERE l.job_id=$1 AND l.revision=$2 AND l.stage=\'brief\' '
                        'AND w.image_job_id=$3', binding.job_id, binding.revision, binding.image_job_id)
                if row is None:
                    raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
                prepared = json.loads(row['prepared_input'])
                if prepared.get('_backend_llm_format') != 'v6z6':
                    raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
                result = decode_result(StageLease(binding, 'brief', row['operation_id'],
                    row['operation_id'], datetime.now(timezone.utc)+timedelta(seconds=10),
                    prepared['request'], json.loads(row['brief_response'])), 'brief',
                    json.loads(row['brief_response']), json.loads(row['record']),
                    body=bytes(row['response_body']))
                if result.held:
                    raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
                approval = self.approval()
                approved_brief = approval.get('brief_body_sha256', approval.get('brief_sha256'))
                if approved_brief != hashlib.sha256(result.body).hexdigest():
                    raise ExecutionError('V6_NATIVE_BRIEF_REQUIRED')
                return result

            async def business_projection(binding, current, remaining):
                if binding != self.binding:
                    raise ExecutionError('V6_BUSINESS_INPUT_MISMATCH')
                return project_business(current)

            self.source = source_reader
            self.llm_credentials = llm_credentials
            self.image_credentials = image_credentials
            self.worker = await assemble_native_worker(self.repository, self.llm, llm_credentials,
                self.image, self.route, image_credentials, source_reader, self.current,
                business_projection, saved_brief, self.storage, limits=self.limits,
                remaining=10, intake_manifest=self.intake,
                intake_sha256=self.profile['intake_sha256'], image_approved=True)
            return self
        except BaseException:
            await stack.aclose()
            raise

    async def __aexit__(self, exc_type, exc, tb):
        await self.stack.__aexit__(exc_type, exc, tb)

    async def preflight_brief(self):
        """No admission or model POST: verify DB/input/business/LLM without Image readyz or cost approval."""
        previous = self._require_image_approval
        self._require_image_approval = False
        try:
            guarded = V6SourceResolver(self.binding, self.source, self.current, self.limits)
            await guarded(self.binding, purpose='generate', remaining=10)
            current = await self.current(self.binding, purpose='generate', remaining=10)
            checked_business(self.request, current, project_business(current))
            await check_llm_contracts(self.llm, 10)
            if self.llm_credentials is not None:
                await self.llm_credentials('brief', 10)
            return 'ready_brief'
        finally:
            self._require_image_approval = previous

    async def preflight(self):
        """No admission or model POST: verify input and closed Image readyz."""
        self.approval()
        guarded = V6SourceResolver(self.binding, self.source, self.current, self.limits)
        await guarded(self.binding, purpose='generate', remaining=10)
        current = await self.current(self.binding, purpose='generate', remaining=10)
        checked_business(self.request, current, project_business(current))
        await check_llm_contracts(self.llm, 10)
        value = await self.image.request('GET', f'/stores/{self.route.scope}/readyz',
            remaining=10, credential=(await self.image_credentials(self.binding, 'readyz', 10)).credential,
            pin_headers={'X-Image-Store-Id': str(self.binding.store_id),
                'X-Image-Engine-Version': self.binding.engine.version,
                'X-Image-Engine-Sha256': self.binding.engine.package_sha256,
                'X-Image-Execution-Mode': 'personal-live'},
            runtime_headers={'x-image-runtime-revision': RUNTIME,
                'x-image-runtime-sha256': self.route.runtime_sha256},
            send_runtime_headers=True, require_no_store=True, limit=4096)
        if (type(value) is not dict or value.get('status') != 'ready'
                or value.get('mode') != 'personal-live'
                or value.get('engine_version') != self.binding.engine.version
                or value.get('runtime') != RUNTIME
                or value.get('runtime_sha256') != self.route.runtime_sha256
                or type(value.get('generation_ready')) is not bool
                or value.get('launcher_ready') is not True
                or value.get('simulated_transport') is not False
                or value.get('new_generation_admission') is not False):
            raise ExecutionError('IMAGE_NOT_READY')
        return 'ready_closed'

    async def _register(self, *, allow_register=False, brief_only=False):
        if allow_register is not True or type(self.profile['registration']) is not dict:
            raise ExecutionError('V6_REGISTER_NOT_APPROVED')
        if brief_only:
            await self.preflight_brief()
        else:
            await self.preflight()
        registration = self.profile['registration']
        if set(registration) != {'budgets', 'plan', 'request_key'}:
            raise ExecutionError('V6_REGISTER_NOT_APPROVED')
        budgets = Budgets(**registration['budgets'])
        plan = WorkflowPlan(self.binding.engine, **registration['plan'])
        if budgets.max_attempts != 1:
            raise ExecutionError('V6_REGISTER_NOT_APPROVED')
        revision = await self.repository.enqueue(self.binding.store_id, self.binding.job_id,
            self.binding.source_asset_id, self.binding.source_sha256, budgets,
            UUID(registration['request_key']), plan=plan, image_job_id=self.binding.image_job_id,
            featured_description=self.featured_description, store_intro=self.store_intro)
        if revision != self.binding.revision:
            raise ExecutionError('V6_REGISTER_BINDING_REJECTED')
        row = await self.repository.workflow_status(self.binding.job_id, revision)
        if row is None or revision_binding(row) != self.binding:
            raise ExecutionError('V6_REGISTER_BINDING_REJECTED')
        return 'registered_brief' if brief_only else 'registered'

    async def operate(self, operation, *, dispatch_id=None, allow_register=False):
        if self.worker is None or self.repository is None:
            raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
        if self.storage_recovery:
            if operation != 'reconcile-storage' or type(dispatch_id) is not UUID or allow_register:
                raise ExecutionError('V6_NATIVE_OPERATION_REJECTED')
            if not await self.worker.reconcile(dispatch_id, storage_only=True):
                raise ExecutionError('STORAGE_RECOVERY_NOT_COMPLETED')
            return 'reconciled_storage'
        if dispatch_id is not None and operation != 'reconcile-channel':
            raise ExecutionError('V6_NATIVE_OPERATION_REJECTED')
        if operation == 'preflight-brief':
            return await self.preflight_brief()
        if operation == 'register-brief':
            return await self._register(allow_register=allow_register, brief_only=True)
        if operation == 'advance-brief':
            previous = self._require_image_approval
            self._require_image_approval = False
            try:
                return 'advanced_brief' if await self.worker.run_brief_once() else 'idle'
            finally:
                self._require_image_approval = previous
        if operation == 'preflight':
            return await self.preflight()
        if operation == 'register':
            return await self._register(allow_register=allow_register, brief_only=False)
        self.approval()
        if operation == 'advance':
            # One run_once call advances at most one stage/dispatch.
            return 'advanced_one_step' if await self.worker.run_once() else 'idle'
        if operation == 'reconcile-image':
            await self.worker.reconcile_image(self.binding.job_id, self.binding.revision)
            return 'reconciled_image'
        if operation == 'reconcile-channel' and type(dispatch_id) is UUID:
            await self.worker.reconcile(dispatch_id)
            return 'reconciled_channel'
        raise ExecutionError('V6_NATIVE_OPERATION_REJECTED')


def create_runtime(*, storage_recovery=False):
    path = os.environ.get('QUOKKA_V6Z6_NATIVE_PROFILE')
    if not path:
        raise ExecutionError('V6_PRIVATE_PROFILE_REJECTED')
    return NativeRuntime(path, storage_recovery=storage_recovery)
