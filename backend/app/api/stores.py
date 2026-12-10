"""Read only the stores this authenticated actor may manage. No self-grants."""
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPBearer

from app.api.owner_common import OwnerRoute, authorized, query, integer
from app.schemas.ad_jobs import StorePage, canonical_id
from app.security.store_access import OwnerError


def create_owner_stores_router(runtime):
    router=APIRouter(route_class=OwnerRoute,tags=['owner-stores'])
    @router.get('/owner/stores',response_model=StorePage,openapi_extra={'parameters':[
        {'name':'limit','in':'query','schema':{'type':'integer','minimum':1,'maximum':100,'default':20}},
        {'name':'after','in':'query','schema':{'type':'string','format':'uuid'}}]})
    async def stores(request: Request,_bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request,runtime) as (current,actor):
            values=query(request,{'limit','after'})
            limit=integer(values.get('limit'),'limit',default=20)
            try:
                after=UUID(canonical_id(values['after'])) if 'after' in values else None
            except ValueError:
                raise OwnerError('INVALID_QUERY',('after',)) from None
            items,next_after=await current.repository.list_stores(actor,limit=limit,after=after)
            return StorePage(items=items,next_after=next_after)
    return router
