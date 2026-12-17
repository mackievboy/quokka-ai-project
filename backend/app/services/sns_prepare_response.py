"""Consumer of #76 18c09ac prepare-success draft; no new wire contract or retry."""
from datetime import datetime, timedelta, timezone
import inspect
from uuid import UUID

from app.services.sns_preparation import PreparationEvidence, PreparationLease, PreparationReply
from app.services.sns_prepare_trace import prepare_trace
from app.services.sns_publication import (
    ExcludedImage, PreparedPublication, PublicationError, aware, canonical, require,
)


REQUIRED = frozenset(('result','request_id','prepare_call_id','account_id','container_id',
    'included_indexes','excluded_images','single_image_fallback','caption','prepared_at',
    'execution_finished_at','expires_at'))
EXCLUSION = frozenset(('index','reason','http_status','meta_code','meta_subcode'))


def utc_timestamp(value):
    require(type(value) is str, 'INVALID_PREPARATION_RESPONSE')
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0),
            'INVALID_PREPARATION_RESPONSE')
    return aware(parsed)


class SNSPrepareResponseDecoder:
    """Mandatory server clock policy; no default skew or classification of errors.

    clock_policy(lease, evidence) is async and must return strict True after
    checking remote finish vs Backend deadline/receive time under an independently
    approved clock-sync/skew policy. A server timestamp alone is not that policy.
    PreparationService's current-authority/content/caption approval checks remain
    mandatory. This decoder never issues/reserves the wire call UUID.
    """
    def __init__(self, *, clock_policy, clock=None):
        require(callable(clock_policy) and (clock is None or callable(clock)),
                'INVALID_PUBLICATION_CONFIGURATION')
        self.clock_policy = clock_policy
        self.clock = clock if clock is not None else lambda: datetime.now(timezone.utc)

    async def __call__(self, lease, payload, response):
        try:
            received_at = aware(self.clock())
            require(type(lease) is PreparationLease, 'INVALID_PREPARATION_RESPONSE')
            lease.__post_init__()
            require(type(payload) is dict and type(response) is dict
                    and REQUIRED <= response.keys(), 'INVALID_PREPARATION_RESPONSE')
            images = payload['images']
            require(type(images) is list and 1 <= len(images) <= 10
                    and len(images) == len(lease.spec.items), 'PREPARATION_REPLY_MISMATCH')
            require(response['result'] == 'prepared'
                    and response['request_id'] == payload['request_id'] == str(lease.spec.request_id)
                    and type(payload['prepare_call_id']) is str, 'PREPARATION_REPLY_MISMATCH')
            call_id = UUID(payload['prepare_call_id'])
            require(response['prepare_call_id'] == str(call_id) and call_id != lease.token
                    and response['account_id'] == lease.spec.account_id
                    and utc_timestamp(payload['deadline_at']) == aware(lease.deadline_at),
                    'PREPARATION_REPLY_MISMATCH')
            included, excluded = response['included_indexes'], response['excluded_images']
            require(type(included) is list and type(excluded) is list
                    and 1 <= len(included) <= len(images) and len(excluded) <= len(images),
                    'INVALID_PREPARATION_RESPONSE')
            exclusions = []
            for entry in excluded:
                require(type(entry) is dict and EXCLUSION <= entry.keys(),
                        'INVALID_PREPARATION_RESPONSE')
                exclusions.append(ExcludedImage(**{key:entry[key] for key in EXCLUSION}))
            prepared = utc_timestamp(response['prepared_at'])
            finished = utc_timestamp(response['execution_finished_at'])
            expiry = utc_timestamp(response['expires_at'])
            require(prepared <= finished and expiry == prepared+timedelta(hours=24),
                    'INVALID_PREPARATION_RESPONSE')
            evidence = PreparationEvidence(call_id, prepared, finished, received_at,
                                           aware(lease.deadline_at), expiry)
            evidence.data()
            plan = PreparedPublication(lease.spec.request_id, response['account_id'],
                response['container_id'], response['caption'], lease.spec.items,
                tuple(included), tuple(exclusions), expiry)
            require(type(response['single_image_fallback']) is bool
                    and response['single_image_fallback'] == plan.single_image_fallback,
                    'INVALID_PREPARATION_RESPONSE')
            # Unknown JSON fields are deliberately neither retained nor used.
            # Do not apply this forward-compatibility rule to enums or required values.
            reply = PreparationReply(lease.spec.request_id, lease.attempt, lease.token,
                                     'prepared', plan, evidence=evidence,
                                     trace=prepare_trace(lease,payload,200,response)).bounded(lease)
            reply.check(lease)
            canonical(reply.data())
            verdict = self.clock_policy(lease, evidence)
            require(inspect.isawaitable(verdict), 'INVALID_PREPARATION_CLOCK_POLICY')
            require(await verdict is True, 'PREPARATION_CLOCK_UNCONFIRMED')
            return reply
        except PublicationError:
            raise
        except Exception:
            raise PublicationError('INVALID_PREPARATION_RESPONSE') from None
