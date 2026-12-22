"""Verification use case only: no persistence, ownership or automatic retries."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
import math
from uuid import UUID

from app.schemas.verification import VerificationInput, VerificationResponse, VerificationResult
from app.security.jwt import AuthenticatedUser, JwtVerifier
from app.security.verification_limits import VerificationLimiter
from app.services.nts import BusinessStatus, BusinessValidation, NtsClient, NtsServiceError


class VerificationForbidden(Exception):
    """Reserved for an agreed eligibility rule; owner membership is not required."""


ProofIssuer = Callable[[UUID, str, str, str | None], Awaitable[tuple[str, datetime]]]


@dataclass(repr=False)
class VerificationRuntime:
    verifier: JwtVerifier
    client: NtsClient
    limiter: VerificationLimiter = field(default_factory=VerificationLimiter)
    deadline_seconds: float = 12.0
    proof_issuer: ProofIssuer | None = None
    allowed_proof_states: frozenset[str] = field(default_factory=lambda: frozenset({"active"}))

    def __post_init__(self):
        if (type(self.deadline_seconds) not in (int, float)
                or not math.isfinite(self.deadline_seconds) or not 0 < self.deadline_seconds <= 12):
            raise ValueError("Verification deadline must be positive and at most 12 seconds.")

    async def validate(
        self,
        user: AuthenticatedUser,
        values: VerificationInput,
        *,
        idempotency_key: str | None = None,
    ) -> VerificationResponse:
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
            verification_ref: str | None = None
            expires_at: datetime | None = None
            if (self.proof_issuer is not None and result.matched
                    and state is not None and state in self.allowed_proof_states):
                # Runs strictly inside the shared overall 12s deadline.
                # Never passes representative_name, opening_date, or raw NTS payload.
                # Persistence must succeed before returning verification_ref; transient storage
                # errors surface as 503 VERIFICATION_UNAVAILABLE instead of 500.
                try:
                    verification_ref, expires_at = await self.proof_issuer(
                        user.user_id, values.business_number, state, idempotency_key,
                    )
                except TimeoutError:
                    raise
                except Exception as exc:
                    if getattr(exc, "code", None) in {"SERVICE_UNAVAILABLE", "IDEMPOTENCY_CONFLICT"}:
                        raise NtsServiceError("NTS_UNAVAILABLE") from None
                    raise
            return VerificationResponse(item=VerificationResult(
                matched=result.matched,
                business_state=state,
                verification_ref=verification_ref,
                expires_at=expires_at,
            ))
