"""Authenticated menu selection including private and unavailable items."""
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPBearer

from app.api.owner_common import OwnerRoute, authorized, integer, path_id, query
from app.schemas.ad_jobs import canonical_id
from app.schemas.owner_selection import OwnerMenuPage
from app.security.store_access import OwnerError


def selection_parameters(request):
    values = query(request, {'limit', 'after'})
    limit = integer(values.get('limit'), 'limit', default=20)
    try:
        after = UUID(canonical_id(values['after'])) if 'after' in values else None
    except ValueError:
        raise OwnerError('INVALID_QUERY', ('after',)) from None
    return limit, after


PARAMETERS = [
    {'name':'store_id','in':'path','required':True,'schema':{'type':'string','format':'uuid'}},
    {'name':'limit','in':'query','schema':{'type':'integer','minimum':1,'maximum':100,'default':20}},
    {'name':'after','in':'query','schema':{'type':'string','format':'uuid'}},
]


def create_owner_menus_router(runtime):
    router = APIRouter(route_class=OwnerRoute, tags=['owner-selection'])

    @router.get('/owner/stores/{store_id}/menus', response_model=OwnerMenuPage,
                openapi_extra={'parameters': PARAMETERS})
    async def menus(request: Request, _bearer=Depends(HTTPBearer(auto_error=False))):
        async with authorized(request, runtime) as (current, actor):
            limit, after = selection_parameters(request)
            items, next_after = await current.repository.list_menus(
                actor, path_id(request, 'store_id'), limit=limit, after=after)
            return OwnerMenuPage(items=items, next_after=next_after)

    return router
