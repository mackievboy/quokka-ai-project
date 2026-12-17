"""Actual producer wheels/PNG decoder with synthetic authority and Mock HTTP."""
import asyncio
import base64
from copy import deepcopy
from dataclasses import replace
import hashlib
from importlib.resources import files
from importlib.util import find_spec
from io import BytesIO
import json
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from app.services.ad_execution import Artifact, ExecutionError, StageResult, prepare_input, snapshot_hash
from app.services.llm_ad_stages import LLMAdStages
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.llm_ad_producer import V6ImageBridge, assemble_verified_worker, assemble_worker
from app.services.service_http import ServiceHTTP, ServiceHTTPError
from app.services.v6z6_package_check import check_image_intake_contracts, check_llm_contracts, main, verify_packages
from app.services.v6z6_validation import ImageLimits, ReceiptBoundSNS, SNSReceiptRejected, V6SourceResolver, receipt_bound_sns
from test_service_adapters import BINDING, context, credential, settings
from test_llm_ad_execution import lease as stage_lease, result as llm_result
from test_llm_ad_stages import FakeRules


AVAILABLE = all(find_spec(n) is not None for n in (
    'PIL', 'quokka_image_validation', 'quokka_image_post_validation', 'quokka_llm_contracts'))
LIMITS = ImageLimits(4096, 4096, 4096*4096)


def png():
    from PIL import Image
    stream = BytesIO()
    Image.new('RGB', (2, 3), (210, 70, 30)).save(stream, format='PNG')
    return stream.getvalue()


def intake_manifest(*, normalize_lines=False):
    package = files('quokka_llm_contracts')
    hashes = {}
    for name in ('__init__.py', 'api.py', 'codes.py', 'facts.py', 'limits.py', 'schemas.py', 'text.py'):
        body = (package/name).read_bytes()
        if normalize_lines:
            body = body.replace(b'\r\n', b'\n')
        hashes[name] = hashlib.sha256(body).hexdigest()
    body = json.dumps({'contracts_version': '0.1.0', 'contract_module_sha256': hashes}).encode()
    return dict(image_intake_manifest=body, image_intake_sha256=hashlib.sha256(body).hexdigest())


def material():
    body = png()
    binding = replace(BINDING, source_sha256=hashlib.sha256(body).hexdigest())
    source = replace(context(), photo_bytes=body)
    source.photo_asset.update(sha256=binding.source_sha256, byte_length=len(body), width=2, height=3)
    artifact = Artifact('sns_final', 'image/png', len(body), hashlib.sha256(body).hexdigest(), 2, 3)
    receipt = {'binding': {
        'backend_store_id': str(binding.store_id), 'backend_job_id': str(binding.job_id),
        'photo_asset_id': str(binding.source_asset_id), 'source_sha256': binding.source_sha256,
        'image_job_id': str(binding.image_job_id), 'image_revision': binding.image_revision,
        'engine_version': binding.engine.version, 'engine_package_sha256': binding.engine.package_sha256,
        'owner_sha256': 'a'*64}, 'image_status': 'rendered',
        'channels': {'sns': {'status': 'rendered', 'attempt': 1}},
        'assets': {'final.png': {'channel': 'sns', 'attempt': 1, 'content_type': 'image/png',
            'byte_length': len(body), 'sha256': artifact.sha256, 'width': 2, 'height': 3}}}
    return binding, source, artifact, receipt


