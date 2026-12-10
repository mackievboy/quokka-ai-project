"""Single-event-loop, single-process development budget from PR #44."""

from collections import Counter, deque
from contextlib import contextmanager
import math
import time
from uuid import UUID


class VerificationRateLimited(Exception):
    def __init__(self, retry_after: int | None = None):
        self.retry_after = retry_after
        super().__init__("Verification limit exceeded.")


class VerificationLimiter:
    """No await between checking and reserving; no queue or cross-request inputs.

    Only the bounded global window (at most 30 entries) and active user counters
    are retained. This is not a distributed or restart-persistent quota.
    """

    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._attempts = deque()
        self._active = Counter()

    @contextmanager
    def slot(self, user_id: UUID):
        now = self._clock()
        while self._attempts and self._attempts[0][0] <= now - 60:
            self._attempts.popleft()
        if self._active[user_id] >= 1 or sum(self._active.values()) >= 3:
            raise VerificationRateLimited()
        user_attempts = [stamp for stamp, user in self._attempts if user == user_id]
        waits = []
        if len(user_attempts) >= 3:
            waits.append(user_attempts[0] + 60 - now)
        if len(self._attempts) >= 30:
            waits.append(self._attempts[0][0] + 60 - now)
        if waits:
            raise VerificationRateLimited(max(1, math.ceil(max(waits))))
        self._attempts.append((now, user_id))
        self._active[user_id] += 1
        try:
            yield
        finally:
            self._active[user_id] -= 1
            if not self._active[user_id]:
                del self._active[user_id]
