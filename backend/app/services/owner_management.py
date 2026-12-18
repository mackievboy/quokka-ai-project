"""Short authorized CRUD transactions; originals are stored by OriginalUpload."""
import hashlib
import json
import asyncio
from uuid import UUID, uuid4
from pydantic import ValidationError

from app.core.management_database import ManagementDatabase
from app.schemas.ad_jobs import idempotency_key
from app.security.store_access import OwnerError
from app.services.ad_jobs_sql import OwnerRepository, page_limit
from app.services.owner_management_values import (StoreValues, MenuValues,
    BusinessSessionValues, merge_management_values)
from app.services.source_assets import SourceAssetRepository
from app.services.store_thumbnails import PreparedThumbnail
from app.services.ad_jobs import OwnerRuntime


class ManagementRuntime(OwnerRuntime):
    def __init__(self,verifier,repository,*,decoder,uploader,reservation_seconds,deadline_seconds=12,
                 photo_concurrency=1,mock_image_handoff=None,thumbnail_publisher=None):
        super().__init__(verifier,repository,deadline_seconds,mock_image_handoff=mock_image_handoff)
        if reservation_seconds is not None and (type(reservation_seconds) is not int or not 1<=reservation_seconds<=86400):
            raise ValueError('An explicit bounded upload reservation lifetime is required.')
        self.decoder,self.uploader,self.reservation_seconds=decoder,uploader,reservation_seconds
        self.thumbnail_publisher=thumbnail_publisher
        if type(photo_concurrency) is not int or not 1<=photo_concurrency<=4:
            raise ValueError('A bounded original-photo concurrency is required.')
        self.photo_slots=asyncio.Semaphore(photo_concurrency)


STORE_FIELDS='id,name,description,category_code,base_region_code,thumbnail_asset_id,photo_asset_id,is_public,is_public_eligible,created_at,updated_at'
MENU_FIELDS='id,store_id,name,price,currency,is_selling,is_sold_out,is_public,display_order,description,is_featured,image_asset_id,created_at,updated_at'
SESSION_FIELDS='id,store_id,start_at,end_at,early_end_at,status,is_closed_all,is_public,region_code,place_name,latitude,longitude,created_at,updated_at'
RESOURCES={'menu':('menus',MENU_FIELDS,MenuValues,'MENU_NOT_FOUND','create_menu','menu_id'),
           'session':('business_sessions',SESSION_FIELDS,BusinessSessionValues,'SESSION_NOT_FOUND','create_session','session_id')}


