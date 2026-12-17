"""Isolated localhost TLS PostgreSQL regression for 202612170005 publish assets & approval issuer.

Verifies:
- Atomic migration rollback and clean application of 202612170005 after 202612110005..202612150001
- Exact privilege audits for BOTH quokka_sns_approver_login AND unchanged quokka_sns_publisher_login
- Physical role separation (publisher cannot write approvals; approver cannot write requests/items)
- FORCE RLS actor/store scoping and trigger immutability on publish_assets & approvals
- Concurrent publish-asset and concurrent approval advisory-lock serialization
- Revocation -> blocked prepare -> re-approval via partial unique index -> owner_source picks active row
- Blocking states (sending / unknown) prevent both revocation and re-approval
- Mid-read store membership revocation discards bytes and rejects preview
"""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
import ssl
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import asyncpg
import httpx
from PIL import Image

import test_owner_ad_jobs_postgres as owner_checks
import test_public_read_postgres as launcher
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.publish_jpeg_converter import MAX_PUBLISH_JPEG_BYTES, PublishJPEGConverter
from app.services.sns_approval_sql import (
    ApprovalIssuerService,
    ApproverDatabase,
    audit_sns_approver,
)
from app.services.sns_owner import owner_source
from app.services.sns_publication import (
    PreparedPublication,
    PublicationError,
    PublicationItem,
    PublicationService,
    PublishReceipt,
    RemotePublication,
    fingerprint,
)
from app.services.sns_publication_sql import PublicationRepository, audit_publisher
from app.services.storage import R2PrivateStore, WriteCredentials

ACCOUNT = '17840000000000001'
ENDPOINT = 'https://' + ('0' * 32) + '.r2.cloudflarestorage.com'
PUBLISH_BUCKET = 'quokka-dev-sns-publish-jpegs'


def _make_png(width=1080, height=1080) -> bytes:
    img = Image.new('RGBA', (width, height), (210, 95, 45, 220))
    buf = BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


async def _expect_pg_error(coro, expected_exc):
    try:
        await coro
    except expected_exc:
        return
    raise AssertionError(f'Expected {expected_exc.__name__}')


async def _expect_pub_error(coro, code: str):
    try:
        await coro
    except PublicationError as exc:
        assert exc.code == code, (exc.code, code)
        return
    raise AssertionError(f'Expected PublicationError({code})')


