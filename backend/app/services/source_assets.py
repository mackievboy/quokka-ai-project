"""Pending -> authenticated R2 verification -> completed, with immutable sources.

No HTTP route, background generation, credential issuer or cleanup is activated.
The storage dependency must use trusted per-object temporary credentials.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from uuid import UUID, uuid4

from app.schemas.ad_jobs import JobView,idempotency_key
from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.ad_execution import ExecutionError,prepare_input
from app.services.source_jpeg import InspectedJPEG


ASSET_COLUMNS = ('id,store_id,created_by,idempotency_key,object_key,content_type,byte_length,'
    'sha256,width,height,reservation_expires_at,stored_at,state,revoked_at,created_at,updated_at')


def original_key(store_id, asset_id):
    if not isinstance(store_id,UUID) or not isinstance(asset_id,UUID):
        raise OwnerUnavailable()
    return f'stores/{store_id}/sources/{asset_id}.jpg'


@dataclass(frozen=True, repr=False)
class CompletedJobSource:
    store_id: UUID
    job_id: UUID
    source_asset_id: UUID
    source_sha256: str
    content_type: str
    byte_length: int
    width: int
    height: int
    object_key: str
    store_intro: str | None
    featured_description: str | None


def prepare_job_input(job,source):
    """Worker boundary: use exact saved owner facts, never reconstruct or trim.

    The automatic-worker owner must pass this same prepared input to workflow
    registration and its LLM/Image bridge. This does not execute a stage or grant
    an Image permit, and does not alter legacy native private-profile wiring.
    """
    if (type(job) is not JobView or type(source) is not CompletedJobSource
            or job.id!=str(source.job_id) or job.store_id!=str(source.store_id)):
        raise ExecutionError('SOURCE_BINDING_REJECTED')
    return prepare_input(job.input_snapshot.model_dump(mode='json'),
        store_intro=source.store_intro,featured_description=source.featured_description)


class JobSourceReader:
    """Use only SourceReaderDatabase and its separate read-only credential."""
    def __init__(self, database):
        from app.core.management_database import SourceReaderDatabase
        if type(database) is not SourceReaderDatabase:
            raise ValueError('The limited source reader database is required.')
        self.database = database

    async def resolve_job_source(self, store_id, job_id):
        if not isinstance(store_id,UUID) or not isinstance(job_id,UUID):
            raise OwnerError('JOB_SOURCE_NOT_READY')
        async with self.database.transaction(store_id=store_id, job_id=job_id) as connection:
            row = await connection.fetchrow('SELECT a.id,a.object_key,a.content_type,a.byte_length,a.sha256,a.width,a.height,b.store_intro,b.featured_description '
                'FROM public.owner_ad_job_sources b JOIN public.owner_source_assets a '
                'ON a.id=b.source_asset_id AND a.store_id=b.store_id '
                "WHERE b.store_id=$1 AND b.job_id=$2 AND a.state='completed' AND a.revoked_at IS NULL",
                store_id,job_id)
            if row is None:
                raise OwnerError('JOB_SOURCE_NOT_READY')
            if row['object_key'] != original_key(store_id,row['id']):
                raise OwnerUnavailable()
            return CompletedJobSource(store_id,job_id,row['id'],row['sha256'],row['content_type'],
                row['byte_length'],row['width'],row['height'],row['object_key'],row['store_intro'],row['featured_description'])


class SourceAssetRepository:
    def __init__(self, database, *, clock=None):
        from app.core.management_database import ManagementDatabase
        if type(database) is not ManagementDatabase:
            raise ValueError('The limited management database is required.')
        self.database = database
        self.clock = clock or (lambda:datetime.now(timezone.utc))

    async def require_store(self, connection, store_id):
        if await connection.fetchval('SELECT id FROM public.stores WHERE id=$1 AND deleted_at IS NULL',store_id) is None:
            raise OwnerError('STORE_NOT_FOUND')

    async def reserve(self, actor, store_id, key, photo, *, expires_at):
        idempotency_key(key)
        if (type(photo) is not InspectedJPEG or type(photo.body) is not bytes
                or hashlib.sha256(photo.body).hexdigest()!=photo.sha256 or len(photo.body)!=photo.byte_length
                or photo.content_type!='image/jpeg' or not isinstance(expires_at,datetime)
                or expires_at.utcoffset() is None):
            raise OwnerError('INVALID_SOURCE_ASSET')
        async with self.database.transaction(actor,write=True) as connection:
            await self.require_store(connection,store_id)
            lock=json.dumps([str(store_id),str(actor),key],separators=(',',':'))
            await connection.execute('SELECT pg_advisory_xact_lock(hashtextextended($1,0))',lock)
            row=await connection.fetchrow(f'SELECT {ASSET_COLUMNS} FROM public.owner_source_assets '
                'WHERE store_id=$1 AND created_by=$2 AND idempotency_key=$3',store_id,actor,key)
            if row is not None:
                if (row['sha256'],row['byte_length'],row['width'],row['height']) != (
                        photo.sha256,photo.byte_length,photo.width,photo.height):
                    raise OwnerError('IDEMPOTENCY_CONFLICT')
                self._usable(row)
                return dict(row),True
            if expires_at<=self.clock():
                raise OwnerError('SOURCE_UPLOAD_EXPIRED')
            row=await connection.fetchrow(f'INSERT INTO public.owner_source_assets '
                '(id,store_id,created_by,idempotency_key,content_type,byte_length,sha256,width,height,reservation_expires_at) '
                f'VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING {ASSET_COLUMNS}',
                uuid4(),store_id,actor,key,photo.content_type,photo.byte_length,photo.sha256,photo.width,photo.height,expires_at)
            return dict(row),False

    def _usable(self,row):
        if row['revoked_at'] is not None:
            raise OwnerError('INVALID_SOURCE_ASSET')
        if row['stored_at'] is None and row['reservation_expires_at']<=self.clock():
            raise OwnerError('SOURCE_UPLOAD_EXPIRED')

    async def complete(self, actor, store_id, asset_id, proof):
        async with self.database.transaction(actor,write=True) as connection:
            await self.require_store(connection,store_id)
            row=await connection.fetchrow(f'SELECT {ASSET_COLUMNS} FROM public.owner_source_assets '
                'WHERE id=$1 AND store_id=$2 FOR UPDATE',asset_id,store_id)
            if row is None:
                raise OwnerError('INVALID_SOURCE_ASSET')
            self._usable(row)
            # Only a trusted R2 store supplies proof; never accept owner JSON here.
            if (type(proof) is not dict or proof.get('object_key')!=row['object_key']
                    or proof.get('content_type')!=row['content_type']
                    or type(proof.get('byte_length')) is not int or proof['byte_length']!=row['byte_length']
                    or proof.get('sha256')!=row['sha256']):
                raise OwnerUnavailable()
            if row['stored_at'] is not None:
                return dict(row)
            result=await connection.fetchrow(f'UPDATE public.owner_source_assets SET stored_at=CURRENT_TIMESTAMP '
                f'WHERE id=$1 RETURNING {ASSET_COLUMNS}',asset_id)
            return dict(result)

    async def get(self,actor,store_id,asset_id,*,completed=False):
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection,store_id)
            condition=" AND state='completed'" if completed else ''
            row=await connection.fetchrow(f'SELECT {ASSET_COLUMNS} FROM public.owner_source_assets '
                'WHERE id=$1 AND store_id=$2 AND revoked_at IS NULL'+condition,asset_id,store_id)
            if row is None: raise OwnerError('SOURCE_ASSET_NOT_FOUND')
            return dict(row)

    async def lock_completed(self, connection, store_id, asset_id):
        row=await connection.fetchrow('SELECT id,sha256 FROM public.owner_source_assets '
            "WHERE id=$1 AND store_id=$2 AND state='completed' AND revoked_at IS NULL FOR SHARE",asset_id,store_id)
        if row is None:
            raise OwnerError('INVALID_SELECTION',('source_asset_id',))
        return dict(row)

    async def bind(self, connection, actor, store_id, job_id, asset_id, featured_menu_id):
        bound=await connection.fetchval('INSERT INTO public.owner_ad_job_sources '
            '(job_id,store_id,source_asset_id,created_by,store_intro,featured_description) '
            'SELECT $1,s.id,$3,$4,s.description,m.description FROM public.stores s '
            'JOIN public.menus m ON m.store_id=s.id AND m.id=$5 '
            'WHERE s.id=$2 AND s.deleted_at IS NULL AND m.deleted_at IS NULL RETURNING job_id',
            job_id,store_id,asset_id,actor,featured_menu_id)
        if bound is None:
            raise OwnerError('INVALID_SELECTION',('source_asset_id',))


@dataclass(frozen=True, repr=False)
class SourceArtifact:
    store_id: UUID
    asset_id: UUID
    content_type: str
    byte_length: int
    sha256: str

    def object_key(self,binding):
        if binding != (self.store_id,self.asset_id):
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
        return original_key(self.store_id,self.asset_id)

    def verify(self,body,content_type):
        if (type(body) is not bytes or content_type!=self.content_type or len(body)!=self.byte_length
                or hashlib.sha256(body).hexdigest()!=self.sha256):
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')


class OriginalUpload:
    """No DB transaction or lock remains open across a storage HTTP operation."""
    def __init__(self,repository,storage):
        self.repository,self.storage=repository,storage

    async def upload(self,actor,store_id,key,photo,*,expires_at,remaining):
        row,replayed=await self.repository.reserve(actor,store_id,key,photo,expires_at=expires_at)
        if row['stored_at'] is not None:
            return row,replayed
        artifact=SourceArtifact(store_id,row['id'],row['content_type'],row['byte_length'],row['sha256'])
        try:
            proof=await self.storage.ensure((store_id,row['id']),artifact,photo.body,remaining,
                write_deadline=row['reservation_expires_at'])
        except Exception:
            # Keep the committed pending record. Cancellation propagates too.
            raise OwnerUnavailable() from None
        return await self.repository.complete(actor,store_id,row['id'],proof),replayed

    async def download(self,actor,store_id,asset_id,*,remaining):
        row=await self.repository.get(actor,store_id,asset_id,completed=True)
        artifact=SourceArtifact(store_id,asset_id,row['content_type'],row['byte_length'],row['sha256'])
        try:
            body=await self.storage.fetch((store_id,asset_id),artifact,remaining)
            artifact.verify(body,'image/jpeg')
        except Exception:
            raise OwnerUnavailable() from None
        # Revocation during R2 I/O discards the bytes before the HTTP response.
        await self.repository.get(actor,store_id,asset_id,completed=True)
        return body
