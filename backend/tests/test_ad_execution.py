"""Synthetic-only execution/storage regressions. No local .env or live services."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx

from app.services.ad_execution import (Artifact, Binding, Budgets, ExecutionError, Lease,
    Observation, observation_json, parse_observation, snapshot_hash)
from app.services.pipeline import ExecutionWorker
from app.services.storage import R2PrivateStore, WriteCredentials

NOW = datetime.now(timezone.utc)
BODY = b'synthetic-private-image-bytes'
SHA = hashlib.sha256(BODY).hexdigest()
BINDING = Binding(UUID(int=1),UUID(int=2),1,'sns',1,UUID(int=3),SHA,UUID(int=4),SHA)
ARTIFACT = Artifact('primary','image/jpeg',len(BODY),SHA)
OBSERVATION = Observation(BINDING,'rendered',UUID(int=5),(ARTIFACT,))
LEASE = Lease(BINDING,UUID(int=6),NOW+timedelta(seconds=60),10,20,NOW+timedelta(seconds=60))
ENDPOINT = 'https://'+'a'*32+'.r2.cloudflarestorage.com'


def receipt():
    return dict(object_key=ARTIFACT.object_key(BINDING),content_type=ARTIFACT.content_type,
        byte_length=ARTIFACT.byte_length,sha256=ARTIFACT.sha256,verified_at=NOW.isoformat())


class ModelTests(TestCase):
    def test_snapshot_canonicalization_and_sensitive_repr(self):
        self.assertEqual(snapshot_hash({'b':1,'a':'가'}),snapshot_hash({'a':'가','b':1}))
        for value in (BINDING,ARTIFACT,OBSERVATION,Budgets(60,20,10,2)):
            self.assertNotIn(SHA,repr(value))
            self.assertNotIn('primary',repr(value))

    def test_round_trip_and_identity_cannot_be_lost(self):
        self.assertEqual(parse_observation(observation_json(OBSERVATION)),OBSERVATION)
        for value in ({},None,'{}','[]'):
            with self.assertRaises(ExecutionError):
                parse_observation(value)

    def test_invalid_budgets_evidence_and_paths_rejected(self):
        for args in ((True,1,1,1),(10,20,1,1),(10,1,1,6),(0,1,1,1)):
            with self.assertRaises(ExecutionError): Budgets(*args)
        for name in ('../secret','https://host','primary.jpg','', 'A'):
            with self.assertRaises(ExecutionError): replace(ARTIFACT,name=name)
        for change in (dict(retry_safe=True),dict(artifacts=()),dict(outcome='unknown'),dict(artifacts=(ARTIFACT,ARTIFACT))):
            with self.assertRaises(ExecutionError): replace(OBSERVATION,**change)

    def test_object_keys_are_scoped_and_versioned(self):
        first = ARTIFACT.object_key(BINDING)
        self.assertIn(f'stores/{BINDING.store_id}/ad-jobs/{BINDING.job_id}/revisions/1/sns/1/',first)
        for change in (dict(channel='landing'),dict(revision=2),dict(attempt=2),dict(dispatch_id=uuid4())):
            self.assertNotEqual(first,ARTIFACT.object_key(replace(BINDING,**change)))


class WorkerTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.repo,self.producer,self.storage = AsyncMock(),AsyncMock(),AsyncMock()
        self.repo.claim.return_value=LEASE
        self.repo.reconcile_claim.return_value=LEASE
        self.repo.may_store.return_value=True
        self.producer.render.return_value=OBSERVATION
        self.producer.lookup.return_value=OBSERVATION
        self.producer.fetch.return_value=(BODY,'image/jpeg')
        self.storage.ensure.return_value=receipt()
        self.worker=ExecutionWorker(self.repo,self.producer,self.storage,clock=lambda:NOW)

    async def test_normal_completion_requires_durable_observation_and_verified_storage(self):
        order=[]
        async def observe(*args): order.append('observed')
        async def store(*args,**kwargs): order.append('verified'); return receipt()
        self.repo.observe.side_effect=observe
        self.storage.ensure.side_effect=store
        await self.worker.run_once()
        self.assertEqual(order,['observed','verified'])
        self.repo.complete.assert_awaited_once_with(LEASE,[receipt()])
        self.producer.lookup.assert_not_called()

    async def test_timeout_is_uncertain_and_does_not_repeat_generation(self):
        self.producer.render.side_effect=TimeoutError('SYNTHETIC_SECRET')
        with self.assertRaises(ExecutionError) as caught: await self.worker.run_once()
        self.assertNotIn('SYNTHETIC_SECRET',str(caught.exception))
        self.producer.render.assert_awaited_once()
        self.repo.uncertain.assert_awaited_once_with(LEASE)
        self.repo.complete.assert_not_called()

    async def test_misbound_remote_result_never_reaches_storage(self):
        self.producer.render.return_value=replace(OBSERVATION,binding=replace(BINDING,revision=2))
        with self.assertRaises(ExecutionError): await self.worker.run_once()
        self.storage.ensure.assert_not_called()
        self.repo.uncertain.assert_awaited_once()

    async def test_reconciliation_only_looks_up_existing_dispatch(self):
        await self.worker.reconcile(BINDING.dispatch_id)
        self.producer.render.assert_not_called()
        self.producer.lookup.assert_awaited_once()
        self.repo.complete.assert_awaited_once()

    async def test_storage_recovery_reuses_durable_manifest_without_model_or_lookup(self):
        self.repo.reconcile_claim.return_value=replace(LEASE,observation=OBSERVATION)
        await self.worker.reconcile(BINDING.dispatch_id)
        self.producer.render.assert_not_called()
        self.producer.lookup.assert_not_called()
        self.storage.ensure.assert_awaited_once()

    async def test_unknown_observation_is_requeried_instead_of_treated_as_final(self):
        self.repo.reconcile_claim.return_value=replace(LEASE,observation=Observation(BINDING,'unknown',uuid4()))
        await self.worker.reconcile(BINDING.dispatch_id)
        self.producer.render.assert_not_called()
        self.producer.lookup.assert_awaited_once()
        self.repo.complete.assert_awaited_once()

    async def test_cancel_supersession_or_revocation_preserves_rendered_result(self):
        self.repo.may_store.return_value=False
        await self.worker.run_once()
        self.repo.observe.assert_awaited_once()
        self.repo.hold.assert_awaited_once()
        self.storage.ensure.assert_not_called()
        self.repo.complete.assert_not_called()

    async def test_failed_held_unknown_cancelled_observations_do_not_store(self):
        for outcome in ('failed','held','unknown','cancelled'):
            with self.subTest(outcome=outcome):
                self.producer.render.return_value=Observation(BINDING,outcome,uuid4())
                await self.worker.run_once()
        self.storage.ensure.assert_not_called()
        self.repo.complete.assert_not_called()

    async def test_corrupt_bytes_do_not_reach_put_or_completion(self):
        self.producer.fetch.return_value=(b'wrong','image/jpeg')
        with self.assertRaises(ExecutionError): await self.worker.run_once()
        self.storage.ensure.assert_not_called()
        self.repo.complete.assert_not_called()

    async def test_caller_cancellation_propagates_after_uncertainty_is_recorded(self):
        self.producer.render.side_effect=asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError): await self.worker.run_once()
        self.repo.uncertain.assert_awaited_once()

    async def test_empty_queue_does_not_call_provider(self):
        self.repo.claim.return_value=None
        self.assertFalse(await self.worker.run_once())
        self.producer.render.assert_not_called()


class R2WriteTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.objects,self.requests={},[]
        self.now=NOW
        async def credentials(key,remaining):
            return WriteCredentials(key,'SYNTHETIC_ACCESS','SYNTHETIC_SECRET','SYNTHETIC_SESSION',NOW+timedelta(seconds=60))
        self.credentials=credentials
        self.put_loses_response=False
        self.put_refused=False
        self.race_content=None
        self.get_status=None
        self.get_mime='image/jpeg'
        self.slow_get=False
        async def handler(request):
            self.requests.append(request)
            path=request.url.path
            if request.method=='PUT':
                self.assertEqual(request.headers['if-none-match'],'*')
                self.assertIn('if-none-match',request.headers['authorization'])
                if self.put_refused: return httpx.Response(503)
                if self.race_content is not None:
                    self.objects[path]=self.race_content
                    return httpx.Response(412)
                if path in self.objects: return httpx.Response(412)
                self.objects[path]=request.content
                if self.put_loses_response: raise httpx.ReadError('SYNTHETIC_SECRET',request=request)
                return httpx.Response(200)
            if self.slow_get:
                self.now=NOW+timedelta(seconds=90)
            if self.get_status: return httpx.Response(self.get_status,headers={'location':'https://attacker.invalid'})
            if path not in self.objects: return httpx.Response(404)
            return httpx.Response(200,content=self.objects[path],headers={'content-type':self.get_mime})
        self.store=await R2PrivateStore(ENDPOINT,'private-test',credentials,max_bytes=1024,
            transport=httpx.MockTransport(handler),clock=lambda:self.now).__aenter__()
        self.addAsyncCleanup(self.store.__aexit__)

    async def ensure(self,deadline=None):
        return await self.store.ensure(BINDING,ARTIFACT,BODY,2,write_deadline=deadline or NOW+timedelta(seconds=30))

    async def test_backend_put_then_authenticated_get_with_integrity_receipt(self):
        result=await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])
        self.assertEqual(result['sha256'],SHA)
        self.assertEqual(result['verified_at'],NOW.isoformat())
        for r in self.requests:
            self.assertIn('authorization',r.headers)
            self.assertNotIn('SYNTHETIC',str(r.url))
        self.assertNotIn('SYNTHETIC',repr(await self.credentials('key',1)))

    async def test_lost_put_response_is_confirmed_without_second_put(self):
        self.put_loses_response=True
        await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])

    async def test_recovery_get_of_existing_object_never_puts(self):
        await self.ensure()
        self.requests.clear()
        await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_existing_wrong_bytes_are_never_overwritten(self):
        self.objects['/private-test/'+ARTIFACT.object_key(BINDING)]=b'corrupt'
        with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_conditional_race_still_requires_matching_get(self):
        for content in (BODY,b'corrupt'):
            self.objects.clear(); self.requests.clear(); self.race_content=content
            if content==BODY: await self.ensure()
            else:
                with self.assertRaises(ExecutionError): await self.ensure()
            self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])

    async def test_put_failure_does_not_count_as_stored(self):
        self.put_refused=True
        with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET','PUT','GET'])

    async def test_expired_total_budget_can_only_read_existing_objects(self):
        with self.assertRaises(ExecutionError): await self.ensure(NOW-timedelta(seconds=1))
        self.assertEqual([r.method for r in self.requests],['GET'])
        self.objects['/private-test/'+ARTIFACT.object_key(BINDING)]=BODY
        await self.ensure(NOW-timedelta(seconds=1))

    async def test_deadline_rechecked_after_initial_get_before_put(self):
        self.slow_get=True
        with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_redirect_unavailable_and_auth_errors_never_write(self):
        for status in (302,401,403,500):
            self.requests.clear(); self.get_status=status
            with self.assertRaises(ExecutionError): await self.ensure()
            self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_mime_and_oversized_body_are_rejected(self):
        key='/private-test/'+ARTIFACT.object_key(BINDING)
        self.objects[key]=BODY
        self.get_mime='text/html'
        with self.assertRaises(ExecutionError): await self.ensure()
        self.get_mime='image/jpeg'; self.objects[key]=BODY+b'x'
        with self.assertRaises(ExecutionError): await self.ensure()

    async def test_wrong_key_and_expired_credentials_never_send(self):
        for key,expires in (('other',NOW+timedelta(seconds=60)),(ARTIFACT.object_key(BINDING),NOW)):
            async def credentials(unused,remaining):
                return WriteCredentials(key,'ACCESS','SECRET','SESSION',expires)
            self.store.credentials=credentials
            with self.assertRaises(ExecutionError): await self.ensure()
        self.assertEqual(self.requests,[])

    async def test_private_http_logging_does_not_expose_path_or_credentials(self):
        logger=logging.getLogger('httpx')
        class Capture(logging.Handler):
            def __init__(self): super().__init__(); self.messages=[]
            def emit(self,record): self.messages.append(record.getMessage())
        capture=Capture(); old=logger.level; logger.setLevel(logging.DEBUG); logger.addHandler(capture)
        try: await self.ensure()
        finally: logger.setLevel(old); logger.removeHandler(capture)
        self.assertEqual(capture.messages,[])
