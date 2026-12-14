"""Call IDs are committed correlation, never authority or a retry permission."""
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.services.sns_preparation import PreparationLease, PreparationRepository, PreparationSpec
from app.services.sns_publication import PublicationError
from test_sns_publication import plan


class PreparationCallTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        saved = plan()
        self.now = datetime.now(timezone.utc)
        spec = PreparationSpec(saved.request_id, saved.account_id, saved.items, 'e'*64,
                               self.now + timedelta(hours=1))
        self.lease = PreparationLease(spec, 1, uuid4(), self.now + timedelta(seconds=960),
            self.now + timedelta(seconds=1020), self.now + timedelta(seconds=1200))
        self.row = dict(token=self.lease.token, input_hash=spec.sha256, state='running',
                       **{key:getattr(self.lease,key) for key in ('deadline_at','timeout_at','lease_until')})
        self.connection = AsyncMock()
        self.connection.fetchrow.side_effect = [self.row, None]
        self.connection.fetchval.side_effect = [1, self.now]
        self.committed = False
        self.commit_error = False

        @asynccontextmanager
        async def transaction():
            yield self.connection
            if self.commit_error:
                raise PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
            self.committed = True

        publications = AsyncMock()
        publications.transaction = transaction
        self.repository = PreparationRepository(publications)

    async def test_commits_distinct_wire_id_and_only_safe_binding(self):
        call_id = await self.repository.reserve_call(self.lease)
        self.assertTrue(self.committed)
        self.assertNotEqual(call_id, self.lease.token)
        args = self.connection.execute.await_args_list[-1].args
        self.assertEqual(args[1:], (self.lease.spec.request_id, 1, self.lease.token,
                                   self.lease.spec.sha256, call_id))
        self.assertNotIn('caption', args[0])

    async def test_reloaded_running_attempt_uses_saved_id_without_insert(self):
        call_id = uuid4()
        self.connection.fetchrow.side_effect = [self.row, dict(token=self.lease.token,
            input_hash=self.lease.spec.sha256, prepare_call_id=call_id)]
        self.assertEqual(await self.repository.reserve_call(self.lease), call_id)
        self.assertEqual(self.connection.execute.await_count, 1)  # only advisory lock

    async def test_commit_ack_failure_does_not_return_wire_id(self):
        self.commit_error = True
        with self.assertRaises(PublicationError) as caught:
            await self.repository.reserve_call(self.lease)
        self.assertEqual(caught.exception.code, 'PUBLICATION_DATABASE_UNAVAILABLE')
        self.assertFalse(self.committed)

    async def test_tampered_lease_cannot_get_or_create_id(self):
        for change in (dict(token=uuid4()), dict(input_hash='a'*64),
                       dict(deadline_at=self.lease.deadline_at+timedelta(seconds=1))):
            self.connection.fetchrow.side_effect = [{**self.row, **change}]
            with self.subTest(change=tuple(change)), self.assertRaises(PublicationError):
                await self.repository.reserve_call(self.lease)
        self.assertEqual(self.connection.execute.await_count, 3)

    async def test_terminal_or_superseded_attempt_is_not_restarted(self):
        for state, latest in (('finished',1), ('unknown',1), ('running',2)):
            self.connection.fetchrow.side_effect = [{**self.row,'state':state}]
            self.connection.fetchval.side_effect = [latest,self.now]
            with self.subTest(state=state, latest=latest), self.assertRaises(PublicationError):
                await self.repository.reserve_call(self.lease)
        self.assertFalse(self.committed)

    async def test_new_request_margin_includes_exact_boundary(self):
        for now in (self.lease.deadline_at-timedelta(seconds=60), self.lease.deadline_at):
            self.connection.fetchrow.side_effect = [self.row]
            self.connection.fetchval.side_effect = [1,now]
            with self.assertRaises(PublicationError):
                await self.repository.reserve_call(self.lease)

    async def test_persisted_wrong_binding_is_rejected_without_replacement(self):
        self.connection.fetchrow.side_effect = [self.row, dict(token=uuid4(),
            input_hash=self.lease.spec.sha256, prepare_call_id=uuid4())]
        with self.assertRaises(PublicationError):
            await self.repository.reserve_call(self.lease)
        self.assertEqual(self.connection.execute.await_count, 1)

    async def test_generated_id_must_never_equal_fencing_token(self):
        with patch('app.services.sns_preparation.uuid4', return_value=self.lease.token):
            with self.assertRaises(PublicationError):
                await self.repository.reserve_call(self.lease)
        self.assertEqual(self.connection.execute.await_count, 1)
