"""Private, durable Archive inputs. No HTTP submission, generation or R2 writes.

Only a trusted registration process receives a registrar pool. A resolver pool
cannot register inputs. Blob readers and Image-owned decoders are mandatory.
"""
import asyncio
import base64
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import stat
from types import MappingProxyType
from uuid import UUID

from app.schemas.ad_jobs import InputSnapshot
from app.services.ad_execution import Binding, RevisionBinding, EnginePin, ExecutionError, digest, snapshot_hash
from app.services.execution_producer import PreparedExecution
from app.services.service_http import budget, json_bytes


def checked_uuid(value):
    if not isinstance(value, UUID):
        raise ExecutionError('ARCHIVE_INPUT_REJECTED')
    return value


class PrivateJPEGFiles:
    """Read-only server-owned fixture directory, named <opaque UUID>.jpg.

    The directory must not be writable by clients. Nothing is copied, uploaded
    or exposed publicly, and original filenames never come from request input.
    """
    def __init__(self, root):
        configured=Path(root)
        if configured.is_symlink():
            raise ValueError('A private ordinary directory is required.')
        self.root=configured.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError('A private ordinary directory is required.')

    def _read(self, blob_id):
        path=self.root/(str(blob_id)+'.jpg')
        if path.resolve(strict=True).parent!=self.root:
            raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
        before=path.stat(follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode) or not 0<before.st_size<=10*1024*1024:
            raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
        descriptor=os.open(path,os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0))
        with os.fdopen(descriptor,'rb') as stream:
            opened=os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode)
                    or (opened.st_dev,opened.st_ino)!=(before.st_dev,before.st_ino)):
                raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
            body=stream.read(10*1024*1024+1)
            after=os.fstat(stream.fileno())
            if (len(body)!=opened.st_size or len(body)>10*1024*1024
                    or (after.st_size,after.st_mtime_ns)!=(opened.st_size,opened.st_mtime_ns)):
                raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
            return body

    async def __call__(self, blob_id, *, remaining):
        checked_uuid(blob_id)
        async with asyncio.timeout(budget(remaining)):
            try:
                return await asyncio.to_thread(self._read,blob_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                raise ExecutionError('ARCHIVE_SOURCE_REJECTED') from None


@dataclass(frozen=True, repr=False)
class FixtureFacts:
    """Explicit release-reviewed mapping, not an inferred Image wire schema."""
    product: str
    price: int
    start_at: datetime
    end_at: datetime
    place: str

    def check_job(self, job):
        """Consume only the reviewed X-024 release facts, not its full schema.

        Unsupported dates/prices/time ranges fail instead of being guessed.
        This fixture uses one Korean local calendar day; overnight is not inferred.
        """
        business=job['business']
        if type(job['year']) is not int:
            raise ExecutionError('ARCHIVE_FIXTURE_MISMATCH')
        date=re.fullmatch(r'(\d{1,2})월 (\d{1,2})일\(([월화수목금토일])\)',business['date'])
        hours=re.fullmatch(r'(\d{2}):(\d{2})[–-](\d{2}):(\d{2})',business['time'])
        price=re.fullmatch(r'(0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)원',business['price'])
        if not date or not hours or not price:
            raise ExecutionError('ARCHIVE_FIXTURE_MISMATCH')
        month,day=int(date[1]),int(date[2])
        zone=timezone(timedelta(hours=9))
        start=datetime(job['year'],month,day,int(hours[1]),int(hours[2]),tzinfo=zone)
        end=datetime(job['year'],month,day,int(hours[3]),int(hours[4]),tzinfo=zone)
        if (date[3]!='월화수목금토일'[start.weekday()]
                or end<=start or (job['product'],int(price[1].replace(',','')),start,end,business['place'])
                != (self.product,self.price,self.start_at,self.end_at,self.place)):
            raise ExecutionError('ARCHIVE_FIXTURE_MISMATCH')

    def check(self, snapshot):
        value = InputSnapshot.model_validate_json(json_bytes(snapshot, 32768))
        menu = next(m for m in value.menus if m.id == value.featured_menu_id)
        if (type(self.price) is not int or self.price < 0
                or not self.product or not self.place
                or self.start_at.tzinfo is None or self.end_at.tzinfo is None
                or self.end_at <= self.start_at
                or len(value.menus) != 1 or menu.is_sold_out
                or (menu.name, menu.price, value.session.start_at,
                    value.session.end_at, value.session.place_name) !=
                   (self.product, self.price, self.start_at, self.end_at, self.place)):
            raise ExecutionError('ARCHIVE_FIXTURE_MISMATCH')


@dataclass(frozen=True, repr=False)
class ApprovedFixture:
    """Server-pinned release bytes; creation is not a release approval workflow.

    The trusted caller must obtain the expected hashes and reviewed facts from
    the authenticated release. No user-supplied hash establishes approval.
    """
    release_id: UUID
    request_bytes: bytes
    request_sha256: str
    source_sha256: str
    facts: FixtureFacts

    def job(self):
        digest(self.request_sha256)
        digest(self.source_sha256)
        checked_uuid(self.release_id)
        if (type(self.request_bytes) is not bytes
                or not 0 < len(self.request_bytes) <= 16 * 1024 * 1024
                or hashlib.sha256(self.request_bytes).hexdigest() != self.request_sha256):
            raise ExecutionError('ARCHIVE_FIXTURE_MISMATCH')
        def unique(pairs):
            result = {}
            for k, v in pairs:
                if k in result:
                    raise ValueError()
                result[k] = v
            return result
        data = json.loads(self.request_bytes, object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if (set(data) != {'job', 'photo_base64', 'photo_sha256'}
                or data['photo_sha256'] != self.source_sha256
                or type(data['job']) is not dict
                or type(data['job'].get('design_brief')) is not dict
                or type(data['photo_base64']) is not str
                or hashlib.sha256(base64.b64decode(data['photo_base64'], validate=True)).hexdigest()
                   != self.source_sha256):
            raise ExecutionError('ARCHIVE_FIXTURE_MISMATCH')
        self.facts.check_job(data['job'])
        return data['job']


async def audit(connection, *, registrar, readonly):
    """Fail closed on elevated, inherited, owned or unexpected SQL privileges."""
    from app.security.store_access import CONTEXT_SQL, METADATA_SQL
    group = 'quokka_archive_registrar' if registrar else 'quokka_archive_reader'
    identity = await connection.fetchrow(CONTEXT_SQL)
    roles = json.loads(identity['roles'])
    if (identity['current_role'] != group + '_login'
            or identity['session_role'] != group + '_login' or not identity['row_security']
            or identity['read_only'] != readonly
            or {r['rolname'] for r in roles} != {group, group + '_login'} or len(roles) != 2
            or any(any(r[k] for k in ('rolsuper', 'rolbypassrls', 'rolcreatedb',
                       'rolcreaterole', 'rolreplication'))
                   or r['rolcanlogin'] != r['rolname'].endswith('_login') for r in roles)):
        raise ExecutionError('ARCHIVE_SOURCE_UNAVAILABLE')
    metadata = await connection.fetchrow(METADATA_SQL)
    expected = {('public', 'ad_jobs'): {'id', 'store_id', 'created_by', 'input_snapshot'},
                ('public', 'store_memberships'): {'store_id', 'user_id', 'revoked_at'},
                ('public', 'stores'): {'id', 'deleted_at'},
                ('archive_source', 'assets'): set(ASSET_COLUMNS.split(',')),
                ('archive_source', 'bindings'): set(BINDING_COLUMNS.split(','))}
    found = set()
    if metadata['schema_create'] or metadata['owns_objects']:
        raise ExecutionError('ARCHIVE_SOURCE_UNAVAILABLE')
    columns, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    if len(columns) > 10000 or len(tables) > 10000:
        raise ExecutionError('ARCHIVE_SOURCE_UNAVAILABLE')
    for c in columns:
        key, col = (c['schema_name'], c['table_name']), c['column_name']
        select = col in expected.get(key, ())
        insert = registrar and key[0] == 'archive_source' and select
        update = registrar and key[0] == 'archive_source' and col == 'revoked_at'
        if (c['can_select'] != select or c['can_insert'] != insert
                or c['can_update'] != update or c['can_reference']):
            raise ExecutionError('ARCHIVE_SOURCE_UNAVAILABLE')
        if select:
            found.add((*key, col))
    if found != {(*key, col) for key, cols in expected.items() for col in cols}:
        raise ExecutionError('ARCHIVE_SOURCE_UNAVAILABLE')
    for t in tables:
        if t['table_select'] or t['can_write'] or ((t['schema_name'], t['table_name']) in expected
                and (t['relkind'] != 'r' or not t['relrowsecurity'] or not t['relforcerowsecurity'])):
            raise ExecutionError('ARCHIVE_SOURCE_UNAVAILABLE')


ASSET_COLUMNS = 'id,store_id,registered_by,blob_id,sha256,byte_length,width,height,release_id,revoked_at'
BINDING_COLUMNS = ('job_id,store_id,revision,asset_id,actor_id,image_job_id,image_revision,'
                   'engine_version,engine_sha256,handler_id,release_id,request_sha256,'
                   'snapshot_sha256,submission_sha256,fixture_job,fixture_facts,revoked_at')


class ArchiveSources:
    """Source reads recheck current authority before and after private blob I/O."""
    def __init__(self, pool, *, read_blob, verify_bytes, approved_engines, registrar=False):
        if not callable(read_blob) or not callable(verify_bytes) or type(registrar) is not bool:
            raise ValueError('Explicit private blob reader and decoder are required.')
        self.pool, self.read_blob, self.verify_bytes = pool, read_blob, verify_bytes
        self.registrar = registrar
        # Independent server approval, never inferred from register(engine=...).
        if (type(approved_engines) is not dict or not approved_engines
                or any(not isinstance(k,UUID) or type(v) is not EnginePin for k,v in approved_engines.items())):
            raise ValueError('An explicit server-owned store engine approval map is required.')
        self.approved_engines=MappingProxyType(dict(approved_engines))

    def _require_engine(self, store_id, engine):
        if type(engine) is not EnginePin or self.approved_engines.get(store_id)!=engine:
            raise ExecutionError('ARCHIVE_ENGINE_NOT_APPROVED')

    @asynccontextmanager
    async def transaction(self, actor, *, write=False):
        checked_uuid(actor)
        if write and not self.registrar:
            raise ExecutionError('ARCHIVE_REGISTRATION_FORBIDDEN')
        async with self.pool.acquire() as c:
            async with c.transaction(readonly=not write):
                if write:
                    await c.execute('SET TRANSACTION READ WRITE')
                await audit(c, registrar=self.registrar, readonly=not write)
                await c.fetchval("SELECT set_config('quokka.user_id',$1,true)", str(actor))
                yield c

    async def _decode(self, asset, body):
        if (type(body) is not bytes or not 0 < len(body) <= 10 * 1024 * 1024
                or len(body) != asset['byte_length'] or not body.startswith(b'\xff\xd8\xff')
                or hashlib.sha256(body).hexdigest() != asset['sha256']):
            raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
        # Image-owned decoder must verify complete JPEG, MIME, dimensions and SHA.
        result = self.verify_bytes({**dict(asset), 'content_type': 'image/jpeg'}, body,
                                   content_type='image/jpeg', content_length=len(body))
        if inspect.isawaitable(result):
            if inspect.iscoroutine(result):
                result.close()
            raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
        if result is False:
            raise ExecutionError('ARCHIVE_SOURCE_REJECTED')

    async def register(self, actor, *, job_id, asset_id, blob_id, image_job_id,
                       handler_id, engine, fixture, byte_length, width, height, remaining):
        """Atomic asset+binding registration; never creates jobs or memberships."""
        async with asyncio.timeout(budget(remaining)):
            try:
                for x in (actor, job_id, asset_id, blob_id, image_job_id, handler_id):
                    checked_uuid(x)
                if type(engine) is not EnginePin or type(fixture) is not ApprovedFixture:
                    raise ValueError()
                if (any(type(x) is not int or x <= 0 for x in (byte_length, width, height))
                        or byte_length > 10 * 1024 * 1024 or width * height > 40_000_000):
                    raise ValueError()
                job = fixture.job()
                async with self.transaction(actor) as c:
                    permitted = await c.fetchrow('SELECT id,store_id,created_by,input_snapshot '
                                                'FROM public.ad_jobs WHERE id=$1',job_id)
                    if permitted is None or permitted['created_by'] != actor:
                        raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
                    self._require_engine(permitted['store_id'],engine)
                    fixture.facts.check(json.loads(permitted['input_snapshot']))
                asset = dict(id=asset_id, blob_id=blob_id, sha256=fixture.source_sha256,
                             byte_length=byte_length, width=width, height=height)
                body = await self.read_blob(blob_id, remaining=remaining)
                await self._decode(asset, body)
                async with self.transaction(actor, write=True) as c:
                    # Serialize the same registration before testing its multiple
                    # unique keys; unrelated jobs do not share a global lock.
                    await c.execute("SELECT pg_advisory_xact_lock(hashtextextended($1,0))",
                                    'archive-source:job:'+str(job_id))
                    row = await c.fetchrow('SELECT id,store_id,created_by,input_snapshot '
                                          'FROM public.ad_jobs WHERE id=$1', job_id)
                    if row is None or row['created_by'] != actor:
                        raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
                    self._require_engine(row['store_id'],engine)
                    snapshot = json.loads(row['input_snapshot'])
                    fixture.facts.check(snapshot)
                    submission = dict(job=job, photo_base64=base64.b64encode(body).decode(),
                                      photo_sha256=asset['sha256'])
                    subsha = hashlib.sha256(json_bytes(submission, 16 * 1024 * 1024,
                                                       sort_keys=True)).hexdigest()
                    facts = asdict(fixture.facts)
                    facts.update(start_at=fixture.facts.start_at.isoformat(),
                                 end_at=fixture.facts.end_at.isoformat())
                    # ON CONFLICT only waits; immutable values are then compared.
                    await c.execute('INSERT INTO archive_source.assets (' + ASSET_COLUMNS + ') '
                        'VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,NULL) ON CONFLICT(id) DO NOTHING',
                        asset_id, row['store_id'], actor, blob_id, asset['sha256'],
                        byte_length, width, height, fixture.release_id)
                    existing = await c.fetchrow('SELECT ' + ASSET_COLUMNS +
                                               ' FROM archive_source.assets WHERE id=$1', asset_id)
                    target = (asset_id,row['store_id'],actor,blob_id,asset['sha256'],
                              byte_length,width,height,fixture.release_id,None)
                    if existing is None or tuple(existing.values()) != target:
                        raise ExecutionError('ARCHIVE_REGISTRATION_CONFLICT')
                    args = (job_id,row['store_id'],1,asset_id,actor,image_job_id,1,
                            engine.version,engine.package_sha256,handler_id,fixture.release_id,
                            fixture.request_sha256,snapshot_hash(snapshot),subsha,
                            json.dumps(job,ensure_ascii=False,allow_nan=False),
                            json.dumps(facts,ensure_ascii=False,allow_nan=False))
                    await c.execute('INSERT INTO archive_source.bindings (' + BINDING_COLUMNS +
                        ') VALUES('+','.join('$'+str(i) for i in range(1,17))+',NULL) '
                        'ON CONFLICT(job_id,revision) DO NOTHING', *args)
                    saved = await c.fetchrow('SELECT '+BINDING_COLUMNS+
                        ' FROM archive_source.bindings WHERE job_id=$1 AND revision=1',job_id)
                    if saved is None:
                        raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
                    actual = list(saved.values())[:-1]
                    expected = list(args)
                    for i in (14,15):
                        actual[i],expected[i] = json.loads(actual[i]),json.loads(expected[i])
                    if actual != expected or saved['revoked_at'] is not None:
                        raise ExecutionError('ARCHIVE_REGISTRATION_CONFLICT')
                return dict(job_id=job_id,asset_id=asset_id,image_job_id=image_job_id,
                            snapshot_sha256=snapshot_hash(snapshot),submission_sha256=subsha)
            except ExecutionError:
                raise
            except asyncio.CancelledError:
                raise
            except Exception:
                raise ExecutionError('ARCHIVE_REGISTRATION_REJECTED') from None

    async def revoke(self, actor, asset_id):
        """Tombstone only; neither remote file deletion nor membership grants."""
        checked_uuid(asset_id)
        async with self.transaction(actor,write=True) as c:
            row=await c.fetchrow('UPDATE archive_source.assets SET revoked_at=CURRENT_TIMESTAMP '
                'WHERE id=$1 AND revoked_at IS NULL RETURNING id',asset_id)
            if row is None:
                raise ExecutionError('ARCHIVE_SOURCE_REJECTED')

    async def _row(self, actor, binding):
        if type(binding) not in (Binding,RevisionBinding):
            raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
        binding.__post_init__()
        if type(binding) is Binding and binding.attempt!=1:
            raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
        async with self.transaction(actor) as c:
            row = await c.fetchrow('SELECT b.*, a.blob_id,a.sha256,a.byte_length,a.width,a.height,'
                'j.input_snapshot FROM archive_source.bindings b JOIN archive_source.assets a '
                'ON (a.id,a.store_id)=(b.asset_id,b.store_id) JOIN public.ad_jobs j '
                'ON (j.id,j.store_id)=(b.job_id,b.store_id) WHERE b.job_id=$1 AND b.revision=$2 '
                'AND b.revoked_at IS NULL AND a.revoked_at IS NULL', binding.job_id,binding.revision)
            if row is None:
                raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
            self._require_engine(row['store_id'],EnginePin(row['engine_version'],row['engine_sha256']))
            expected=(binding.store_id,binding.source_asset_id,binding.source_sha256,
                      binding.snapshot_sha256,binding.image_job_id,binding.image_revision,
                      binding.engine.version,binding.engine.package_sha256)
            if tuple(row[k] for k in ('store_id','asset_id','sha256','snapshot_sha256',
                    'image_job_id','image_revision','engine_version','engine_sha256')) != expected:
                raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
            return dict(row)

    async def preflight(self, actor, binding, *, remaining):
        """Return private handoff data only; no print, network or file export."""
        async with asyncio.timeout(budget(remaining)):
            prepared=await self.resolver(actor)(binding,purpose='read',remaining=remaining)
            row=await self._row(actor,binding)
            return dict(record=prepared.record,photo_asset=prepared.photo_asset,
                validated_brief=prepared.validated_brief,image_job_id=str(row['image_job_id']),
                handler_id=str(row['handler_id']),release_id=str(row['release_id']),
                request_sha256=row['request_sha256'],submission_sha256=row['submission_sha256'],
                mode='archive',fixture_schema_only=True,brief_applied=False,
                publish_eligible=False,generation_calls=0)

    async def authorized_submission(self, actor, binding, *, handler_id, authorize, remaining):
        """Explicit approved handoff only; not a one-shot dispatch claim or POST.

        authorize is a trusted async approval check. The caller still needs its
        separate durable single-dispatch authority before actually submitting.
        """
        checked_uuid(handler_id)
        if not callable(authorize):
            raise ExecutionError('ARCHIVE_SUBMISSION_NOT_AUTHORIZED')
        async with asyncio.timeout(budget(remaining)):
            prepared=await self.resolver(actor)(binding,purpose='read',remaining=remaining)
            row=await self._row(actor,binding)
            if row['handler_id']!=handler_id:
                raise ExecutionError('ARCHIVE_SUBMISSION_NOT_AUTHORIZED')
            try:
                approved=await authorize(actor,handler_id,binding,row['submission_sha256'],remaining=remaining)
            except asyncio.CancelledError:
                raise
            except Exception:
                raise ExecutionError('ARCHIVE_SUBMISSION_NOT_AUTHORIZED') from None
            if approved is not True:
                raise ExecutionError('ARCHIVE_SUBMISSION_NOT_AUTHORIZED')
            latest=await self._row(actor,binding)
            if latest!=row or prepared.submission_sha256!=row['submission_sha256']:
                raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
            return dict(submission=deepcopy(prepared.submission),submission_sha256=row['submission_sha256'],
                        image_job_id=str(row['image_job_id']),handler_id=str(handler_id),mode='archive')

    def resolver(self, actor):
        """Bind a verified actor at assembly; never infer actor from request data."""
        checked_uuid(actor)
        async def resolve(binding, *, purpose, remaining):
            if purpose != 'read':
                raise ExecutionError('ARCHIVE_EXECUTION_DISABLED')
            async with asyncio.timeout(budget(remaining)):
                try:
                    row = await self._row(actor,binding)
                    body = await self.read_blob(row['blob_id'],remaining=remaining)
                    await self._decode(row,body)
                    if await self._row(actor,binding) != row:
                        raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
                    snapshot=json.loads(row['input_snapshot'])
                    if snapshot_hash(snapshot)!=row['snapshot_sha256']:
                        raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
                    facts=json.loads(row['fixture_facts'])
                    facts.update(start_at=datetime.fromisoformat(facts['start_at']),
                                 end_at=datetime.fromisoformat(facts['end_at']))
                    FixtureFacts(**facts).check(snapshot)
                    job=json.loads(row['fixture_job'])
                    submission=dict(job=job,photo_base64=base64.b64encode(body).decode(),
                                    photo_sha256=row['sha256'])
                    if hashlib.sha256(json_bytes(submission,16*1024*1024,sort_keys=True)).hexdigest()!=row['submission_sha256']:
                        raise ExecutionError('ARCHIVE_SOURCE_REJECTED')
                    return PreparedExecution(
                        record=dict(id=str(row['job_id']),store_id=str(row['store_id']),input_snapshot=snapshot),
                        photo_asset=dict(id=str(row['asset_id']),store_id=str(row['store_id']),
                            content_type='image/jpeg',sha256=row['sha256'],byte_length=row['byte_length'],
                            width=row['width'],height=row['height']),photo_bytes=body,can_generate=False,
                        submission=deepcopy(submission),submission_sha256=row['submission_sha256'],
                        validated_brief=dict(content=deepcopy(job['design_brief']),issues=[],
                            source_sha256=row['sha256'],input_snapshot_sha256=row['snapshot_sha256']),
                        expected_attempts={'sns':1,'landing':1})
                except ExecutionError:
                    raise
                except asyncio.CancelledError:
                    raise
                except Exception:
                    raise ExecutionError('ARCHIVE_SOURCE_REJECTED') from None
        return resolve
