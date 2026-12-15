"""Fresh localhost TLS only; synthetic approvals and fake publication, never Meta."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import ssl
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import asyncpg
import httpx

import test_public_read_postgres as launcher
import test_owner_ad_jobs_postgres as owner_checks
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.sns_http import publish_error_receipt
from app.services.sns_publication import (
    ExcludedImage, PreparedPublication, PublicationError, PublicationItem, PublicationService,
    PublishReceipt, RemotePublication, fingerprint,
)
from app.services.sns_publication_sql import PublicationRepository, audit_publisher

ACCOUNT = '17840000000000001'


async def rejects(call, code):
    try:
        await call
    except PublicationError as error:
        assert error.code == code, (error.code, code)
        return
    raise AssertionError('Expected publication rejection')


class FakePublisher:
    def __init__(self, observer):
        self.observer, self.calls, self.lookups = observer, [], []
        self.lose_reply = False
        self.status = 'FINISHED'

    async def publish(self, claim):
        plan=claim.plan
        # A DIFFERENT connection sees the committed plan and sending intent.
        row = await self.observer.fetchrow('SELECT state,send_token,plan,plan_hash '
                                         'FROM sns_publish.requests WHERE id=$1', plan.request_id)
        assert row['state'] == 'sending' and row['send_token'] is not None
        assert row['send_token']==claim.token and claim.authorization()['plan_hash']==row['plan_hash']
        assert row['plan_hash'] == plan.sha256 and json.loads(row['plan']) == plan.data()
        assert await self.observer.fetchval('SELECT count(*) FROM sns_publish.items WHERE request_id=$1',
                                           plan.request_id) == len(plan.items)
        self.calls.append((plan.request_id, plan.account_id, plan.container_id))
        if self.lose_reply:
            raise TimeoutError('synthetic private provider text')
        return PublishReceipt('99887766',plan.account_id,plan.container_id,claim.token,plan.sha256)

    async def lookup(self, plan):
        self.lookups.append((plan.account_id, plan.container_id))
        return RemotePublication(self.status,plan.account_id,plan.container_id)


async def run(port, password, certificate):
    await owner_checks.run(port, password, certificate)
    options = dict(host='127.0.0.1', port=port, database='postgres', password=password,
                   ssl=ssl.create_default_context(cafile=str(certificate)))
    admin = await asyncpg.connect(user='postgres', **options)
    pools = []
    try:
        migration = (launcher.ROOT/'supabase/migrations/202612110005_sns_publication_candidate.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(migration.replace('COMMIT;', 'SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Migration rollback was not exercised')
        assert await admin.fetchval("SELECT to_regnamespace('sns_publish')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_sns_publisher')")
        await admin.execute(migration)
        followup=(launcher.ROOT/'supabase/migrations/202612110006_sns_publication_followup.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(followup.replace('COMMIT;','SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Followup migration was not atomic')
        assert await admin.fetchval("SELECT to_regclass('sns_publish.results')") is None
        await admin.execute(followup)
        calls_migration=(launcher.ROOT/'supabase/migrations/202612140001_sns_prepare_calls.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(calls_migration.replace('COMMIT;', 'SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Call reservation migration was not atomic')
        assert await admin.fetchval("SELECT to_regclass('sns_publish.preparation_calls')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                                       "WHERE n.nspname='sns_publish' AND p.proname='guard_preparation_call')")
        await admin.execute(calls_migration)
        await admin.execute("ALTER ROLE quokka_sns_publisher_login PASSWORD '"+password+"'")
        pool = await asyncpg.create_pool(user='quokka_sns_publisher_login', min_size=0, max_size=4, **options)
        owner_pool = await asyncpg.create_pool(user='quokka_owner_api_login', min_size=0, max_size=2, **options)
        pools.extend((pool, owner_pool))
        repo = PublicationRepository(pool)
        owner = OwnerRepository(OwnerDatabase(owner_pool))
        store, menu, session = uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'Synthetic SNS truck','fixture-food')", store)
        await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)', store, owner_checks.A)
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Synthetic meal',5000,true)", menu, store)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) "
                            "VALUES($1,$2,$3,$4,'confirmed','Synthetic square')",
                            session, store, now-timedelta(minutes=1), now+timedelta(hours=2))
        values = JobCreate(menu_ids=[str(menu)], featured_menu_id=str(menu), session_id=str(session))

        async def source():
            job, _ = await owner.submit(owner_checks.A, store, 'sns-fixture-'+str(uuid4()), values)
            from uuid import UUID
            job_id = UUID(job.id)
            snapshot = json.loads(await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1', job_id))
            item = PublicationItem(uuid4(), store, job_id, 1, 1, uuid4(), 'a'*64, 'b'*64, fingerprint(snapshot))
            await admin.execute('INSERT INTO sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,'
                'asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,valid_until) '
                'VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)',
                item.approval_id, ACCOUNT, store, job_id, item.revision, item.sns_attempt, item.asset_id,
                item.asset_sha256, item.source_png_sha256, item.input_snapshot_sha256, owner_checks.A, now+timedelta(hours=1))
            return item

        async def prepared(count=3):
            items = tuple([await source() for _ in range(count)])
            return PreparedPublication(uuid4(), ACCOUNT, str(uuid4().int)[:32], 'Synthetic final caption',
                items, tuple(i for i in range(count) if i != 1),
                (ExcludedImage(1, 'image_rejected'),) if count > 1 else (),
                datetime.now(timezone.utc)+timedelta(minutes=5))

        fake = FakePublisher(admin)
        service = PublicationService(repo, fake, timeout_seconds=2,allowed_accounts=(ACCOUNT,))
        plan = await prepared()
        first, second = await asyncio.gather(service.prepare(plan), service.prepare(plan))
        assert first['id'] == second['id'] and first['plan']['caption'] == plan.caption
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.events WHERE request_id=$1', plan.request_id) == 1
        await rejects(service.prepare(replace(plan, caption='Different final text')), 'IDEMPOTENCY_CONFLICT')
        await service.send(plan.request_id)
        assert (await repo.get(plan.request_id))['state'] == 'published'
        assert await admin.fetchval('SELECT array_agg(included_order ORDER BY original_index) '
                                   'FROM sns_publish.items WHERE request_id=$1', plan.request_id) == [0, None, 1]
        assert [r['state'] for r in await admin.fetch('SELECT state FROM sns_publish.events WHERE request_id=$1 ORDER BY id',
                                                     plan.request_id)] == ['prepared', 'sending', 'published']
        await service.send(plan.request_id)
        await service.prepare(plan)
        assert len([v for v in fake.calls if v[0] == plan.request_id]) == 1
        before = await admin.fetchval('SELECT count(*) FROM sns_publish.requests')
        await rejects(service.prepare(replace(plan, request_id=uuid4(), container_id='776655')), 'DUPLICATE_PUBLICATION')
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.requests') == before
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.events e '
            'LEFT JOIN sns_publish.requests r ON r.id=e.request_id WHERE r.id IS NULL)')
        print('PASS: prepare commit precedes fake publish, exact order/caption, concurrent replay, no orphan rows or duplicate source', flush=True)

        # Internal prepare lifecycle: committed source order, two attempts maximum,
        # fresh fencing and no retry from unknown merely because a lease expired.
        from app.services.sns_preparation import PreparationSpec,PreparationRepository,PreparationReply
        preparations=PreparationRepository(repo)
        remote_plan=replace(await prepared(),expires_at=now+timedelta(hours=24),
            excluded_images=(ExcludedImage(1,'image_rejected',400,36003,2207009),))
        bounded_spec=PreparationSpec(remote_plan.request_id,ACCOUNT,remote_plan.items,'e'*64,
            now+timedelta(minutes=30))
        bounded_lease=await preparations.begin(bounded_spec)
        real_transaction = repo.transaction
        @asynccontextmanager
        async def rollback_reservation():
            async with real_transaction() as connection:
                yield connection
                raise PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
        with patch.object(repo, 'transaction', rollback_reservation):
            await rejects(preparations.reserve_call(bounded_lease), 'PUBLICATION_DATABASE_UNAVAILABLE')
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparation_calls WHERE token=$1', bounded_lease.token)==0
        @asynccontextmanager
        async def lost_reservation_ack():
            async with real_transaction() as connection:
                yield connection
            raise PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
        with patch.object(repo, 'transaction', lost_reservation_ack):
            await rejects(preparations.reserve_call(bounded_lease), 'PUBLICATION_DATABASE_UNAVAILABLE')
        committed_call = await admin.fetchval('SELECT prepare_call_id FROM sns_publish.preparation_calls WHERE token=$1', bounded_lease.token)
        call_ids = await asyncio.gather(*(preparations.reserve_call(bounded_lease) for _ in range(3)))
        assert all(call_id==committed_call and call_id!=bounded_lease.token for call_id in call_ids)
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparation_calls WHERE token=$1', bounded_lease.token)==1
        restarted_pool = await asyncpg.create_pool(user='quokka_sns_publisher_login', min_size=0, max_size=1, **options)
        try:
            restarted = PreparationRepository(PublicationRepository(restarted_pool))
            assert await restarted.reserve_call(bounded_lease)==committed_call
        finally:
            await restarted_pool.close()
        async with pool.acquire() as c:
            async with c.transaction():
                await c.execute('SET TRANSACTION READ WRITE')
                await audit_publisher(c)
                for statement in ('UPDATE sns_publish.preparation_calls SET prepare_call_id=$1 WHERE token=$2',
                                  'DELETE FROM sns_publish.preparation_calls WHERE prepare_call_id=$1 AND token=$2'):
                    await owner_checks.denied(c, statement, uuid4(), bounded_lease.token)
                # A bound attempt cannot be rewritten through a second INSERT.
                await owner_checks.denied(c, 'INSERT INTO sns_publish.preparation_calls('
                    'request_id,attempt,token,input_hash,prepare_call_id) VALUES($1,$2,$3,$4,$5)',
                    bounded_spec.request_id, 1, bounded_lease.token, 'a'*64, uuid4(), error_type=asyncpg.RaiseError)
        print('PASS: call ID rollback/lost-COMMIT-ack, concurrent stable reservation, restart, immutable restricted binding', flush=True)
        from app.services.sns_prepare_response import SNSPrepareResponseDecoder
        remote_time=datetime.now(timezone.utc)
        remote_plan=replace(remote_plan,expires_at=remote_time+timedelta(hours=24))
        wire_payload=dict(request_id=str(remote_plan.request_id),prepare_call_id=str(committed_call),
                          deadline_at=bounded_lease.deadline_at.isoformat(),images=['https://synthetic.invalid/image']*len(remote_plan.items))
        wire_response=dict(result='prepared',request_id=wire_payload['request_id'],
            prepare_call_id=wire_payload['prepare_call_id'],account_id=remote_plan.account_id,
            container_id=remote_plan.container_id,caption=remote_plan.caption,
            included_indexes=list(remote_plan.included_indexes),
            excluded_images=[dict(index=v.index,reason=v.reason,http_status=v.http_status,
                                  meta_code=v.meta_code,meta_subcode=v.meta_subcode) for v in remote_plan.excluded_images],
            single_image_fallback=remote_plan.single_image_fallback,prepared_at=remote_time.isoformat(),
            execution_finished_at=remote_time.isoformat(),expires_at=remote_plan.expires_at.isoformat(),
            unknown='discarded')
        async def synthetic_clock_policy(lease,evidence):
            return evidence.execution_finished_at<=lease.deadline_at and evidence.execution_finished_at<=evidence.received_at
        from app.services.sns_http import SNSHTTPAdapter
        class ResponseStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield json.dumps(wire_response).encode()
        async def fake_prepare_http(request):
            body=json.loads(request.content)
            # Another DB connection sees the reservation before HTTP is entered.
            assert body['prepare_call_id']==str(await admin.fetchval(
                'SELECT prepare_call_id FROM sns_publish.preparation_calls WHERE token=$1', bounded_lease.token))
            assert str(bounded_lease.token) not in request.content.decode()
            return httpx.Response(200, headers={'Content-Type':'application/json'}, stream=ResponseStream())
        url_expiry=now+timedelta(minutes=30)
        source_payload={key:value for key,value in wire_payload.items() if key!='prepare_call_id'}
        source_payload['url_expires_at']=url_expiry.isoformat()
        adapter=SNSHTTPAdapter('https://synthetic.invalid', token_provider=AsyncMock(return_value='x'*32),
            prepare_source=AsyncMock(return_value=source_payload), validate_prepare_request=AsyncMock(return_value=True),
            decode_prepare_response=SNSPrepareResponseDecoder(clock_policy=synthetic_clock_policy),
            reserve_prepare_call=preparations.reserve_call, transport=httpx.MockTransport(fake_prepare_http))
        remote_reply=await adapter.prepare(bounded_lease,url_expires_at=url_expiry)
        assert 'prepare_call_id' not in source_payload
        await rejects(preparations.finish(bounded_lease, replace(remote_reply,
            evidence=replace(remote_reply.evidence, prepare_call_id=uuid4()))), 'PREPARATION_REPLY_MISMATCH')
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparation_observations WHERE token=$1', bounded_lease.token)==0
        assert await preparations.finish(bounded_lease,remote_reply)
        await rejects(preparations.reserve_call(bounded_lease), 'PREPARATION_RESTART_FORBIDDEN')
        reader=await asyncpg.connect(user='quokka_sns_publisher_login',**options)
        try:
            payload=json.loads(await reader.fetchval('SELECT payload FROM sns_publish.preparation_observations WHERE token=$1',bounded_lease.token))
            assert payload['evidence']==remote_reply.evidence.data()
            assert 'unknown' not in payload and 'images' not in payload
        finally:await reader.close()
        bounded_plan=remote_reply.bounded(bounded_lease).plan
        await preparations.materialize(bounded_lease,bounded_plan)
        saved=await repo.get(remote_plan.request_id)
        assert saved['plan']==bounded_plan.data()
        assert saved['plan']['excluded_images']==[dict(index=1,reason='image_rejected',
            http_status=400,meta_code=36003,meta_subcode=2207009)]
        assert saved['plan']['expires_at']==bounded_spec.valid_until.isoformat()
        assert saved['plan_hash']==bounded_plan.sha256
        assert not any(v[0]==remote_plan.request_id for v in fake.calls)
        print('PASS: 24h Meta expiry capped by approval before durable plan hash; exclusion codes survive SQL roundtrip; no publish',flush=True)
        prepared_plan=await prepared(1)
        spec=PreparationSpec(prepared_plan.request_id,ACCOUNT,prepared_plan.items,'d'*64,
                             datetime.now(timezone.utc)+timedelta(minutes=30))
        one=await preparations.begin(spec)
        first_call=await preparations.reserve_call(one)
        await rejects(preparations.begin(spec,retry=True),'PREPARATION_RESTART_FORBIDDEN')
        early=PreparationReply(spec.request_id,1,one.token,'retryable',error_code='META_UNAVAILABLE')
        assert await preparations.finish(one,early)
        two=await preparations.begin(spec,retry=True)
        assert await preparations.reserve_call(two)!=first_call
        await rejects(preparations.reserve_call(one), 'PREPARATION_RESTART_FORBIDDEN')
        assert two.attempt==2 and two.token!=one.token and two.deadline_at>one.deadline_at
        assert (two.timeout_at-two.deadline_at).total_seconds()==60
        assert (two.lease_until-two.deadline_at).total_seconds()==240
        late=PreparationReply(spec.request_id,1,one.token,'prepared',prepared_plan)
        assert not await preparations.finish(one,late)
        accepted=PreparationReply(spec.request_id,2,two.token,'prepared',prepared_plan)
        assert await preparations.finish(two,accepted)
        await preparations.materialize(two,prepared_plan)
        await rejects(preparations.begin(spec,retry=True),'PREPARATION_RESTART_FORBIDDEN')
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparation_observations WHERE request_id=$1',spec.request_id)==3
        unclear_plan=await prepared(1)
        unclear_spec=PreparationSpec(unclear_plan.request_id,ACCOUNT,unclear_plan.items,'e'*64,spec.valid_until)
        unclear=await preparations.begin(unclear_spec)
        await preparations.uncertain(unclear)
        await rejects(preparations.reserve_call(unclear), 'PREPARATION_RESTART_FORBIDDEN')
        await rejects(preparations.begin(unclear_spec,retry=True),'PREPARATION_RESTART_FORBIDDEN')
        assert not await preparations.finish(unclear,PreparationReply(unclear_spec.request_id,1,unclear.token,'prepared',unclear_plan))
        assert await admin.fetchval('SELECT state FROM sns_publish.preparations WHERE request_id=$1',unclear_spec.request_id)=='unknown'
        print('PASS: durable prepare attempts/deadlines, fresh fencing, late response retention and no unknown/third retry',flush=True)

        for outcome in ('not_sent','rejected','already_published'):
            value=await prepared(1)
            await service.prepare(value)
            async def reply(claim):
                return PublishReceipt(None,claim.plan.account_id,claim.plan.container_id,
                    claim.token,claim.plan.sha256,outcome=outcome,
                    media_publish_sent=(outcome=='rejected'),
                    error_code='PUBLISH_REJECTED' if outcome=='rejected' else
                               'ACCOUNT_MISMATCH' if outcome=='not_sent' else None)
            with patch.object(fake,'publish',AsyncMock(side_effect=reply)) as call:
                service.rejection_validator=lambda r:True # synthetic reviewed classifier only
                result=await service.send(value.request_id)
                assert result['last_call_result']['outcome']==outcome
                assert result['state']==('published_id_unknown' if outcome=='already_published' else 'unknown')
                await service.send(value.request_id)
                assert call.await_count==1
            service.rejection_validator=None
        forbidden=await prepared(1)
        await service.prepare(forbidden)
        restricted=PublicationService(repo,fake,timeout_seconds=2,allowed_accounts=('999',))
        assert (await restricted.send(forbidden.request_id))['state']=='blocked'
        print('PASS: bound per-call evidence, rejected/not-sent do not authorize resend, configured account blocks before sending',flush=True)

        # Upgrade a database containing committed evidence from the old publisher.
        previous_result = await repo.get(value.request_id)
        previous_guard = await admin.fetchval("SELECT pg_get_functiondef('sns_publish.request_guard()'::regprocedure)")
        v1_migration = (launcher.ROOT/'supabase/migrations/202612150001_sns_publish_v1_outcomes.sql').read_text(encoding='utf-8')
        try:
            await admin.execute(v1_migration.replace('COMMIT;', 'SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Publish v1 migration was not atomic')
        assert previous_guard == await admin.fetchval("SELECT pg_get_functiondef('sns_publish.request_guard()'::regprocedure)")
        await admin.execute(v1_migration)
        assert await repo.get(value.request_id) == previous_result

        def v1_error(claim, status, code, *, meta=None):
            error = {'code': code, 'message': 'Synthetic provider text', 'fields': []}
            if meta is not None:
                error['meta'] = meta
            return publish_error_receipt(claim, status, {
                **claim.authorization(), 'error': error, 'media_publish_sent': code == 'PUBLISH_REJECTED',
            })

        for status, code, expected, meta in (
            (409, 'CONTAINER_NOT_READY', 'not_sent', None),
            (424, 'PUBLISH_REJECTED', 'rejected', {'http_status': 400, 'code': -2, 'subcode': 2207020}),
            (409, 'PUBLISH_IN_PROGRESS', 'sending', None),
        ):
            target = await prepared(1)
            await service.prepare(target)
            async def response(claim):
                return v1_error(claim, status, code, meta=meta)
            with patch.object(fake, 'publish', AsyncMock(side_effect=response)) as call:
                stored = await service.send(target.request_id)
                assert stored['state'] == expected
                assert stored['last_call_result']['error_code'] == code
                assert stored['last_call_result']['http_status'] == status
                assert 'Synthetic provider text' not in json.dumps(stored['last_call_result'])
                await service.send(target.request_id)
                assert call.await_count == 1
            old_lookups = len(fake.lookups)
            reconciled = await service.reconcile(target.request_id)
            if expected == 'sending':
                assert reconciled['state'] == 'unknown'
                assert fake.lookups[old_lookups:] == [(target.account_id, target.container_id)]
            else:
                assert reconciled['state'] == expected and len(fake.lookups) == old_lookups
                claim = call.await_args.args[0]
                try:
                    async with pool.acquire() as connection:
                        async with connection.transaction():
                            await connection.execute('SET TRANSACTION READ WRITE')
                            await connection.execute("UPDATE sns_publish.requests SET state='unknown' WHERE id=$1",
                                                     target.request_id)
                except asyncpg.RaiseError as error:
                    assert error.message == 'SNS_TRANSITION_REJECTED'
                else:
                    raise AssertionError('Terminal state reopened without conflicting evidence')
                await repo.record_result(claim, v1_error(claim, 409, 'PUBLISH_IN_PROGRESS'))
                assert (await repo.get(target.request_id))['state'] == 'unknown'
                assert await repo.claim(target.request_id) is None
                success = PublishReceipt('11223344', target.account_id, target.container_id, claim.token, target.sha256)
                await repo.record_result(claim, success)
                await repo.record_result(claim, v1_error(claim, 409, 'PUBLISH_IN_PROGRESS'))
                finished = await repo.get(target.request_id)
                assert (finished['state'], finished['media_id']) == ('published', '11223344')
                assert await admin.fetchval('SELECT count(*) FROM sns_publish.results WHERE request_id=$1',
                                            target.request_id) == 3
                assert await repo.claim(target.request_id) is None

        for prior in ('unknown', 'in_progress'):
            target = await prepared(1)
            await repo.save(target)
            claim = await repo.claim(target.request_id)
            try:
                async with pool.acquire() as connection:
                    async with connection.transaction():
                        await connection.execute('SET TRANSACTION READ WRITE')
                        await connection.execute("UPDATE sns_publish.requests SET state='not_sent' WHERE id=$1",
                                                 target.request_id)
            except asyncpg.RaiseError:
                pass
            else:
                raise AssertionError('Terminal state without evidence was accepted')
            if prior == 'unknown':
                await repo.uncertain(claim)
            else:
                await repo.record_result(claim, v1_error(claim, 409, 'PUBLISH_IN_PROGRESS'))
            await repo.record_result(claim, v1_error(claim, 409, 'CONTAINER_NOT_READY'))
            assert (await repo.get(target.request_id))['state'] == 'unknown'
            assert await repo.claim(target.request_id) is None
        print('PASS: v1 upgrade/rollback, durable terminal evidence, in-progress and unknown never re-send', flush=True)

        late = await prepared(1)
        await repo.save(late)
        late_claim = await repo.claim(late.request_id)
        await repo.record_result(late_claim, v1_error(late_claim, 409, 'CONTAINER_NOT_READY'))
        await repo.record_result(late_claim, v1_error(late_claim, 409, 'PUBLISH_IN_PROGRESS'))
        lookup_started, finish_lookup = asyncio.Event(), asyncio.Event()

        async def delayed_lookup(plan):
            assert (plan.account_id, plan.container_id) == (late.account_id, late.container_id)
            lookup_started.set()
            await finish_lookup.wait()
            return RemotePublication('FINISHED', plan.account_id, plan.container_id)

        with patch.object(fake, 'lookup', AsyncMock(side_effect=delayed_lookup)):
            lookup_task = asyncio.create_task(service.reconcile(late.request_id))
            try:
                await asyncio.wait_for(lookup_started.wait(), timeout=1)
                await repo.record_result(late_claim, PublishReceipt('33445566', late.account_id,
                    late.container_id, late_claim.token, late.sha256))
            finally:
                finish_lookup.set()
            raced = await lookup_task
        assert (raced['state'], raced['media_id']) == ('published', '33445566')
        assert await repo.claim(late.request_id) is None

        # A PUBLISHED lookup can beat a negative receipt that arrived while it was in flight.
        observed = await prepared(1)
        await repo.save(observed)
        observed_claim = await repo.claim(observed.request_id)
        lookup_started.clear()
        finish_lookup.clear()

        async def published_lookup(plan):
            assert (plan.account_id, plan.container_id) == (observed.account_id, observed.container_id)
            lookup_started.set()
            await finish_lookup.wait()
            return RemotePublication('PUBLISHED', plan.account_id, plan.container_id)

        with patch.object(fake, 'lookup', AsyncMock(side_effect=published_lookup)):
            lookup_task = asyncio.create_task(service.reconcile(observed.request_id))
            try:
                await asyncio.wait_for(lookup_started.wait(), timeout=1)
                failure = v1_error(observed_claim, 424, 'PUBLISH_REJECTED',
                                   meta={'http_status': 400, 'code': -2, 'subcode': 2207020})
                await repo.record_result(observed_claim, failure)
                assert (await repo.get(observed.request_id))['state'] == 'rejected'
            finally:
                finish_lookup.set()
            reconciled = await lookup_task
        assert (reconciled['state'], reconciled['media_id']) == ('published_id_unknown', None)
        await repo.record_result(observed_claim, PublishReceipt('44556677', observed.account_id,
            observed.container_id, observed_claim.token, observed.sha256))
        finished = await repo.get(observed.request_id)
        assert (finished['state'], finished['media_id']) == ('published', '44556677')
        assert await repo.claim(observed.request_id) is None

        async def insert_split_evidence(claim, receipt):
            body = receipt.data()
            await admin.execute(
                'INSERT INTO sns_publish.results(id,request_id,send_id,plan_hash,outcome,media_publish_sent,result_hash,payload) '
                'VALUES($1,$2,$3,$4,$5,$6,$7,$8::jsonb)', uuid4(), claim.plan.request_id, claim.token,
                claim.plan.sha256, receipt.outcome, receipt.media_publish_sent, fingerprint(body), json.dumps(body),
            )

        # Recover terminal rows whose evidence was persisted separately from the request state.
        for expected, status, code, meta in (
            ('not_sent', 409, 'CONTAINER_NOT_READY', None),
            ('rejected', 424, 'PUBLISH_REJECTED', {'http_status': 400, 'code': -2, 'subcode': 2207020}),
        ):
            target = await prepared(1)
            await repo.save(target)
            claim = await repo.claim(target.request_id)
            await repo.record_result(claim, v1_error(claim, status, code, meta=meta))
            already_published = PublishReceipt(None, target.account_id, target.container_id, claim.token,
                                               target.sha256, outcome='already_published', media_publish_sent=False)
            await insert_split_evidence(claim, already_published)
            assert (await repo.get(target.request_id))['state'] == expected
            with patch.object(fake, 'lookup', AsyncMock(side_effect=TimeoutError)) as lookup:
                recovered = await service.reconcile(target.request_id)
                lookup.assert_not_awaited()
            assert (recovered['state'], recovered['media_id']) == ('published_id_unknown', None)
            assert recovered['send_token'] == claim.token and await repo.claim(target.request_id) is None

        split = await prepared(1)
        await repo.save(split)
        split_claim = await repo.claim(split.request_id)
        await repo.record_result(split_claim, v1_error(split_claim, 409, 'CONTAINER_NOT_READY'))
        await insert_split_evidence(split_claim, PublishReceipt(None, split.account_id, split.container_id,
            split_claim.token, split.sha256, outcome='already_published', media_publish_sent=False))
        late_success = PublishReceipt('55667788', split.account_id, split.container_id, split_claim.token, split.sha256)
        await insert_split_evidence(split_claim, late_success)
        old_lookups = len(fake.lookups)
        recovered_split = await service.reconcile(split.request_id)
        assert (recovered_split['state'], recovered_split['media_id']) == ('published', '55667788')
        assert len(fake.lookups) == old_lookups and await repo.claim(split.request_id) is None
        print('PASS: reverse-order terminal receipts, reconcile race, priority for known media ID, '
              'already-published recovery without lookup, and no new send', flush=True)

        # New request, same remote container, different approved source: still rejected.
        collision = replace(await prepared(1), container_id=plan.container_id)
        await rejects(service.prepare(collision), 'DUPLICATE_PUBLICATION')
        concurrent = await prepared(1)
        await service.prepare(concurrent)
        await asyncio.gather(service.send(concurrent.request_id), service.send(concurrent.request_id))
        assert len([v for v in fake.calls if v[0] == concurrent.request_id]) == 1
        fallback = await prepared(2)
        await service.prepare(fallback)
        assert fallback.single_image_fallback
        await service.send(fallback.request_id)

        lost = await prepared(1)
        await service.prepare(lost)
        fake.lose_reply = True
        await rejects(service.send(lost.request_id), 'PUBLICATION_RESULT_UNKNOWN')
        fake.lose_reply = False
        assert (await repo.get(lost.request_id))['state'] == 'unknown'
        await service.send(lost.request_id)
        assert len([v for v in fake.calls if v[0] == lost.request_id]) == 1
        assert (await service.reconcile(lost.request_id))['state'] == 'unknown'
        fake.status = 'PUBLISHED'
        observed = await service.reconcile(lost.request_id)
        assert observed['state'] == 'published_id_unknown' and observed['media_id'] is None
        assert fake.lookups[-1] == (lost.account_id, lost.container_id)
        await service.send(lost.request_id)
        assert len([v for v in fake.calls if v[0] == lost.request_id]) == 1

        crashed = await prepared(1)
        await service.prepare(crashed)
        claim = await repo.claim(crashed.request_id)  # Simulate process loss after intent commit.
        assert claim is not None
        await pool.close()
        pool = await asyncpg.create_pool(user='quokka_sns_publisher_login', min_size=0, max_size=3, **options)
        pools.append(pool)
        repo = PublicationRepository(pool)
        service = PublicationService(repo, fake, timeout_seconds=2,allowed_accounts=(ACCOUNT,))
        assert (await service.send(crashed.request_id))['state'] == 'sending'
        assert not [v for v in fake.calls if v[0] == crashed.request_id]
        assert (await service.reconcile(crashed.request_id))['state'] == 'published_id_unknown'
        print('PASS: concurrent sending once, single fallback, lost reply/restart never republishes, same-container lookup without invented media ID', flush=True)

        completion = await prepared(1)
        await service.prepare(completion)
        with patch.object(repo, '_complete_locked', AsyncMock(side_effect=PublicationError('SYNTHETIC_DB_LOSS'))):
            await rejects(service.send(completion.request_id), 'PUBLICATION_RESULT_UNKNOWN')
        assert (await repo.get(completion.request_id))['state'] == 'unknown'
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.results WHERE request_id=$1',completion.request_id)==0
        assert (await repo.get(completion.request_id))['media_id'] is None
        await service.send(completion.request_id)
        assert len([v for v in fake.calls if v[0] == completion.request_id]) == 1

        # Lost reply AFTER COMMIT cannot leave a split success: media_id/state and
        # evidence are visible together, and the followup send never calls Meta.
        committed=await prepared(1)
        await service.prepare(committed)
        real_record=repo.record_result
        async def lost_commit_reply(claim,receipt):
            await real_record(claim,receipt)
            raise PublicationError('SYNTHETIC_COMMIT_REPLY_LOST')
        with patch.object(repo,'record_result',side_effect=lost_commit_reply):
            await rejects(service.send(committed.request_id),'PUBLICATION_RESULT_UNKNOWN')
        recovered=await service.send(committed.request_id)
        assert (recovered['state'],recovered['media_id'])==('published','99887766')
        assert len([v for v in fake.calls if v[0]==committed.request_id])==1

        # Legacy split state: reconstruct only from bound, fingerprint-verified
        # stored success evidence. Reopen the pool to exercise actual restart.
        legacy=await prepared(1)
        await service.prepare(legacy)
        legacy_claim=await repo.claim(legacy.request_id)
        proof=PublishReceipt('11223344',legacy.account_id,legacy.container_id,legacy_claim.token,legacy.sha256)
        payload=proof.data()
        await admin.execute('INSERT INTO sns_publish.results(id,request_id,send_id,plan_hash,outcome,media_publish_sent,result_hash,payload) '
            "VALUES($1,$2,$3,$4,'published',true,$5,$6::jsonb)",uuid4(),legacy.request_id,legacy_claim.token,
            legacy.sha256,fingerprint(payload),json.dumps(payload))
        assert (await repo.get(legacy.request_id))['state']=='sending'
        await pool.close()
        pool=await asyncpg.create_pool(user='quokka_sns_publisher_login',min_size=0,max_size=3,**options)
        pools.append(pool);repo=PublicationRepository(pool)
        service=PublicationService(repo,fake,timeout_seconds=2,allowed_accounts=(ACCOUNT,))
        lookups_before=len(fake.lookups)
        recovered=await service.reconcile(legacy.request_id)
        assert (recovered['state'],recovered['media_id'])==('published','11223344')
        assert len(fake.lookups)==lookups_before
        assert not any(v[0]==legacy.request_id for v in fake.calls)
        await service.reconcile(legacy.request_id)
        await service.send(legacy.request_id)
        assert len(fake.lookups)==lookups_before and not any(v[0]==legacy.request_id for v in fake.calls)
        print('PASS: atomic success evidence/state rollback, lost COMMIT reply, restart recovers legacy media_id without send/lookup',flush=True)

        async def blocked(change, restore, reason):
            value = await prepared(1)
            await service.prepare(value)
            await change(value)
            before = len(fake.calls)
            result = await service.send(value.request_id)
            assert (result['state'], result['reason']) == ('blocked', reason), (result['state'], result['reason'])
            assert len(fake.calls) == before
            if restore:
                await restore(value)

        await blocked(lambda p: admin.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1',
                                              p.items[0].approval_id), None, 'APPROVAL_REVOKED')
        await blocked(lambda p: admin.execute('UPDATE public.store_memberships SET revoked_at=clock_timestamp() WHERE store_id=$1', store),
                      lambda p: admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1', store), 'NOT_AUTHORIZED')
        await blocked(lambda p: admin.execute("UPDATE public.menus SET price=6000 WHERE id=$1", menu),
                      lambda p: admin.execute("UPDATE public.menus SET price=5000 WHERE id=$1", menu), 'INPUT_CHANGED')
        await blocked(lambda p: admin.execute("UPDATE public.business_sessions SET status='cancelled' WHERE id=$1", session),
                      lambda p: admin.execute("UPDATE public.business_sessions SET status='confirmed' WHERE id=$1", session), 'INPUT_CHANGED')
        await blocked(lambda p: admin.execute('UPDATE public.business_sessions SET early_end_at=clock_timestamp()+interval \'1 minute\' WHERE id=$1', session),
                      lambda p: admin.execute('UPDATE public.business_sessions SET early_end_at=NULL WHERE id=$1', session), 'EXPIRED')
        async def supersede(p):
            await admin.execute('INSERT INTO sns_publish.approvals SELECT $2,account_id,store_id,job_id,2,sns_attempt,'
                'asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,clock_timestamp(),valid_until,NULL '
                'FROM sns_publish.approvals WHERE id=$1', p.items[0].approval_id, uuid4())
        await blocked(supersede, None, 'STALE_APPROVAL')
        expiring = replace(await prepared(1), expires_at=datetime.now(timezone.utc)+timedelta(seconds=1))
        await service.prepare(expiring)
        await asyncio.sleep(1.1)
        assert (await service.send(expiring.request_id))['reason'] == 'EXPIRED'
        print('PASS: approval/membership revocation, changed menu/session, early close, superseded revision, expiry block before network', flush=True)

        # A source edit that already holds a row lock must settle before claim;
        # claim must see the committed new price and never call the publisher.
        racing = await prepared(1)
        await service.prepare(racing)
        observer = await asyncpg.connect(user='postgres', **options)
        pending = None
        try:
            async with admin.transaction():
                await admin.execute('UPDATE public.menus SET price=6000 WHERE id=$1', menu)
                pending = asyncio.create_task(service.send(racing.request_id))
                async with asyncio.timeout(3):
                    while not await observer.fetchval("SELECT EXISTS(SELECT 1 FROM pg_stat_activity "
                            "WHERE usename='quokka_sns_publisher_login' AND wait_event_type='Lock' "
                            "AND query LIKE '%sns_publish.lock_sources%')"):
                        await asyncio.sleep(.01)
                assert not pending.done()
            result = await pending
            assert (result['state'], result['reason']) == ('blocked', 'INPUT_CHANGED')
            assert not any(v[0] == racing.request_id for v in fake.calls)
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            await observer.close()
            await admin.execute('UPDATE public.menus SET price=5000 WHERE id=$1', menu)
        print('PASS: concurrent source edit serializes before sending commit and blocks stale publication', flush=True)

        async with pool.acquire() as c:
            async with c.transaction():
                await c.execute('SET TRANSACTION READ WRITE')
                await audit_publisher(c)
                await owner_checks.denied(c, 'UPDATE sns_publish.requests SET plan=\'{}\' WHERE id=$1', plan.request_id)
                await owner_checks.denied(c, 'UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', plan.items[0].approval_id)
                await owner_checks.denied(c, 'DELETE FROM sns_publish.requests WHERE id=$1', plan.request_id)
                await owner_checks.denied(c, 'SET ROLE quokka_owner_api_login')
                for ids in (None, [], [plan.items[0].approval_id]*2):
                    await owner_checks.denied(c, 'SELECT sns_publish.lock_sources($1::uuid[])', ids,
                                              error_type=asyncpg.RaiseError)
        await admin.execute('GRANT INSERT(id) ON sns_publish.approvals TO quokka_sns_publisher')
        await rejects(repo.get(plan.request_id), 'PUBLICATION_DATABASE_UNAVAILABLE')
        await admin.execute('REVOKE INSERT(id) ON sns_publish.approvals FROM quokka_sns_publisher')
        for role in ('quokka_owner_api_login', 'quokka_public_reader', 'anon', 'authenticated', 'service_role'):
            async with admin.transaction():
                await admin.execute('SET LOCAL ROLE '+role)
                await owner_checks.denied(admin, 'SELECT plan FROM sns_publish.requests')
                await owner_checks.denied(admin, 'SELECT prepare_call_id FROM sns_publish.preparation_calls')
        # Existing exact owner/read/worker capability audits must remain valid.
        async with owner_pool.acquire() as c:
            async with c.transaction(readonly=True):
                await owner_checks.audit_owner_connection(c)
        assert await admin.fetchval('SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class c '
            "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sns_publish' AND c.relkind='r'")
        print('PASS: restricted role/TLS/RLS, owner/public isolation, no self-approval or immutable edits, privilege drift fails closed, existing owner grants unchanged', flush=True)
    finally:
        for pool in pools:
            await pool.close()
        await admin.close()


if __name__ == '__main__':
    launcher.run_database_checks = run
    raise SystemExit(launcher.main())