@unittest.skipUnless(AVAILABLE, 'Install the three approved producer wheels and Pillow')
class V6SourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.binding, self.source, _, _ = material()
        self.resolve = AsyncMock(return_value=self.source)
        self.current = AsyncMock(return_value=prepare_input(self.source.record['input_snapshot']))
        self.guarded = V6SourceResolver(self.binding.revision_binding(), self.resolve, self.current, LIMITS)

    async def test_real_decoder_and_current_business_pass_with_owned_source(self):
        result = await self.guarded(self.binding.revision_binding(), purpose='generate', remaining=1)
        result.record['input_snapshot']['session']['place_name'] = 'changed by consumer'
        self.assertNotEqual(result.record, self.source.record)
        self.current.assert_awaited_once()
        self.assertEqual(self.current.await_args.kwargs['purpose'], 'generate')
        self.assertLessEqual(self.current.await_args.kwargs['remaining'], 1)

    async def test_changed_current_business_is_rejected_even_if_frozen_db_snapshot_is_unchanged(self):
        original = prepare_input(self.source.record['input_snapshot'])
        for key, value in [('place', 'new place'), ('promotion', 'new promotion'),
                ('start_at', '2026-12-13T08:00:00Z'), ('end_at', '2026-12-13T12:00:00Z'),
                ('featured', {'name': 'Meal', 'price': 6000})]:
            changed = deepcopy(original)
            changed['today'][key] = value
            self.current.return_value = changed
            with self.subTest(key=key), self.assertRaises(ExecutionError):
                await self.guarded(self.binding.revision_binding(), purpose='generate', remaining=1)
        self.assertEqual(prepare_input(self.source.record['input_snapshot']), original)

    async def test_revoked_authority_and_foreign_job_fail_before_current_read(self):
        self.resolve.return_value = replace(self.source, can_generate=False)
        with self.assertRaises(ExecutionError):
            await self.guarded(self.binding.revision_binding(), purpose='generate', remaining=1)
        with self.assertRaises(ExecutionError):
            await self.guarded(replace(self.binding.revision_binding(), job_id=uuid4()),
                               purpose='generate', remaining=1)
        self.current.assert_not_awaited()
        self.assertEqual(self.resolve.await_count, 1)

    async def test_authorized_readonly_recovery_does_not_require_new_generation_permission(self):
        self.resolve.return_value = replace(self.source, can_generate=False)
        result = await self.guarded(self.binding.revision_binding(), purpose='read', remaining=1)
        self.assertFalse(result.can_generate)
        self.assertEqual(result.photo_bytes, self.source.photo_bytes)
        self.current.assert_not_awaited()
        self.resolve.assert_awaited_once_with(self.binding.revision_binding(), purpose='read', remaining=1)

    async def test_actual_source_bytes_mime_geometry_and_pixel_limit_are_checked(self):
        for change in ({'width': 3}, {'height': True}, {'content_type': 'image/jpeg'}, {'byte_length': 0}):
            original = deepcopy(self.source.photo_asset)
            self.source.photo_asset.update(change)
            with self.subTest(change=change), self.assertRaises(ExecutionError):
                await self.guarded(self.binding.revision_binding(), purpose='generate', remaining=1)
            self.source.photo_asset.clear()
            self.source.photo_asset.update(original)
        self.resolve.return_value = replace(self.source, photo_bytes=self.source.photo_bytes[:-1] + b'X')
        with self.assertRaises(ExecutionError):
            await self.guarded(self.binding.revision_binding(), purpose='generate', remaining=1)

    async def test_current_read_consumes_same_timeout_and_cancellation_propagates(self):
        async def pending(*args, **kwargs):
            await asyncio.sleep(.04)
        self.current.side_effect = pending
        with self.assertRaises(ExecutionError):
            await self.guarded(self.binding.revision_binding(), purpose='generate', remaining=.005)
        self.current.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.guarded(self.binding.revision_binding(), purpose='generate', remaining=1)


