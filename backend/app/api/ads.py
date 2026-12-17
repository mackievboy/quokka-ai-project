"""Opt-in owner admission/status APIs; no generation or state-write endpoint."""
import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer

from app.api.owner_common import OwnerRoute, authorized, query, integer, path_id, job_input
from app.api.stores import create_owner_stores_router
from app.api.menus import create_owner_menus_router, selection_parameters, PARAMETERS
from app.api.sessions import create_owner_sessions_router
from app.schemas.ad_jobs import (JobCreate,AdmissionResponse,JobResponse,JobPage,EventPage,
                                 OwnerErrorResponse,idempotency_key)
from app.security.store_access import OwnerError, OwnerUnavailable

PATH='/owner/stores/{store_id}/ad-jobs'
RESPONSES={status:{'model':OwnerErrorResponse} for status in (400,401,404,409,413,422,500,503)}
STORE_PARAMETER={'name':'store_id','in':'path','required':True,'schema':{'type':'string','format':'uuid'}}
JOB_PARAMETER={'name':'job_id','in':'path','required':True,'schema':{'type':'string','format':'uuid'}}


def create_owner_router(runtime,*,management=False):
    router=APIRouter(route_class=OwnerRoute,tags=['owner-ad-jobs'],responses=RESPONSES)
    router.include_router(create_owner_stores_router(runtime))
    router.include_router(create_owner_menus_router(runtime,management=management))
    router.include_router(create_owner_sessions_router(runtime,management=management))
    @router.get(PATH,response_model=JobPage,openapi_extra={'parameters':PARAMETERS})
    async def history(request: Request,_bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request,runtime) as (current,actor):
            limit,after=selection_parameters(request)
            items,next_after=await current.repository.list_jobs(
                actor,path_id(request,'store_id'),limit=limit,after=after)
            return JobPage(items=items,next_after=next_after)

    @router.post(PATH,response_model=AdmissionResponse,status_code=202,
        responses={200:{'model':AdmissionResponse}},openapi_extra={
            'parameters':[STORE_PARAMETER,{'name':'Idempotency-Key','in':'header','required':True,
                'schema':{'type':'string','minLength':16,'maxLength':128}}],
            'requestBody':{'required':True,'content':{'application/json':{'schema':JobCreate.model_json_schema()}}}})
    async def submit(request: Request,_bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request,runtime) as (current,actor):
            query(request,set())
            store_id=path_id(request,'store_id')
            keys=request.headers.getlist('idempotency-key')
            try:
                key=idempotency_key(keys[0]) if len(keys)==1 else idempotency_key(None)
            except ValueError:
                raise OwnerError('VALIDATION_ERROR',('idempotency_key',)) from None
            values=await job_input(request)
            job,replayed=await current.repository.submit(actor,store_id,key,values)
            if current.mock_image_handoff is not None:
                try:
                    await asyncio.to_thread(current.mock_image_handoff.publish, job, store_id)
                except (OSError, ValueError):
                    # Submission has committed. A retry with the same idempotency
                    # key can recover the handoff without creating a new job.
                    raise OwnerUnavailable() from None
            return JSONResponse(status_code=200 if replayed else 202,
                content=AdmissionResponse(item=job,replayed=replayed).model_dump(mode='json'),
                headers={'Cache-Control':'no-store'})
    @router.get(PATH+'/{job_id}',response_model=JobResponse,
                openapi_extra={'parameters':[STORE_PARAMETER,JOB_PARAMETER]})
    async def detail(request: Request,_bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request,runtime) as (current,actor):
            query(request,set())
            job=await current.repository.get_job(actor,path_id(request,'store_id'),path_id(request,'job_id'))
            return JobResponse(item=job)
    @router.get(PATH+'/{job_id}/events',response_model=EventPage,openapi_extra={'parameters':[
        STORE_PARAMETER,JOB_PARAMETER,
        {'name':'limit','in':'query','schema':{'type':'integer','minimum':1,'maximum':100,'default':20}},
        {'name':'after_version','in':'query','schema':{'type':'integer','minimum':0,'maximum':2147483647}}]})
    async def events(request: Request,_bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request,runtime) as (current,actor):
            values=query(request,{'limit','after_version'})
            items,next_after=await current.repository.events(actor,path_id(request,'store_id'),path_id(request,'job_id'),
                limit=integer(values.get('limit'),'limit',default=20),
                after_version=integer(values.get('after_version'),'after_version',maximum=2147483647))
            return EventPage(items=items,next_after_version=next_after)
    return router