class ManagementRepository(OwnerRepository):
    def __init__(self,database,*,ad_input_preflight=None):
        if type(database) is not ManagementDatabase:
            raise ValueError('The limited management database is required.')
        self.sources=SourceAssetRepository(database)
        super().__init__(database,ad_input_preflight=ad_input_preflight,source_assets=self.sources)

    async def get_store(self,actor,store_id):
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection,store_id)
            return dict(await connection.fetchrow(f'SELECT {STORE_FIELDS} FROM public.stores WHERE id=$1',store_id))

    async def has_active_thumbnail(self,actor,store_id,thumbnail_asset_id):
        if thumbnail_asset_id is None:
            return False
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection,store_id)
            found=await connection.fetchval(
                'SELECT id FROM public.image_assets WHERE id=$1 AND store_id=$2 '
                'AND stored_at IS NOT NULL AND is_public_eligible AND revoked_at IS NULL AND deleted_at IS NULL',
                thumbnail_asset_id,store_id)
            return found is not None

    async def get_resource(self,actor,store_id,identity,kind):
        table,fields,_,not_found,_,_=RESOURCES[kind]
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection,store_id)
            row=await connection.fetchrow(f'SELECT {fields} FROM public.{table} WHERE id=$1 AND store_id=$2 AND deleted_at IS NULL',identity,store_id)
            if row is None: raise OwnerError(not_found)
            return dict(row)

    async def list_managed(self,actor,store_id,kind,*,limit=20,after=None):
        page_limit(limit)
        table,fields,_,_,_,_=RESOURCES[kind]
        async with self.database.transaction(actor) as connection:
            await self.require_store(connection,store_id)
            ordering='display_order' if kind=='menu' else 'start_at'
            datatype='bigint' if kind=='menu' else 'timestamptz'
            position=None
            if after is not None:
                position=await connection.fetchval(f'SELECT {ordering} FROM public.{table} '
                    'WHERE id=$1 AND store_id=$2 AND deleted_at IS NULL',after,store_id)
                if position is None: raise OwnerError('INVALID_QUERY',('after',))
            rows=await connection.fetch(f'SELECT {fields} FROM public.{table} WHERE store_id=$1 '
                f'AND deleted_at IS NULL AND ($2::{datatype} IS NULL OR ({ordering},id)>($2,$3::uuid)) '
                f'ORDER BY {ordering},id LIMIT $4',store_id,position,after,limit+1)
            return [dict(row) for row in rows[:limit]],str(rows[limit-1]['id']) if len(rows)>limit else None

    async def _catalogs(self,connection,values):
        if 'category_code' in values:
            if not await connection.fetchval('SELECT code FROM public.store_categories WHERE code=$1 AND is_active',values['category_code']):
                raise OwnerError('VALIDATION_ERROR',('category_code',))
        for name in ('base_region_code','region_code'):
            if values.get(name) is not None:
                found=await connection.fetchval('SELECT r.code FROM public.regions r LEFT JOIN public.regions p ON p.code=r.parent_code '
                    "WHERE r.code=$1 AND r.is_active AND (r.level='sido' OR p.is_active)",values[name])
                if found is None: raise OwnerError('VALIDATION_ERROR',(name,))

    async def _photo(self,connection,store_id,values):
        for name in ('photo_asset_id','image_asset_id'):
            if values.get(name) is not None:
                try:
                    await self.sources.lock_completed(connection,store_id,UUID(values[name]))
                except OwnerError:
                    raise OwnerError('VALIDATION_ERROR',(name,)) from None

    async def _store_lock(self,connection,store_id):
        await connection.execute('SELECT pg_advisory_xact_lock(hashtextextended($1,0))','management:'+str(store_id))

    async def _session_overlap(self,connection,store_id,values,identity=None):
        if values.status!='confirmed' or values.is_closed_all: return
        exists=await connection.fetchval('SELECT EXISTS(SELECT 1 FROM public.business_sessions '
            "WHERE store_id=$1 AND deleted_at IS NULL AND status='confirmed' AND NOT is_closed_all "
            'AND ($2::uuid IS NULL OR id<>$2) AND start_at<$4 AND COALESCE(early_end_at,end_at)>$3)',
            store_id,identity,values.start_at,values.early_end_at or values.end_at)
        if exists: raise OwnerError('SESSION_OVERLAP')

    async def create_resource(self,actor,store_id,key,kind,values):
        table,fields,model,not_found,operation,reference=RESOURCES[kind]
        if type(values) is not model: raise ValueError('Validated management values required.')
        idempotency_key(key)
        encoded=json.dumps(values.model_dump(mode='json'),sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
        fingerprint=hashlib.sha256(encoded.encode()).hexdigest()
        async with self.database.transaction(actor,write=True) as connection:
            await self.require_store(connection,store_id)
            await connection.execute('SELECT pg_advisory_xact_lock(hashtextextended($1,0))',json.dumps([str(store_id),str(actor),operation,key]))
            previous=await connection.fetchrow(f'SELECT request_sha256,{reference} FROM public.owner_management_requests '
                'WHERE store_id=$1 AND created_by=$2 AND operation=$3 AND idempotency_key=$4',store_id,actor,operation,key)
            if previous is not None:
                if previous['request_sha256']!=fingerprint: raise OwnerError('IDEMPOTENCY_CONFLICT')
                row=await connection.fetchrow(f'SELECT {fields} FROM public.{table} WHERE id=$1 AND store_id=$2 AND deleted_at IS NULL',previous[reference],store_id)
                if row is None: raise OwnerError(not_found)
                return dict(row),True
            payload=values.model_dump()
            await self._catalogs(connection,payload)
            await self._photo(connection,store_id,payload)
            await self._store_lock(connection,store_id)
            if kind=='session': await self._session_overlap(connection,store_id,values)
            if kind=='menu' and values.is_featured:
                await connection.execute('UPDATE public.menus SET is_featured=false WHERE store_id=$1 AND deleted_at IS NULL AND is_featured',store_id)
            for name in ('photo_asset_id','image_asset_id'):
                if name in payload and payload[name] is not None: payload[name]=UUID(payload[name])
            identity=uuid4()
            names=['id','store_id',*payload]
            # Column names come exclusively from the validated local model.
            query=f"INSERT INTO public.{table} ({','.join(names)}) VALUES({','.join('$'+str(i+1) for i in range(len(names)))}) RETURNING {fields}"
            row=await connection.fetchrow(query,identity,store_id,*payload.values())
            await connection.execute(f'INSERT INTO public.owner_management_requests '
                f'(store_id,created_by,operation,idempotency_key,request_sha256,{reference}) VALUES($1,$2,$3,$4,$5,$6)',
                store_id,actor,operation,key,fingerprint,identity)
            return dict(row),False

    async def update(self,actor,store_id,changes,*,kind='store',identity=None,expected_updated_at=None,public_thumbnail=None,reused_thumbnail_id=None):
        if kind=='store': table,fields,model,not_found='stores',STORE_FIELDS,StoreValues,'STORE_NOT_FOUND';identity=store_id
        else: table,fields,model,not_found,_,_=RESOURCES[kind]
        if public_thumbnail is not None:
            if kind!='store' or type(public_thumbnail) is not PreparedThumbnail:
                raise ValueError('Prepared public thumbnail is only valid for store updates.')
        async with self.database.transaction(actor,write=True) as connection:
            await self.require_store(connection,store_id)
            await self._store_lock(connection,store_id)
            scope='' if kind=='store' else ' AND store_id=$2'
            row=await connection.fetchrow(f'SELECT {fields} FROM public.{table} WHERE id=$1'+scope+' AND deleted_at IS NULL FOR UPDATE',
                *([identity] if kind=='store' else [identity,store_id]))
            if row is None: raise OwnerError(not_found)
            if expected_updated_at is not None and row['updated_at']!=expected_updated_at: raise OwnerError('VERSION_CONFLICT')
            if reused_thumbnail_id is not None:
                # Recheck under the same locks as the final write: the initial
                # HTTP-side read is only an optimization, never a binding proof.
                if (kind!='store' or public_thumbnail is not None
                        or row['thumbnail_asset_id']!=reused_thumbnail_id
                        or str(row['photo_asset_id'])!=changes.get('photo_asset_id')):
                    raise OwnerError('VERSION_CONFLICT')
                active=await connection.fetchval(
                    'SELECT id FROM public.image_assets WHERE id=$1 AND store_id=$2 '
                    'AND stored_at IS NOT NULL AND is_public_eligible AND revoked_at IS NULL '
                    'AND deleted_at IS NULL FOR UPDATE',reused_thumbnail_id,store_id)
                if active is None: raise OwnerError('VERSION_CONFLICT')
            current={name:row[name] for name in model.model_fields}
            for name in ('photo_asset_id','image_asset_id'):
                if current.get(name) is not None: current[name]=str(current[name])
            try:
                if 'currency' in changes: raise ValueError('Currency is fixed.')
                value=merge_management_values(model.model_validate(current),changes)
            except ValidationError as error:
                fields=tuple(dict.fromkeys(p['loc'][0] for p in error.errors(include_input=False,include_context=False)
                    if p['loc'] and isinstance(p['loc'][0],str)))
                raise OwnerError('VALIDATION_ERROR',fields) from None
            except (ValueError,TypeError):
                raise OwnerError('VALIDATION_ERROR') from None
            payload={name:getattr(value,name) for name in changes}
            await self._catalogs(connection,payload)
            await self._photo(connection,store_id,payload)
            if kind=='session': await self._session_overlap(connection,store_id,value,identity)
            if kind=='menu' and payload.get('is_featured'):
                await connection.execute('UPDATE public.menus SET is_featured=false WHERE store_id=$1 AND id<>$2 AND deleted_at IS NULL AND is_featured',store_id,identity)
            for name in ('photo_asset_id','image_asset_id'):
                if payload.get(name) is not None: payload[name]=UUID(payload[name])
            previous_thumbnail_id=row['thumbnail_asset_id'] if kind=='store' else None
            if kind=='store' and public_thumbnail is not None:
                art=public_thumbnail.artifact
                if (art.store_id!=store_id or payload.get('photo_asset_id')!=public_thumbnail.source_asset_id
                        or public_thumbnail.asset_id==public_thumbnail.source_asset_id):
                    raise ValueError('Public thumbnail binding mismatch.')
                await connection.execute(
                    "INSERT INTO public.image_assets "
                    "(id,store_id,kind,content_type,byte_length,sha256,width,height,stored_at,is_public_eligible) "
                    "VALUES($1,$2,'store_thumbnail',$3,$4,$5,$6,$7,CURRENT_TIMESTAMP,true)",
                    public_thumbnail.asset_id,store_id,art.content_type,art.byte_length,art.sha256,art.width,art.height)
                payload['thumbnail_asset_id']=public_thumbnail.asset_id
            elif kind=='store' and 'photo_asset_id' in changes and payload.get('photo_asset_id') is None:
                payload['thumbnail_asset_id']=None
            sets=','.join(name+'=$'+str(i+2) for i,name in enumerate(payload))
            result=await connection.fetchrow(f'UPDATE public.{table} SET {sets} WHERE id=$1 RETURNING {fields}',identity,*payload.values())
            if kind=='store' and previous_thumbnail_id is not None and result['thumbnail_asset_id']!=previous_thumbnail_id:
                await connection.execute(
                    'UPDATE public.image_assets SET revoked_at=CURRENT_TIMESTAMP,is_public_eligible=false '
                    'WHERE id=$1 AND store_id=$2 AND revoked_at IS NULL',
                    previous_thumbnail_id,store_id)
            return dict(result)

    async def delete(self,actor,store_id,*,kind,identity=None):
        if kind=='store': table,not_found='stores','STORE_NOT_FOUND';identity=store_id
        else: table,_,_,not_found,_,_=RESOURCES[kind]
        async with self.database.transaction(actor,write=True) as connection:
            await self.require_store(connection,store_id)
            await self._store_lock(connection,store_id)
            scope='' if kind=='store' else ' AND store_id=$2'
            result=await connection.fetchval(f'UPDATE public.{table} SET deleted_at=CURRENT_TIMESTAMP WHERE id=$1'+scope+' AND deleted_at IS NULL RETURNING id',
                *([identity] if kind=='store' else [identity,store_id]))
            if result is None: raise OwnerError(not_found)
