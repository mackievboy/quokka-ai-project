"""Synthetic single-GET checks, preserving existing RC2 transport protections."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from app.services.ad_execution import ExecutionError
from app.services.image_readiness_only import (ENGINE_VERSION,ENGINE_SHA256,RUNTIME_REVISION,RUNTIME_SHA256,
    ReadinessOnlyRoute,check_readiness_only)
from app.services.service_http import ServiceCredential,ServiceHTTP,ServiceHTTPSettings


class ReadinessOnlyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.route=ReadinessOnlyRoute(uuid4(),'synthetic-scope',ENGINE_VERSION,ENGINE_SHA256,RUNTIME_REVISION,RUNTIME_SHA256)
        self.credential=ServiceCredential('synthetic-read-only-token',datetime.now(timezone.utc)+timedelta(minutes=5))
        self.settings=ServiceHTTPSettings('https://readiness.invalid',2,1,1,4096,1)
        self.body=dict(status='ready',mode='readiness-only',engine_version=ENGINE_VERSION,
                       new_generation_admission=False,generation_ready=False,simulated_transport=False)
        self.headers={**self.route.pins(), 'X-Image-Runtime-Revision':RUNTIME_REVISION,'X-Image-Runtime-Sha256':RUNTIME_SHA256}
        self.requests=[];self.status=200;self.transport_handler=None

    async def checker(self,http,**args):
        return await http.request('GET',f"/stores/{args['scope']}/readyz",remaining=args['timeout_seconds'],
            credential=args['credential'],pin_headers=self.route.pins(),runtime_headers=self.route.runtime())

    async def check(self,**changes):
        async def handler(request):
            self.requests.append(request)
            if self.transport_handler:return await self.transport_handler(request)
            return httpx.Response(self.status,json=self.body,headers=self.headers)
        async with ServiceHTTP(self.settings,transport=httpx.MockTransport(handler)) as http:
            return await check_readiness_only(http,changes.pop('route',self.route),changes.pop('credential',self.credential),
                checker=changes.pop('checker',self.checker),timeout_seconds=changes.pop('timeout_seconds',1),**changes)

    async def test_one_scoped_get_six_response_pins_and_safe_read_only_summary(self):
        summary=await self.check()
        self.assertEqual(len(self.requests),1)
        request=self.requests[0]
        self.assertEqual((request.method,request.url.path,request.content),('GET',f'/stores/{self.route.scope}/readyz',b''))
        self.assertEqual(request.headers['authorization'],'Bearer '+self.credential.token)
        self.assertEqual(request.headers['x-image-execution-mode'],'readiness-only')
        self.assertNotIn('x-image-runtime-revision',request.headers)
        self.assertTrue(summary['readiness_only']);self.assertFalse(summary['generation_ready'])
        self.assertTrue(all(type(v) is bool for v in summary.values()))
        for value in (self.route.scope,str(self.route.store_id),self.credential.token):
            self.assertNotIn(value,str(summary))

    async def test_all_six_missing_mismatched_or_duplicate_headers_fail(self):
        original=dict(self.headers)
        for name in original:
            for mode in ('missing','wrong','duplicate'):
                with self.subTest(name=name,mode=mode):
                    pairs=list(original.items())
                    if mode=='missing':pairs=[p for p in pairs if p[0]!=name]
                    elif mode=='wrong':pairs=[(k,'wrong' if k==name else v) for k,v in pairs]
                    else:pairs.append((name,original[name]))
                    self.headers=pairs
                    with self.assertRaises(ExecutionError):await self.check()
        self.headers=original

    async def test_mode_generation_admission_simulation_and_nonboolean_flags_fail(self):
        original=dict(self.body)
        for key,value in [('status','starting'),('mode','personal-live'),('mode','archive'),
                ('engine_version','other'),('generation_ready',True),('generation_ready',0),
                ('new_generation_admission',True),('new_generation_admission',0),('simulated_transport',True),
                ('simulated_transport',0),('extra','unexpected')]:
            with self.subTest(key=key,value=value):
                self.body={**original,key:value}
                with self.assertRaises(ExecutionError):await self.check()

    async def test_expired_token_rejected_before_native_code_and_network(self):
        checker=AsyncMock(return_value=self.body)
        with self.assertRaises(ExecutionError):
            await self.check(credential=replace(self.credential,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)),checker=checker)
        checker.assert_not_awaited();self.assertEqual(self.requests,[])

    async def test_checker_cannot_skip_http_or_forge_success_after_different_body(self):
        async def forged(http,**args):return dict(self.body)
        with self.assertRaises(ExecutionError):await self.check(checker=forged)
        self.assertEqual(self.requests,[])
        expected=dict(self.body);self.body['generation_ready']=True
        async def changed(http,**args):await self.checker(http,**args);return expected
        with self.assertRaises(ExecutionError):await self.check(checker=changed)
        self.assertEqual(len(self.requests),1)

    async def test_checker_cannot_post_change_scope_auth_or_pins(self):
        for mode in ('post','scope','auth','pins','runtime','options'):
            async def forbidden(http,**args):
                options=dict(remaining=args['timeout_seconds'],credential=args['credential'],pin_headers=self.route.pins(),runtime_headers=self.route.runtime())
                method='POST' if mode=='post' else 'GET'
                path='/stores/other/readyz' if mode=='scope' else f'/stores/{self.route.scope}/readyz'
                if mode=='auth':options['credential']=replace(self.credential,token='other')
                if mode=='pins':options['pin_headers']={**self.route.pins(),'X-Image-Execution-Mode':'personal-live'}
                if mode=='runtime':options['runtime_headers']={}
                if mode=='options':options['statuses']=(200,401)
                return await http.request(method,path,**options)
            with self.subTest(mode=mode),self.assertRaises(ExecutionError):await self.check(checker=forbidden)
        self.assertEqual(self.requests,[])

    async def test_second_call_from_checker_never_reaches_transport(self):
        async def twice(http,**args):
            await self.checker(http,**args)
            return await self.checker(http,**args)
        with self.assertRaises(ExecutionError):await self.check(checker=twice)
        self.assertEqual(len(self.requests),1)

    async def test_401_409_5xx_redirect_and_bad_lengths_do_not_retry(self):
        for status in (401,409,503,307):
            self.status=status
            with self.subTest(status=status),self.assertRaises(ExecutionError):await self.check()
        self.status=200;self.headers={**self.headers,'Content-Length':'1'}
        with self.assertRaises(ExecutionError):await self.check()
        self.assertEqual(len(self.requests),5)

    async def test_body_limit_duplicate_json_and_timeout_fail(self):
        for content in (b'x'*4097,b'{"status":"ready","status":"ready"}'):
            async def bad(request):return httpx.Response(200,content=content,headers={**self.headers,'content-type':'application/json'})
            self.transport_handler=bad
            with self.assertRaises(ExecutionError):await self.check()
        async def slow(request):await asyncio.sleep(.1);return httpx.Response(200,json=self.body,headers=self.headers)
        self.transport_handler=slow
        with self.assertRaises(ExecutionError):await self.check(timeout_seconds=.01)
        self.assertEqual(len(self.requests),3)

    async def test_cancellation_propagates(self):
        entered=asyncio.Event()
        async def wait(request):entered.set();await asyncio.Future()
        self.transport_handler=wait
        task=asyncio.create_task(self.check())
        await entered.wait();task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(len(self.requests),1)

    def test_profile_rejects_old_runtime_engine_and_unsafe_scope(self):
        for change in [dict(scope='../bad'),dict(scope='bad/scope'),dict(runtime_revision='x051-ocr-service-rc2'),
                dict(runtime_sha256='f'*64),dict(engine_version='X-024-art1-rc1'),dict(engine_sha256='f'*64)]:
            with self.subTest(change=change),self.assertRaises(ExecutionError):replace(self.route,**change)
