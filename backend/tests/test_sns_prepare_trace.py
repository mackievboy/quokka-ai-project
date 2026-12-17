"""#121 correlated traces and fail-closed consumption, without external I/O."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.services.sns_http import SNSHTTPAdapter
from app.services.sns_preparation import PreparationLease, PreparationService, PreparationSpec
from app.services.sns_prepare_response import SNSPrepareResponseDecoder
from app.services.sns_prepare_trace import prepare_trace
from app.services.sns_publication import PublicationError
from test_sns_publication import plan


class PrepareTraceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = datetime.now(timezone.utc)
        self.saved = plan(expires_at=self.now+timedelta(minutes=30))
        self.spec = PreparationSpec(self.saved.request_id,self.saved.account_id,self.saved.items,
                                    'f'*64,self.now+timedelta(hours=1))
        self.lease = PreparationLease(self.spec,1,uuid4(),self.now+timedelta(seconds=960),
            self.now+timedelta(seconds=1020),self.now+timedelta(seconds=1200))
        self.call_id = uuid4()
        self.expiry = self.now+timedelta(minutes=30)
        self.payload = dict(request_id=str(self.spec.request_id),prepare_call_id=str(self.call_id),
            deadline_at=self.lease.deadline_at.isoformat(),url_expires_at=self.expiry.isoformat(),
            images=['https://images.invalid/private?signature=PRIVATE_URL']*len(self.spec.items))
        self.repo = AsyncMock()
        self.repo.begin.return_value = self.lease
        self.repo.record_failure.return_value = True
        self.calls = []

    def failure(self, outcome='META_UNKNOWN', attempted=None, **changes):
        code={'PRECHECK_FAILED':'DEADLINE_TOO_CLOSE','META_REJECTED':'META_REJECTED',
              'META_UNKNOWN':'META_UNAVAILABLE'}[outcome]
        return dict(request_id=self.payload['request_id'],prepare_call_id=str(self.call_id),
            prepare_request_id=str(uuid4()),outcome=outcome,meta_attempted=attempted,
            meta_request_id=None,container_id=None,error_code=code,
            error=dict(code=code,message='PRIVATE_URL',fields=[]),**changes)

    def service(self, body, *, status=424):
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self): yield json.dumps(body).encode()
        def handler(request):
            self.calls.append(request)
            return httpx.Response(status,headers={'content-type':'application/json'},stream=Stream())
        adapter = SNSHTTPAdapter('https://llm.invalid',token_provider=AsyncMock(return_value='x'*32),
            prepare_source=AsyncMock(return_value=self.payload),
            validate_prepare_request=AsyncMock(return_value=True),decode_prepare_response=AsyncMock(),
            reserve_prepare_call=AsyncMock(return_value=self.call_id),transport=httpx.MockTransport(handler))
        return PreparationService(self.repo,adapter,recheck=AsyncMock(return_value=True),
            retry_validator=AsyncMock(return_value=False),validate_reply=AsyncMock(return_value=True))

    async def test_null_true_false_are_preserved_and_private_values_are_discarded(self):
        for outcome,attempted in (('META_UNKNOWN',None),('META_UNKNOWN',True),('PRECHECK_FAILED',False)):
            with self.subTest(outcome=outcome):
                body = self.failure(outcome,attempted)
                body['private_extra'] = self.payload['images'][0]
                trace = prepare_trace(self.lease,self.payload,409 if outcome=='PRECHECK_FAILED' else 424,body)
                self.assertIs(trace.data()['meta_attempted'],attempted)
                self.assertEqual(trace.data()['outcome'],outcome)
                self.assertNotIn('PRIVATE',str(trace.data()))
                self.assertNotIn('signature',str(trace.data()))

    async def test_wrong_request_call_or_partial_trace_is_rejected(self):
        for field,value in (('request_id',str(uuid4())),('prepare_call_id',str(uuid4())),
                            ('meta_attempted',0),('meta_attempted',1),
                            ('meta_request_id','https://private.invalid/a?signature=PRIVATE'),
                            ('container_id','not-numeric'),('outcome','FUTURE_OUTCOME')):
            with self.subTest(field=field),self.assertRaises(PublicationError):
                prepare_trace(self.lease,self.payload,424,{**self.failure(),field:value})
        for field in ('outcome','prepare_request_id','meta_attempted','error_code'):
            body = self.failure();del body[field]
            with self.subTest(missing=field),self.assertRaises(PublicationError):
                prepare_trace(self.lease,self.payload,424,body)
        with self.assertRaises(PublicationError):
            prepare_trace(self.lease,{**self.payload,'prepare_call_id':str(self.lease.token)},424,self.failure())

    async def test_false_attempt_cannot_include_meta_identifiers(self):
        for extra in ({'container_id':'400'},{'meta_request_id':'meta-id'}):
            with self.assertRaises(PublicationError):
                prepare_trace(self.lease,self.payload,409,{**self.failure('PRECHECK_FAILED',False),**extra})
        body=self.failure();body['error']['code']='OTHER_ERROR'
        with self.assertRaises(PublicationError):prepare_trace(self.lease,self.payload,424,body)

    async def test_unbound_errors_are_limited_to_documented_auth_validation_and_500(self):
        for status,code in ((400,'INVALID_REQUEST'),(401,'UNAUTHORIZED'),(503,'SERVICE_UNAVAILABLE')):
            body=self.failure('PRECHECK_FAILED',False)
            del body['request_id'];del body['prepare_call_id']
            body['error_code']=body['error']['code']=code
            trace=prepare_trace(self.lease,self.payload,status,body)
            self.assertFalse(trace.response_bound)
            self.assertEqual(trace.prepare_call_id,self.call_id)
        body=self.failure();del body['request_id'];del body['prepare_call_id']
        body['error_code']=body['error']['code']='INTERNAL_ERROR'
        self.assertIsNone(prepare_trace(self.lease,self.payload,500,body).meta_attempted)
        with self.assertRaises(PublicationError):prepare_trace(self.lease,self.payload,424,body)
        body=self.failure();del body['prepare_call_id']
        with self.assertRaises(PublicationError):prepare_trace(self.lease,self.payload,424,body)

    async def test_legacy_body_remains_legacy(self):
        self.assertIsNone(prepare_trace(self.lease,self.payload,200,{'result':'prepared','container_id':'400'}))

    async def test_success_trace_is_bound_to_accepted_plan(self):
        response=dict(result='prepared',request_id=self.payload['request_id'],prepare_call_id=str(self.call_id),
            account_id=self.saved.account_id,container_id=self.saved.container_id,included_indexes=[0,2],
            excluded_images=[dict(index=1,reason='image_rejected',http_status=None,meta_code=None,meta_subcode=None)],
            single_image_fallback=False,caption=self.saved.caption,prepared_at=self.now.isoformat(),
            execution_finished_at=(self.now+timedelta(seconds=1)).isoformat(),
            expires_at=(self.now+timedelta(hours=24)).isoformat(),prepare_request_id=str(uuid4()),
            outcome='PREPARED',meta_attempted=True,meta_request_id='meta-400',error_code=None)
        decoder=SNSPrepareResponseDecoder(clock_policy=AsyncMock(return_value=True),
            clock=lambda:self.now+timedelta(seconds=2))
        reply=await decoder(self.lease,self.payload,response)
        reply.check(self.lease)
        self.assertEqual(reply.trace.container_id,reply.plan.container_id)
        self.assertEqual(reply.data()['trace']['meta_request_id'],'meta-400')
        raw=deepcopy(response);raw['meta_attempted']=None
        with self.assertRaises(PublicationError):await decoder(self.lease,self.payload,raw)

    async def test_known_failures_are_recorded_without_retry_materialization_or_publish(self):
        for outcome,attempted in (('PRECHECK_FAILED',False),('META_REJECTED',True),
                                  ('META_UNKNOWN',True),('META_UNKNOWN',None)):
            self.repo.reset_mock();self.calls.clear()
            body=self.failure(outcome,attempted)
            if attempted is True:
                body.update(container_id='400',meta_request_id='observed-meta-id')
            service=self.service(body,status=409 if outcome=='PRECHECK_FAILED' else 424)
            with self.assertRaises(PublicationError) as error:
                await service.execute(self.spec,url_expires_at=self.expiry)
            self.assertEqual(error.exception.code,'PREPARATION_RESULT_UNCONFIRMED')
            self.assertEqual(len(self.calls),1)
            self.repo.record_failure.assert_awaited_once()
            trace=self.repo.record_failure.await_args.args[1]
            self.assertIs(trace.meta_attempted,attempted)
            self.repo.finish.assert_not_awaited();self.repo.materialize.assert_not_awaited()
            service.retry_validator.assert_not_awaited()
            self.repo.uncertain.assert_not_awaited()

    async def test_malformed_or_unbound_trace_stays_unknown_without_recording_untrusted_evidence(self):
        body=self.failure();body['prepare_call_id']=str(uuid4())
        service=self.service(body)
        with self.assertRaises(PublicationError):await service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.record_failure.assert_not_awaited()
        self.repo.uncertain.assert_awaited_once_with(self.lease)
        self.assertEqual(len(self.calls),1)

    async def test_failed_evidence_commit_never_repeats_http(self):
        self.repo.record_failure.side_effect=PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
        service=self.service(self.failure())
        with self.assertRaises(PublicationError):await service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.uncertain.assert_awaited_once_with(self.lease)
        self.assertEqual(len(self.calls),1)

    async def test_cancellation_during_evidence_commit_propagates_and_never_retries(self):
        self.repo.record_failure.side_effect=asyncio.CancelledError()
        service=self.service(self.failure())
        with self.assertRaises(asyncio.CancelledError):await service.execute(self.spec,url_expires_at=self.expiry)
        self.repo.uncertain.assert_awaited_once_with(self.lease)
        self.assertEqual(len(self.calls),1)
