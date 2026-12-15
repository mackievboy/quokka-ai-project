"""Internal publication invariants; no .env, real publisher, or external requests."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from app.services.sns_publication import (
    ExcludedImage, PreparedPublication, PublicationError, PublicationItem,
    PublicationService, PublishReceipt, RemotePublication, SendClaim, fingerprint,
)
from app.services.sns_publication_sql import PublicationRepository


def item():
    return PublicationItem(uuid4(), uuid4(), uuid4(), 1, 1, uuid4(), 'a'*64, 'b'*64, 'c'*64)


def plan(**changes):
    values = dict(request_id=uuid4(), account_id='123', container_id='456',
                  caption='Synthetic final caption', items=(item(), item(), item()),
                  included_indexes=(0, 2), excluded_images=(ExcludedImage(1, 'image_rejected'),),
                  expires_at=datetime.now(timezone.utc)+timedelta(minutes=10))
    return PreparedPublication(**{**values, **changes})


def receipt(claim, **changes):
    values=dict(media_id='789',account_id=claim.plan.account_id,container_id=claim.plan.container_id,
                send_id=claim.token,plan_hash=claim.plan.sha256)
    return PublishReceipt(**{**values,**changes})


class PublicationDataTests(unittest.TestCase):
    def test_exclusion_evidence_roundtrip_and_legacy_fingerprint(self):
        legacy=plan()
        self.assertEqual(legacy.data()['excluded_images'],[{'index':1,'reason':'image_rejected'}])
        self.assertEqual(PreparedPublication.from_data(legacy.data()).sha256,legacy.sha256)
        evidence=ExcludedImage(1,'image_rejected',400,36003,2207009)
        value=replace(legacy,excluded_images=(evidence,))
        self.assertEqual(PreparedPublication.from_data(value.data()),value)
        self.assertNotEqual(value.sha256,legacy.sha256)
        for field,bad in (('http_status',True),('http_status',600),('meta_code',-1),
                          ('meta_code','PRIVATE'),('meta_subcode',False),('meta_subcode',2147483648)):
            with self.subTest(field=field,bad=bad),self.assertRaises(PublicationError):
                replace(evidence,**{field:bad})

    def test_unknown_container_failure_is_not_an_excludable_photo(self):
        for reason in ('container_error','container_wait_timeout'):
            with self.assertRaises(PublicationError):ExcludedImage(0,reason)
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
            ExcludedImage(0, 'image_rejected'), ExcludedImage(1, 'image_rejected')))
        self.assertTrue(value.single_image_fallback)
        single = plan(items=(item(),), included_indexes=(0,), excluded_images=())
        self.assertFalse(single.single_image_fallback)

    def test_invalid_partition_order_duplicate_or_boolean_index_rejected(self):
        for indexes, excluded in (
            ((2, 0), (ExcludedImage(1, 'image_rejected'),)),
            ((0, 0), (ExcludedImage(1, 'image_rejected'), ExcludedImage(2, 'image_rejected'))),
            ((True, 2), (ExcludedImage(0, 'image_rejected'),)),
            ((0,), (ExcludedImage(1, 'image_rejected'),)),
            ((0, 2), (ExcludedImage(0, 'image_rejected'),)),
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


class RecoveryIntegrityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plan=plan();self.claim=SendClaim(self.plan,uuid4())
        self.row=dict(id=self.plan.request_id,state='unknown',plan=self.plan.data(),
                      send_token=self.claim.token,plan_hash=self.plan.sha256)
        self.repository=PublicationRepository(None)
        self.repository._complete_locked=AsyncMock()
        self.connection=AsyncMock()

    async def test_corrupt_or_cross_bound_evidence_never_completes(self):
        for proof in (receipt(self.claim), receipt(self.claim, outcome='already_published',
                                                   media_publish_sent=False, media_id=None)):
            for kind in ('hash', 'account', 'token', 'outcome'):
                with self.subTest(outcome=proof.outcome, kind=kind):
                    body = proof.data()
                    if kind == 'account':
                        body['account_id'] = '999'
                    if kind == 'token':
                        body['send_id'] = str(uuid4())
                    outcome = proof.outcome
                    if kind == 'outcome':
                        outcome = 'already_published' if outcome == 'published' else 'published'
                    sha = '0'*64 if kind == 'hash' else fingerprint(body)
                    self.connection.fetch.return_value = [dict(outcome=outcome, payload=json.dumps(body), result_hash=sha)]
                    with self.assertRaises(PublicationError):
                        await self.repository._recover_locked(self.connection, self.row)
        self.repository._complete_locked.assert_not_awaited()
        self.connection.execute.assert_not_awaited()

    async def test_conflicting_media_ids_are_not_guessed(self):
        bodies=[receipt(self.claim).data(),receipt(self.claim,media_id='888').data()]
        self.connection.fetch.return_value=[dict(outcome='published',payload=json.dumps(b),result_hash=fingerprint(b))
                                            for b in bodies]
        with self.assertRaises(PublicationError) as caught:
            await self.repository._recover_locked(self.connection,self.row)
        self.assertEqual(caught.exception.code,'PUBLICATION_RESULT_CONFLICT')
        self.repository._complete_locked.assert_not_awaited()


class PublicationServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plan = plan()
        self.claim = SendClaim(self.plan, uuid4())
        self.repo, self.publisher = AsyncMock(), AsyncMock()
        self.repo.recover.return_value=False
        self.repo.claim.return_value = self.claim
        self.repo.get.return_value = {'state':'published'}
        self.publisher.publish.return_value = receipt(self.claim)
        self.service = PublicationService(self.repo, self.publisher, timeout_seconds=1,allowed_accounts=(self.plan.account_id,))

    async def test_no_publisher_call_until_persisted_claim_returns(self):
        events = []
        async def claim(identity,**kwargs):
            events.append('claim_committed')
            return self.claim
        async def publish(value):
            self.assertEqual(events, ['claim_committed'])
            self.assertEqual(value, self.claim)
            events.append('publish')
            return receipt(self.claim)
        self.repo.claim.side_effect, self.publisher.publish.side_effect = claim, publish
        await self.service.send(self.plan.request_id)
        self.repo.record_result.assert_awaited_once_with(self.claim,receipt(self.claim))
        self.repo.complete.assert_not_awaited()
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
            self.repo.record_result.side_effect = PublicationError('PRIVATE_DATABASE') if failure == 'database' else None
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

    async def test_each_response_binding_mismatch_is_unknown(self):
        for changes in ({'account_id':'999'},{'container_id':'999'},
                        {'send_id':uuid4()},{'plan_hash':'f'*64}):
            self.publisher.publish.return_value=receipt(self.claim,**changes)
            with self.assertRaises(PublicationError):await self.service.send(self.plan.request_id)
        self.repo.record_result.assert_not_awaited()
        self.repo.complete.assert_not_awaited()

    async def test_not_sent_preserves_evidence_and_never_retries(self):
        value=receipt(self.claim,media_id=None,outcome='not_sent',media_publish_sent=False,error_code='ACCOUNT_MISMATCH')
        self.publisher.publish.return_value=value
        await self.service.send(self.plan.request_id)
        self.repo.record_result.assert_awaited_once_with(self.claim,value)
        self.repo.uncertain.assert_not_awaited()
        self.repo.complete.assert_not_awaited()

    async def test_rejection_without_reviewed_classifier_is_unknown(self):
        self.publisher.publish.return_value=receipt(self.claim,media_id=None,outcome='rejected',error_code='PUBLISH_REJECTED')
        with self.assertRaises(PublicationError):await self.service.send(self.plan.request_id)
        self.repo.record_result.assert_not_awaited()
        self.repo.uncertain.assert_awaited_once()

    async def test_validated_rejection_is_recorded_without_new_request_state(self):
        self.service.rejection_validator=lambda value:True
        value=receipt(self.claim,media_id=None,outcome='rejected',error_code='PUBLISH_REJECTED')
        self.publisher.publish.return_value=value
        await self.service.send(self.plan.request_id)
        self.repo.record_result.assert_awaited_once_with(self.claim,value)
        self.repo.complete.assert_not_awaited()

    async def test_already_published_never_invents_external_id(self):
        value=receipt(self.claim,media_id=None,outcome='already_published',media_publish_sent=False)
        self.publisher.publish.return_value=value
        await self.service.send(self.plan.request_id)
        self.repo.record_result.assert_awaited_once_with(self.claim,value)
        self.repo.reconcile.assert_not_awaited()
        self.repo.complete.assert_not_awaited()

    async def test_committed_success_evidence_recovers_without_network_lookup(self):
        self.repo.get.side_effect=[{'state':'sending','plan':self.plan.data()},
                                   {'state':'published','media_id':'789'}]
        self.repo.recover.return_value=True
        result=await self.service.reconcile(self.plan.request_id)
        self.assertEqual(result['media_id'],'789')
        self.publisher.lookup.assert_not_awaited()
        self.publisher.publish.assert_not_awaited()

    async def test_wrong_reconcile_account_never_changes_saved_state(self):
        self.repo.get.return_value={'state':'unknown','plan':self.plan.data()}
        self.publisher.lookup.return_value=RemotePublication('PUBLISHED','999',self.plan.container_id)
        with self.assertRaises(PublicationError):await self.service.reconcile(self.plan.request_id)
        self.repo.reconcile.assert_not_awaited()

    async def test_account_removed_after_save_never_calls_publisher(self):
        self.service.allowed_accounts=frozenset({'999'})
        with self.assertRaises(PublicationError):await self.service.send(self.plan.request_id)
        self.publisher.publish.assert_not_awaited()
        self.repo.uncertain.assert_awaited_once_with(self.claim)

    async def test_prepare_with_unlisted_account_never_saves(self):
        with self.assertRaises(PublicationError):await self.service.prepare(replace(self.plan,account_id='999'))
        self.repo.save.assert_not_awaited()

    async def test_reconcile_reads_same_saved_container_without_publishing(self):
        self.repo.get.side_effect = [
            {'state':'unknown', 'plan':deepcopy(self.plan.data())},
            {'state':'published_id_unknown'}]
        self.publisher.lookup.return_value = RemotePublication('PUBLISHED',self.plan.account_id,self.plan.container_id)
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
        for value in (True, 0, -1, float('nan'), 181):
            with self.assertRaises(PublicationError):
                PublicationService(self.repo, self.publisher, timeout_seconds=value,allowed_accounts=(self.plan.account_id,))


if __name__ == '__main__':
    unittest.main()
