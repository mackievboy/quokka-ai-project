"""Opt-in candidate integration using synthetic HTTP/validators, no real models."""
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from app.core.config import DatabaseSettings
from app.services import image_trial_runtime
from app.services.ad_execution import StageResult,ExecutionError,image_artifacts
from app.services.execution_producer import ExecutionProducer,ImageValidation
from app.services.image_candidate import ImageCandidate, ImageTrialApproval, image_json_sha256
from app.services.image_client import ImageClient
from app.services.llm_stages import LLMStages
from app.services.service_http import ServiceHTTP,ServiceHTTPError
from app.services.pipeline import ExecutionWorker
from app.services.storage import R2PrivateStore
import test_service_adapters as adapters
from test_service_adapters import BINDING,BRIEF,META,FINAL,settings,pins


class SavedPins:
    def __init__(self):self.values={}
    async def ensure(self,candidate):
        key=(candidate.binding.job_id,candidate.binding.revision)
        old=self.values.setdefault(key,candidate.sha256)
        if old!=candidate.sha256:raise ExecutionError('IMAGE_CANDIDATE_PIN_CONFLICT')


class TrialCommandTests(unittest.TestCase):
    def test_command_uses_the_explicit_factory_and_parses_dispatch_id(self):
        dispatch_id = uuid4()
        runtime = object()
        module = SimpleNamespace(build=lambda: runtime)
        output = io.StringIO()
        with (
            patch.object(image_trial_runtime, 'import_module', return_value=module) as load_module,
            patch.object(image_trial_runtime, 'run_trial', new_callable=AsyncMock) as run_trial,
            redirect_stdout(output),
        ):
            run_trial.return_value = 'reconciled'
            self.assertEqual(image_trial_runtime.main([
                '--factory', 'deployment.trial:build', 'reconcile-channel', str(dispatch_id),
            ]), 0)
        load_module.assert_called_once_with('deployment.trial')
        run_trial.assert_awaited_once_with(runtime, 'reconcile-channel', dispatch_id=dispatch_id)
        self.assertEqual(json.loads(output.getvalue()), {'operation': 'reconcile-channel', 'status': 'reconciled'})


class CandidateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        h=self.h=adapters.AdapterTests('test_brief_uses_original_bytes_and_only_llm_wire_fields')
        await h.asyncSetUp()
        self.addAsyncCleanup(h.image_http.__aexit__)
        self.addAsyncCleanup(h.llm_http.__aexit__)
        self.approval=ImageCandidate(BINDING.revision_binding(),settings().base_url,'lab','synthetic-x051','c'*64)
        self.pins=SavedPins()
        self.runtime_headers=self.approval.headers
        self.admission=True
        self.bodies={'final.png':FINAL,'base-art.png':b'\x89PNG\r\n\x1a\nbase',
            'artwork.svg':b'<svg>art</svg>','information.svg':b'<svg>info</svg>',
            'information-fields.json':b'{"synthetic":true}', 'app-512.jpg':b'\xff\xd8\xffsynthetic-jpeg',
            'landing.png':b'\x89PNG\r\n\x1a\nlanding','landing-result.json':b'{"landing":true}'}
        self.assets={}
        for name,body in self.bodies.items():
            mime=('image/png' if name.endswith('.png') else 'image/jpeg' if name.endswith('.jpg')
                  else 'image/svg+xml' if name.endswith('.svg') else 'application/json')
            meta=dict(content_type=mime,byte_length=len(body),sha256=hashlib.sha256(body).hexdigest())
            if name.endswith(('.png','.jpg')):meta.update(width=512 if name.endswith('.jpg') else 2,height=512 if name.endswith('.jpg') else 2)
            if name=='app-512.jpg':meta['derived_from_sha256']=self.assets['final.png']['sha256']
            self.assets[name]=meta
        self.base_status=h.status
        h.status=self.status
        self.http=await self.enterAsyncContext(ServiceHTTP(settings(),transport=httpx.MockTransport(self.handler)))
        h.llm=LLMStages(h.llm_http,h.contracts,preserve_meta=True)
        self.image=self.client(self.approval)
        h.producer=ExecutionProducer(h.llm,self.image,h.resolve,
            ImageValidation(h.rules.bind,h.rules.receipt,h.rules.verify,True))

    def client(self,approval):
        def validate(binding,response,route):
            value=deepcopy(response);value.pop('new_generation_admission',None)
            self.h.rules.ready(binding,value,route)
        return ImageClient(self.http,self.h.route,self.h.get_access,validate,
            candidates={approval.binding.image_job_id:approval},candidate_pins=self.pins)

    def status(self):
        status=self.base_status()
        status['assets']=deepcopy(self.assets)
        status['channels']['landing']['status']='rendered'
        return status

    def handler(self,request):
        path=request.url.path
        if '/assets/' in path:
            self.h.requests.append(request)
            name=path.rsplit('/',1)[1]
            response=httpx.Response(200,content=self.bodies[name],headers={**pins(self.h.route),'content-type':self.assets[name]['content_type']})
        elif path.endswith('/content-handoff'):
            self.h.requests.append(request)
            response=httpx.Response(200,json={'job_id':str(BINDING.image_job_id)},headers=pins(self.h.route))
        else:
            response=self.h.image_handler(request)
            if path.endswith('/readyz'):
                value=response.json();value['new_generation_admission']=self.admission
                response=httpx.Response(200,json=value,headers={k:v for k,v in response.headers.items() if k!='content-length'})
        response.headers.update(self.runtime_headers)
        return response

    def stage(self):
        return replace(self.h.stage('image'),brief_response={**deepcopy(BRIEF),'meta':{**META,'trace':{'approved':'synthetic'}}})

    def trial_approval(self, brief, *, expires_at=None):
        return ImageTrialApproval(
            self.approval, image_json_sha256(self.h.source.submission['job']),
            image_json_sha256(brief), expires_at or datetime.now(timezone.utc) + timedelta(minutes=5),
        )

    async def test_trial_worker_reuses_frozen_brief_and_posts_only_fixed_image_job(self):
        stage = self.stage()
        frozen = stage.brief_response
        trial = self.trial_approval(frozen)
        repository = AsyncMock()
        repository.claim_stage.side_effect = [self.h.stage('brief'), stage]
        worker = ExecutionWorker(repository, self.h.producer, AsyncMock())
        self.assertTrue(await worker.run_image_trial_once(trial, frozen))
        self.assertEqual(self.h.requests, [])
        self.assertEqual(repository.finish_stage.await_args.args[1].response, frozen)
        self.assertTrue(await worker.run_image_trial_once(trial, frozen))
        repository.claim_stage.assert_awaited_with(trial_binding=self.approval.binding)
        posts = [request for request in self.h.requests if request.method == 'POST']
        self.assertEqual([request.url.path for request in posts], [self.image.path(stage.binding)])
        self.assertEqual(json.loads(posts[0].content)['brief_response'], frozen)

    async def test_trial_rejects_changed_approval_and_rechecks_expiry_after_readyz(self):
        stage = self.stage()
        trial = self.trial_approval(stage.brief_response)
        wrong_owner = replace(trial, owner_sha256='a' * 64)
        with self.assertRaises(ExecutionError) as caught:
            await self.h.producer.submit_image(stage, 4, trial=wrong_owner)
        self.assertEqual(caught.exception.code, 'IMAGE_TRIAL_OWNER_MISMATCH')
        self.assertEqual(self.h.requests, [])
        self.h.producer.clock = unittest.mock.Mock(side_effect=[
            trial.expires_at - timedelta(seconds=1), trial.expires_at,
        ])
        with self.assertRaises(ExecutionError) as caught:
            await self.h.producer.submit_image(stage, 4, trial=trial)
        self.assertEqual(caught.exception.code, 'IMAGE_TRIAL_APPROVAL_EXPIRED')
        self.assertEqual([request.method for request in self.h.requests], ['GET'])

    async def test_expired_trial_only_recovers_existing_work_without_a_new_stage(self):
        stage = self.stage()
        frozen = stage.brief_response
        trial = self.trial_approval(frozen, expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        repository = AsyncMock()
        repository.claim.return_value = None
        repository.reconcile_image_stage.return_value = stage
        worker = ExecutionWorker(repository, self.h.producer, AsyncMock())
        self.assertFalse(await worker.run_image_trial_once(trial, frozen))
        repository.claim_stage.assert_not_awaited()
        repository.claim.assert_awaited_once_with(trial_binding=stage.binding)
        await worker.reconcile_trial_image(trial)
        repository.reconcile_image_stage.assert_awaited_once_with(
            stage.binding.job_id, stage.binding.revision, trial_binding=stage.binding,
        )
        self.assertEqual([request.method for request in self.h.requests], ['GET', 'GET'])

    def trial_runtime(self, approval, frozen_brief=None):
        return image_trial_runtime.ImageTrialRuntime(
            approval=approval,
            database=DatabaseSettings('db.example.invalid', 5432, 'quokka_ad_executor_login', 'synthetic', 'postgres'),
            image_http=ServiceHTTP(settings(), transport=httpx.MockTransport(self.handler)),
            image_route=self.h.route,
            image_credentials=self.h.get_access,
            ready_validator=self.image.ready_validator,
            resolve=self.h.resolve,
            image_validation=self.h.producer.validation,
            llm_contracts=self.h.contracts,
            storage=R2PrivateStore(
                f'https://{"a" * 32}.r2.cloudflarestorage.com', 'synthetic-results',
                AsyncMock(side_effect=AssertionError('Unexpected storage request')), max_bytes=1024,
            ),
            frozen_brief=frozen_brief,
        )

    async def test_trial_runtime_advances_only_approved_job_and_closes_resources(self):
        stage = self.stage()
        runtime = self.trial_runtime(self.trial_approval(stage.brief_response), stage.brief_response)
        repository = AsyncMock()
        repository.claim_stage.return_value = stage
        with (
            patch.object(image_trial_runtime, 'open_database', new_callable=AsyncMock) as open_db,
            patch.object(image_trial_runtime, 'close_database', new_callable=AsyncMock) as close_db,
            patch.object(image_trial_runtime, 'TrialExecutionRepository', return_value=repository),
            patch.object(image_trial_runtime, 'ImageCandidatePins', return_value=self.pins),
        ):
            self.assertEqual(await image_trial_runtime.run_trial(runtime, 'advance'), 'advanced')
        open_db.assert_awaited_once_with(replace(runtime.database, command_timeout=10))
        self.assertEqual(runtime.database.command_timeout, 5)
        close_db.assert_awaited_once_with(open_db.return_value, runtime.database.connect_timeout)
        self.assertIsNone(runtime.image_http.client)
        self.assertIsNone(runtime.storage.client)
        repository.claim_stage.assert_awaited_once_with(trial_binding=stage.binding)
        repository.claim.assert_not_awaited()
        self.assertEqual([request.method for request in self.h.requests], ['GET', 'POST', 'GET'])
        self.assertEqual(self.h.requests[1].url.path, self.image.path(stage.binding))
        self.assertEqual(self.h.llm_requests, [])

    async def test_trial_runtime_reconciles_expired_job_without_new_submission(self):
        stage = self.stage()
        approval = self.trial_approval(stage.brief_response, expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        runtime = self.trial_runtime(approval)
        repository = AsyncMock()
        repository.reconcile_image_stage.return_value = stage
        with (
            patch.object(image_trial_runtime, 'open_database', new_callable=AsyncMock),
            patch.object(image_trial_runtime, 'close_database', new_callable=AsyncMock),
            patch.object(image_trial_runtime, 'TrialExecutionRepository', return_value=repository),
            patch.object(image_trial_runtime, 'ImageCandidatePins', return_value=self.pins),
        ):
            self.assertEqual(await image_trial_runtime.run_trial(runtime, 'reconcile-image'), 'reconciled')
        repository.reconcile_image_stage.assert_awaited_once_with(
            stage.binding.job_id, stage.binding.revision, trial_binding=stage.binding,
        )
        repository.claim_stage.assert_not_awaited()
        self.assertEqual([request.method for request in self.h.requests], ['GET', 'GET'])
        self.assertEqual(self.h.requests[-1].url.path, self.image.path(stage.binding))

    async def test_trial_runtime_rejects_missing_brief_and_non_executor_before_opening_db(self):
        stage = self.stage()
        runtime = self.trial_runtime(self.trial_approval(stage.brief_response))
        wrong_role = replace(runtime, database=replace(runtime.database, user='quokka_owner_api_login'))
        with patch.object(image_trial_runtime, 'open_database', new_callable=AsyncMock) as open_db:
            with self.assertRaises(ExecutionError) as error:
                await image_trial_runtime.run_trial(runtime, 'advance')
            self.assertEqual(error.exception.code, 'IMAGE_TRIAL_BRIEF_MISMATCH')
            with self.assertRaises(ExecutionError) as error:
                await image_trial_runtime.run_trial(wrong_role, 'reconcile-image')
            self.assertEqual(error.exception.code, 'INVALID_IMAGE_TRIAL_RUNTIME')
            with self.assertRaises(ExecutionError) as error:
                await image_trial_runtime.run_trial(runtime, 'reconcile-channel')
            self.assertEqual(error.exception.code, 'INVALID_IMAGE_TRIAL_OPERATION')
        open_db.assert_not_awaited()
        self.assertEqual(self.h.requests, [])

    async def test_trial_runtime_routes_channel_recovery_and_closes_resources_on_failure(self):
        stage = self.stage()
        runtime = self.trial_runtime(self.trial_approval(stage.brief_response))
        dispatch_id = uuid4()
        repository = AsyncMock()
        repository.reconcile_claim.side_effect = ExecutionError('RECONCILIATION_CONFLICT')
        with (
            patch.object(image_trial_runtime, 'open_database', new_callable=AsyncMock) as open_db,
            patch.object(image_trial_runtime, 'close_database', new_callable=AsyncMock) as close_db,
            patch.object(image_trial_runtime, 'TrialExecutionRepository', return_value=repository),
            patch.object(image_trial_runtime, 'ImageCandidatePins', return_value=self.pins),
        ):
            with self.assertRaises(ExecutionError) as error:
                await image_trial_runtime.run_trial(runtime, 'reconcile-channel', dispatch_id=dispatch_id)
        self.assertEqual(error.exception.code, 'RECONCILIATION_CONFLICT')
        repository.reconcile_claim.assert_awaited_once_with(dispatch_id, trial_binding=stage.binding)
        repository.claim.assert_not_awaited()
        close_db.assert_awaited_once_with(open_db.return_value, runtime.database.connect_timeout)
        self.assertIsNone(runtime.image_http.client)
        self.assertIsNone(runtime.storage.client)
        self.assertEqual(self.h.requests, [])

    async def test_brief_meta_survives_validation_projection_and_wire_copy(self):
        result=await self.h.producer.brief(self.h.stage('brief'),4)
        saved,held=result.validated_response()
        self.assertFalse(held)
        self.assertEqual(saved['meta'],{**META,'private':'excluded'})
        self.assertNotIn('meta',BRIEF)
        self.h.requests.clear()
        before=deepcopy(self.h.source.submission)
        original_hash=self.h.source.submission_sha256
        stage=self.stage()
        await self.h.producer.submit_image(stage,4)
        self.assertEqual([r.method for r in self.h.requests],['GET','POST','GET'])
        posted=json.loads(self.h.requests[1].content)
        self.assertEqual(posted,{**before,'brief_response':stage.brief_response})
        self.assertEqual(self.h.source.submission,before)
        self.assertEqual(self.h.source.submission_sha256,original_hash)
        self.assertNotIn('x-image-runtime-revision',self.h.requests[1].headers)

    async def test_missing_meta_mismatched_content_or_issues_never_submits(self):
        for brief in (BRIEF,{**BRIEF,'meta':{}},{**BRIEF,'issues':[{'field':'mood','code':'HELD'}],'meta':META},
                      {**BRIEF,'content':{**BRIEF['content'],'mood':'changed'},'meta':META}):
            with self.assertRaises(ExecutionError):
                await self.h.producer.submit_image(replace(self.stage(),brief_response=deepcopy(brief)),4)
        self.assertEqual(self.h.requests,[])

    async def test_all_eight_files_and_content_handoff_use_same_runtime(self):
        for channel in ('sns','landing'):
            binding=replace(BINDING,channel=channel)
            observation=await self.h.producer.lookup_channel(binding,4)
            self.assertEqual(observation.outcome,'rendered')
            for artifact in observation.artifacts:
                body,mime=await self.h.producer.fetch(binding,artifact,4)
                self.assertEqual(hashlib.sha256(body).hexdigest(),artifact.sha256)
        self.assertEqual(sum('/assets/' in r.url.path for r in self.h.requests),8)
        self.assertEqual((await self.image.content_handoff(BINDING.revision_binding(),4))['job_id'],str(BINDING.image_job_id))

    async def test_missing_duplicate_or_changed_runtime_headers_fail_closed(self):
        b=BINDING.revision_binding()
        operations=[lambda:self.image.ready(b,4),lambda:self.image.submit(b,{},4),lambda:self.image.status(b,4),
            lambda:self.image.asset(b,'final.png','image/png',len(FINAL),4),lambda:self.image.content_handoff(b,4)]
        for bad in ({},{**self.approval.headers,'x-image-runtime-sha256':'d'*64},
                    {**self.approval.headers,'x-image-runtime-revision':'other'},
                    {**self.approval.headers,'x-image-runtime-sha256':self.approval.runtime_sha256+','+self.approval.runtime_sha256}):
            self.runtime_headers=bad
            for operation in operations:
                with self.assertRaises(ServiceHTTPError):await operation()

    async def test_runtime_binding_cannot_change_after_restart_or_fall_back_to_other_job(self):
        b=BINDING.revision_binding()
        await self.image.ready(b,4)
        self.h.requests.clear()
        other=self.client(replace(self.approval,runtime_sha256='e'*64))
        with self.assertRaises(ExecutionError):await other.ready(b,4)
        with self.assertRaises(ExecutionError):await self.image.ready(replace(b,image_job_id=uuid4()),4)
        self.assertEqual(self.h.requests,[])

    async def test_attempt_edit_scope_origin_and_admission_guards(self):
        for changed in (replace(BINDING,attempt=2),):
            with self.assertRaises(ExecutionError):await self.h.producer.retry_channel(changed,4)
        with self.assertRaises(ExecutionError):await self.image.retry(BINDING.revision_binding(),'sns',1,uuid4(),4)
        for changes in ({'origin':'https://other.example.invalid'},{'scope':'other'}):
            with self.assertRaises(ExecutionError):self.client(replace(self.approval,**changes))
        with self.assertRaises(ExecutionError):replace(self.approval,binding=replace(BINDING.revision_binding(),revision=2))
        self.assertEqual(self.h.requests,[])
        self.admission=False
        with self.assertRaises(ExecutionError):await self.image.ready(BINDING.revision_binding(),4,require_admission=True)
        await self.image.ready(BINDING.revision_binding(),4) # rollback must still permit read-only recovery

    async def test_partial_hold_never_releases_sns_or_thumbnail_but_landing_survives(self):
        self.h.sns_state='hold'
        sns=await self.h.producer.lookup_channel(BINDING,4)
        self.assertEqual((sns.outcome,sns.artifacts),('held',()))
        landing=replace(BINDING,channel='landing')
        observed=await self.h.producer.lookup_channel(landing,4)
        self.assertEqual(len(observed.artifacts),2)
        for artifact in observed.artifacts:await self.h.producer.fetch(landing,artifact,4)
        thumb=image_artifacts('sns',{'final.png':self.assets['final.png'],'app-512.jpg':self.assets['app-512.jpg']})[1]
        with self.assertRaises(ExecutionError):await self.h.producer.fetch(BINDING,thumb,4)

    async def test_pin_commit_failure_and_lost_post_never_auto_resubmits(self):
        self.pins.ensure=AsyncMock(side_effect=ExecutionError('EXECUTOR_UNAVAILABLE'))
        with self.assertRaises(ExecutionError):await self.h.producer.submit_image(self.stage(),4)
        self.assertEqual(self.h.requests,[])
        self.pins=SavedPins();self.image.candidate_pins=self.pins
        self.h.post_lost=True
        with self.assertRaises(ExecutionError):await self.h.producer.submit_image(self.stage(),4)
        self.assertEqual(sum(r.method=='POST' for r in self.h.requests),1)
        self.h.requests.clear();self.h.post_lost=False
        await self.h.producer.lookup_image(self.stage(),4)
        self.assertEqual([r.method for r in self.h.requests],['GET','GET'])

    async def test_runtime_change_on_accepted_post_preserves_unknown_stage(self):
        original=self.handler
        def changed(request):
            response=original(request)
            if request.method=='POST':response.headers['x-image-runtime-sha256']='f'*64
            return response
        async with ServiceHTTP(settings(),transport=httpx.MockTransport(changed)) as http:
            self.image.http=http
            repository=AsyncMock();stage=self.stage()
            repository.claim_stage.return_value=stage
            repository.authorize_stage.return_value=True
            with self.assertRaises(ExecutionError):
                await ExecutionWorker(repository,self.h.producer,AsyncMock()).run_once()
            repository.stage_uncertain.assert_awaited_once_with(stage)
            repository.finish_stage.assert_not_awaited()
        self.assertEqual([r.method for r in self.h.requests],['GET','POST'])

    async def test_stopped_admission_blocks_submit_but_preserves_same_id_lookup(self):
        self.admission=False
        with self.assertRaises(ExecutionError):await self.h.producer.submit_image(self.stage(),4)
        self.assertEqual([r.method for r in self.h.requests],['GET'])
        self.h.requests.clear()
        await self.h.producer.lookup_image(self.stage(),4)
        self.assertEqual([r.method for r in self.h.requests],['GET','GET'])

    async def test_invalid_meta_and_validator_rewriting_meta_are_rejected(self):
        for meta in ({},None,{**META,'input_tokens':True},{**META,'elapsed_seconds':float('nan')}):
            with self.assertRaises(ExecutionError):
                StageResult(BINDING.revision_binding(),'brief',uuid4(),{**BRIEF,'meta':meta}).validated_response()
        original=self.h.llm.contracts.validate_response
        from app.services.llm_stages import LLMContracts
        def rewritten(stage,value):
            result=original(stage,value);result['meta'].pop('private',None);return result
        self.h.llm.contracts=LLMContracts(self.h.validate_request,rewritten)
        with self.assertRaises(ExecutionError):await self.h.producer.brief(self.h.stage('brief'),4)
