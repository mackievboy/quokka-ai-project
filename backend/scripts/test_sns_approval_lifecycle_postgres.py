"""Fresh localhost TLS; actual approver/publisher logins, synthetic grants only."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import ssl
from uuid import UUID, uuid4

import asyncpg

import test_sns_approval_foundation_postgres as foundation
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.sns_approvals import ApprovalConflict, ApprovalLifecycle, audit_approver
from app.services.sns_locking import lock_publication_account
from app.services.sns_preparation import PreparationRepository, PreparationReply, PreparationSpec
from app.services.sns_publication import PreparedPublication, PublicationItem, fingerprint
from app.services.sns_publication_sql import PublicationRepository, audit_publisher

ACCOUNT = '17840000000000003'
MIGRATION = '202612170006_sns_approval_lifecycle_candidate.sql'


async def run(port, password, certificate):
    await foundation.run(port, password, certificate)
    previous = foundation.previous
    checks = previous.owner_checks
    options = dict(host='127.0.0.1', port=port, database='postgres', password=password,
                   ssl=ssl.create_default_context(cafile=str(certificate)))
    admin = await asyncpg.connect(user='postgres', **options)
    observer = await asyncpg.connect(user='postgres', **options)
    pools, tasks = [], []
    try:
        migration = (previous.launcher.ROOT/'supabase/migrations'/MIGRATION).read_text(encoding='utf-8')
        history = await admin.fetchval("SELECT jsonb_agg(to_jsonb(a) ORDER BY id)::text FROM sns_publish.approvals a")
        try:
            await admin.execute(migration.replace('COMMIT;', 'SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Expected atomic migration rollback')
        assert await admin.fetchval("SELECT to_regclass('sns_publish.approval_endings')") is None
        await admin.execute(migration)
        assert history == await admin.fetchval("SELECT jsonb_agg(to_jsonb(a) ORDER BY id)::text FROM sns_publish.approvals a")
        publisher_pool = await asyncpg.create_pool(user='quokka_sns_publisher_login', min_size=0, max_size=3, **options)
        approver_pool = await asyncpg.create_pool(user='quokka_sns_approver_login', min_size=0, max_size=1, **options)
        owners = await asyncpg.create_pool(user='quokka_owner_api_login', min_size=0, max_size=1, **options)
        pools.extend((publisher_pool, approver_pool, owners))
        publications = PublicationRepository(publisher_pool)
        lifecycle = ApprovalLifecycle(approver_pool, ACCOUNT)
        async with publications.transaction() as c:
            await audit_publisher(c)
            await checks.denied(c, 'SELECT sns_publish.get_owner_approval($1,$2,$3,$4)', ACCOUNT, uuid4(), uuid4(), uuid4())
        async with lifecycle.transaction(checks.A, write=True) as c:
            await audit_approver(c, write=True)
            for sql in ('SELECT * FROM sns_publish.approvals', 'SELECT * FROM sns_publish.approval_endings',
                        'INSERT INTO sns_publish.approvals(id) VALUES(gen_random_uuid())',
                        'UPDATE sns_publish.approvals SET revoked_at=clock_timestamp()',
                        'DELETE FROM sns_publish.approval_endings', 'SET ROLE quokka_sns_publisher',
                        'SELECT sns_publish.approval_lifecycle_view(NULL::sns_publish.approvals)'):
                await checks.denied(c, sql)
        print('PASS: atomic migration/history preservation; unchanged publisher audit; approver only has two scoped functions', flush=True)

        store, menu, session = uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'Synthetic lifecycle','fixture-food')", store)
        await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2),($1,$3)', store, checks.A, checks.B)
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Synthetic meal',5000,true)", menu, store)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) VALUES($1,$2,$3,$4,'confirmed','Synthetic square')", session, store, now-timedelta(minutes=1), now+timedelta(hours=2))
        owner = OwnerRepository(OwnerDatabase(owners))
        values = JobCreate(menu_ids=[str(menu)], featured_menu_id=str(menu), session_id=str(session))

        async def source(*, expired=False):
            job, _ = await owner.submit(checks.A, store, 'lifecycle-'+str(uuid4()), values)
            job_id = UUID(job.id)
            snapshot = json.loads(await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1', job_id))
            item = PublicationItem(uuid4(), store, job_id, 1, 1, uuid4(), 'a'*64, 'b'*64, fingerprint(snapshot))
            approved = now-timedelta(minutes=10) if expired else now
            valid = now-timedelta(minutes=1) if expired else now+timedelta(hours=1)
            await admin.execute('INSERT INTO sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,approved_at,valid_until) VALUES($1,$2,$3,$4,1,1,$5,$6,$7,$8,$9,$10,$11)', item.approval_id, ACCOUNT, store, job_id, item.asset_id, item.asset_sha256, item.source_png_sha256, item.input_snapshot_sha256, checks.A, approved, valid)
            return item

        async def future_source():
            item = await source()
            # A synthetic future grant is not usable before its approval time.
            # Create a separate immutable row without updating the original.
            new = uuid4()
            await admin.execute('INSERT INTO sns_publish.approvals SELECT $2,account_id,store_id,job_id,revision,sns_attempt+1,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,clock_timestamp()+interval \'10 minutes\',clock_timestamp()+interval \'1 hour\',NULL FROM sns_publish.approvals WHERE id=$1', item.approval_id, new)
            return item, new

        async def copy(item):
            new = uuid4()
            await admin.execute('INSERT INTO sns_publish.approvals SELECT $2,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,clock_timestamp(),clock_timestamp()+interval \'1 hour\',NULL FROM sns_publish.approvals WHERE id=$1', item.approval_id, new)
            return new

        async def get(item, actor=checks.A):
            return await lifecycle.get(actor, store, item.job_id, item.approval_id)

        async def revoke(item, actor=checks.A):
            return await lifecycle.revoke(actor, store, item.job_id, item.approval_id)

        async def conflict(operation, code, state=None):
            try:
                await operation
            except ApprovalConflict as error:
                assert error.code == code, (error.code, code)
                if state:
                    assert error.approval['publication_state'] == state
                return
            raise AssertionError('Expected fail-closed approval conflict')

        def plan(item):
            return PreparedPublication(uuid4(), ACCOUNT, str(uuid4().int)[:32], 'Synthetic caption',
                                       (item,), (0,), (), now+timedelta(minutes=5))

        item = await source()
        initial = await get(item)
        assert initial['approval_state'] == 'active' and initial['revoke_allowed'] and not initial['prepare_started']
        for actor in (checks.B, checks.C):
            await previous.rejects(get(item, actor), 'NOT_AUTHORIZED')
            await previous.rejects(revoke(item, actor), 'NOT_AUTHORIZED')
        for account, parent, job in (('1', store, item.job_id), (ACCOUNT, uuid4(), item.job_id), (ACCOUNT, store, uuid4())):
            await previous.rejects(ApprovalLifecycle(approver_pool, account).get(checks.A, parent, job, item.approval_id), 'NOT_AUTHORIZED')
        async with approver_pool.acquire() as c:
            assert not await c.fetchval("SELECT NULLIF(current_setting('quokka.user_id',true),'')")
            async with c.transaction():
                await checks.denied(c, 'SELECT sns_publish.get_owner_approval($1,$2,$3,$4)', ACCOUNT, store, item.job_id, item.approval_id)
        print('PASS: issuer-only access/revocation even for another active manager; account/store/job binding and context cleanup', flush=True)

        future, future_id = await future_source()
        await previous.rejects(lifecycle.get(checks.A, store, future.job_id, future_id), 'NOT_AUTHORIZED')
        await previous.rejects(lifecycle.revoke(checks.A, store, future.job_id, future_id), 'NOT_AUTHORIZED')

        ended = await revoke(item)
        assert ended['approval_state'] == 'revoked' and ended['ended_at'] and not ended['revoke_allowed']
        assert await revoke(item) == ended
        await copy(item)
        assert await get(item) == ended  # Explicit old approval still has its immutable history.
        async with admin.transaction():
            for sql in ("UPDATE sns_publish.approval_endings SET kind='expired'", 'DELETE FROM sns_publish.approval_endings'):
                try:
                    async with admin.transaction():
                        await admin.execute(sql)
                except asyncpg.PostgresError as error:
                    assert error.message == 'SNS_RECORD_IMMUTABLE'
                else:
                    raise AssertionError('Ending history was changed')
        expired = await source(expired=True)
        assert (await get(expired))['approval_state'] == 'expired'
        assert await admin.fetchval('SELECT revoked_at FROM sns_publish.approvals WHERE id=$1', expired.approval_id) is None
        await conflict(revoke(expired), 'APPROVAL_EXPIRED')
        closed = await lifecycle.expire(checks.A, store, expired.job_id, expired.approval_id)
        assert closed['approval_state'] == 'expired' and closed['ended_at']
        assert await lifecycle.expire(checks.A, store, expired.job_id, expired.approval_id) == closed
        await copy(expired)
        active = await source()
        await conflict(lifecycle.expire(checks.A, store, active.job_id, active.approval_id), 'APPROVAL_NOT_EXPIRED')
        print('PASS: pre-prepare revoke/expiry retain separate append-only endings and allow same-attempt replacement; GET is read-only', flush=True)

        preparations = PreparationRepository(publications)
        item = await source()
        spec = PreparationSpec(uuid4(), ACCOUNT, (item,), 'c'*64, now+timedelta(hours=1))
        lease = await preparations.begin(spec)
        await conflict(revoke(item), 'PREPARATION_IN_PROGRESS', 'preparing')
        await preparations.uncertain(lease)
        await conflict(revoke(item), 'APPROVAL_REVOKE_UNKNOWN', 'unknown')
        assert (await get(item))['prepare_started']
        try:
            await copy(item)
        except asyncpg.PostgresError as error:
            assert error.message == 'SNS_REAPPROVAL_AFTER_PREPARE'
        else:
            raise AssertionError('Uncertain prepare reopened approval')

        item = await source()
        spec = PreparationSpec(uuid4(), ACCOUNT, (item,), 'c'*64, now+timedelta(hours=1))
        lease = await preparations.begin(spec)
        await preparations.finish(lease, PreparationReply(spec.request_id, lease.attempt, lease.token, 'permanent', error_code='PRECHECK_FAILED'))
        assert (await get(item))['publication_state'] == 'failed'
        await revoke(item)  # Stops permission; never authorizes a retry or replacement.
        try:
            await copy(item)
        except asyncpg.PostgresError as error:
            assert error.message == 'SNS_REAPPROVAL_AFTER_PREPARE'
        else:
            raise AssertionError('Precheck failure reopened approval')
        print('PASS: running/unknown prepare fail closed; failed precheck can end consent but cannot reapprove or retry', flush=True)

        for state in ('sending', 'unknown', 'published_id_unknown', 'published'):
            item = await source()
            publication = plan(item)
            await publications.save(publication)
            claim = await publications.claim(publication.request_id)
            assert claim
            if state == 'unknown':
                await publications.uncertain(claim)
            elif state == 'published':
                await publications.complete(claim, '99887766')
            elif state == 'published_id_unknown':
                await admin.execute("UPDATE sns_publish.requests SET state='published_id_unknown' WHERE id=$1", publication.request_id)
            await conflict(revoke(item), 'APPROVAL_REVOKE_'+state.upper(), state)
            assert await admin.fetchval('SELECT revoked_at FROM sns_publish.approvals WHERE id=$1', item.approval_id) is None
        print('PASS: sending/unknown/published_id_unknown/published deny revocation with state-specific codes and preserve facts', flush=True)

        # No request row exists: the real approver wins before prepare admission.
        item = await source()
        request = PreparationSpec(uuid4(), ACCOUNT, (item,), 'c'*64, now+timedelta(hours=1))
        async with lifecycle.transaction(checks.A, write=True) as c:
            await c.fetchval('SELECT sns_publish.end_owner_approval($1,$2,$3,$4,$5)', ACCOUNT, store, item.job_id, item.approval_id, 'revoked')
            tracked = foundation.TrackedRepository(publisher_pool)
            task = asyncio.create_task(PreparationRepository(tracked).begin(request))
            tasks.append(task)
            await asyncio.wait_for(tracked.connected.wait(), 3)
            await foundation.waiting(observer, tracked.connection_pid)
        await previous.rejects(task, 'APPROVAL_REVOKED')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.preparations WHERE request_id=$1)', request.request_id)

        # Prepare admission wins; the real approver must observe its committed intent.
        item = await source()
        request = PreparationSpec(uuid4(), ACCOUNT, (item,), 'c'*64, now+timedelta(hours=1))
        tracked = foundation.TrackedRepository(publisher_pool)
        tracked.pause_preparation = True
        preparing = asyncio.create_task(PreparationRepository(tracked).begin(request))
        tasks.append(preparing)
        try:
            await asyncio.wait_for(tracked.inserted.wait(), 3)
            async with approver_pool.acquire() as c:
                approver_pid = await c.fetchval('SELECT pg_backend_pid()')
            revoking = asyncio.create_task(revoke(item))
            tasks.append(revoking)
            await foundation.waiting(observer, approver_pid)
        finally:
            tracked.release.set()
        await preparing
        await conflict(revoking, 'PREPARATION_IN_PROGRESS', 'preparing')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.approval_endings WHERE approval_id=$1)', item.approval_id)
        print('PASS: real approver versus prepare with no request row in both orders; no uncommitted intent is bypassed', flush=True)

        # Both the closure and its event must roll back after an interrupted transaction.
        item = await source()
        try:
            async with lifecycle.transaction(checks.A, write=True) as c:
                await c.fetchval('SELECT sns_publish.end_owner_approval($1,$2,$3,$4,$5)', ACCOUNT, store, item.job_id, item.approval_id, 'revoked')
                raise RuntimeError('Synthetic interruption')
        except Exception as error:
            assert getattr(error, 'code', None) == 'APPROVAL_DATABASE_UNAVAILABLE'
        else:
            raise AssertionError('Expected interrupted transaction')
        assert (await get(item))['approval_state'] == 'active'
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.approval_endings WHERE approval_id=$1)', item.approval_id)
        print('PASS: interrupted approver transaction rolls back closure and event together', flush=True)

        # A caller disconnect or bounded DB deadline cannot leave a late revocation.
        for cancel in (True, False):
            item = await source()
            bounded = ApprovalLifecycle(approver_pool, ACCOUNT, timeout=1)
            async with approver_pool.acquire() as c:
                approver_pid = await c.fetchval('SELECT pg_backend_pid()')
            async with admin.transaction():
                await lock_publication_account(admin, ACCOUNT)
                task = asyncio.create_task(bounded.revoke(checks.A, store, item.job_id, item.approval_id))
                tasks.append(task)
                await foundation.waiting(observer, approver_pid)
                if cancel:
                    task.cancel()
                    outcome = await asyncio.gather(task, return_exceptions=True)
                    assert isinstance(outcome[0], asyncio.CancelledError)
                else:
                    await previous.rejects(task, 'APPROVAL_DATABASE_UNAVAILABLE')
            assert (await get(item))['approval_state'] == 'active'
            assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.approval_endings WHERE approval_id=$1)', item.approval_id)
            async with approver_pool.acquire() as c:
                assert not await c.fetchval("SELECT NULLIF(current_setting('quokka.user_id',true),'')")
        print('PASS: caller cancellation/timeout preserve the original grant, roll back atomically and clear actor context', flush=True)

        # Actual approver revocation wins before publisher claim; no reverse row lock.
        item = await source()
        publication = plan(item)
        await publications.save(publication)
        async with lifecycle.transaction(checks.A, write=True) as c:
            await c.fetchval('SELECT sns_publish.end_owner_approval($1,$2,$3,$4,$5)', ACCOUNT, store, item.job_id, item.approval_id, 'revoked')
            tracked = foundation.TrackedRepository(publisher_pool)
            task = asyncio.create_task(tracked.claim(publication.request_id))
            tasks.append(task)
            await asyncio.wait_for(tracked.connected.wait(), 3)
            await foundation.waiting(observer, tracked.connection_pid)
            assert await c.fetchval("SELECT NULLIF(current_setting('quokka.user_id',true),'')") == str(checks.A)
        assert await task is None
        assert (await publications.get(publication.request_id))['reason'] == 'APPROVAL_REVOKED'

        # A committed sending intent must win; a waiting revoke cannot undo it.
        item = await source()
        publication = plan(item)
        await publications.save(publication)
        async with approver_pool.acquire() as held:
            # Reserve this one-connection pool's PID before returning it.
            approver_pid = await held.fetchval('SELECT pg_backend_pid()')
        async with publications.transaction() as c:
            await lock_publication_account(c, ACCOUNT)
            token = uuid4()
            await c.execute("UPDATE sns_publish.requests SET state='sending',send_token=$2 WHERE id=$1", publication.request_id, token)
            task = asyncio.create_task(revoke(item))
            tasks.append(task)
            await foundation.waiting(observer, approver_pid)
        await conflict(task, 'APPROVAL_REVOKE_SENDING', 'sending')
        print('PASS: real approver revoke versus publisher claim in both orders has no deadlock, double-send or lost history', flush=True)

        await previous.rejects(ApprovalLifecycle(publisher_pool, ACCOUNT).get(checks.A, store, item.job_id, item.approval_id), 'APPROVAL_DATABASE_UNAVAILABLE')
        await previous.rejects(get(item, None), 'NOT_AUTHORIZED')

        # Runtime audit refuses privilege drift, even if RLS would hide all rows.
        try:
            await admin.execute('GRANT SELECT(id) ON sns_publish.approvals TO quokka_sns_approver')
            await previous.rejects(get(item), 'APPROVAL_DATABASE_UNAVAILABLE')
        finally:
            await admin.execute('REVOKE SELECT(id) ON sns_publish.approvals FROM quokka_sns_approver')
        await admin.execute('UPDATE public.store_memberships SET revoked_at=clock_timestamp() WHERE store_id=$1 AND user_id=$2', store, checks.A)
        await previous.rejects(get(item), 'NOT_AUTHORIZED')
        await previous.rejects(revoke(item), 'NOT_AUTHORIZED')
        print('PASS: privilege drift and revoked membership fail closed without leaking historical status', flush=True)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for pool in pools:
            await pool.close()
        await observer.close()
        await admin.close()


if __name__ == '__main__':
    foundation.previous.launcher.run_database_checks = run
    raise SystemExit(foundation.previous.launcher.main())
