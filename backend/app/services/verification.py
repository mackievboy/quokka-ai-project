"""Verification use case only: no persistence, ownership or automatic retries."""

from dataclasses import dataclass, field
import math

from app.schemas.verification import VerificationInput, VerificationResponse, VerificationResult
from app.security.jwt import AuthenticatedUser, JwtVerifier
from app.security.verification_limits import VerificationLimiter
from app.services.nts import BusinessStatus, BusinessValidation, NtsClient, NtsServiceError


class VerificationForbidden(Exception):
    """Reserved for an agreed eligibility rule; owner membership is not required."""


@dataclass(repr=False)
class VerificationRuntime:
    verifier: JwtVerifier
    client: NtsClient
    limiter: VerificationLimiter = field(default_factory=VerificationLimiter)
    deadline_seconds: float = 12.0

    def __post_init__(self):
        if (type(self.deadline_seconds) not in (int, float)
                or not math.isfinite(self.deadline_seconds) or not 0 < self.deadline_seconds <= 12):
            raise ValueError("Verification deadline must be positive and at most 12 seconds.")

    async def validate(self, user: AuthenticatedUser, values: VerificationInput) -> VerificationResponse:
        # Input and authentication must already have passed. The attempted call
        # consumes the rate budget even on failure; release concurrency only
        # after the client has completed response/stream cancellation cleanup.
        with self.limiter.slot(user.user_id):
            result = await self.client.validate(values.business_number, values.opening_date,
                                                values.representative_name)
            if (not isinstance(result, BusinessValidation) or type(result.matched) is not bool
                    or result.business_number != values.business_number):
                raise NtsServiceError("NTS_INVALID_RESPONSE")
            state = None
            if result.matched:
                if (not isinstance(result.status, BusinessStatus)
                        or result.status.business_number != values.business_number
                        or result.status.state not in {"active", "suspended", "closed"}):
                    raise NtsServiceError("NTS_INVALID_RESPONSE")
                state = result.status.state
            elif result.status is not None:
                raise NtsServiceError("NTS_INVALID_RESPONSE")
            return VerificationResponse(item=VerificationResult(matched=result.matched, business_state=state))
