"""Fresh localhost TLS only; synthetic history/races, no HTTP or live publisher."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import ssl
from uuid import UUID, uuid4
from types import SimpleNamespace

import asyncpg

import test_sns_publication_postgres as previous
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.sns_locking import lock_publication_account
from app.services.sns_preparation import PreparationRepository, PreparationSpec, PreparationReply
from app.services.sns_publication import PreparedPublication, PublicationItem, fingerprint
from app.services.sns_publication_sql import PublicationRepository, audit_publisher
from app.services.sns_owner import owner_source


ACCOUNT = '17840000000000002'
MIGRATION = '202612170005_sns_approval_foundation.sql'


async def waiting(observer, pid):
    """Wait for PostgreSQL to prove blocking, not a scheduler-dependent sleep."""
    async with asyncio.timeout(3):
        while not await observer.fetchval('SELECT cardinality(pg_blocking_pids($1))>0', pid):
            await asyncio.sleep(.01)


class TrackedRepository(PublicationRepository):
    def __init__(self, pool):
        super().__init__(pool)
        self.connection_pid = None
        self.connected = asyncio.Event()
        self.inserted = asyncio.Event()
        self.release = asyncio.Event()
        self.pause_preparation = False

    @asynccontextmanager
    async def transaction(self):
        async with super().transaction() as connection:
            self.connection_pid = await connection.fetchval('SELECT pg_backend_pid()')
            self.connected.set()
            if not self.pause_preparation:
                yield connection
                return
            owner = self

            class Connection:
                def __getattr__(self, name):
                    return getattr(connection, name)

                async def execute(self, sql, *args):
                    result = await connection.execute(sql, *args)
                    if sql.startswith('INSERT INTO sns_publish.preparations('):
                        owner.inserted.set()
                        await owner.release.wait()
                    return result

            yield Connection()


async def run(port, password, certificate):
    await previous.run(port, password, certificate)
    options = dict(host='127.0.0.1', port=port, database='postgres', password=password,
                   ssl=ssl.create_default_context(cafile=str(certificate)))
    admin = await asyncpg.connect(user='postgres', **options)
    observer = await asyncpg.connect(user='postgres', **options)
    revoker = await asyncpg.connect(user='postgres', **options)
    pools, connections, tasks = [], [], []
    tracked = None
    try:
        history_sql = 'SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY id),\'[]\'::jsonb)::text FROM sns_publish.approvals a'
        history = await admin.fetchval(history_sql)
        index_sql = "SELECT indexdef FROM pg_indexes WHERE schemaname='sns_publish' AND indexname='sns_once_per_approved_source'"
        once_index = await admin.fetchval(index_sql)
        migration = (previous.launcher.ROOT/'supabase/migrations'/MIGRATION).read_text(encoding='utf-8')
        try:
            await admin.execute(migration.replace('COMMIT;', 'SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('Migration rollback was not exercised')
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_sns_approver')")
        assert await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='sns_publish.approvals'::regclass AND conname='approvals_account_id_job_id_revision_sns_attempt_key')")
        assert await admin.fetchval(history_sql) == history
        await admin.execute(migration)
        assert await admin.fetchval(history_sql) == history
        assert await admin.fetchval(index_sql) == once_index
        assert await admin.fetchval("SELECT pg_get_expr(indpred,indrelid) FROM pg_index WHERE indexrelid='sns_publish.sns_approval_one_unrevoked'::regclass") == '(revoked_at IS NULL)'
        print('PASS: migration failure rollback, unchanged approval history/FK identity and once-per-source index', flush=True)

        pool = await asyncpg.create_pool(user='quokka_sns_publisher_login', min_size=0, max_size=4, **options)
        owners = await asyncpg.create_pool(user='quokka_owner_api_login', min_size=0, max_size=1, **options)
        pools.extend((pool, owners))
        repo = PublicationRepository(pool)
        async with repo.transaction() as connection:
            await audit_publisher(connection)
            await previous.owner_checks.denied(connection, 'UPDATE sns_publish.approvals SET revoked_at=clock_timestamp()')
            await previous.owner_checks.denied(connection, 'SET ROLE quokka_sns_approver')
        await admin.execute("ALTER ROLE quokka_sns_approver_login PASSWORD '"+password+"'")
        approver = await asyncpg.connect(user='quokka_sns_approver_login', **options)
        connections.append(approver)
        assert await approver.fetchval('SHOW default_transaction_read_only') == 'on'
        assert not await admin.fetchval("SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication FROM pg_roles WHERE rolname='quokka_sns_approver_login'")
        async with approver.transaction():
            await approver.execute('SET TRANSACTION READ WRITE')
            for sql in ('SELECT id FROM sns_publish.approvals',
                        'INSERT INTO sns_publish.approvals(id) VALUES(gen_random_uuid())',
                        'UPDATE sns_publish.approvals SET revoked_at=clock_timestamp()',
                        'DELETE FROM sns_publish.approvals',
                        'SELECT sns_publish.approval_insert_guard()',
                        'SELECT sns_publish.lock_prepare_account()',
                        'SET ROLE quokka_sns_publisher'):
                await previous.owner_checks.denied(approver, sql)
        print('PASS: unchanged publisher exact audit; separate approver has no table writes, reads, publisher membership or privileged attributes', flush=True)

        store, menu, session = uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'Synthetic approval safety','fixture-food')", store)
        await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)', store, previous.owner_checks.A)
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Synthetic meal',5000,true)", menu, store)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) VALUES($1,$2,$3,$4,'confirmed','Synthetic square')", session, store, now-timedelta(minutes=1), now+timedelta(hours=2))
        owner = OwnerRepository(OwnerDatabase(owners))
        values = JobCreate(menu_ids=[str(menu)], featured_menu_id=str(menu), session_id=str(session))

        async def source(*, expired=False):
            job, _ = await owner.submit(previous.owner_checks.A, store, 'sns-safety-'+str(uuid4()), values)
            job_id = UUID(job.id)
            snapshot = json.loads(await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1', job_id))
            item = PublicationItem(uuid4(), store, job_id, 1, 1, uuid4(), 'a'*64, 'b'*64, fingerprint(snapshot))
            approved_at = now-timedelta(minutes=10) if expired else now
            valid_until = now-timedelta(minutes=1) if expired else now+timedelta(hours=1)
            await admin.execute('INSERT INTO sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,approved_at,valid_until) VALUES($1,$2,$3,$4,1,1,$5,$6,$7,$8,$9,$10,$11)',
                item.approval_id, ACCOUNT, store, job_id, item.asset_id, item.asset_sha256,
                item.source_png_sha256, item.input_snapshot_sha256, previous.owner_checks.A, approved_at, valid_until)
            return item

        def plan(item):
            return PreparedPublication(uuid4(), ACCOUNT, str(uuid4().int)[:32], 'Synthetic approved caption',
                (item,), (0,), (), now+timedelta(minutes=5))

        def spec(item):
            return PreparationSpec(uuid4(), ACCOUNT, (item,), 'c'*64, now+timedelta(hours=1))

        async def copy_approval(item, *, connection=None, revision=None, attempt=None):
            connection = connection if connection is not None else admin
            new = replace(item, approval_id=uuid4(),
                revision=item.revision if revision is None else revision,
                sns_attempt=item.sns_attempt if attempt is None else attempt)
            await connection.execute("INSERT INTO sns_publish.approvals SELECT $2,account_id,store_id,job_id,$3,$4,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,clock_timestamp(),GREATEST(valid_until,clock_timestamp()+interval '1 hour'),NULL FROM sns_publish.approvals WHERE id=$1", item.approval_id, new.approval_id, new.revision, new.sns_attempt)
            return new

        async def blocked_registration(operation):
            try:
                await operation
            except asyncpg.PostgresError as error:
                assert (error.sqlstate, error.message) == ('55000', 'SNS_REAPPROVAL_AFTER_PREPARE')
            else:
                raise AssertionError('A started revision accepted another approval')

        async def rotate_approval(item, connection):
            # Administrative fixture for a single atomic replacement attempt.
            # Production issuer/revoker permissions and HTTP API remain closed.
            async with connection.transaction():
                await lock_publication_account(connection, ACCOUNT)
                await connection.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', item.approval_id)
                return await copy_approval(item, connection=connection)

        item = await source()
        retained = await admin.fetchval('SELECT to_jsonb(a)::text FROM sns_publish.approvals a WHERE id=$1', item.approval_id)
        try:
            await copy_approval(item)
        except asyncpg.UniqueViolationError:
            pass
        else:
            raise AssertionError('Two unrevoked approvals were accepted')
        await admin.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', item.approval_id)
        frozen = await admin.fetchval('SELECT to_jsonb(a)::text FROM sns_publish.approvals a WHERE id=$1', item.approval_id)
        active = await copy_approval(item)  # Administrative fixture only; no issuance API is exposed.
        assert await admin.fetchval('SELECT to_jsonb(a)::text FROM sns_publish.approvals a WHERE id=$1', item.approval_id) == frozen
        assert json.loads(retained)['revoked_at'] is None and json.loads(frozen)['revoked_at'] is not None
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.approvals WHERE account_id=$1 AND job_id=$2', ACCOUNT, item.job_id) == 2

        class Results:
            async def owner_status(self, actor, store_id, job_id, *, include_assets):
                assert (actor, store_id, job_id, include_assets) == (previous.owner_checks.A, store, item.job_id, True)
                return dict(state='stored', confirmed_revision=1, current_revision=1,publish_eligible=True,
                    confirmed_result=dict(revision=1, instagram_caption='Synthetic confirmed caption', hashtags=[]),
                    assets=dict(sns_final=SimpleNamespace(content_type='image/png', sha256=item.source_png_sha256)),
                    channels=[dict(channel='sns', state='stored', attempt=1)])

        loaded = await owner_source(Results(), repo, ACCOUNT)(previous.owner_checks.A, store, item.job_id)
        assert loaded.spec.items[0].approval_id == active.approval_id
        print('PASS: owner loader selects the active approval when revoked history has the same SNS attempt', flush=True)

        expired = await source(expired=True)
        expired_before = await admin.fetchval('SELECT to_jsonb(a)::text FROM sns_publish.approvals a WHERE id=$1', expired.approval_id)
        await previous.rejects(repo.save(plan(expired)), 'EXPIRED')
        try:
            await copy_approval(expired)
        except asyncpg.UniqueViolationError:
            pass
        else:
            raise AssertionError('Expired unrevoked approval was silently replaced')
        assert await admin.fetchval('SELECT to_jsonb(a)::text FROM sns_publish.approvals a WHERE id=$1', expired.approval_id) == expired_before
        print('PASS: append-only revoked history, one unrevoked approval; expired NULL revocation stays unchanged and fails closed', flush=True)

        once = await source()
        first = plan(once)
        await repo.save(first)
        await previous.rejects(repo.save(plan(once)), 'DUPLICATE_PUBLICATION')
        await admin.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', once.approval_id)
        await blocked_registration(copy_approval(once))
        await copy_approval(once, attempt=2)
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.items WHERE account_id=$1 AND job_id=$2 AND included_order IS NOT NULL', ACCOUNT, once.job_id) == 1
        print('PASS: once-per-source uniqueness preserved; legacy prepared request blocks the same SNS attempt', flush=True)

        preparations = PreparationRepository(repo)
        for outcome in ('running', 'retryable', 'permanent', 'unknown', 'prepared'):
            item = await source()
            request = spec(item)
            lease = await preparations.begin(request)
            if outcome == 'unknown':
                await preparations.uncertain(lease)
            elif outcome != 'running':
                prepared = replace(plan(item), request_id=request.request_id) if outcome == 'prepared' else None
                reply = PreparationReply(request.request_id, lease.attempt, lease.token,
                    outcome, prepared, None if prepared else 'INPUT_REJECTED')
                assert await preparations.finish(lease, reply)
            # Revocation and a fresh UUID must never reopen the started attempt.
            await admin.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', item.approval_id)
            snapshot = await admin.fetchval('SELECT to_jsonb(a)::text FROM sns_publish.approvals a WHERE id=$1', item.approval_id)
            await blocked_registration(copy_approval(item))
            await copy_approval(item, attempt=2)
            assert await admin.fetchval('SELECT to_jsonb(a)::text FROM sns_publish.approvals a WHERE id=$1', item.approval_id) == snapshot
            assert await admin.fetchval('SELECT count(*) FROM sns_publish.approvals WHERE account_id=$1 AND job_id=$2 AND sns_attempt=1', ACCOUNT, item.job_id) == 1
            assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.requests WHERE id=$1)', request.request_id)
        print('PASS: every prepare outcome blocks replacement UUID for its SNS attempt; another attempt is a separate scope', flush=True)

        # The guard is revision-scoped; a genuinely new revision uses a new identity.
        await copy_approval(item, revision=item.revision+1)
        print('PASS: cutoff does not rewrite history or prohibit a different revision', flush=True)

        # A preparation INSERT that rolls back did not establish the cutoff.
        item = await source()
        request = spec(item)
        tracked = TrackedRepository(pool)
        tracked.pause_preparation = True
        task = asyncio.create_task(PreparationRepository(tracked).begin(request))
        tasks.append(task)
        await asyncio.wait_for(tracked.inserted.wait(), 3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.preparations WHERE request_id=$1)', request.request_id)
        await copy_approval(item, attempt=2)
        print('PASS: rolled-back prepare leaves no cutoff; no request or response is fabricated', flush=True)

        # Preparation owns the account lock before COMMIT. A concurrent new
        # approval waits and must see the committed history after it wakes.
        item = await source()
        request = spec(item)
        tracked = TrackedRepository(pool)
        tracked.pause_preparation = True
        task = asyncio.create_task(PreparationRepository(tracked).begin(request))
        tasks.append(task)
        await asyncio.wait_for(tracked.inserted.wait(), 3)
        registration_pid = await revoker.fetchval('SELECT pg_backend_pid()')
        registering = asyncio.create_task(rotate_approval(item, revoker))
        tasks.append(registering)
        await waiting(observer, registration_pid)
        tracked.release.set()
        await task
        await blocked_registration(registering)
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.approvals WHERE account_id=$1 AND job_id=$2', ACCOUNT, item.job_id) == 1
        assert await admin.fetchval('SELECT revoked_at FROM sns_publish.approvals WHERE id=$1', item.approval_id) is None
        print('PASS: prepare-first concurrent approval waits, then rejects from durable history', flush=True)

        # If a new approval wins first, the old source cannot begin preparation.
        item = await source()
        request = spec(item)
        tracked = TrackedRepository(pool)
        async with admin.transaction():
            await rotate_approval(item, admin)
            task = asyncio.create_task(PreparationRepository(tracked).begin(request))
            tasks.append(task)
            await asyncio.wait_for(tracked.connected.wait(), 3)
            await waiting(observer, tracked.connection_pid)
        await previous.rejects(task, 'APPROVAL_REVOKED')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.preparations WHERE request_id=$1)', request.request_id)
        print('PASS: approval-first race rejects stale preparation before any lease or external call', flush=True)

        # A real restricted publisher INSERT deliberately skips the Python helper.
        item = await source()
        request = spec(item)
        direct_pid = asyncio.get_running_loop().create_future()

        async def direct_prepare_insert():
            async with pool.acquire() as connection:
                async with connection.transaction():
                    await connection.execute('SET TRANSACTION READ WRITE')
                    await audit_publisher(connection)
                    direct_pid.set_result(await connection.fetchval('SELECT pg_backend_pid()'))
                    current = datetime.now(timezone.utc)
                    await connection.execute('INSERT INTO sns_publish.preparations(request_id,attempt,token,account_id,input_hash,input_data,deadline_at,timeout_at,lease_until) VALUES($1,1,$2,$3,$4,$5::jsonb,$6,$7,$8)',
                        request.request_id, uuid4(), ACCOUNT, request.sha256, json.dumps(request.data()),
                        current+timedelta(seconds=960), current+timedelta(seconds=1020), current+timedelta(seconds=1200))

        async with admin.transaction():
            await lock_publication_account(admin, ACCOUNT)
            task = asyncio.create_task(direct_prepare_insert())
            tasks.append(task)
            await waiting(observer, await asyncio.wait_for(direct_pid, 3))
            assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.preparations WHERE request_id=$1)', request.request_id)
        await task
        await blocked_registration(copy_approval(item))
        print('PASS: direct restricted SQL INSERT also locks the account and establishes the same cutoff', flush=True)

        # Revocation wins before any request/preparation row exists.
        item = await source()
        request = spec(item)
        tracked = TrackedRepository(pool)
        async with admin.transaction():
            await lock_publication_account(admin, ACCOUNT)
            task = asyncio.create_task(PreparationRepository(tracked).begin(request))
            tasks.append(task)
            await asyncio.wait_for(tracked.connected.wait(), 3)
            await waiting(observer, tracked.connection_pid)
            assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.preparations WHERE request_id=$1)', request.request_id)
            assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.requests WHERE id=$1)', request.request_id)
            await admin.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', item.approval_id)
        await previous.rejects(task, 'APPROVAL_REVOKED')
        assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.preparations WHERE request_id=$1)', request.request_id)
        print('PASS: revoke wins against prepare with no request row; no preparation or external call is created', flush=True)

        # Preparation wins but is paused before its COMMIT; revocation waits.
        item = await source()
        request = spec(item)
        tracked = TrackedRepository(pool)
        tracked.pause_preparation = True
        task = asyncio.create_task(PreparationRepository(tracked).begin(request))
        tasks.append(task)
        await asyncio.wait_for(tracked.inserted.wait(), 3)
        revoker_pid = await revoker.fetchval('SELECT pg_backend_pid()')

        async def revoke():
            async with revoker.transaction():
                await lock_publication_account(revoker, ACCOUNT)
                await revoker.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', item.approval_id)

        revoked = asyncio.create_task(revoke())
        tasks.append(revoked)
        await waiting(observer, revoker_pid)
        tracked.release.set()
        lease = await task
        await revoked
        assert lease.spec == request
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparations WHERE request_id=$1', request.request_id) == 1
        await previous.rejects(repo.save(plan(item)), 'APPROVAL_REVOKED')
        print('PASS: prepare-first COMMIT serializes revocation, preserves its history and blocks later materialization', flush=True)

        # Existing request: revoke must not deadlock with claim holding its row.
        item = await source()
        publication = plan(item)
        await repo.save(publication)
        tracked = TrackedRepository(pool)
        async with admin.transaction():
            await lock_publication_account(admin, ACCOUNT)
            await admin.fetchval('SELECT id FROM sns_publish.approvals WHERE id=$1 FOR UPDATE', item.approval_id)
            task = asyncio.create_task(tracked.claim(publication.request_id))
            tasks.append(task)
            await asyncio.wait_for(tracked.connected.wait(), 3)
            await waiting(observer, tracked.connection_pid)
            assert await admin.fetchval('SELECT id FROM sns_publish.requests WHERE id=$1 FOR UPDATE NOWAIT', publication.request_id) == publication.request_id
            await admin.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1', item.approval_id)
        assert await task is None
        saved = await repo.get(publication.request_id)
        assert (saved['state'], saved['reason'], saved['send_token']) == ('blocked', 'APPROVAL_REVOKED', None)
        print('PASS: revoke/claim use account-before-row order, no deadlock or sending intent', flush=True)
    except asyncpg.CheckViolationError as error:
        import traceback
        frames = traceback.extract_tb(error.__traceback__)
        print('Local constraint failure:', error.constraint_name,
              [(frame.name, frame.lineno) for frame in frames if frame.filename == __file__], flush=True)
        raise
    finally:
        if tracked is not None:
            tracked.release.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for pool in pools:
            await pool.close()
        for connection in connections:
            await connection.close()
        await revoker.close()
        await observer.close()
        await admin.close()


if __name__ == '__main__':
    previous.launcher.run_database_checks = run
    raise SystemExit(previous.launcher.main())
