"""Bound, sanitized consumer evidence for #121; never a retry authorization."""
from dataclasses import dataclass
import re
from uuid import UUID

from app.services.sns_publication import PublicationError, canonical, identifier, require

FIELDS = frozenset(('prepare_request_id', 'outcome', 'meta_attempted',
                    'meta_request_id', 'container_id', 'error_code'))
PRECHECK = {400: 'INVALID_REQUEST', 401: 'UNAUTHORIZED', 503: 'SERVICE_UNAVAILABLE'}
PRECHECK_CODES = {**{status: (code,) for status, code in PRECHECK.items()},
                  409: ('DEADLINE_TOO_CLOSE', 'IMAGE_URL_EXPIRING'), 422: ('CAPTION_INVALID',)}


@dataclass(frozen=True, repr=False)
class PrepareTrace:
    request_id: UUID
    prepare_call_id: UUID
    response_bound: bool
    http_status: int
    prepare_request_id: str
    outcome: str
    meta_attempted: bool | None
    meta_request_id: str | None
    container_id: str | None
    error_code: str | None

    def data(self):
        code = 'INVALID_PREPARATION_TRACE'
        require(isinstance(self.request_id, UUID) and isinstance(self.prepare_call_id, UUID)
                and type(self.response_bound) is bool and type(self.http_status) is int
                and self.http_status in (200, 400, 401, 409, 422, 424, 500, 503), code)
        require(type(self.prepare_request_id) is str and re.fullmatch(
            r'[A-Za-z0-9._:-]{1,128}', self.prepare_request_id), code)
        require(self.meta_attempted is None or type(self.meta_attempted) is bool, code)
        require(self.meta_request_id is None or (type(self.meta_request_id) is str and re.fullmatch(
            r'[A-Za-z0-9._+/=-]{1,256}', self.meta_request_id)), code)
        if self.container_id is not None:
            identifier(self.container_id)
        require(self.outcome in ('PREPARED', 'PRECHECK_FAILED', 'META_REJECTED', 'META_UNKNOWN'), code)
        if self.outcome == 'PREPARED':
            require(self.http_status == 200 and self.response_bound and self.meta_attempted is True
                    and self.container_id is not None and self.error_code is None, code)
        else:
            require(self.http_status != 200 and type(self.error_code) is str
                    and re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}', self.error_code), code)
        if self.outcome == 'PRECHECK_FAILED':
            require(self.meta_attempted is False and self.meta_request_id is None
                    and self.container_id is None
                    and self.error_code in PRECHECK_CODES.get(self.http_status, ()), code)
        if self.outcome == 'META_REJECTED':
            require(self.meta_attempted is True and self.http_status in (422, 424), code)
        if self.meta_attempted is False:
            require(self.meta_request_id is None and self.container_id is None, code)
        if not self.response_bound:
            precheck = (self.outcome == 'PRECHECK_FAILED'
                        and PRECHECK.get(self.http_status) == self.error_code)
            unknown = (self.http_status == 500 and self.outcome == 'META_UNKNOWN'
                       and self.error_code == 'INTERNAL_ERROR' and self.meta_attempted is None
                       and self.meta_request_id is None and self.container_id is None)
            require(precheck or unknown, code)
        result = dict(request_id=str(self.request_id), prepare_call_id=str(self.prepare_call_id),
            response_bound=self.response_bound, http_status=self.http_status,
            **{name: getattr(self, name) for name in FIELDS})
        canonical(result)
        return result


class PrepareHTTPFailure(PublicationError):
    def __init__(self, trace):
        require(type(trace) is PrepareTrace and trace.http_status != 200,
                'INVALID_PREPARATION_TRACE')
        trace.data()
        super().__init__('PREPARATION_HTTP_FAILURE')
        self.trace = trace


def prepare_trace(lease, payload, status, body):
    """Legacy bodies stay legacy. Partial/new malformed traces fail closed.

    request_id and prepare_call_id are the authoritative correlation fields.
    prepare_request_id is producer evidence, not an authentication/idempotency key.
    Error messages, arbitrary fields, signed URLs and unknown keys are discarded.
    """
    try:
        require(type(body) is dict, 'INVALID_PREPARATION_TRACE')
        if not (FIELDS - {'container_id'}).intersection(body):
            return None
        require(FIELDS <= body.keys(), 'INVALID_PREPARATION_TRACE')
        lease.__post_init__()
        call_id = UUID(payload['prepare_call_id'])
        require(payload['request_id'] == str(lease.spec.request_id) and call_id != lease.token,
                'PREPARATION_REPLY_MISMATCH')
        has_request, has_call = 'request_id' in body, 'prepare_call_id' in body
        require(has_request == has_call, 'PREPARATION_REPLY_MISMATCH')
        if has_request:
            require(body['request_id'] == payload['request_id']
                    and body['prepare_call_id'] == str(call_id), 'PREPARATION_REPLY_MISMATCH')
        if status != 200:
            error = body.get('error')
            require(type(error) is dict and type(error.get('message')) is str
                    and type(error.get('fields')) is list
                    and error.get('code') == body['error_code'], 'INVALID_PREPARATION_TRACE')
        else:
            require(body.get('result') == 'prepared', 'INVALID_PREPARATION_TRACE')
        trace = PrepareTrace(lease.spec.request_id, call_id, has_request, status,
                             **{name: body[name] for name in FIELDS})
        trace.data()
        return trace
    except PublicationError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError):
        raise PublicationError('INVALID_PREPARATION_TRACE') from None
