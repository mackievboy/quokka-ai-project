"""Opt-in owner management and raw original JPEG upload. Never starts generation."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import re
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPBearer
from pydantic import ValidationError

from app.api.owner_common import (ERRORS, OwnerRoute, authorized, path_id, query,
    unique_object)
from app.schemas.ad_jobs import idempotency_key, OwnerErrorResponse
from app.schemas.owner_management import (ManagedStore, ManagedMenu, ManagedSession,
    SourceAsset, project)
from app.services.owner_management_values import StoreValues, MenuValues, BusinessSessionValues
from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.source_jpeg import SourceJPEGError
from app.services.store_thumbnails import record_thumbnail_event


MANAGEMENT_FIELDS=('name','description','category_code','base_region_code','photo_asset_id','is_public',
    'price','is_selling','is_sold_out','display_order','is_featured','image_asset_id',
    'start_at','end_at','early_end_at','status','is_closed_all','region_code','place_name','latitude','longitude',
    'expected_updated_at','source_asset_id','file','idempotency_key','limit','after','view')
MANAGEMENT_ERRORS={**ERRORS,
    'MENU_NOT_FOUND':(404,'Menu not found.'),'SESSION_NOT_FOUND':(404,'Business session not found.'),
    'SOURCE_ASSET_NOT_FOUND':(404,'Original photo not found.'),
    'VERSION_CONFLICT':(409,'The resource changed. Reload before applying this edit.'),
    'SESSION_OVERLAP':(409,'The confirmed business interval overlaps another interval.'),
    'INVALID_SOURCE_ASSET':(422,'The original photo cannot be used.'),
    'SOURCE_UPLOAD_EXPIRED':(409,'This upload reservation expired. A new upload key is required.'),
    'UNSUPPORTED_MEDIA_TYPE':(415,'A raw image/jpeg body is required.'),
    'SOURCE_UPLOAD_BUSY':(429,'Original photo validation is busy.')}


def management_error(code,fields=()):
    if code not in MANAGEMENT_ERRORS: code='INTERNAL_ERROR'
    status,message=MANAGEMENT_ERRORS[code]
    headers={'Cache-Control':'no-store'}
    if status==401: headers['WWW-Authenticate']='Bearer'
    return JSONResponse(status_code=status,headers=headers,content={'error':{
        'code':code,'message':message,'fields':[field for field in MANAGEMENT_FIELDS if field in fields]}})


class ManagementRoute(OwnerRoute):
    error_response=staticmethod(management_error)


@asynccontextmanager
async def photo_slot(current):
    slots=getattr(current,'photo_slots',None)
    if slots is None: raise OwnerUnavailable()
    if slots.locked(): raise OwnerError('SOURCE_UPLOAD_BUSY')
    await slots.acquire()
    try: yield
    finally: slots.release()


def key(request):
    values=request.headers.getlist('idempotency-key')
    try: return idempotency_key(values[0] if len(values)==1 else None)
    except ValueError: raise OwnerError('VALIDATION_ERROR',('idempotency_key',)) from None


async def json_input(request):
    if (len(request.headers.getlist('content-type'))!=1
            or request.headers['content-type'].split(';',1)[0].strip().lower()!='application/json'
            or request.headers.get('content-encoding','identity').lower()!='identity'):
        raise OwnerError('VALIDATION_ERROR')
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>16384: raise OwnerError('REQUEST_TOO_LARGE')
        body.extend(chunk)
    def invalid(value): raise ValueError()
    try:
        value=json.loads(body.decode('utf-8'),object_pairs_hook=unique_object,parse_constant=invalid)
        if type(value) is not dict: raise ValueError()
        return value
    except (ValueError,UnicodeError,RecursionError):
        raise OwnerError('VALIDATION_ERROR') from None


def instants(values):
    result=dict(values)
    for name in ('start_at','end_at','early_end_at','expected_updated_at'):
        if name in result and result[name] is not None:
            try:
                if type(result[name]) is not str: raise ValueError()
                instant=datetime.fromisoformat(result[name])
                if instant.utcoffset() is None: raise ValueError()
                result[name]=instant.astimezone(timezone.utc)
            except ValueError:
                raise OwnerError('VALIDATION_ERROR',(name,)) from None
    return result


def validated(model,values):
    try: return model.model_validate(values)
    except ValidationError as error:
        fields=[item['loc'][0] for item in error.errors(include_input=False,include_context=False) if item['loc']]
        raise OwnerError('VALIDATION_ERROR',fields) from None


def create_management_router(runtime):
    router=APIRouter(route_class=ManagementRoute,tags=['owner-management'],
        responses={status:{'model':OwnerErrorResponse} for status in (400,401,404,409,413,415,422,429,500,503)})
    bearer=HTTPBearer(auto_error=False)
    root='/owner/stores/{store_id}'

    @router.get(root)
    async def store(request:Request,_bearer=Depends(bearer)):
        async with authorized(request,runtime) as (current,actor):
            query(request,set())
            item=await current.repository.get_store(actor,path_id(request,'store_id'))
            return {'item':project(ManagedStore,item)}

    @router.patch(root)
    async def update_store(request:Request,_bearer=Depends(bearer)):
        started=asyncio.get_running_loop().time()
        async with authorized(request,runtime) as (current,actor):
            query(request,set())
            store_id=path_id(request,'store_id')
            values=instants(await json_input(request))
            expected=values.pop('expected_updated_at',None)
            public_thumbnail=None
            reused_thumbnail_id=None
            publisher=getattr(current,'thumbnail_publisher',None)
            if publisher is not None and 'photo_asset_id' in values and values['photo_asset_id'] is not None:
                raw_photo=values['photo_asset_id']
                source_uuid=None
                if isinstance(raw_photo,str):
                    try:
                        parsed=UUID(raw_photo)
                        if str(parsed)==raw_photo:
                            source_uuid=parsed
                    except ValueError:
                        source_uuid=None
                if source_uuid is not None:
                    current_store=await current.repository.get_store(actor,store_id)
                    if expected is not None and current_store['updated_at']!=expected:
                        raise OwnerError('VERSION_CONFLICT')
                    current_photo=current_store.get('photo_asset_id')
                    current_thumb=current_store.get('thumbnail_asset_id')
                    same_photo=(current_photo is not None and str(current_photo)==raw_photo)
                    has_active=(
                        same_photo
                        and current_thumb is not None
                        and await current.repository.has_active_thumbnail(actor,store_id,current_thumb)
                    )
                    if has_active:
                        reused_thumbnail_id=current_thumb
                    if not has_active:
                        async with photo_slot(current):
                            remaining=current.deadline_seconds-(asyncio.get_running_loop().time()-started)
                            if remaining<=0:
                                raise OwnerUnavailable()
                            public_thumbnail=await publisher.publish_from_source(
                                actor,store_id,source_uuid,remaining=remaining)
            if public_thumbnail is not None:
                try:
                    item=await current.repository.update(
                        actor,store_id,values,expected_updated_at=expected,public_thumbnail=public_thumbnail)
                except BaseException:
                    record_thumbnail_event(public_thumbnail.artifact,'link_uncertain')
                    raise
                record_thumbnail_event(public_thumbnail.artifact,'linked')
            elif reused_thumbnail_id is not None:
                item=await current.repository.update(
                    actor,store_id,values,expected_updated_at=expected,reused_thumbnail_id=reused_thumbnail_id)
            else:
                item=await current.repository.update(actor,store_id,values,expected_updated_at=expected)
            return {'item':project(ManagedStore,item)}

    @router.delete(root,status_code=204)
    async def delete_store(request:Request,_bearer=Depends(bearer)):
        async with authorized(request,runtime) as (current,actor):
            query(request,set())
            await current.repository.delete(actor,path_id(request,'store_id'),kind='store')
            return Response(status_code=204)

    def resource_routes(kind,path,identifier,model,view,defaults):
        child=APIRouter(route_class=ManagementRoute)
        @child.post(root+path,status_code=201,name='create_'+kind)
        async def create(request:Request,_bearer=Depends(bearer)):
            async with authorized(request,runtime) as (current,actor):
                query(request,set())
                request_key=key(request)
                values=validated(model,instants({**defaults,**await json_input(request)}))
                row,replayed=await current.repository.create_resource(actor,path_id(request,'store_id'),request_key,kind,values)
                return JSONResponse(status_code=200 if replayed else 201,content={'item':project(view,row),'replayed':replayed})
        @child.get(root+path+'/{'+identifier+'}',name='get_'+kind)
        async def detail(request:Request,_bearer=Depends(bearer)):
            async with authorized(request,runtime) as (current,actor):
                query(request,set())
                row=await current.repository.get_resource(actor,path_id(request,'store_id'),path_id(request,identifier),kind)
                return {'item':project(view,row)}
        @child.patch(root+path+'/{'+identifier+'}',name='update_'+kind)
        async def update(request:Request,_bearer=Depends(bearer)):
            async with authorized(request,runtime) as (current,actor):
                query(request,set())
                values=instants(await json_input(request));expected=values.pop('expected_updated_at',None)
                row=await current.repository.update(actor,path_id(request,'store_id'),values,kind=kind,
                    identity=path_id(request,identifier),expected_updated_at=expected)
                return {'item':project(view,row)}
        @child.delete(root+path+'/{'+identifier+'}',status_code=204,name='delete_'+kind)
        async def delete(request:Request,_bearer=Depends(bearer)):
            async with authorized(request,runtime) as (current,actor):
                query(request,set())
                await current.repository.delete(actor,path_id(request,'store_id'),kind=kind,identity=path_id(request,identifier))
                return Response(status_code=204)
        return child
    children=[resource_routes('menu','/menus','menu_id',MenuValues,ManagedMenu,
        dict(currency='KRW',is_selling=True,is_sold_out=False,is_public=True,display_order=0)),
        resource_routes('session','/business-sessions','session_id',BusinessSessionValues,ManagedSession,
        dict(status='confirmed',is_closed_all=False,is_public=True))]

    @router.post(root+'/source-assets',status_code=201)
    async def upload(request:Request,_bearer=Depends(bearer)):
        started=asyncio.get_running_loop().time()
        async with authorized(request,runtime) as (current,actor),photo_slot(current):
            query(request,set())
            request_key=key(request)
            store_id=path_id(request,'store_id')
            await current.repository.get_store(actor,store_id)
            if not getattr(current,'uploader',None) or not getattr(current,'decoder',None) or not current.reservation_seconds:
                raise OwnerUnavailable()
            if (len(request.headers.getlist('content-type'))!=1
                    or request.headers['content-type'].split(';',1)[0].strip().lower()!='image/jpeg'
                    or request.headers.get('content-encoding','identity').lower()!='identity'):
                raise OwnerError('UNSUPPORTED_MEDIA_TYPE',('file',))
            lengths=request.headers.getlist('content-length')
            if len(lengths)>1 or (lengths and (not lengths[0].isascii() or not lengths[0].isdigit())):
                raise OwnerError('VALIDATION_ERROR',('file',))
            maximum=current.decoder.limits.max_bytes
            if lengths and len(lengths[0])>10: raise OwnerError('REQUEST_TOO_LARGE',('file',))
            if lengths and int(lengths[0])>maximum: raise OwnerError('REQUEST_TOO_LARGE',('file',))
            body=bytearray()
            async for chunk in request.stream():
                if len(body)+len(chunk)>maximum: raise OwnerError('REQUEST_TOO_LARGE',('file',))
                body.extend(chunk)
            if lengths and len(body)!=int(lengths[0]): raise OwnerError('VALIDATION_ERROR',('file',))
            try: photo=await current.decoder.inspect(bytes(body),content_type='image/jpeg')
            except SourceJPEGError as error:
                code={'SOURCE_JPEG_BUSY':'SOURCE_UPLOAD_BUSY','SOURCE_JPEG_TOO_LARGE':'REQUEST_TOO_LARGE',
                      'SOURCE_JPEG_DECODER_UNAVAILABLE':'SERVICE_UNAVAILABLE'}.get(error.code,'VALIDATION_ERROR')
                raise OwnerError(code,('file',)) from None
            remaining=current.deadline_seconds-(asyncio.get_running_loop().time()-started)
            if remaining<=0: raise OwnerUnavailable()
            row,replayed=await current.uploader.upload(actor,store_id,request_key,photo,
                expires_at=datetime.now(timezone.utc)+timedelta(seconds=current.reservation_seconds),remaining=remaining)
            return JSONResponse(status_code=200 if replayed else 201,content={'item':project(SourceAsset,row),'replayed':replayed})

    @router.get(root+'/source-assets/{asset_id}')
    async def asset(request:Request,_bearer=Depends(bearer)):
        async with authorized(request,runtime) as (current,actor):
            query(request,set())
            row=await current.repository.sources.get(actor,path_id(request,'store_id'),path_id(request,'asset_id'))
            return {'item':project(SourceAsset,row)}

    @router.get(root+'/source-assets/{asset_id}/content')
    async def content(request:Request,_bearer=Depends(bearer)):
        started=asyncio.get_running_loop().time()
        async with authorized(request,runtime) as (current,actor),photo_slot(current):
            query(request,set())
            if not getattr(current,'uploader',None): raise OwnerUnavailable()
            body=await current.uploader.download(actor,path_id(request,'store_id'),path_id(request,'asset_id'),
                remaining=current.deadline_seconds-(asyncio.get_running_loop().time()-started))
            return Response(content=body,media_type='image/jpeg',headers={
                'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                'Content-Disposition':'inline; filename="original.jpg"'})
    # These handlers receive Request to enforce bounded streaming/duplicate-key
    # rejection. Describe their real path/body/response schemas explicitly.
    routes=list(router.routes)
    for child in children: routes.extend(child.routes)
    for route in routes:
        params=[{'name':name,'in':'path','required':True,'schema':{'type':'string','format':'uuid'}}
                for name in re.findall(r'\{([^}]+)\}',route.path)]
        extra={'parameters':params}
        is_post='POST' in route.methods
        is_patch='PATCH' in route.methods
        source=route.path.startswith(root+'/source-assets')
        view=SourceAsset if source else ManagedMenu if '/menus' in route.path else ManagedSession if '/business-sessions' in route.path else ManagedStore
        if is_post:
            params.append({'name':'Idempotency-Key','in':'header','required':True,
                'schema':{'type':'string','minLength':16,'maxLength':128,'pattern':'^[A-Za-z0-9._:-]+$'}})
        if source and is_post:
            extra['requestBody']={'required':True,'content':{'image/jpeg':{'schema':{'type':'string','format':'binary'}}}}
        elif is_post or is_patch:
            model=StoreValues if view is ManagedStore else MenuValues if view is ManagedMenu else BusinessSessionValues
            schema=model.model_json_schema()
            if is_patch:
                schema.pop('required',None)
                if model is MenuValues: schema['properties'].pop('currency',None)
                schema['properties']['expected_updated_at']={'anyOf':[{'type':'string','format':'date-time'},{'type':'null'}]}
                schema['minProperties']=1
            else:
                defaults={'currency','is_selling','is_sold_out','is_public','display_order','is_featured'} if model is MenuValues else {'status','is_closed_all','is_public'}
                schema['required']=[name for name in schema.get('required',[]) if name not in defaults]
            extra['requestBody']={'required':True,'content':{'application/json':{'schema':schema}}}
        if route.path.endswith('/content'):
            extra['responses']={'200':{'description':'Private original JPEG','content':{'image/jpeg':{'schema':{'type':'string','format':'binary'}}}}}
        elif 'DELETE' not in route.methods:
            body={'type':'object','required':['item'],'properties':{'item':view.model_json_schema()}}
            if is_post:
                body['required'].append('replayed');body['properties']['replayed']={'type':'boolean'}
            extra['responses']={code:{'description':'Success','content':{'application/json':{'schema':body}}} for code in (('200','201') if is_post else ('200',))}
        route.openapi_extra=extra
    for child in children: router.include_router(child)
    return router
