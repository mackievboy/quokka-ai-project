"""Deterministic PR #44 admission tests without sleeps, network or DB."""

from contextlib import ExitStack
import unittest
from uuid import UUID

from app.security.verification_limits import VerificationLimiter, VerificationRateLimited


class VerificationLimitTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.limiter = VerificationLimiter(clock=lambda: self.now)
        self.user = UUID(int=1)

    def call(self, user=None):
        with self.limiter.slot(user or self.user):
            pass

    def test_user_sliding_window_and_rounding(self):
        for now in (0, 10, 20):
            self.now = now
            self.call()
        self.now = 30.1
        with self.assertRaises(VerificationRateLimited) as caught:
            self.call()
        self.assertEqual(caught.exception.retry_after, 30)
        self.now = 59.99
        with self.assertRaises(VerificationRateLimited) as caught:
            self.call()
        self.assertEqual(caught.exception.retry_after, 1)
        self.now = 60
        self.call()
        self.assertEqual(len(self.limiter._attempts), 3)

    def test_global_window_is_shared_across_users_and_remains_bounded(self):
        for identity in range(1, 11):
            for _ in range(3):
                self.call(UUID(int=identity))
        for identity in range(11, 111):
            with self.assertRaises(VerificationRateLimited) as caught:
                self.call(UUID(int=identity))
            self.assertEqual(caught.exception.retry_after, 60)
        self.assertEqual(len(self.limiter._attempts), 30)
        self.assertEqual(len(self.limiter._active), 0)
        self.now = 60
        self.call(UUID(int=111))
        self.assertEqual(len(self.limiter._attempts), 1)

    def test_user_concurrency_has_no_predicted_retry_after(self):
        with self.limiter.slot(self.user):
            with self.assertRaises(VerificationRateLimited) as caught:
                self.call()
            self.assertIsNone(caught.exception.retry_after)
            self.assertEqual(len(self.limiter._attempts), 1)
        self.call()

    def test_global_concurrency_rejects_without_queue_or_counting_denials(self):
        with ExitStack() as stack:
            for identity in range(1, 4):
                stack.enter_context(self.limiter.slot(UUID(int=identity)))
            with self.assertRaises(VerificationRateLimited) as caught:
                self.call(UUID(int=4))
            self.assertIsNone(caught.exception.retry_after)
            self.assertEqual(len(self.limiter._attempts), 3)
        self.call(UUID(int=4))
        self.assertEqual(len(self.limiter._active), 0)

    def test_failure_consumes_attempt_but_returns_concurrency_slot(self):
        for _ in range(3):
            with self.assertRaisesRegex(RuntimeError, "synthetic"):
                with self.limiter.slot(self.user):
                    raise RuntimeError("synthetic")
        self.assertEqual(len(self.limiter._active), 0)
        with self.assertRaises(VerificationRateLimited):
            self.call()

    def test_no_quota_or_active_counter_is_shared_between_apps(self):
        for _ in range(3):
            self.call()
        with VerificationLimiter(clock=lambda: self.now).slot(self.user):
            pass
