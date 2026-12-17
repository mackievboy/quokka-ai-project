"""Private owner business-session selection, independent of public listing."""
from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPBearer

from app.api.menus import PARAMETERS, selection_parameters
from app.api.owner_common import OwnerRoute, authorized, path_id
from app.schemas.owner_selection import OwnerBusinessSessionPage


def create_owner_sessions_router(runtime,*,management=False):
    from fastapi.responses import JSONResponse
    from app.api.owner_management import ManagementRoute
    from app.schemas.owner_management import ManagedSession,ManagedSessionPage,project
    router = APIRouter(route_class=ManagementRoute if management else OwnerRoute, tags=['owner-selection'])
    parameters=PARAMETERS+([{'name':'view','in':'query','schema':{'type':'string','enum':['selection','management'],'default':'selection'}}] if management else [])

    @router.get('/owner/stores/{store_id}/business-sessions', response_model=OwnerBusinessSessionPage|ManagedSessionPage if management else OwnerBusinessSessionPage,
                openapi_extra={'parameters': parameters})
    async def sessions(request: Request, _bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request, runtime) as (current, actor):
            limit, after = selection_parameters(request,allow_view=management)
            if management and request.query_params.get('view')=='management':
                items,next_after=await current.repository.list_managed(actor,path_id(request,'store_id'),'session',limit=limit,after=after)
                return JSONResponse(content={'items':[project(ManagedSession,item) for item in items],'next_after':next_after})
            items, next_after = await current.repository.list_business_sessions(
                actor, path_id(request, 'store_id'), limit=limit, after=after)
            return OwnerBusinessSessionPage(items=items, next_after=next_after)

    return router
