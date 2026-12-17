"""Local owner HTTP policy; fixed errors and private responses including 404/405."""
import asyncio
from contextlib import asynccontextmanager
import json
import re
from uuid import UUID

from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.schemas.ad_jobs import JobCreate, canonical_id
from app.security.dependencies import authentication_dependency
from app.security.errors import MissingAccessToken, InvalidAccessToken, AuthenticationUnavailable
from app.security.jwt import AuthenticatedUser
from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.ad_jobs import OwnerRuntime

FIELDS = ('menu_ids','featured_menu_id','session_id','source_asset_id','mood','promotion','idempotency_key','limit','after','after_version')
ERRORS = {
 'AUTHENTICATION_REQUIRED': (401,'An authenticated session is required.'),
 'INVALID_QUERY': (400,'Invalid query parameters.'),
 'VALIDATION_ERROR': (422,'Invalid advertisement request.'),
 'INVALID_SELECTION': (422,'The selected store data cannot be used.'),
 'REQUEST_TOO_LARGE': (413,'Request body is too large.'),
 'STORE_NOT_FOUND': (404,'Store not found.'),
 'JOB_NOT_FOUND': (404,'Job not found.'),
 'IDEMPOTENCY_CONFLICT': (409,'This idempotency key was used for different input.'),
 'SERVICE_UNAVAILABLE': (503,'Owner service is temporarily unavailable.'),
 'INTERNAL_ERROR': (500,'Owner operation could not be completed.'),
}


def error_response(code, fields=()):
    if code not in ERRORS:
        code = 'INTERNAL_ERROR'
    status,message = ERRORS[code]
    headers = {'Cache-Control':'no-store'}
    if status==401:
        headers['WWW-Authenticate']='Bearer'
    return JSONResponse(status_code=status,headers=headers,content={
        'error':{'code':code,'message':message,'fields':[name for name in FIELDS if name in fields]}})


class OwnerRoute(APIRoute):
    error_response=staticmethod(error_response)
    def get_route_handler(self):
        original = super().get_route_handler()
        async def handler(request):
            try:
                response = await original(request)
            except (MissingAccessToken,InvalidAccessToken):
                response = self.error_response('AUTHENTICATION_REQUIRED')
            except AuthenticationUnavailable:
                response = self.error_response('SERVICE_UNAVAILABLE')
            except OwnerError as error:
                response = self.error_response(error.code,error.fields)
            except TimeoutError:
                response = self.error_response('SERVICE_UNAVAILABLE')
            except Exception:
                response = self.error_response('INTERNAL_ERROR')
            response.headers['Cache-Control']='no-store'
            return response
        return handler


class OwnerNoStoreMiddleware:
    def __init__(self, app):
        self.app = app
    async def __call__(self, scope, receive, send):
        async def no_store(message):
            if message['type']=='http.response.start' and scope.get('path','').startswith('/owner/'):
                message=dict(message,headers=[(k,v) for k,v in message.get('headers',[])
                    if k.lower()!=b'cache-control']+[(b'cache-control',b'no-store')])
            await send(message)
        await self.app(scope,receive,no_store)


@asynccontextmanager
async def authorized(request, runtime):
    current = runtime() if callable(runtime) else runtime
    if not isinstance(current,OwnerRuntime):
        raise OwnerUnavailable()
    async with asyncio.timeout(current.deadline_seconds):
        user = await authentication_dependency(current.verifier)(request)
        if not isinstance(user,AuthenticatedUser) or not isinstance(user.user_id,UUID):
            raise InvalidAccessToken()
        yield current,user.user_id


def path_id(request, name):
    try:
        return UUID(canonical_id(request.path_params[name]))
    except (ValueError,KeyError):
        raise OwnerError('INVALID_QUERY') from None


def query(request, allowed):
    values = {}
    for key,value in request.query_params.multi_items():
        if key not in allowed or key in values:
            raise OwnerError('INVALID_QUERY')
        values[key]=value
    return values


def integer(value, name, *, default=None, maximum=100):
    if value is None:
        return default
    if re.fullmatch(r'(0|[1-9][0-9]{0,9})',value) is None:
        raise OwnerError('INVALID_QUERY',(name,))
    number=int(value)
    if number>maximum or (name=='limit' and number<1):
        raise OwnerError('INVALID_QUERY',(name,))
    return number


def unique_object(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError()
        result[key]=value
    return result


async def job_input(request):
    if (len(request.headers.getlist('content-type'))!=1
            or request.headers['content-type'].split(';',1)[0].strip().lower()!='application/json'
            or request.headers.get('content-encoding','identity').lower()!='identity'):
        raise OwnerError('VALIDATION_ERROR')
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>16384:
            raise OwnerError('REQUEST_TOO_LARGE')
        body.extend(chunk)
    def bad_constant(value):
        raise ValueError()
    try:
        value=json.loads(body.decode('utf-8'),object_pairs_hook=unique_object,parse_constant=bad_constant)
        return JobCreate.model_validate(value)
    except ValidationError as error:
        fields=[p['loc'][0] for p in error.errors(include_input=False,include_context=False) if p['loc']]
        raise OwnerError('VALIDATION_ERROR',[name for name in FIELDS if name in fields]) from None
    except (ValueError,UnicodeError,RecursionError):
        raise OwnerError('VALIDATION_ERROR') from None
