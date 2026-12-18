"""Private HTTP boundary tests; no service credentials or external network."""
import json
import asyncio
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.services.sns_http import SNSHTTPAdapter
from app.services.sns_publication import (
    PUBLISH_CONFIGURATION_ERROR, PublicationError, SendClaim, PublicationService,
)
from test_sns_publication import plan


class SNSHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def test_token_supply_is_inside_total_budget_and_sends_nothing(self):
        cancelled = asyncio.Event()
        requests = []
        async def blocked_token():
            try:
                await asyncio.Future()
            finally:
                cancelled.set()
        adapter = self.adapter(lambda request: requests.append(request), token_provider=blocked_token)
        with self.assertRaises(PublicationError) as caught:
            await asyncio.wait_for(adapter._call('/instagram/limit', timeout=.02), timeout=1)
        self.assertEqual(caught.exception.code, 'SNS_HTTP_RESULT_UNKNOWN')
        self.assertTrue(cancelled.is_set())
        self.assertEqual(requests, [])

    async def test_cancellation_during_token_supply_propagates_without_http(self):
        started = asyncio.Event()
        requests = []
        async def blocked_token():
            started.set()
            await asyncio.Future()
        adapter = self.adapter(lambda request: requests.append(request), token_provider=blocked_token)
        task = asyncio.create_task(adapter.limit())
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(requests, [])

    def adapter(self, handler, **changes):
        class Stream(httpx.AsyncByteStream):
            def __init__(self, body): self.body = body
            async def __aiter__(self): yield self.body
        def streaming(request):
            response = handler(request)
            return httpx.Response(response.status_code, headers=response.headers,
                                  stream=Stream(response.content))
        return SNSHTTPAdapter('https://llm.invalid', **{
            'token_provider': AsyncMock(return_value='x'*32),
            'prepare_source': AsyncMock(),
            'validate_prepare_request': AsyncMock(return_value=True),
            'decode_prepare_response': AsyncMock(),
            'transport': httpx.MockTransport(streaming), **changes})

    async def test_publish_exact_claim_and_service_auth(self):
        claim = SendClaim(plan(), uuid4())
        def handler(request):
            self.assertEqual(request.url.path, '/instagram/publish')
            self.assertEqual(request.method, 'POST')
            self.assertEqual(request.headers['authorization'], 'Bearer '+'x'*32)
            self.assertEqual(request.extensions['timeout']['read'], 180)
            self.assertEqual(json.loads(request.content), claim.authorization())
            return httpx.Response(200, json={**claim.authorization(), 'result':'published', 'media_id':'789'})
        result = await self.adapter(handler).publish(claim)
        self.assertEqual(result.media_id, '789')
        result.check_claim(claim)

    async def test_unknown_or_already_published_never_invents_media_id(self):
        claim = SendClaim(plan(), uuid4())
        for outcome in ('already_published', 'uncertain'):
            result = await self.adapter(lambda r: httpx.Response(200,
                json={**claim.authorization(), 'result':outcome})).publish(claim)
            self.assertIsNone(result.media_id)
            self.assertEqual(result.media_publish_sent, outcome == 'uncertain')

    async def test_all_correlation_fields_rejected(self):
        claim = SendClaim(plan(), uuid4())
        for field, bad in (('account_id','999'), ('container_id','999'),
                           ('send_id',str(uuid4())), ('plan_hash','f'*64)):
            response = {**claim.authorization(), 'result':'published', 'media_id':'789', field:bad}
            with self.subTest(field=field), self.assertRaises(PublicationError):
                await self.adapter(lambda r: httpx.Response(200,json=response)).publish(claim)

    async def test_reconcile_only_observes_same_container(self):
        saved = plan()
        def handler(request):
            self.assertEqual(request.method, 'POST')
            self.assertEqual(request.url.path, '/instagram/reconcile')
            self.assertEqual(json.loads(request.content),
                dict(account_id=saved.account_id, container_id=saved.container_id))
            return httpx.Response(200,json=dict(account_id=saved.account_id,
                container_id=saved.container_id,status_code='PUBLISHED'))
        result = await self.adapter(handler).lookup(saved)
        self.assertEqual(result.status, 'PUBLISHED')
        self.assertFalse(hasattr(result,'media_id'))

    async def test_limit_strict_integers_and_arithmetic(self):
        valid = dict(used=1,total=100,window_seconds=86400,remaining=99)
        adapter = self.adapter(lambda r:httpx.Response(200,json=valid))
        self.assertEqual(await adapter.limit(), valid)
        for bad in ({**valid,'used':True},{**valid,'remaining':100}, {**valid,'window_seconds':0}):
            with self.assertRaises(PublicationError):
                await self.adapter(lambda r:httpx.Response(200,json=bad)).limit()

    async def test_non200_redirect_invalid_json_and_oversize_fail_closed(self):
        claim = SendClaim(plan(), uuid4())
        for response in (
            httpx.Response(503,json={'media_publish_sent':False}),
            httpx.Response(302,headers={'location':'https://other.invalid'}),
            httpx.Response(200,content=b'{"result":1,"result":2}',headers={'content-type':'application/json'}),
            httpx.Response(200,content=b' '*65537,headers={'content-type':'application/json'}),
            httpx.Response(200,content=b'{}',headers={'content-type':'text/html'}),
        ):
            calls=[]
            def handler(request):
                calls.append(request)
                return response
            with self.assertRaises(PublicationError):
                await self.adapter(handler).publish(claim)
            self.assertEqual(len(calls),1)

    async def test_v1_bound_error_statuses_are_recorded_without_private_text(self):
        claim = SendClaim(plan(), uuid4())
        cases = (
            (503, 'SERVICE_UNAVAILABLE', False, None),
            (409, 'ACCOUNT_MISMATCH', False, None),
            (409, 'PUBLISH_IN_PROGRESS', False, None),
            (409, 'CONTAINER_EXPIRED', False, None),
            (409, 'CONTAINER_NOT_READY', False, None),
            (424, 'META_REJECTED', False, {'http_status': 400, 'code': 17}),
            (424, 'META_UNAVAILABLE', False, None),
            (424, 'PUBLISH_LIMIT_REACHED', True, {'http_status': 400, 'code': 9, 'subcode': 2207042}),
            *((424, 'PUBLISH_REJECTED', True, {'http_status': 400, 'code': code, 'subcode': subcode})
              for code, subcode in ((4, 2207051), (25, 2207050), (9007, 2207027), (-2, 2207020))),
        )
        for status, code, sent, meta in cases:
            with self.subTest(code=code, meta=meta):
                error = {'code': code, 'message': 'PRIVATE', 'fields': []}
                if meta is not None:
                    error['meta'] = meta
                payload = {**claim.authorization(), 'error': error, 'media_publish_sent': sent}
                receipt = await self.adapter(lambda _: httpx.Response(status, json=payload)).publish(claim)
                self.assertEqual(receipt.outcome, 'rejected' if sent else 'not_sent')
                self.assertEqual((receipt.http_status, receipt.error_code), (status, code))
                self.assertEqual(receipt.meta_code, meta.get('code') if meta else None)
                self.assertNotIn('PRIVATE', json.dumps(receipt.data()))

    async def test_v1_error_requires_exact_binding_status_boolean_and_meta_pair(self):
        claim = SendClaim(plan(), uuid4())
        detail = {'code': 'PUBLISH_REJECTED', 'message': 'fixture', 'fields': [],
                  'meta': {'http_status': 400, 'code': 4, 'subcode': 2207051}}
        bound = {**claim.authorization(), 'error': detail, 'media_publish_sent': True}
        wrong_values = (
            (409, bound), (424, {**bound, 'media_publish_sent': 1}),
            (424, {**bound, 'media_publish_sent': False}), (424, {**bound, 'media_id': '999'}),
            (424, {**bound, 'error': {**detail, 'fields': 'not a list'}}),
            (424, {**bound, 'error': {**detail, 'meta': {'http_status': 400, 'code': 4}}}),
            (424, {**bound, 'error': {**detail, 'meta': {**detail['meta'], 'http_status': 429}}}),
            (424, {**bound, 'error': {**detail, 'meta': {**detail['meta'], 'subcode': 2207050}}}),
            *((424, {**bound, key: 'wrong'}) for key in claim.authorization()),
            *((424, {key: value for key, value in bound.items() if key != missing})
              for missing in claim.authorization()),
        )
        for status, payload in wrong_values:
            with self.subTest(status=status, payload=payload), self.assertRaises(PublicationError) as caught:
                await self.adapter(lambda _: httpx.Response(status, json=payload)).publish(claim)
            self.assertEqual(caught.exception.code, 'SNS_HTTP_RESULT_UNKNOWN')

    async def test_unbound_v1_errors_remain_unknown_with_configuration_diagnostic(self):
        claim = SendClaim(plan(), uuid4())
        for status, code in ((400, 'INVALID_REQUEST'), (401, 'UNAUTHORIZED'), (503, 'SERVICE_UNAVAILABLE')):
            with self.subTest(status=status):
                repo = AsyncMock()
                repo.claim.return_value = claim
                payload = {'error': {'code': code, 'message': 'fixture', 'fields': []}, 'media_publish_sent': False}
                adapter = self.adapter(lambda _: httpx.Response(status, json=payload))
                service = PublicationService(repo, adapter, timeout_seconds=180, allowed_accounts=('123',))
                with self.assertRaises(PublicationError) as caught:
                    await service.send(claim.plan.request_id)
                self.assertEqual(caught.exception.code, PUBLISH_CONFIGURATION_ERROR)
                repo.uncertain.assert_awaited_once_with(claim)
                repo.record_result.assert_not_awaited()

    async def test_short_credential_never_sends(self):
        transport = unittest.mock.Mock()
        adapter = self.adapter(transport,token_provider=AsyncMock(return_value='short'))
        with self.assertRaises(PublicationError):
            await adapter.limit()
        transport.assert_not_called()

    async def test_transport_loss_commits_unknown_without_second_send(self):
        claim = SendClaim(plan(),uuid4())
        calls=[]
        def handler(request):
            calls.append(request)
            raise httpx.ReadError('PRIVATE')
        repo=AsyncMock()
        repo.claim.side_effect=[claim,None]
        repo.get.return_value={'state':'unknown'}
        service=PublicationService(repo,self.adapter(handler),timeout_seconds=180,allowed_accounts=('123',))
        with self.assertRaises(PublicationError):
            await service.send(claim.plan.request_id)
        repo.uncertain.assert_awaited_once_with(claim)
        await service.send(claim.plan.request_id)
        self.assertEqual(len(calls),1)
        repo.record_result.assert_not_awaited()

    async def test_prepare_requires_distinct_reserved_id_and_bound_reply(self):
        from datetime import datetime,timedelta,timezone
        from app.services.sns_preparation import PreparationSpec,PreparationLease,PreparationReply
        saved=plan()
        now=datetime.now(timezone.utc)
        spec=PreparationSpec(saved.request_id,saved.account_id,saved.items,'a'*64,now+timedelta(hours=1))
        lease=PreparationLease(spec,1,uuid4(),now+timedelta(seconds=960),
            now+timedelta(seconds=1020),now+timedelta(seconds=1200))
        expiry=now+timedelta(seconds=1200)
        payload=dict(request_id=str(saved.request_id),prepare_call_id=str(uuid4()),
            deadline_at=lease.deadline_at.isoformat(),url_expires_at=expiry.isoformat())
        source=AsyncMock(return_value=payload)
        decoder=AsyncMock(return_value=PreparationReply(saved.request_id,1,lease.token,'prepared',saved))
        adapter=self.adapter(lambda r:httpx.Response(200,json=payload),
            prepare_source=source,decode_prepare_response=decoder)
        result=await adapter.prepare(lease,url_expires_at=expiry)
        result.check(lease)
        decoder.assert_awaited_once()
        # The repository-backed path can fill an absent ID on an owned copy.
        reserved = uuid4()
        without_id = {key:value for key,value in payload.items() if key != 'prepare_call_id'}
        source = AsyncMock(return_value=without_id)
        reservation = AsyncMock(return_value=reserved)
        requests = []
        def reserved_response(request):
            sent = json.loads(request.content)
            self.assertEqual(sent['prepare_call_id'], str(reserved))
            self.assertEqual(request.extensions['timeout']['read'], 1020)
            requests.append(request)
            return httpx.Response(200,json=sent)
        bound = self.adapter(reserved_response, prepare_source=source,
            decode_prepare_response=decoder, reserve_prepare_call=reservation)
        await bound.prepare(lease,url_expires_at=expiry)
        reservation.assert_awaited_once_with(lease)
        self.assertNotIn('prepare_call_id', without_id)
        # A conflicting source ID cannot silently replace the committed ID.
        source.return_value = payload
        with self.assertRaises(PublicationError):
            await bound.prepare(lease,url_expires_at=expiry)
        self.assertEqual(len(requests), 1)
        # Failed/unknown COMMIT never reaches source loading or HTTP.
        source.reset_mock()
        reservation.side_effect = PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
        with self.assertRaises(PublicationError):
            await bound.prepare(lease,url_expires_at=expiry)
        source.assert_not_awaited()
        self.assertEqual(len(requests), 1)
        previous_decodes = decoder.await_count
        payload['prepare_call_id']=str(lease.token)
        with self.assertRaises(PublicationError):
            await adapter.prepare(lease,url_expires_at=expiry)
        self.assertEqual(decoder.await_count,previous_decodes)


if __name__ == '__main__':
    unittest.main()
