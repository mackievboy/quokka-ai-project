"""Internal publication invariants; no .env, real publisher, or external requests."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from app.services.sns_publication import (
    ExcludedImage, PreparedPublication, PublicationError, PublicationItem,
    PublicationService, PublishReceipt, RemotePublication, SendClaim,
)


def item():
    return PublicationItem(uuid4(), uuid4(), uuid4(), 1, 1, uuid4(), 'a'*64, 'b'*64, 'c'*64)


def plan(**changes):
    values = dict(request_id=uuid4(), account_id='123', container_id='456',
                  caption='Synthetic final caption', items=(item(), item(), item()),
                  included_indexes=(0, 2), excluded_images=(ExcludedImage(1, 'container_error'),),
                  expires_at=datetime.now(timezone.utc)+timedelta(minutes=10))
    return PreparedPublication(**{**values, **changes})


class PublicationDataTests(unittest.TestCase):
    def test_order_full_text_and_approval_binding_survive_roundtrip(self):
        value = plan()
        decoded = PreparedPublication.from_data(value.data())
        self.assertEqual(decoded, value)
        self.assertEqual(decoded.sha256, value.sha256)
        self.assertEqual(decoded.caption, 'Synthetic final caption')
        self.assertEqual(decoded.items[2].approval_id, value.items[2].approval_id)
        self.assertEqual(decoded.included_indexes, (0, 2))

    def test_single_fallback_is_derived_from_final_selection(self):
        value = plan(included_indexes=(2,), excluded_images=(
            ExcludedImage(0, 'image_rejected'), ExcludedImage(1, 'container_error')))
        self.assertTrue(value.single_image_fallback)
        single = plan(items=(item(),), included_indexes=(0,), excluded_images=())
        self.assertFalse(single.single_image_fallback)

    def test_invalid_partition_order_duplicate_or_boolean_index_rejected(self):
        for indexes, excluded in (
            ((2, 0), (ExcludedImage(1, 'container_error'),)),
            ((0, 0), (ExcludedImage(1, 'container_error'), ExcludedImage(2, 'container_error'))),
            ((True, 2), (ExcludedImage(0, 'container_error'),)),
            ((0,), (ExcludedImage(1, 'container_error'),)),
            ((0, 2), (ExcludedImage(0, 'container_error'),)),
            ((), ()),
        ):
            with self.subTest(indexes=indexes), self.assertRaises(PublicationError):
                plan(included_indexes=indexes, excluded_images=excluded)

    def test_duplicate_source_job_and_unbounded_plan_rejected(self):
        first = item()
        with self.assertRaises(PublicationError):
            plan(items=(first, replace(first, approval_id=uuid4()), item()))
        with self.assertRaises(PublicationError):
            plan(caption='x'*2201)
        with self.assertRaises(PublicationError):
            plan(items=tuple(item() for _ in range(11)))

    def test_fingerprint_changes_with_caption_container_order_and_attempt(self):
        value = plan()
        for changed in (
            replace(value, caption='Another approved caption'),
            replace(value, container_id='999'),
            replace(value, items=(value.items[2], value.items[1], value.items[0])),
            replace(value, items=(replace(value.items[0], sns_attempt=2), *value.items[1:])),
        ):
            self.assertNotEqual(changed.sha256, value.sha256)

    def test_invalid_ids_hashes_timestamps_and_reasons_hide_input(self):
        for changes in ({'account_id':'PRIVATE/path'}, {'container_id':'PRIVATE?token'},
                        {'caption':' '}, {'expires_at':datetime.now()}):
            with self.assertRaises(PublicationError) as caught:
                plan(**changes)
            self.assertNotIn('PRIVATE', str(caught.exception))
        with self.assertRaises(PublicationError):
            replace(item(), asset_sha256='PRIVATE')
        with self.assertRaises(PublicationError):
            ExcludedImage(0, 'PRIVATE_PROVIDER_MESSAGE')

    def test_repr_and_serialized_copy_do_not_leak_or_mutate_saved_input(self):
        value = plan()
        self.assertNotIn(value.caption, repr(value))
        data = value.data()
        data['items'][0]['asset_sha256'] = 'f'*64
        self.assertEqual(value.items[0].asset_sha256, 'a'*64)
        with self.assertRaises(PublicationError):
            PreparedPublication.from_data({'private':'SECRET'})


class PublicationServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plan = plan()
        self.claim = SendClaim(self.plan, uuid4())
        self.repo, self.publisher = AsyncMock(), AsyncMock()
        self.repo.claim.return_value = self.claim
        self.repo.get.return_value = {'state':'published'}
        self.publisher.publish.return_value = PublishReceipt('789')
        self.service = PublicationService(self.repo, self.publisher, timeout_seconds=1)

    async def test_no_publisher_call_until_persisted_claim_returns(self):
        events = []
        async def claim(identity):
            events.append('claim_committed')
            return self.claim
        async def publish(value):
            self.assertEqual(events, ['claim_committed'])
            self.assertEqual(value, self.plan)
            events.append('publish')
            return PublishReceipt('789')
        self.repo.claim.side_effect, self.publisher.publish.side_effect = claim, publish
        await self.service.send(self.plan.request_id)
        self.repo.complete.assert_awaited_once_with(self.claim, '789')
        self.assertEqual(events, ['claim_committed', 'publish'])

    async def test_claim_or_save_failure_never_calls_publisher(self):
        self.repo.save.side_effect = PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
        with self.assertRaises(PublicationError):
            await self.service.prepare(self.plan)
        self.repo.claim.side_effect = PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
        with self.assertRaises(PublicationError):
            await self.service.send(self.plan.request_id)
        self.publisher.publish.assert_not_awaited()

    async def test_already_claimed_or_blocked_request_never_sends(self):
        self.repo.claim.return_value = None
        await self.service.send(self.plan.request_id)
        self.publisher.publish.assert_not_awaited()
        self.repo.complete.assert_not_awaited()

    async def test_lost_reply_or_failed_result_commit_is_unknown_without_retry(self):
        for failure in ('remote', 'database'):
            self.publisher.publish.side_effect = TimeoutError('PRIVATE_REPLY') if failure == 'remote' else None
            self.repo.complete.side_effect = PublicationError('PRIVATE_DATABASE') if failure == 'database' else None
            with self.assertRaises(PublicationError) as caught:
                await self.service.send(self.plan.request_id)
            self.assertEqual(caught.exception.code, 'PUBLICATION_RESULT_UNKNOWN')
            self.assertNotIn('PRIVATE', str(caught.exception))
        self.assertEqual(self.publisher.publish.await_count, 2)  # one per independent test case
        self.assertEqual(self.repo.uncertain.await_count, 2)

    async def test_cancellation_marks_uncertain_and_propagates(self):
        self.publisher.publish.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.service.send(self.plan.request_id)
        self.repo.uncertain.assert_awaited_once_with(self.claim)
        self.repo.complete.assert_not_awaited()

    async def test_invalid_publish_result_never_marks_success(self):
        self.publisher.publish.return_value = {'id':'unvalidated'}
        with self.assertRaises(PublicationError):
            await self.service.send(self.plan.request_id)
        self.repo.complete.assert_not_awaited()
        self.repo.uncertain.assert_awaited_once()

    async def test_reconcile_reads_same_saved_container_without_publishing(self):
        self.repo.get.side_effect = [
            {'state':'unknown', 'plan':deepcopy(self.plan.data())},
            {'state':'published_id_unknown'}]
        self.publisher.lookup.return_value = RemotePublication('PUBLISHED')
        result = await self.service.reconcile(self.plan.request_id)
        self.assertEqual(result['state'], 'published_id_unknown')
        self.publisher.lookup.assert_awaited_once_with(self.plan)
        self.repo.reconcile.assert_awaited_once_with(self.plan.request_id, self.plan.sha256, 'PUBLISHED')
        self.publisher.publish.assert_not_awaited()

    async def test_expired_dispatch_does_not_start_network_request(self):
        expired = replace(self.plan, expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
        self.repo.claim.return_value = SendClaim(expired, uuid4())
        with self.assertRaises(PublicationError):
            await self.service.send(self.plan.request_id)
        self.publisher.publish.assert_not_awaited()

    def test_configuration_requires_bounded_explicit_timeout(self):
        for value in (True, 0, -1, float('nan'), 121):
            with self.assertRaises(PublicationError):
                PublicationService(self.repo, self.publisher, timeout_seconds=value)


if __name__ == '__main__':
    unittest.main()
