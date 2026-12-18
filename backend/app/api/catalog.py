"""Public active category/region choices using the existing read-only source."""
import asyncio
import re
from typing import Literal

from fastapi import APIRouter,Request

from app.api.public_read import (PublicReadRoute,QueryError,parameters,page_limit,
    snapshot_at_request,validate_snapshot)
from app.schemas.public_read import PublicDTO,Category,RegionRef,Code,ErrorResponse
from app.services.public_read import ReadQuery,InvalidReadData
from app.services.public_read_source import (PublicReadRuntime,PublicReadPageSource,
    PublicReadRequest,ReadSourceUnavailable)


class CatalogRegion(RegionRef):
    level: Literal['sido','sigungu']
    parent_code: Code | None


class CategoryPage(PublicDTO):
    items: tuple[Category,...]
    next_after: Code | None


class RegionPage(PublicDTO):
    items: tuple[CatalogRegion,...]
    next_after: Code | None


async def metadata(runtime):
    if not isinstance(runtime,PublicReadRuntime): raise ReadSourceUnavailable()
    if not isinstance(runtime.source,PublicReadPageSource):
        data,_=await snapshot_at_request(runtime,'list',query=ReadQuery(limit=1))
        return data
    try:
        async with asyncio.timeout(runtime.source_timeout):
            intent=PublicReadRequest('list',runtime.cursor_codec.clock(),query=ReadQuery(limit=1))
            async with runtime.source.open(intent) as reader:
                validate_snapshot(reader.metadata)
                # No store page, schedule, menu or private actor is read.
                return reader.metadata
    except TimeoutError:
        raise ReadSourceUnavailable() from None


def create_catalog_router(runtime):
    router=APIRouter(route_class=PublicReadRoute,tags=['public-catalog'],
        responses={status:{'model':ErrorResponse} for status in (400,500,503)})
    docs={'parameters':[
        {'name':'limit','in':'query','schema':{'type':'integer','minimum':1,'maximum':100,'default':20}},
        {'name':'after','in':'query','schema':{'type':'string','maxLength':64,'pattern':'^[a-z0-9][a-z0-9_-]*$'}}]}

    async def items(request,kind):
        values=parameters(request,{'limit','after'})
        limit=page_limit(values);after=values.get('after')
        if after is not None and re.fullmatch('[a-z0-9][a-z0-9_-]{0,63}',after) is None:
            raise QueryError('after')
        current=runtime() if callable(runtime) else runtime
        data=await metadata(current)
        if kind=='categories':
            rows=[Category(code=code,name=name) for code,name in sorted(data.category_names.items())]
        else:
            try:
                rows=[CatalogRegion(code=r.code,name=data.region_names[r.code],level=r.level,parent_code=r.parent_code)
                    for r in sorted(data.catalog.regions,key=lambda r:r.code) if data.catalog.enabled(r.code)]
            except KeyError:
                raise InvalidReadData('Invalid public catalog.') from None
        rows=[row for row in rows if after is None or row.code>after]
        next_after=rows[limit-1].code if len(rows)>limit else None
        return tuple(rows[:limit]),next_after

    @router.get('/categories',response_model=CategoryPage,openapi_extra=docs)
    async def categories(request:Request):
        rows,next_after=await items(request,'categories')
        return CategoryPage(items=rows,next_after=next_after)

    @router.get('/regions',response_model=RegionPage,openapi_extra=docs)
    async def regions(request:Request):
        rows,next_after=await items(request,'regions')
        return RegionPage(items=rows,next_after=next_after)
    return router