@unittest.skipUnless(AVAILABLE, 'Install the three approved producer wheels and Pillow')
class V6ImageTests(unittest.TestCase):
    def setUp(self):
        self.binding, self.source, self.artifact, self.receipt = material()
        self.engine = {'sns_copy': 'actual synthetic engine copy', 'sns_concept': 'actual synthetic scene'}

    def image(self, **overrides):
        value = dict(binding=self.binding, artifact=self.artifact, body=self.source.photo_bytes,
                     engine=self.engine, receipt=self.receipt, owner_sha256='a'*64, limits=LIMITS)
        return receipt_bound_sns(**(value | overrides))

    def test_real_receipt_bound_png_verifier_rechecks_binding_and_owns_engine(self):
        image, verify = self.image()
        self.engine.clear()
        self.receipt['assets']['final.png']['sha256'] = 'f'*64
        self.assertEqual(image.engine['sns_copy'], 'actual synthetic engine copy')
        self.assertTrue(verify(image.binding, image.artifact, image.body))
        for binding in (replace(image.binding, revision=2), replace(image.binding, dispatch_id=uuid4()),
                        replace(image.binding, attempt=2)):
            with self.subTest(binding=binding), self.assertRaises(ExecutionError):
                verify(binding, image.artifact, image.body)

    def test_wrong_receipt_thumbnail_damage_and_geometry_are_rejected(self):
        damaged = self.source.photo_bytes[:-8]
        for overrides in ({'owner_sha256': 'b'*64}, {'body': damaged},
                {'artifact': replace(self.artifact, name='app_thumbnail')},
                {'artifact': replace(self.artifact, width=3)}):
            with self.subTest(overrides=list(overrides)), self.assertRaises(ExecutionError):
                self.image(**overrides)
        # A self-consistent hash cannot make malformed PNG bytes valid.
        self.source = replace(self.source, photo_bytes=damaged)
        self.artifact = replace(self.artifact, byte_length=len(damaged), sha256=hashlib.sha256(damaged).hexdigest())
        self.receipt['assets']['final.png'].update(byte_length=len(damaged), sha256=self.artifact.sha256)
        with self.assertRaises(ExecutionError):
            self.image()

    def test_partial_landing_does_not_block_a_verified_sns_but_held_sns_does(self):
        self.receipt['image_status'] = 'partial'
        image, verify = self.image()
        self.assertTrue(verify(image.binding, image.artifact, image.body))
        self.receipt['channels']['sns']['status'] = 'hold'
        with self.assertRaises(ExecutionError):
            self.image()

    def test_package_and_decoder_failures_do_not_expose_provider_messages(self):
        with patch('app.services.v6z6_validation.version', return_value='wrong'):
            with self.assertRaises(ExecutionError) as error:
                self.image()
        self.assertNotIn('wrong', str(error.exception))


