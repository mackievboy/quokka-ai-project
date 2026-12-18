"""Opt-in candidate consent routes; existing prepare/approve meanings are unchanged."""
import re
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.owner_common import OwnerRoute,authorized,path_id,query
from app.services.sns_publication import PublicationError


def caption_consent_router(service):
    router=APIRouter(route_class=OwnerRoute)
    path='/owner/stores/{store_id}/ad-jobs/{job_id}/instagram'

    async def handle(request,consent=False):
        async with authorized(request,request.app.state.runtime) as (_,actor):
            query(request,set())
            store,job=path_id(request,'store_id'),path_id(request,'job_id')
            if consent:
                # Never accept caption/account/asset facts in a request body.
                async for chunk in request.stream():
                    if chunk:
                        return JSONResponse({'error':{'code':'INVALID_REQUEST'}},status_code=422)
        try:
            if consent:
                tags=request.headers.getlist('if-match')
                if len(tags)!=1 or not re.fullmatch(r'"[a-f0-9]{64}"',tags[0]):
                    raise PublicationError('INPUT_CHANGED')
                scope=request.headers.getlist('x-instagram-posting-scope')
                if scope!=['single-and-regional-carousel']:
                    raise PublicationError('INPUT_CHANGED')
                result=await service.consent(actor,store,job,tags[0][1:-1],scope[0])
                return JSONResponse(result,status_code=201,headers={'Cache-Control':'no-store'})
            result=await service.preview(actor,store,job)
            return JSONResponse(result,headers={'Cache-Control':'no-store','ETag':'"'+result['preview_hash']+'"'})
        except PublicationError as error:
            if error.code=='NOT_AUTHORIZED': status,code=404,'PUBLICATION_NOT_FOUND'
            elif error.code in ('INPUT_CHANGED','EXPIRED','PREPARATION_RESTART_FORBIDDEN'):
                status,code=409,error.code
            else: status,code=503,'PUBLICATION_UNAVAILABLE'
            return JSONResponse({'error':{'code':code}},status_code=status,headers={'Cache-Control':'no-store'})

    @router.get(path+'/consent-preview')
    async def preview(request:Request): return await handle(request)

    @router.post(path+'/consent')
    async def consent(request:Request): return await handle(request,True)
    return router
