"""Dispatch claims never send HTTP or authorize replay after an uncertain commit."""
from contextlib import asynccontextmanager
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,patch
from uuid import uuid4

from app.services.ad_execution import ExecutionError
from app.services.archive_dispatch import ArchiveDispatch


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.actor,self.handler=uuid4(),uuid4()
        self.binding=SimpleNamespace(job_id=uuid4(),image_job_id=uuid4())
        self.prepared=SimpleNamespace(submission={'synthetic':True},submission_sha256='a'*64)
        self.sources=SimpleNamespace(resolver=lambda actor:AsyncMock(return_value=self.prepared),
            _row=AsyncMock(return_value={'handler_id':self.handler,'submission_sha256':'a'*64}),
            authorized_submission=AsyncMock(return_value={'submission_sha256':'a'*64}))
        self.c=AsyncMock();self.c.fetchval.return_value=True
        self.commit_error=None
        @asynccontextmanager
        async def transaction():
            yield
            if self.commit_error:raise self.commit_error
        self.c.transaction=transaction
        @asynccontextmanager
        async def acquire():yield self.c
        self.dispatch=ArchiveDispatch(SimpleNamespace(acquire=acquire),self.sources)
        self.audit=patch('app.services.archive_dispatch.audit',new=AsyncMock())
        self.audit.start();self.addCleanup(self.audit.stop)

    async def claim(self):
        return await self.dispatch.claim(self.actor,self.binding,handler_id=self.handler,remaining=2)

    async def test_payload_only_after_successful_consumption_commit(self):
        result=await self.claim()
        self.assertEqual(result['action'],'submit')
        self.assertEqual(result['submission'],self.prepared.submission)
        self.c.fetchval.return_value=False
        replay=await self.claim()
        self.assertEqual(replay['action'],'lookup_only')
        self.assertEqual(replay['image_job_id'],result['image_job_id'])
        self.assertNotIn('submission',replay)

    async def test_commit_reply_lost_or_cancellation_returns_no_submit_permission(self):
        import asyncio
        for failure in (TimeoutError(),asyncio.CancelledError()):
            self.commit_error=failure
            with self.assertRaises(asyncio.CancelledError if isinstance(failure,asyncio.CancelledError) else ExecutionError):
                await self.claim()
        self.commit_error=None;self.c.fetchval.return_value=False
        self.assertEqual((await self.claim())['action'],'lookup_only')

    async def test_wrong_handler_or_changed_fingerprint_never_consumes(self):
        for row in ({'handler_id':uuid4(),'submission_sha256':'a'*64},
                    {'handler_id':self.handler,'submission_sha256':'b'*64}):
            self.sources._row.return_value=row
            with self.assertRaises(ExecutionError):await self.claim()
        self.c.fetchval.assert_not_awaited()

    async def test_approval_and_consumption_roles_are_separate(self):
        expiry=datetime.now(timezone.utc)+timedelta(minutes=1)
        with self.assertRaises(ExecutionError):
            await self.dispatch.approve(self.actor,self.binding,handler_id=self.handler,
                expires_at=expiry,authorize=AsyncMock(return_value=True),remaining=2)
        self.dispatch.approver=True
        with self.assertRaises(ExecutionError):await self.claim()
        policy=AsyncMock(return_value=True)
        result=await self.dispatch.approve(self.actor,self.binding,handler_id=self.handler,
            expires_at=expiry,authorize=policy,remaining=2)
        self.assertTrue(result['approved'])
        self.assertNotIn('submission',result)
        self.sources.authorized_submission.assert_awaited_once()
        with self.assertRaises(ExecutionError):
            await self.dispatch.approve(self.actor,self.binding,handler_id=self.handler,
                expires_at=datetime.now(timezone.utc)-timedelta(seconds=1),authorize=policy,remaining=2)

    async def test_bad_source_or_engine_prevents_consumption(self):
        self.sources._row.side_effect=ExecutionError('ARCHIVE_ENGINE_NOT_APPROVED')
        with self.assertRaises(ExecutionError):await self.claim()
        self.c.fetchval.assert_not_awaited()