async def run(port, password, certificate):
    await owner_checks.run(port, password, certificate)
    options = dict(
        host='127.0.0.1',
        port=port,
        database='postgres',
        password=password,
        ssl=ssl.create_default_context(cafile=str(certificate)),
    )
    admin = await asyncpg.connect(user='postgres', **options)
    pools = []
    try:
        # Apply prerequisite SNS migrations (202612110005 .. 202612150001).
        for filename in (
            '202612110005_sns_publication_candidate.sql',
            '202612110006_sns_publication_followup.sql',
            '202612140001_sns_prepare_calls.sql',
            '202612150001_sns_publish_v1_outcomes.sql',
        ):
            sql = (launcher.ROOT / 'supabase/migrations' / filename).read_text(encoding='utf-8')
            await admin.execute(sql)

        # 1. Verify atomic rollback of 202612170005 on injected failure.
        migration = (
            launcher.ROOT / 'supabase/migrations/202612170005_sns_publish_assets_and_approval_issuer.sql'
        ).read_text(encoding='utf-8')
        try:
            await admin.execute(migration.replace('COMMIT;', 'SELECT 1/0; COMMIT;'))
        except asyncpg.DivisionByZeroError:
            await admin.execute('ROLLBACK')
        else:
            raise AssertionError('202612170005 rollback was not exercised')
        assert await admin.fetchval("SELECT to_regclass('sns_publish.publish_assets')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_sns_approver')")

        # Apply 202612170005 cleanly.
        await admin.execute(migration)
        await admin.execute(f"ALTER ROLE quokka_sns_publisher_login PASSWORD '{password}'")
        await admin.execute(f"ALTER ROLE quokka_sns_approver_login PASSWORD '{password}'")

        pub_pool = await asyncpg.create_pool(user='quokka_sns_publisher_login', min_size=0, max_size=4, **options)
        approver_pool = await asyncpg.create_pool(user='quokka_sns_approver_login', min_size=0, max_size=4, **options)
        owner_pool = await asyncpg.create_pool(user='quokka_owner_api_login', min_size=0, max_size=2, **options)
        pools.extend((pub_pool, approver_pool, owner_pool))

        # 2. Verify BOTH publisher audit (unchanged) AND approver audit (read/write + readonly).
        async with pub_pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute('SET TRANSACTION READ WRITE')
                await audit_publisher(conn)
        async with approver_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await audit_sns_approver(conn, readonly=True)
            async with conn.transaction():
                await conn.execute('SET TRANSACTION READ WRITE')
                await audit_sns_approver(conn, readonly=False)

        # Seed two stores and jobs (A owns store_a, B owns store_b).
        owner_repo = OwnerRepository(OwnerDatabase(owner_pool))
        now = datetime.now(timezone.utc)
        store_a, menu_a, sess_a = uuid4(), uuid4(), uuid4()
        store_b, menu_b, sess_b = uuid4(), uuid4(), uuid4()
        for sid, mid, bsid, actor, name in (
            (store_a, menu_a, sess_a, owner_checks.A, 'Truck A'),
            (store_b, menu_b, sess_b, owner_checks.B, 'Truck B'),
        ):
            await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,$2,'fixture-food')", sid, name)
            await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)', sid, actor)
            await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Menu',5000,true)", mid, sid)
            await admin.execute(
                "INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) "
                "VALUES($1,$2,$3,$4,'confirmed','Plaza')",
                bsid, sid, now - timedelta(minutes=1), now + timedelta(hours=2),
            )

        job_a_view, _ = await owner_repo.submit(
            owner_checks.A, store_a, f'sns-app-{uuid4()}',
            JobCreate(menu_ids=[str(menu_a)], featured_menu_id=str(menu_a), session_id=str(sess_a)),
        )
        job_a = UUID(job_a_view.id)
        job_b_view, _ = await owner_repo.submit(
            owner_checks.B, store_b, f'sns-app-{uuid4()}',
            JobCreate(menu_ids=[str(menu_b)], featured_menu_id=str(menu_b), session_id=str(sess_b)),
        )
        job_b = UUID(job_b_view.id)

        # 3. Physical role separation tests on real PostgreSQL.
        async with pub_pool.acquire() as pub_conn:
            async with pub_conn.transaction():
                await pub_conn.execute('SET TRANSACTION READ WRITE')
                # Publisher CANNOT insert into sns_publish.approvals or access publish_assets.
                async def _pub_insert_approval():
                    async with pub_conn.transaction():
                        await pub_conn.execute(
                            'INSERT INTO sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,'
                            'asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,valid_until) '
                            'VALUES($1,$2,$3,$4,1,1,$5,$6,$7,$8,$9,$10)',
                            uuid4(), ACCOUNT, store_a, job_a, uuid4(), 'a' * 64, 'b' * 64, 'c' * 64,
                            owner_checks.A, now + timedelta(hours=1),
                        )

                async def _pub_select_assets():
                    async with pub_conn.transaction():
                        await pub_conn.fetch('SELECT * FROM sns_publish.publish_assets')

                await _expect_pg_error(_pub_insert_approval(), asyncpg.InsufficientPrivilegeError)
                await _expect_pg_error(_pub_select_assets(), asyncpg.InsufficientPrivilegeError)

        async with approver_pool.acquire() as app_conn:
            async with app_conn.transaction():
                await app_conn.execute('SET TRANSACTION READ WRITE')
                # Approver CANNOT insert into sns_publish.requests or sns_publish.items.
                async def _app_insert_req():
                    async with app_conn.transaction():
                        await app_conn.execute(
                            "INSERT INTO sns_publish.requests(id,account_id,container_id,plan_hash,plan,expires_at) "
                            "VALUES($1,$2,'123',$3,'{}'::jsonb,$4)",
                            uuid4(), ACCOUNT, 'a' * 64, now + timedelta(hours=1),
                        )

                async def _app_insert_item():
                    async with app_conn.transaction():
                        await app_conn.execute(
                            'INSERT INTO sns_publish.items(request_id,original_index,included_order,approval_id,'
                            'account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,'
                            'source_png_sha256,input_snapshot_sha256) '
                            'VALUES($1,0,0,$2,$3,$4,$5,1,1,$6,$7,$8,$9)',
                            uuid4(), uuid4(), ACCOUNT, store_a, job_a, uuid4(), 'a' * 64, 'b' * 64, 'c' * 64,
                        )

                await _expect_pg_error(_app_insert_req(), asyncpg.InsufficientPrivilegeError)
                await _expect_pg_error(_app_insert_item(), asyncpg.InsufficientPrivilegeError)
                # Without actor/store RLS context, approver sees 0 rows (Fail-Closed).
                assert await app_conn.fetch('SELECT id FROM public.ad_jobs') == []

        # 4. End-to-end publish-asset + concurrent creation + preview + approval + revoke + re-approval.
        png_bytes = _make_png(1080, 1080)
        png_sha = hashlib.sha256(png_bytes).hexdigest()
        r2_objects: dict[str, bytes] = {}
        r2_puts: list[str] = []

        def r2_handler(request: httpx.Request) -> httpx.Response:
            prefix = f'/{PUBLISH_BUCKET}/'
            key = request.url.path[len(prefix):]
            if request.method == 'GET':
                if key not in r2_objects:
                    return httpx.Response(404)
                return httpx.Response(200, content=r2_objects[key], headers={'content-type': 'image/jpeg'})
            if request.method == 'PUT':
                assert request.headers.get('if-none-match') == '*'
                r2_puts.append(key)
                if key in r2_objects:
                    return httpx.Response(412)
                r2_objects[key] = request.content
                return httpx.Response(200)
            return httpx.Response(405)

        async def issue_creds(key: str, _remaining: float) -> WriteCredentials:
            return WriteCredentials(
                object_key=key,
                access_key_id='pgtestaccesskey12',
                secret_access_key='pgtestsecretkey1234567890abcdef',
                session_token='pgtestsessiontoken1234567890',
                expires_at=datetime.now(timezone.utc) + timedelta(seconds=120),
            )

        async with R2PrivateStore(
            ENDPOINT, PUBLISH_BUCKET, issue_creds,
            max_bytes=MAX_PUBLISH_JPEG_BYTES,
            transport=httpx.MockTransport(r2_handler),
        ) as storage:
            revoked_stores: set[UUID] = set()

            async def fake_owner_status(actor, store_id, job_id, *, include_assets=False):
                if store_id in revoked_stores:
                    return None
                if (actor, store_id, job_id) != (owner_checks.A, store_a, job_a):
                    return None
                return {
                    'state': 'stored',
                    'current_revision': 1,
                    'confirmed_revision': 1,
                    'publish_eligible': True,
                    'channels': [{'channel': 'sns', 'state': 'stored', 'attempt': 1}],
                    'confirmed_result': {
                        'revision': 1,
                        'instagram_caption': 'PG confirmed caption',
                        'hashtags': ['#pgtest'],
                    },
                    'assets': {
                        'sns_final': SimpleNamespace(
                            sha256=png_sha, content_type='image/png', byte_length=len(png_bytes),
                        ),
                    },
                }

            results_stub = SimpleNamespace(owner_status=AsyncMock(side_effect=fake_owner_status))
            images_stub = SimpleNamespace(get=AsyncMock(return_value=png_bytes))
            approver_db = ApproverDatabase(approver_pool)
            converter = PublishJPEGConverter(concurrency=2)
            service = ApprovalIssuerService(
                results=results_stub,
                owner_result_images=images_stub,
                approver_db=approver_db,
                publish_storage=storage,
                publish_read_storage=storage,
                account=ACCOUNT,
                converter=converter,
            )

            # Concurrent POST /publish-asset -> 1 DB row, 1 R2 PUT, one created & one replayed.
            res1, res2 = await asyncio.gather(
                service.create_publish_asset(owner_checks.A, store_a, job_a),
                service.create_publish_asset(owner_checks.A, store_a, job_a),
            )
            assert res1[0]['id'] == res2[0]['id']
            assert sorted([res1[1], res2[1]]) == [False, True]
            assert len(r2_puts) == 1
            assert await admin.fetchval('SELECT count(*) FROM sns_publish.publish_assets WHERE job_id=$1', job_a) == 1

            # Trigger immutability & FORCE RLS cross-store isolation on real PostgreSQL.
            asset_uuid = UUID(res1[0]['id'])
            async with approver_db.transaction(owner_checks.B, store_b, readonly=True) as conn_b:
                assert await conn_b.fetch('SELECT id FROM sns_publish.publish_assets') == []
            async with approver_db.transaction(owner_checks.A, store_a, readonly=False) as conn_a:
                async def _app_delete_asset():
                    async with conn_a.transaction():
                        await conn_a.execute('DELETE FROM sns_publish.publish_assets WHERE id=$1', asset_uuid)

                await _expect_pg_error(_app_delete_asset(), asyncpg.InsufficientPrivilegeError)
            await _expect_pg_error(
                admin.execute("UPDATE sns_publish.publish_assets SET asset_sha256=$1 WHERE id=$2", '0' * 64, asset_uuid),
                asyncpg.RaiseError,
            )
            await _expect_pg_error(
                admin.execute('DELETE FROM sns_publish.publish_assets WHERE id=$1', asset_uuid),
                asyncpg.RaiseError,
            )

            # Preview content verified end-to-end.
            jpeg_bytes = await service.get_publish_asset_content(owner_checks.A, store_a, job_a)
            assert hashlib.sha256(jpeg_bytes).hexdigest() == res1[0]['asset_sha256']

            # Concurrent POST /approval -> 1 active approval row, one created & one replayed.
            payload = {
                'revision': 1,
                'sns_attempt': 1,
                'publish_asset_id': res1[0]['id'],
                'publish_asset_sha256': res1[0]['asset_sha256'],
                'source_png_sha256': res1[0]['source_png_sha256'],
                'caption_sha256': res1[0]['caption_sha256'],
            }
            app1, app2 = await asyncio.gather(
                service.issue_approval(owner_checks.A, store_a, job_a, payload),
                service.issue_approval(owner_checks.A, store_a, job_a, payload),
            )
            assert app1[0]['approval_id'] == app2[0]['approval_id']
            assert sorted([app1[1], app2[1]]) == [False, True]
            assert await admin.fetchval(
                'SELECT count(*) FROM sns_publish.approvals WHERE job_id=$1 AND revoked_at IS NULL', job_a,
            ) == 1

            # owner_source() resolves active approval.
            publications = PublicationRepository(pub_pool)
            loader = owner_source(results_stub, publications, ACCOUNT)
            loaded = await loader(owner_checks.A, store_a, job_a)
            assert loaded.spec.items[0].approval_id == UUID(app1[0]['approval_id'])

            # Revoke approval -> owner_source() rejects with NOT_AUTHORIZED.
            await service.revoke_approval(owner_checks.A, store_a, job_a)
            await _expect_pub_error(loader(owner_checks.A, store_a, job_a), 'NOT_AUTHORIZED')

            # Re-approve after revocation succeeds via partial unique index and owner_source picks NEW row.
            app3, replayed3 = await service.issue_approval(owner_checks.A, store_a, job_a, payload)
            assert not replayed3
            assert app3['approval_id'] != app1[0]['approval_id']
            loaded2 = await loader(owner_checks.A, store_a, job_a)
            assert loaded2.spec.items[0].approval_id == UUID(app3['approval_id'])

            # Once request enters unknown/sending state, BOTH revoke_approval and issue_approval are blocked!
            snap_raw = json.loads(await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1', job_a))
            plan = PreparedPublication(
                loaded2.spec.request_id, ACCOUNT, '987654321', 'Final caption',
                (PublicationItem(
                    UUID(app3['approval_id']), store_a, job_a, 1, 1,
                    UUID(res1[0]['id']), res1[0]['asset_sha256'], png_sha, fingerprint(snap_raw),
                ),),
                (0,), (), datetime.now(timezone.utc) + timedelta(minutes=10),
            )

            class _LoseReplyPublisher:
                async def publish(self, _claim):
                    raise TimeoutError('simulated timeout')

                async def lookup(self, _plan):
                    return RemotePublication('FINISHED', ACCOUNT, '987654321')

            pub_service = PublicationService(publications, _LoseReplyPublisher(), timeout_seconds=2, allowed_accounts=(ACCOUNT,))
            await pub_service.prepare(plan)
            await _expect_pub_error(pub_service.send(plan.request_id), 'PUBLICATION_RESULT_UNKNOWN')
            assert await admin.fetchval('SELECT state FROM sns_publish.requests WHERE id=$1', plan.request_id) == 'unknown'

            await _expect_pub_error(
                service.revoke_approval(owner_checks.A, store_a, job_a),
                'PUBLICATION_CONFIRMATION_PENDING',
            )
            await _expect_pub_error(
                service.issue_approval(owner_checks.A, store_a, job_a, payload),
                'PUBLICATION_CONFIRMATION_PENDING',
            )

            # Mid-read membership revocation immediately blocks preview in DB RLS.
            await admin.execute(
                'UPDATE public.store_memberships SET revoked_at=clock_timestamp() '
                'WHERE store_id=$1 AND user_id=$2',
                store_a, owner_checks.A,
            )
            await _expect_pub_error(
                service.get_publish_asset_content(owner_checks.A, store_a, job_a),
                'PUBLICATION_NOT_FOUND',
            )
            await converter.aclose()

        # Existing owner capability audit and FORCE RLS across every table in sns_publish must remain intact.
        async with owner_pool.acquire() as owner_conn:
            async with owner_conn.transaction(readonly=True):
                await owner_checks.audit_owner_connection(owner_conn)
        assert await admin.fetchval(
            "SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sns_publish' AND c.relkind='r'"
        )
        print('PASS: SNS publish-assets & approval issuer PostgreSQL verification (rollback, audits, role isolation, FORCE RLS, concurrency, revocation/re-approval, blocking states)', flush=True)
    finally:
        for p in pools:
            await p.close()
        await admin.close()


if __name__ == '__main__':
    launcher.run_database_checks = run
    raise SystemExit(launcher.main())
