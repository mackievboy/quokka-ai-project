"""#76 prepare-success consumption, no Meta, signed URL issuance or shared DB."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx

from app.services.sns_preparation import PreparationSpec, PreparationLease, PreparationReply
from app.services.sns_prepare_response import SNSPrepareResponseDecoder
from app.services.sns_publication import PublicationError
from test_sns_publication import plan
import test_sns_http as http_tests


class PrepareResponseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = datetime(2026,12,11,12,tzinfo=timezone.utc)
        self.saved = plan(expires_at=self.now+timedelta(minutes=30))
        self.spec = PreparationSpec(self.saved.request_id,self.saved.account_id,
            self.saved.items,'a'*64,self.saved.expires_at)
        self.lease = PreparationLease(self.spec,1,uuid4(),self.now+timedelta(seconds=960),
            self.now+timedelta(seconds=1020),self.now+timedelta(seconds=1200))
        self.payload = dict(request_id=str(self.saved.request_id),prepare_call_id=str(uuid4()),
            deadline_at=self.lease.deadline_at.isoformat(),
            url_expires_at=(self.now+timedelta(minutes=30)).isoformat(),
            images=['https://images.invalid/'+str(i)+'?signed=PRIVATE' for i in range(3)])
        self.response = dict(result='prepared',request_id=self.payload['request_id'],
            prepare_call_id=self.payload['prepare_call_id'],account_id=self.saved.account_id,
            container_id=self.saved.container_id,included_indexes=[0,2],
            excluded_images=[dict(index=1,reason='image_rejected',http_status=None,
                                  meta_code=None,meta_subcode=None)],single_image_fallback=False,
            caption=self.saved.caption,prepared_at=self.now.isoformat(),
            execution_finished_at=(self.now+timedelta(seconds=10)).isoformat(),
            expires_at=(self.now+timedelta(hours=24)).isoformat())
        # A synthetic zero-skew policy, not an agreed deployment tolerance.
        async def policy(lease,evidence):
            return (evidence.execution_finished_at <= lease.deadline_at
                    and evidence.execution_finished_at <= evidence.received_at)
        self.policy = AsyncMock(side_effect=policy)
        self.decoder = SNSPrepareResponseDecoder(clock_policy=self.policy,
            clock=lambda:self.now+timedelta(seconds=20))

    async def decode(self, **changes):
        return await self.decoder(self.lease,self.payload,{**self.response,**changes})

    async def test_null_exclusions_expiry_cap_and_safe_evidence(self):
        reply = await self.decode()
        self.assertEqual(reply.plan,self.saved)
        self.assertEqual(reply.plan.data()['excluded_images'],[{'index':1,'reason':'image_rejected'}])
        self.assertEqual(reply.evidence.prepare_call_id,UUID(self.payload['prepare_call_id']))
        self.assertEqual(reply.evidence.remote_expires_at,self.now+timedelta(hours=24))
        self.assertEqual(reply.evidence.received_at,self.now+timedelta(seconds=20))
        self.assertNotIn('PRIVATE',str(reply.data()))
        self.policy.assert_awaited_once()

    async def test_unknown_fields_ignored_at_both_levels(self):
        raw=deepcopy(self.response)
        raw['private_extra']='PRIVATE_RESPONSE'
        raw['excluded_images'][0]['unknown']='PRIVATE_EXCLUSION'
        reply=await self.decoder(self.lease,self.payload,raw)
        self.assertNotIn('PRIVATE',str(reply.data()))

    async def test_all_required_fields_must_exist(self):
        for key in self.response:
            raw=self.response.copy();del raw[key]
            with self.subTest(key=key),self.assertRaises(PublicationError):
                await self.decoder(self.lease,self.payload,raw)
        for key in self.response['excluded_images'][0]:
            raw=deepcopy(self.response);del raw['excluded_images'][0][key]
            with self.subTest(exclusion_key=key),self.assertRaises(PublicationError):
                await self.decoder(self.lease,self.payload,raw)

    async def test_request_account_call_and_image_count_mismatch(self):
        for key,value in [('request_id',str(uuid4())),('prepare_call_id',str(uuid4())),
                          ('account_id','999'),('container_id','not-numeric'),('result','unknown')]:
            with self.subTest(key=key),self.assertRaises(PublicationError):
                await self.decode(**{key:value})
        self.payload['images'].pop()
        with self.assertRaises(PublicationError):await self.decode()

    async def test_index_partitions_and_strict_types(self):
        for indices in ([2,0],[0,0],[True,2],[0,1],[0,3],[],[0.0,2]):
            with self.subTest(indices=indices),self.assertRaises(PublicationError):
                await self.decode(included_indexes=indices)

    async def test_unknown_exclusion_and_invalid_codes_rejected(self):
        for key,value in [('reason','container_error'),('index',True),('http_status',True),
                          ('http_status',600),('meta_code',-1),('meta_subcode','PRIVATE')]:
            raw=deepcopy(self.response);raw['excluded_images'][0][key]=value
            with self.subTest(key=key),self.assertRaises(PublicationError):
                await self.decoder(self.lease,self.payload,raw)

    async def test_fallback_derived_from_original_image_count(self):
        excluded=[dict(index=i,reason='image_rejected',http_status=400,meta_code=1,meta_subcode=None)
                  for i in (0,1)]
        reply=await self.decode(included_indexes=[2],excluded_images=excluded,single_image_fallback=True)
        self.assertTrue(reply.plan.single_image_fallback)
        for value in (False,1,'true'):
            with self.subTest(value=value),self.assertRaises(PublicationError):
                await self.decode(included_indexes=[2],excluded_images=excluded,single_image_fallback=value)

    async def test_caption_never_trimmed_or_accepted_when_empty(self):
        for caption in ('','   ','a'*2201):
            with self.assertRaises(PublicationError):await self.decode(caption=caption)
        reply=await self.decode(caption='  approved caption  ')
        self.assertEqual(reply.plan.caption,'  approved caption  ')

    async def test_local_remote_time_order_and_24h_expiry(self):
        cases=[dict(prepared_at=self.now.replace(tzinfo=None).isoformat()),
               dict(execution_finished_at=(self.now-timedelta(seconds=1)).isoformat()),
               dict(expires_at=(self.now+timedelta(hours=23)).isoformat()),
               dict(prepared_at='2026-12-11T21:00:00+09:00')]
        for changes in cases:
            with self.subTest(changes=changes),self.assertRaises(PublicationError):
                await self.decode(**changes)

    async def test_clock_policy_must_confirm_and_never_defaults(self):
        self.policy.side_effect=None;self.policy.return_value=False
        with self.assertRaises(PublicationError) as caught:await self.decode()
        self.assertEqual(caught.exception.code,'PREPARATION_CLOCK_UNCONFIRMED')
        self.decoder=SNSPrepareResponseDecoder(clock_policy=lambda *args:True)
        with self.assertRaises(PublicationError):await self.decode()
        with self.assertRaises(TypeError):SNSPrepareResponseDecoder()

    async def test_finished_time_not_arrival_determines_deadline(self):
        self.decoder=SNSPrepareResponseDecoder(clock_policy=self.policy,
            clock=lambda:self.now+timedelta(seconds=980))
        reply=await self.decode(execution_finished_at=self.lease.deadline_at.isoformat())
        self.assertLess(reply.evidence.execution_finished_at,reply.evidence.received_at)
        with self.assertRaises(PublicationError):
            await self.decode(execution_finished_at=(self.lease.deadline_at+timedelta(seconds=1)).isoformat())

    async def test_http_adapter_uses_real_decoder_and_strips_unknowns(self):
        helper=http_tests.SNSHTTPTests('test_publish_exact_claim_and_service_auth')
        adapter=helper.adapter(lambda r:httpx.Response(200,json={**self.response,'extra':'PRIVATE'}),
            prepare_source=AsyncMock(return_value=self.payload),decode_prepare_response=self.decoder)
        reply=await adapter.prepare(self.lease,
            url_expires_at=self.now+timedelta(minutes=30))
        self.assertEqual(reply.plan,self.saved)
        self.assertNotIn('PRIVATE',str(reply.data()))

    async def test_legacy_reply_data_unchanged_and_evidence_bound_to_lease(self):
        legacy=PreparationReply(self.spec.request_id,1,self.lease.token,'prepared',self.saved)
        self.assertNotIn('evidence',legacy.data())
        reply=await self.decode()
        for evidence in (replace(reply.evidence,prepare_call_id=self.lease.token),
                         replace(reply.evidence,deadline_at=self.lease.deadline_at+timedelta(seconds=1))):
            with self.assertRaises(PublicationError):replace(reply,evidence=evidence).check(self.lease)
