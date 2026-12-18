"""Opt-in #76 HTTP consumer. No router, credential issuance or automatic retry."""
import asyncio
from http.cookiejar import CookieJar
import ssl
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from app.services.llm_client import _NoCookies, _json
from app.services.r2_reader import _private_request, _protect_http_logs
from app.services.sns_prepare_trace import PrepareHTTPFailure, prepare_trace
from app.services.sns_publication import (
    PUBLISH_CONFIGURATION_ERROR, PublicationError, PublishReceipt, RemotePublication, canonical, require,
)


def sns_origin(origin):
    try:
        require(type(origin) is str and not any(ord(c) <= 32 or ord(c) >= 127 for c in origin)
                and not any(c in origin for c in '\\?#'), 'INVALID_PUBLICATION_CONFIGURATION')
        parsed = urlsplit(origin)
        require(parsed.scheme == 'https' and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
                and parsed.path in ('', '/')
                and (parsed.port is None or 1 <= parsed.port <= 65535),
                'INVALID_PUBLICATION_CONFIGURATION')
        httpx.URL(origin)
    except (ValueError, httpx.InvalidURL):
        raise PublicationError('INVALID_PUBLICATION_CONFIGURATION') from None
    return origin.rstrip('/')


def service_token(token):
    require(type(token) is str and 32 <= len(token) <= 8192
            and all(32 < ord(c) < 127 for c in token), 'SNS_SERVICE_AUTH_UNAVAILABLE')
    return token


def sns_http_client(timeout, ssl_context=None, transport=None):
    require(ssl_context is None or (isinstance(ssl_context, ssl.SSLContext)
            and ssl_context.check_hostname and ssl_context.verify_mode == ssl.CERT_REQUIRED),
            'INVALID_PUBLICATION_CONFIGURATION')
    verify = True if ssl_context is None else ssl_context
    limits = httpx.Limits(max_connections=1, max_keepalive_connections=0)
    if transport is None:
        transport = httpx.AsyncHTTPTransport(verify=verify, trust_env=False, retries=0, limits=limits)
    client = httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False,
        cookies=CookieJar(policy=_NoCookies()), timeout=timeout, limits=limits,
    )
    _protect_http_logs()
    return client


async def sns_json_response(response, limit_bytes):
    require(len(response.headers.get_list('content-type')) == 1
            and response.headers['content-type'].split(';')[0].strip().lower()
            == 'application/json', 'SNS_HTTP_RESULT_UNKNOWN')
    require(response.headers.get('content-encoding', 'identity') == 'identity',
            'SNS_HTTP_RESULT_UNKNOWN')
    data = bytearray()
    async for chunk in response.aiter_raw():
        require(len(data) + len(chunk) <= limit_bytes, 'SNS_HTTP_RESULT_UNKNOWN')
        data.extend(chunk)
    result = _json(data)
    require(type(result) is dict, 'SNS_HTTP_RESULT_UNKNOWN')
    return result


def publish_error_receipt(claim, status, body):
    unknown = 'SNS_HTTP_RESULT_UNKNOWN'
    error = body.get('error')
    sent = body.get('media_publish_sent')
    require(type(error) is dict and type(sent) is bool, unknown)
    require({'code', 'message', 'fields'} <= error.keys() <= {'code', 'message', 'fields', 'meta'}
            and type(error['code']) is str and type(error['message']) is str
            and type(error['fields']) is list and all(type(field) is str for field in error['fields']), unknown)

    envelope = {'error', 'media_publish_sent'}
    code = error['code']
    unbound_codes = {400: 'INVALID_REQUEST', 401: 'UNAUTHORIZED', 503: 'SERVICE_UNAVAILABLE'}
    if body.keys() == envelope and sent is False and 'meta' not in error and unbound_codes.get(status) == code:
        raise PublicationError(PUBLISH_CONFIGURATION_ERROR)
    identifiers = claim.authorization()
    require(body.keys() == envelope | identifiers.keys()
            and all(body[name] == value for name, value in identifiers.items()), unknown)
    meta = error.get('meta', {})
    require(type(meta) is dict and meta.keys() <= {'http_status', 'code', 'subcode'}, unknown)
    try:
        return PublishReceipt(
            None, claim.plan.account_id, claim.plan.container_id, claim.token, claim.plan.sha256,
            outcome='rejected' if sent else 'not_sent', media_publish_sent=sent, error_code=code,
            http_status=status, meta_http_status=meta.get('http_status'),
            meta_code=meta.get('code'), meta_subcode=meta.get('subcode'),
        )
    except PublicationError:
        raise PublicationError(unknown) from None