@unittest.skipUnless(AVAILABLE, 'Install the three approved producer wheels and Pillow')
class V6PackageAndHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.response = httpx.Response(200, json={'status': 'ok', 'contracts_version': '0.1.0'})
        async def transport(request):
            self.requests.append(request)
            return self.response
        self.http = await self.enterAsyncContext(ServiceHTTP(settings('https://llm.example.invalid'),
            transport=httpx.MockTransport(transport)))

    def recovery_worker(self):
        binding, source, _, _ = material()
        value = replace(stage_lease('image'), binding=binding.revision_binding())
        saved = llm_result(replace(value, stage='brief'))
        resolve = AsyncMock(return_value=source)
        current = AsyncMock(return_value=prepare_input(source.record['input_snapshot']))
        guard = V6SourceResolver(value.binding, resolve, current, LIMITS)
        repository = V6ExecutionRepository(AsyncMock(), target_binding=value.binding)
        repository.saved_result = AsyncMock(return_value=saved)
        repository.claim_stage = AsyncMock(return_value=value)
        repository.authorize_stage = AsyncMock(return_value=True)
        repository.stage_uncertain = AsyncMock()
        repository.hold_stage = AsyncMock()
        repository.reconcile_image_stage = AsyncMock(return_value=value)
        repository.finish_stage = AsyncMock()
        bridge = V6ImageBridge(*(AsyncMock() for _ in range(6)), generation_ready=True)
        bridge.lookup.return_value = StageResult(value.binding, 'image', value.operation_id, {'accepted': True})
        llm = LLMAdStages(self.http, FakeRules().contracts(), credentials=AsyncMock(return_value=credential()))
        worker = assemble_worker(repository, llm, guard, bridge, AsyncMock())
        return worker, repository, bridge, resolve, current, value, saved, source

    async def test_lost_image_reply_then_price_change_allows_same_id_lookup_but_blocks_submission(self):
        worker, repo, image, resolve, current, value, saved, source = self.recovery_worker()
        image.submit.side_effect = ServiceHTTPError('SERVICE_RESULT_UNKNOWN', request_state='unknown')
        with self.assertRaises(ExecutionError):
            await worker.run_once()
        repo.stage_uncertain.assert_awaited_once_with(value)
        image.submit.assert_awaited_once()
        original_image_id = image.submit.await_args.args[0].binding.image_job_id

        current.return_value['store']['menus'][0]['price'] = 6000
        current.return_value['today']['featured']['price'] = 6000
        resolve.return_value = replace(source, can_generate=False)
        current_reads = current.await_count
        await worker.reconcile_image(value.binding.job_id, value.binding.revision)
        self.assertEqual(resolve.await_args.kwargs['purpose'], 'read')
        self.assertEqual(current.await_count, current_reads)
        called, frozen, _ = image.lookup.await_args.args
        self.assertEqual(called.binding, value.binding)
        self.assertEqual(called.binding.image_job_id, original_image_id)
        self.assertEqual(frozen, saved)
        repo.finish_stage.assert_awaited_once_with(value, image.lookup.return_value)

        # Price mismatch alone must block a new submit even with generation
        # permission restored; reconciliation must not weaken write checks.
        resolve.return_value = source
        with self.assertRaises(ExecutionError):
            await worker.producer.submit_image(value, 1)
        self.assertEqual(image.submit.await_count, 1)
        self.assertEqual(image.lookup.await_count, 1)
        self.assertEqual(resolve.await_args.kwargs['purpose'], 'generate')
        self.assertEqual(self.requests, [])

    async def test_image_lookup_still_requires_current_read_permission(self):
        worker, repo, image, resolve, current, value, _, _ = self.recovery_worker()
        resolve.side_effect = ExecutionError('SOURCE_BINDING_REJECTED')
        with self.assertRaises(ExecutionError):
            await worker.producer.lookup_image(value, 1)
        resolve.assert_awaited_once_with(value.binding, purpose='read', remaining=1)
        current.assert_not_awaited()
        repo.saved_result.assert_not_awaited()
        image.lookup.assert_not_awaited()
        image.submit.assert_not_awaited()
        self.assertEqual(self.requests, [])

    async def test_image_lookup_rejects_different_revision_id_and_changed_stored_input(self):
        worker, _, image, resolve, _, value, _, source = self.recovery_worker()
        for binding in (replace(value.binding, revision=2), replace(value.binding, image_job_id=uuid4())):
            with self.subTest(binding=binding), self.assertRaises(ExecutionError):
                await worker.producer.lookup_image(replace(value, binding=binding), 1)
        resolve.assert_not_awaited()
        changed = deepcopy(source)
        changed.record['input_snapshot']['menus'][0]['price'] = 6000
        resolve.return_value = changed
        with self.assertRaises(ExecutionError):
            await worker.producer.lookup_image(value, 1)
        image.lookup.assert_not_awaited()
        image.submit.assert_not_awaited()

    async def test_price_change_is_held_before_image_submission_but_source_io_failure_is_unknown(self):
        worker, repo, image, resolve, current, value, _, _ = self.recovery_worker()
        current.return_value['today']['featured']['price'] = 6000
        self.assertTrue(await worker.run_once())
        repo.hold_stage.assert_awaited_once_with(value, None)
        repo.stage_uncertain.assert_not_awaited()
        image.submit.assert_not_awaited()
        self.assertEqual(self.requests, [])

        repo.hold_stage.reset_mock()
        resolve.side_effect = TimeoutError('synthetic source read timeout')
        with self.assertRaises(ExecutionError):
            await worker.run_once()
        repo.hold_stage.assert_not_awaited()
        repo.stage_uncertain.assert_awaited_once_with(value)

    async def test_verified_worker_receives_sns_receipt_after_assembly_and_calls_post_once(self):
        binding, source, artifact, receipt = material()
        cases = json.loads((files('quokka_llm_contracts')/'vectors'/'validate_response.json').read_text('utf-8'))['cases']
        brief_case, post_case = (deepcopy(next(c for c in cases if c['stage'] == stage
            and c['expected'] and not c['response']['issues'])) for stage in ('brief', 'post'))
        prepared = brief_case['request']
        prepared['store'].pop('intro', None)
        prepared['today']['featured'].pop('description', None)
        brief_case['response']['brief']['store']['intro'] = None
        snapshot = deepcopy(source.record['input_snapshot'])
        snapshot['store'].update(name=prepared['store']['name'], category_name=prepared['store']['category'])
        snapshot['menus'] = [dict(id=str(uuid4()), name=v['name'], price=v['price'], currency='KRW',
            is_sold_out=False) for v in prepared['store']['menus']]
        snapshot['featured_menu_id'] = next(v['id'] for v in snapshot['menus']
            if v['name'] == prepared['today']['featured']['name'])
        for name in ('start_at', 'end_at'):
            snapshot['session'][name] = prepared['today'][name]
        snapshot['session']['place_name'] = prepared['today']['place']
        snapshot.update(mood=prepared['today']['mood'], promotion=prepared['today']['promotion'])
        binding = replace(binding, snapshot_sha256=snapshot_hash(snapshot))
        source = replace(source, record={**source.record, 'input_snapshot': snapshot})
        self.assertEqual(prepare_input(snapshot), prepared)
        values = [replace(stage_lease(stage), binding=binding.revision_binding(), prepared_input=prepared,
            post_image=(binding, artifact) if stage == 'post' else None) for stage in ('brief', 'image', 'post')]
        repo = V6ExecutionRepository(AsyncMock(), target_binding=binding.revision_binding())
        repo.claim_stage = AsyncMock(side_effect=[*values, None])
        repo.claim = AsyncMock(return_value=None)
        repo.authorize_stage = AsyncMock(return_value=True)
        saved, events = {}, []
        async def finish(value, commit):
            if value.stage != 'image':
                saved[value.stage] = commit.result
            events.append('saved-' + value.stage)
        repo.finish_stage = AsyncMock(side_effect=finish)
        repo.saved_result = AsyncMock(side_effect=lambda *args: saved['brief'])
        available = {'receipt': None}
        async def generate(value, brief, remaining):
            self.assertEqual(brief, saved['brief'])
            events.append('image-generation')
            available['receipt'] = deepcopy(receipt)
            return StageResult(value.binding, 'image', value.operation_id, {'accepted': True})
        async def receive(actual_binding, actual_artifact, body, remaining):
            self.assertIsNotNone(available['receipt'])
            events.append('sns-receipt')
            bound = receipt_bound_sns(actual_binding, actual_artifact, body, post_case['request']['engine'],
                available['receipt'], owner_sha256='a'*64, limits=LIMITS)
            self.assertIs(type(bound), ReceiptBoundSNS)
            return bound
        bridge = V6ImageBridge(AsyncMock(side_effect=generate), AsyncMock(), AsyncMock(), AsyncMock(),
            AsyncMock(return_value=(source.photo_bytes, 'image/png')), AsyncMock(side_effect=receive), generation_ready=True)
        worker = await assemble_verified_worker(repo, self.http, AsyncMock(return_value=credential()),
            AsyncMock(return_value=source), AsyncMock(return_value=prepared), bridge, AsyncMock(),
            limits=LIMITS, remaining=1, **intake_manifest())
        original_verifier = worker.producer.llm.contracts.verify_image
        self.assertIsNone(available['receipt'])
        self.assertTrue(worker.producer.require_receipt)
        self.response = httpx.Response(200, json=brief_case['response'])
        self.assertTrue(await worker.run_once())
        self.assertTrue(await worker.run_once())
        self.response = httpx.Response(200, json=post_case['response'])
        self.assertTrue(await worker.run_once())
        self.assertFalse(await worker.run_once())
        self.assertEqual(events, ['saved-brief', 'image-generation', 'saved-image', 'sns-receipt', 'saved-post'])
        self.assertEqual([r.url.path for r in self.requests], ['/health', '/brief', '/post'])
        payload = json.loads(self.requests[-1].content)
        self.assertEqual(base64.b64decode(payload['image']['data'], validate=True), source.photo_bytes)
        self.assertEqual(payload['brief'], saved['brief'].response['brief'])
        self.assertEqual(saved['post'].artifact_sha256, artifact.sha256)
        self.assertEqual(saved['post'].sns_binding, binding)
        self.assertEqual(saved['post'].response, post_case['response'])
        self.assertIs(worker.producer.llm.contracts.verify_image, original_verifier)
        bridge.submit.assert_awaited_once()
        bridge.sns_image.assert_awaited_once()

    async def test_verified_post_requires_receipt_bound_result_without_reusing_unbound_callback(self):
        worker, repo, bridge, _, _, value, saved, source = self.recovery_worker()
        binding, _, artifact, _ = material()
        value = replace(value, stage='post', post_image=(binding, artifact))
        repo.claim_stage.return_value = value
        worker.producer.require_receipt = True
        bridge.fetch.return_value = source.photo_bytes, 'image/png'
        from app.services.llm_ad_stages import SNSPostImage
        bridge.sns_image.return_value = SNSPostImage(binding, artifact, source.photo_bytes,
            {'sns_copy': 'copy', 'sns_concept': 'concept'})
        self.assertTrue(await worker.run_once())
        repo.hold_stage.assert_awaited_once_with(value, None)
        repo.stage_uncertain.assert_not_awaited()
        self.assertEqual(self.requests, [])

    async def test_receipt_owner_sha_rejection_holds_post_before_credentials_and_http(self):
        worker, repo, bridge, _, _, value, _, source = self.recovery_worker()
        binding, _, artifact, receipt = material()
        value = replace(value, stage='post', post_image=(binding, artifact))
        repo.claim_stage.return_value = value
        worker.producer.require_receipt = True
        bridge.fetch.return_value = source.photo_bytes, 'image/png'
        async def receive(binding, artifact, body, remaining):
            return receipt_bound_sns(binding, artifact, body,
                {'sns_copy':'copy','sns_concept':'concept'}, receipt,
                owner_sha256='b'*64, limits=LIMITS)
        bridge.sns_image.side_effect = receive
        self.assertTrue(await worker.run_once())
        repo.hold_stage.assert_awaited_once_with(value, None)
        repo.stage_uncertain.assert_not_awaited()
        repo.finish_stage.assert_not_awaited()
        worker.producer.llm.credentials.assert_not_awaited()
        self.assertEqual(self.requests, [])

    def test_receipt_rejection_is_typed_but_dependency_or_io_failure_is_not(self):
        binding, source, artifact, receipt = material()
        args = (binding, artifact, source.photo_bytes,
                {'sns_copy':'copy','sns_concept':'concept'}, receipt)
        with self.assertRaises(SNSReceiptRejected):
            receipt_bound_sns(*args, owner_sha256='b'*64, limits=LIMITS)
        for failure in (ExecutionError('IMAGE_CONTRACT_REQUIRED'), TimeoutError(), OSError()):
            with self.subTest(failure=type(failure).__name__), patch(
                    'app.services.v6z6_validation._image_packages', side_effect=failure):
                with self.assertRaises(Exception) as error:
                    receipt_bound_sns(*args, owner_sha256='a'*64, limits=LIMITS)
                self.assertNotIsInstance(error.exception, SNSReceiptRejected)

    async def test_health_is_one_readonly_get_and_does_not_request_model_credentials(self):
        self.assertTrue(await check_llm_contracts(self.http, 1))
        self.assertEqual([(r.method, r.url.path) for r in self.requests], [('GET', '/health')])
        self.assertNotIn('authorization', self.requests[0].headers)

    async def test_missing_wrong_version_and_http_failure_do_not_retry(self):
        for response in ({'status': 'ok'}, {'status': 'ok', 'contracts_version': '0.2.0'},
                         {'status': 'not-ready', 'contracts_version': '0.1.0'}):
            self.response = httpx.Response(200, json=response)
            with self.subTest(response=response), self.assertRaises(ExecutionError):
                await check_llm_contracts(self.http, 1)
        self.response = httpx.Response(503, json={'internal': 'PRIVATE'})
        with self.assertRaises(ExecutionError) as caught:
            await check_llm_contracts(self.http, 1)
        self.assertNotIn('PRIVATE', str(caught.exception))
        self.assertEqual(len(self.requests), 4)

    async def test_real_llm_wheel_and_image_wheels_make_one_same_revision_post(self):
        binding, source, artifact, receipt = material()
        cases = json.loads((files('quokka_llm_contracts')/'vectors'/'validate_response.json').read_text('utf-8'))['cases']
        brief, post = (next(c for c in cases if c['stage'] == stage and c['expected']
                           and not c['response']['issues']) for stage in ('brief', 'post'))
        image, verify = receipt_bound_sns(binding, artifact, source.photo_bytes, post['request']['engine'],
            receipt, owner_sha256='a'*64, limits=LIMITS)
        credentials = AsyncMock(return_value=credential())
        adapter = LLMAdStages.from_official_wheel(self.http, credentials=credentials, verify_image=verify)
        self.response = httpx.Response(200, json=brief['response'])
        saved = await adapter.call('brief', binding.revision_binding(), brief['request'], 1)
        self.response = httpx.Response(200, json=post['response'])
        result = await adapter.call('post', binding.revision_binding(), brief['request'], 1, brief=saved, image=image)
        self.assertEqual(result.response, post['response'])
        self.assertEqual(result.sns_binding, binding)
        self.assertEqual([r.url.path for r in self.requests], ['/brief', '/post'])
        self.assertEqual(result.response['meta'], post['response']['meta'])

    async def test_verified_assembly_requires_approved_single_job_and_never_claims(self):
        binding, source, _, _ = material()
        pool = AsyncMock()
        repository = V6ExecutionRepository(pool, target_binding=binding.revision_binding())
        bridge = V6ImageBridge(*(AsyncMock() for _ in range(6)), generation_ready=False)
        async def assemble(repo, image):
            return await assemble_verified_worker(repo, self.http, AsyncMock(return_value=credential()),
                AsyncMock(return_value=source), AsyncMock(return_value=prepare_input(source.record['input_snapshot'])),
                image, AsyncMock(), limits=LIMITS, remaining=1, **intake_manifest())
        with self.assertRaises(ExecutionError):
            await assemble(repository, bridge)
        with self.assertRaises(ExecutionError):
            await assemble(V6ExecutionRepository(pool), replace(bridge, generation_ready=True))
        self.assertEqual(self.requests, [])
        worker = await assemble(repository, replace(bridge, generation_ready=True))
        self.assertIsInstance(worker.producer.resolve, V6SourceResolver)
        self.assertEqual([(r.method, r.url.path) for r in self.requests], [('GET', '/health')])
        pool.acquire.assert_not_called()
        for callback in (bridge.submit, bridge.lookup, bridge.fetch):
            callback.assert_not_awaited()

    async def test_version_mismatch_prevents_worker_assembly_and_claim(self):
        self.response = httpx.Response(200, json={'status': 'ok', 'contracts_version': '0.2.0'})
        pool = AsyncMock()
        repository = V6ExecutionRepository(pool, target_binding=BINDING.revision_binding())
        bridge = V6ImageBridge(*(AsyncMock() for _ in range(6)), generation_ready=True)
        with self.assertRaises(ExecutionError):
            await assemble_verified_worker(repository, self.http, AsyncMock(), AsyncMock(), AsyncMock(),
                bridge, AsyncMock(), limits=LIMITS, remaining=1, **intake_manifest())
        pool.acquire.assert_not_called()

    def test_exact_intake_module_pins_pass_but_line_normalization_cannot_bypass_them(self):
        matching = intake_manifest()
        self.assertTrue(check_image_intake_contracts(matching['image_intake_manifest'], matching['image_intake_sha256']))
        changed = intake_manifest(normalize_lines=True)
        self.assertNotEqual(matching, changed)  # the official wheel preserves CRLF bytes
        with self.assertRaises(ExecutionError) as caught:
            check_image_intake_contracts(changed['image_intake_manifest'], changed['image_intake_sha256'])
        self.assertEqual(caught.exception.code, 'IMAGE_LLM_MODULE_PIN_MISMATCH')
        self.assertEqual(len(caught.exception.fields), 7)

    async def test_intake_mismatch_blocks_before_health_or_database_claim(self):
        pool = AsyncMock()
        repository = V6ExecutionRepository(pool, target_binding=BINDING.revision_binding())
        bridge = V6ImageBridge(*(AsyncMock() for _ in range(6)), generation_ready=True)
        with self.assertRaises(ExecutionError) as caught:
            await assemble_verified_worker(repository, self.http, AsyncMock(), AsyncMock(), AsyncMock(),
                bridge, AsyncMock(), limits=LIMITS, remaining=1,
                **intake_manifest(normalize_lines=True))
        self.assertEqual(caught.exception.code, 'IMAGE_LLM_MODULE_PIN_MISMATCH')
        self.assertEqual(self.requests, [])
        pool.acquire.assert_not_called()

    def test_unpinned_or_malformed_intake_manifest_is_rejected(self):
        value = intake_manifest()
        for body, sha in ((value['image_intake_manifest'], 'a'*64), (b'{}', hashlib.sha256(b'{}').hexdigest()),
                          (b'x'*32769, 'a'*64), (value['image_intake_manifest'], 'not-a-sha')):
            with self.subTest(sha=sha), self.assertRaises(ExecutionError):
                check_image_intake_contracts(body, sha)

    def test_package_check_never_reports_generation_ready(self):
        self.assertTrue(verify_packages())
        from contextlib import redirect_stdout
        import io
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main([]), 0)
        report = json.loads(output.getvalue())
        self.assertFalse(report['live_generation_ready'])
        self.assertFalse(report['image_http_handoff_verified'])
        with patch('app.services.v6z6_package_check.version', return_value='0.2.0'):
            with self.assertRaises(ExecutionError):
                verify_packages()
