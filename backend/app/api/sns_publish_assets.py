"""#123 item DTO and private preview, with all source identity read server-side."""
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.api.owner_common import OwnerRoute, authorized, path_id, query
from app.services.sns_owner_assets import OwnerPublishAssets
from app.services.sns_publication import PublicationError

PATH='/owner/stores/{store_id}/ad-jobs/{job_id}/instagram/publish-asset'


def attach_publish_assets(app, *, publish_asset_store):
    service=OwnerPublishAssets(app.state.runtime.repository,app.state.images,publish_asset_store)
    app.include_router(publish_assets_router(service))
    app.state.publish_asset_store=publish_asset_store
    return service


def publish_assets_router(service):
    router=APIRouter(route_class=OwnerRoute)

    async def handle(request, *, content=False):
        async with authorized(request,request.app.state.runtime) as (_,actor):
            query(request,set())
            store,job=path_id(request,'store_id'),path_id(request,'job_id')
        try:
            # No client caption, URL, asset/hash/revision, account or actor body.
            async for chunk in request.stream():
                if chunk: raise PublicationError('INPUT_CHANGED')
            if content:
                body=await service.content(actor,store,job)
                return Response(body,media_type='image/jpeg',headers={
                    'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                    'Content-Disposition':'inline; filename="publish.jpg"'})
            item,replayed=await service.register(actor,store,job)
            return JSONResponse({'item':item},status_code=200 if replayed else 201,
                                headers={'Cache-Control':'no-store'})
        except PublicationError as error:
            if error.code in ('NOT_AUTHORIZED','PUBLICATION_NOT_FOUND'):
                status,code=404,'PUBLICATION_NOT_FOUND'
            elif error.code=='INPUT_CHANGED': status,code=409,error.code
            elif error.code=='PUBLISH_CONVERSION_BUSY': status,code=429,error.code
            elif error.code=='PUBLISH_IMAGE_UNSUPPORTED': status,code=422,error.code
            else: status,code=503,'PUBLICATION_UNAVAILABLE'
            return JSONResponse({'error':{'code':code}},status_code=status,
                                headers={'Cache-Control':'no-store'})

    @router.post(PATH)
    async def register(request:Request): return await handle(request)

    @router.get(PATH+'/content')
    async def content(request:Request): return await handle(request,content=True)

    return router