class SNSHTTPAdapter:
    """Server-configured destination and async service-token supplier only.

    prepare_source must load a durably reserved, distinct prepare_call_id and
    approved frozen inputs. Producer-owned validators remain mandatory for preparation.
    """

    def __init__(self, origin, *, token_provider, prepare_source,
                 validate_prepare_request, decode_prepare_response,
                 max_response_bytes=65536, transport=None, reserve_prepare_call=None,
                 ssl_context=None):
        self.origin = sns_origin(origin)
        require(all(callable(v) for v in (token_provider, prepare_source,
                    validate_prepare_request, decode_prepare_response)),
                'INVALID_PUBLICATION_CONFIGURATION')
        require(reserve_prepare_call is None or callable(reserve_prepare_call),
                'INVALID_PUBLICATION_CONFIGURATION')
        require(type(max_response_bytes) is int and 0 < max_response_bytes <= 1048576,
                'INVALID_PUBLICATION_CONFIGURATION')
        self.token_provider = token_provider
        self.prepare_source = prepare_source
        self.validate_request = validate_prepare_request
        self.decode_response = decode_prepare_response
        self.limit_bytes = max_response_bytes
        self.transport = transport
        self.ssl_context = ssl_context
        self.reserve_prepare_call = reserve_prepare_call

    async def _call(self, path, payload=None, *, timeout=180, publish_claim=None, prepare_lease=None):
        marker = _private_request.set(True)
        try:
            async with asyncio.timeout(timeout):
                # Token/Secret supply is part of the same total call budget.
                # It may block or be cancelled before any HTTP request exists.
                token = service_token(await self.token_provider())
                body = canonical(payload) if payload is not None else None
                async with sns_http_client(timeout, self.ssl_context, self.transport) as client:
                    async with client.stream('GET' if payload is None else 'POST',
                            self.origin + path, content=body,
                            headers={'Authorization': 'Bearer ' + token,
                                     'Content-Type': 'application/json',
                                     'Accept': 'application/json', 'Accept-Encoding': 'identity'}) as response:
                        if response.status_code == 200:
                            return await sns_json_response(response, self.limit_bytes)
                        if prepare_lease is not None and response.status_code in (400,401,409,422,424,500,503):
                            error_body = await sns_json_response(response, self.limit_bytes)
                            trace = prepare_trace(prepare_lease,payload,response.status_code,error_body)
                            require(trace is not None,'SNS_HTTP_RESULT_UNKNOWN')
                            raise PrepareHTTPFailure(trace)
                        require(publish_claim is not None and response.status_code in (400, 401, 409, 424, 503),
                                'SNS_HTTP_RESULT_UNKNOWN')
                        error_body = await sns_json_response(response, self.limit_bytes)
                        return publish_error_receipt(publish_claim, response.status_code, error_body)
        except asyncio.CancelledError:
            raise
        except PublicationError:
            raise
        except Exception:
            raise PublicationError('SNS_HTTP_RESULT_UNKNOWN') from None
        finally:
            _private_request.reset(marker)

    async def publish(self, claim):
        claim.__post_init__()
        value = await self._call('/instagram/publish', claim.authorization(), publish_claim=claim)
        if isinstance(value, PublishReceipt):
            return value
        require(value.keys() <= {'result', 'account_id', 'container_id', 'send_id',
                                 'plan_hash', 'media_id'}, 'INVALID_PUBLICATION_RESULT')
        require(value.get('result') in ('published', 'already_published', 'uncertain'),
                'INVALID_PUBLICATION_RESULT')
        try:
            receipt = PublishReceipt(value.get('media_id'), value['account_id'],
                value['container_id'], UUID(value['send_id']), value['plan_hash'],
                outcome=value['result'], media_publish_sent=value['result'] != 'already_published')
            receipt.check_claim(claim)
            return receipt
        except (KeyError, TypeError, ValueError, AttributeError):
            raise PublicationError('INVALID_PUBLICATION_RESULT') from None

    async def lookup(self, plan):
        plan.__post_init__()
        value = await self._call('/instagram/reconcile',
            dict(account_id=plan.account_id, container_id=plan.container_id))
        require(set(value) == {'account_id', 'container_id', 'status_code'}
                and (value['account_id'], value['container_id']) ==
                    (plan.account_id, plan.container_id), 'INVALID_PUBLICATION_RESULT')
        return RemotePublication(value['status_code'], value['account_id'], value['container_id'])

    async def limit(self):
        value = await self._call('/instagram/limit')
        require(set(value) == {'used', 'total', 'window_seconds', 'remaining'}
                and all(type(v) is int and 0 <= v <= 2147483647 for v in value.values())
                and value['window_seconds'] > 0
                and value['remaining'] == max(value['total'] - value['used'], 0),
                'INVALID_PUBLICATION_RESULT')
        return value

    async def preview(self,store):
        value=await self._call('/instagram/preview',{'store':store},timeout=30)
        require(type(value) is dict and set(value)=={'caption'},'INVALID_PREPARATION_RESPONSE')
        from app.services.sns_caption_consent import caption_digest
        caption_digest(value['caption'])
        return value['caption']

    async def preview_many(self,stores,region):
        require(type(stores) is list and 2<=len(stores)<=10 and type(region) is str
                and bool(region.strip()),'INVALID_PREPARATION_RESPONSE')
        value=await self._call('/instagram/preview',{'stores':stores,'region':region},timeout=30)
        require(type(value) is dict and set(value)=={'caption'},'INVALID_PREPARATION_RESPONSE')
        from app.services.sns_caption_consent import caption_digest
        caption_digest(value['caption'])
        return value['caption']

    async def prepare(self, lease, *, url_expires_at):
        lease.__post_init__()
        reserved = await self.reserve_prepare_call(lease) if self.reserve_prepare_call is not None else None
        if self.reserve_prepare_call is not None:
            require(isinstance(reserved, UUID) and reserved != lease.token,
                    'PREPARATION_REPLY_MISMATCH')
        payload = await self.prepare_source(lease, url_expires_at=url_expires_at)
        # Owned JSON copy before validation/I/O. Never expose the DB fencing token.
        payload = _json(canonical(payload))
        if self.reserve_prepare_call is not None:
            require(type(payload) is dict and payload.get('prepare_call_id', str(reserved)) == str(reserved),
                    'PREPARATION_REPLY_MISMATCH')
            payload['prepare_call_id'] = str(reserved)
        try:
            call_id = UUID(payload['prepare_call_id'])
            require(call_id != lease.token
                    and payload['request_id'] == str(lease.spec.request_id)
                    and payload['deadline_at'] == lease.deadline_at.isoformat()
                    and payload['url_expires_at'] == url_expires_at.isoformat(),
                    'PREPARATION_REPLY_MISMATCH')
            require(await self.validate_request(lease, payload) is True,
                    'INVALID_PUBLICATION')
            value = await self._call('/instagram/prepare', payload, timeout=1020, prepare_lease=lease)
            require(value.get('request_id') == payload['request_id']
                    and value.get('prepare_call_id') == str(call_id),
                    'PREPARATION_REPLY_MISMATCH')
            reply = await self.decode_response(lease, payload, value)
            reply = reply.bounded(lease)
            reply.check(lease)
            return reply
        except (KeyError, TypeError, ValueError, AttributeError):
            raise PublicationError('INVALID_PUBLICATION_RESULT') from None
