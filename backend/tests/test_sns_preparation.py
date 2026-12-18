"""Synthetic preparation reply/fencing/deadline boundaries; no Meta or URLs."""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from app.services.sns_publication import PublicationError
from app.services.sns_preparation import PreparationSpec,PreparationLease,PreparationReply,PreparationService
from test_sns_publication import plan


class PreparationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plan=plan()
        now=datetime.now(timezone.utc)
        self.spec=PreparationSpec(self.plan.request_id,self.plan.account_id,self.plan.items,'f'*64,now+timedelta(hours=1))
        self.lease=PreparationLease(self.spec,1,uuid4(),now+timedelta(seconds=960),now+timedelta(seconds=1020),now+timedelta(seconds=1200))
        self.repo,self.producer=AsyncMock(),AsyncMock()
        self.repo.begin.return_value=self.lease;self.repo.finish.return_value=True
        self.reply=PreparationReply(self.spec.request_id,1,self.lease.token,'prepared',self.plan)
        self.producer.prepare.return_value=self.reply
        self.recheck=AsyncMock(return_value=True);self.retry_policy=AsyncMock(return_value=True)
        self.service=PreparationService(self.repo,self.producer,recheck=self.recheck,
            retry_validator=self.retry_policy,validate_reply=AsyncMock(return_value=True))
        self.expiry=now+timedelta(minutes=30)

    async def test_committed_attempt_before_external_call_and_verified_plan_only(self):
        async def prepare(lease,**kwargs):
            self.repo.begin.assert_awaited_once_with(self.spec,retry=False)
            self.assertEqual(lease,self.lease)
            return self.reply
        self.producer.prepare.side_effect=prepare
        await self.service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.materialize.assert_awaited_once_with(self.lease,self.plan)
        self.assertEqual(self.recheck.await_count,2)

    async def test_expiring_url_or_revoked_authority_prevents_begin(self):
        with self.assertRaises(PublicationError):
            await self.service.execute(self.spec,url_expires_at=datetime.now(timezone.utc)+timedelta(minutes=19))
        self.recheck.return_value=False
        with self.assertRaises(PublicationError):await self.service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.begin.assert_not_awaited();self.producer.prepare.assert_not_awaited()

    async def test_meta_expiry_is_capped_before_policy_observation_and_save(self):
        remote=replace(self.plan,expires_at=self.spec.valid_until+timedelta(hours=24))
        self.producer.prepare.return_value=replace(self.reply,plan=remote)
        await self.service.execute(self.spec,url_expires_at=self.expiry)
        expected=replace(self.reply,plan=replace(remote,expires_at=self.spec.valid_until))
        self.service.validate_reply.assert_awaited_once_with(self.lease,expected)
        self.repo.finish.assert_awaited_once_with(self.lease,expected)
        self.repo.materialize.assert_awaited_once_with(self.lease,expected.plan)
        self.assertGreater(remote.expires_at,self.spec.valid_until)

    async def test_other_binding_still_rejected_after_expiry_cap(self):
        self.producer.prepare.return_value=replace(self.reply,plan=replace(
            self.plan,account_id='999',expires_at=self.spec.valid_until+timedelta(hours=24)))
        with self.assertRaises(PublicationError):
            await self.service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.finish.assert_not_awaited()

    async def test_reply_from_other_attempt_or_token_never_materializes(self):
        for reply in (replace(self.reply,attempt=2),replace(self.reply,token=uuid4()),
                      replace(self.reply,request_id=uuid4())):
            self.producer.prepare.return_value=reply
            with self.assertRaises(PublicationError):await self.service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.finish.assert_not_awaited();self.repo.materialize.assert_not_awaited()

    async def test_unknown_timeout_and_cancellation_never_retry(self):
        for error in (TimeoutError(),__import__('asyncio').CancelledError()):
            self.producer.prepare.side_effect=error
            with self.assertRaises(type(error) if not isinstance(error,Exception) else PublicationError):
                await self.service.execute(self.spec,url_expires_at=self.expiry)
        self.assertEqual(self.producer.prepare.await_count,2)
        self.assertEqual(self.repo.uncertain.await_count,2)
        self.repo.materialize.assert_not_awaited()

    async def test_retryable_label_requires_backend_policy(self):
        self.producer.prepare.return_value=PreparationReply(self.spec.request_id,1,self.lease.token,'retryable',error_code='IMAGE_FETCH_FAILED')
        self.retry_policy.return_value=False
        with self.assertRaises(PublicationError):await self.service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.finish.assert_not_awaited()

    async def test_late_correct_reply_is_saved_but_never_published(self):
        self.repo.finish.return_value=False
        with self.assertRaises(PublicationError):await self.service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.finish.assert_awaited_once_with(self.lease,self.reply)
        self.repo.materialize.assert_not_awaited()

    async def test_retry_rechecks_policy_and_requests_new_attempt(self):
        self.producer.prepare.return_value=PreparationReply(self.spec.request_id,1,self.lease.token,'permanent',error_code='CAPTION_INVALID')
        await self.service.execute(self.spec,url_expires_at=self.expiry,retry=True)
        self.repo.begin.assert_awaited_once_with(self.spec,retry=True)
        self.repo.materialize.assert_not_awaited()
