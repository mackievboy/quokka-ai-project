"""Private owner business-session selection, independent of public listing."""
from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPBearer

from app.api.menus import PARAMETERS, selection_parameters
from app.api.owner_common import OwnerRoute, authorized, path_id
from app.schemas.owner_selection import OwnerBusinessSessionPage


def create_owner_sessions_router(runtime):
    router = APIRouter(route_class=OwnerRoute, tags=['owner-selection'])

    @router.get('/owner/stores/{store_id}/business-sessions', response_model=OwnerBusinessSessionPage,
                openapi_extra={'parameters': PARAMETERS})
    async def sessions(request: Request, _bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request, runtime) as (current, actor):
            limit, after = selection_parameters(request)
            items, next_after = await current.repository.list_business_sessions(
                actor, path_id(request, 'store_id'), limit=limit, after=after)
            return OwnerBusinessSessionPage(items=items, next_after=next_after)

    return router
