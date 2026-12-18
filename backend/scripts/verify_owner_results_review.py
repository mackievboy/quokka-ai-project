"""Localhost TLS upgrade and HTTP checks; synthetic data and Mock R2/JWKS only.

Run with Python 3.12 and --bin-dir pointing at existing PostgreSQL 17 binaries.
Preserves source/converted SQL and hashes. Never reads .env or shared services.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review-root', type=Path, required=True, help='Directory produced by build_owner_results_review.py')
    parser.add_argument('--bin-dir', type=Path, required=True, help='Existing PostgreSQL 17 binary directory')
    args = parser.parse_args(argv)
    if sys.version_info[:2] != (3, 12) or sys.flags.optimize:
        parser.error('Use Python 3.12 without -O; verification assertions must remain enabled')
    repository = Path(__file__).resolve().parents[2]
    allowed = (repository/'backend/.venv').resolve()
    HERE = args.review_root.resolve()
    if HERE == allowed or not HERE.is_relative_to(allowed):
        parser.error('--review-root must be under this repository backend/.venv')
    ROOT = HERE/'snapshot'
    if (HERE/'integration-proof.json').exists():
        parser.error('Prior integration evidence exists; build a new review directory')
    from build_owner_results_review import PINS
    source = json.loads((HERE/'source-proof.json').read_text(encoding='utf-8'))
    if source['pins'] != PINS:
        parser.error('Snapshot pins do not match this review')
    for row in source['snapshot_files']:
        file = (ROOT/row['path']).resolve()
        if not file.is_relative_to(ROOT.resolve()) or hashlib.sha256(file.read_bytes()).hexdigest() != row['sha256']:
            parser.error('Snapshot source differs from the build manifest')
    args.bin_dir = args.bin_dir.resolve()

    sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'backend/scripts'), str(ROOT/'backend/tests')]
    import asyncpg
    import httpx
    import test_owner_ad_jobs_postgres as owner
    from test_auth import SETTINGS, token, jwk
    from app.core.owner_database import OwnerDatabase
    from app.core.owner_result_database import OwnerResultDatabase
    from app.security.jwt import JwtVerifier
    from app.schemas.ad_jobs import JobCreate
    from app.services.ad_jobs import OwnerRuntime
    from app.services.ad_jobs_sql import OwnerRepository, JobWorkerRepository
    from app.services.ad_execution_sql import ExecutionRepository
    from app.services.ad_execution import ExecutionError
    from app.services.ad_result_read_sql import OwnerResultRepository
    from app.services.sns_publication_sql import PublicationRepository
    from app.services.sns_publication import PublicationError, PublicationItem, fingerprint
    from app.services.sns_preparation import PreparationRepository, PreparationSpec
    from app.services.x024_archive_review import X024ArchiveReview
    from app.services.owner_result_images import OwnerResultImages
    from app.services.r2_reader import R2ObjectReader
    from app.owner_result_dev import result_app, RESULT_PATH

    MIGRATIONS = ROOT/'supabase/migrations'
    BASE = ['202612100001', '202612100002', '202612100003', '202612100004', '202612110001', '202612110002']
    UPGRADE = ['202612110000', '202612110003', '202612110004', '202612110005', '202612110006', '202612140001']
    PROOF = {'checks': [], 'batches': [], 'fingerprints': {},
        'source_proof_sha256': hashlib.sha256((HERE/'source-proof.json').read_bytes()).hexdigest()}

    def digest(data):
        return hashlib.sha256(data).hexdigest()

    def passed(label):
        PROOF['checks'].append(label)
        print('PASS:', label, flush=True)
        save()

    def save():
        (HERE/'integration-proof.json').write_text(json.dumps(PROOF, indent=2)+'\n', encoding='utf-8', newline='\n')

    def migration(version):
        paths = list(MIGRATIONS.glob(version+'_*.sql'))
        assert len(paths) == 1
        return paths[0]

    def converted(version):
        path = migration(version)
        raw = path.read_bytes()
        text = raw.decode('utf-8')
        # Only exact standalone outer statements; function bodies use BEGIN without ';'.
        text, starts = re.subn(r'(?m)^BEGIN;[ \t]*\r?$', '-- outer BEGIN supplied by psql', text)
        text, ends = re.subn(r'(?m)^COMMIT;[ \t]*\r?$', '-- outer COMMIT supplied by psql', text)
        assert starts == ends == 1, path.name
        return path, raw, text.encode('utf-8')

    async def psql_batch(options, certificate, versions, label, *, fail=False):
        pieces, manifest = [], []
        for version in versions:
            path, raw, transformed = converted(version)
            pieces.append(b'\n-- SOURCE '+path.name.encode()+b'\n'+transformed)
            manifest.append({'file': path.name, 'original_sha256': digest(raw),
                             'transformed_sha256': digest(transformed)})
        pieces.append(b"\nSELECT count(*) FROM pg_catalog.pg_class;\nSELECT count(*) FROM pg_catalog.pg_roles;\n")
        if fail:
            pieces.append(b'SELECT 1/0; -- after all files and catalog queries, before outer COMMIT\n')
        sql = b''.join(pieces)
        target = HERE/(label+'.sql')
        target.write_bytes(sql)
        env = dict(os.environ)
        # Override connection-related inherited environment; no shared DSN is accepted.
        for key in list(env):
            if key.startswith('PG'):
                env.pop(key)
        password_file = HERE/'local-only-password'
        descriptor=os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w', encoding='ascii') as stream:
            stream.write(f"127.0.0.1:{options['port']}:postgres:postgres:{options['password']}\n")
        env.update(PGHOST='127.0.0.1', PGPORT=str(options['port']), PGUSER='postgres', PGDATABASE='postgres',
                   PGPASSFILE=str(password_file), PGSSLMODE='verify-full', PGSSLROOTCERT=str(certificate),
                   PGCLIENTENCODING='UTF8', PGCONNECT_TIMEOUT='5')
        binary = args.bin_dir / ('psql.exe' if os.name=='nt' else 'psql')
        command = [str(binary), '-X', '--single-transaction', '--set=ON_ERROR_STOP=1', '--file', str(target)]
        try:
            def invoke():
                flags = subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
                with (HERE/(label+'.psql.log')).open('wb') as output:
                    return subprocess.run(command, env=env, stdout=output, stderr=output, timeout=45, creationflags=flags).returncode
            result = await asyncio.to_thread(invoke)
        finally:
            password_file.unlink(missing_ok=True)
        PROOF['batches'].append({'label': label, 'files': manifest, 'batch_sha256': digest(sql),
            'exit_code': result, 'single_transaction': True, 'on_error_stop': True, 'injected_final_error': fail})
        save()
        return result

    async def db_fingerprint(connection):
        """Hashes catalog definitions, effective grant metadata, roles and synthetic data.

        Excludes passwords/statistics/OID allocation counters. No row bodies persisted.
        """
        user_schema = "n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'"
        queries = {
            'schemas': f'SELECT n.nspname,n.nspowner,n.nspacl FROM pg_namespace n WHERE {user_schema} ORDER BY 1',
            'relations': f'SELECT n.nspname,c.relname,c.relkind,c.relowner,c.relacl,c.relrowsecurity,c.relforcerowsecurity,c.reloptions '
                         f'FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE {user_schema} ORDER BY 1,2',
            'columns': f'SELECT n.nspname,c.relname,a.attname,a.atttypid,a.attnotnull,a.attacl,a.attidentity,a.attgenerated,pg_get_expr(d.adbin,d.adrelid) AS default_expr '
                       f'FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace '
                       f'LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum WHERE a.attnum>0 AND NOT a.attisdropped AND {user_schema} ORDER BY 1,2,a.attnum',
            'functions': f'SELECT n.nspname,p.proname,pg_get_function_identity_arguments(p.oid) AS args,p.proowner,p.proacl,pg_get_functiondef(p.oid) AS definition '
                         f'FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE {user_schema} AND p.prokind IN (\'f\',\'p\') ORDER BY 1,2,3',
            'constraints': f'SELECT n.nspname,c.conname,c.conrelid,pg_get_constraintdef(c.oid) AS definition FROM pg_constraint c '
                           f'JOIN pg_namespace n ON n.oid=c.connamespace WHERE {user_schema} ORDER BY 1,2,c.conrelid',
            'indexes': "SELECT * FROM pg_indexes WHERE schemaname NOT LIKE 'pg_%' AND schemaname <> 'information_schema' ORDER BY schemaname,indexname",
            'triggers': f'SELECT n.nspname,c.relname,t.tgname,t.tgenabled,pg_get_triggerdef(t.oid) AS definition FROM pg_trigger t '
                        f'JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE {user_schema} AND NOT t.tgisinternal ORDER BY 1,2,3',
            'policies': 'SELECT * FROM pg_policies ORDER BY schemaname,tablename,policyname',
            'defaults': 'SELECT defaclrole,defaclnamespace,defaclobjtype,defaclacl FROM pg_default_acl ORDER BY 1,2,3',
            'roles': 'SELECT rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls,rolconnlimit,rolconfig,rolvaliduntil FROM pg_roles ORDER BY rolname',
            'memberships': 'SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY roleid,member,grantor',
            'role_settings': 'SELECT setdatabase,setrole,setconfig FROM pg_db_role_setting ORDER BY setdatabase,setrole',
            'sequences': 'SELECT schemaname,sequencename,start_value,min_value,max_value,increment_by,cycle,cache_size,last_value FROM pg_sequences ORDER BY schemaname,sequencename',
        }
        parts = {}
        for name, query in queries.items():
            rows = [dict(row) for row in await connection.fetch(query)]
            parts[name] = digest(json.dumps(rows, sort_keys=True, default=str).encode())
        tables = await connection.fetch(f"SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE {user_schema} AND c.relkind IN ('r','p') ORDER BY 1,2")
        for row in tables:
            schema, table = row['nspname'], row['relname']
            quote = lambda s: '"'+s.replace('"','""')+'"'
            values = await connection.fetchval(f"SELECT coalesce(jsonb_agg(v ORDER BY v::text),'[]'::jsonb)::text FROM (SELECT to_jsonb(t) AS v FROM {quote(schema)}.{quote(table)} t) q")
            parts['data:'+schema+'.'+table] = digest(values.encode())
        return parts

    async def checks(port, password, certificate):
        await owner.run(port, password, certificate)
        options = dict(host='127.0.0.1', port=port, database='postgres', password=password,
                       ssl=ssl.create_default_context(cafile=str(certificate)))
        admin = await asyncpg.connect(user='postgres', **options)
        pools = []
        async def pool(role):
            await admin.execute('ALTER ROLE '+role+" PASSWORD '"+password+"'")
            result = await asyncpg.create_pool(user=role, min_size=0, max_size=3, **options)
            pools.append(result)
            return result
        try:
            PROOF['postgres_version'] = await admin.fetchval('SHOW server_version')
            PROOF['python'] = sys.version.split()[0]
            for version in BASE:
                await admin.execute(migration(version).read_text(encoding='utf-8'))
            # Preserve committed synthetic pre-existing rows across failure and success.
            op = await pool('quokka_owner_api_login')
            rp = await pool('quokka_ad_result_reader_login')
            wp = await pool('quokka_ad_job_worker_login')
            repository = OwnerRepository(OwnerDatabase(op))
            result_repository = OwnerResultRepository(OwnerResultDatabase(rp))
            store, menu, session = uuid4(), uuid4(), uuid4()
            await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'X024 archive fixture','fixture-food')", store)
            await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)', store, owner.A)
            await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'빈대떡',5000,true)", menu, store)
            await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) VALUES($1,$2,'2026-12-12 17:00:00+09','2026-12-12 21:00:00+09','confirmed','한빛공원 입구')", session, store)
            values = JobCreate(menu_ids=[str(menu)], featured_menu_id=str(menu), session_id=str(session))
            record, _ = await repository.submit(owner.A, store, 'upgrade-synthetic-existing', values)
            job = UUID(record.id)
            await admin.execute('CREATE ROLE quokka_review_importer_login LOGIN IN ROLE quokka_ad_archive_importer')
            ip = await pool('quokka_review_importer_login')
            assert not (await X024ArchiveReview(ip,None)._record(store, job, owner.A))['confirmed']
            body = b'\x89PNG\r\n\x1a\nsynthetic-private-image'
            key = f'stores/{store}/ad-jobs/{job}/revisions/1/sns/1/{uuid5(NAMESPACE_URL,"pr78-upgrade-review")}.png'
            receipt = dict(object_key=key, content_type='image/png', byte_length=len(body), sha256=digest(body))
            # Direct synthetic fixture only: tests read boundary, not sealed X-024 registration.
            await admin.execute("UPDATE ad_execution.result_scopes SET snapshot_sha256=repeat('a',64),reviewed_post=$2::jsonb,receipts=$3::jsonb,confirmed_at=clock_timestamp() WHERE job_id=$1", job,
                json.dumps({'content':{'instagram_caption':'Synthetic','landing_intro':'Synthetic','hashtags':[]}}), json.dumps({'sns_final':receipt}))

            calls, mode = [], {'action': 'normal'}
            async def r2(request):
                assert request.method == 'GET'
                calls.append('GET')
                if mode['action'] == 'revoke':
                    await admin.execute('UPDATE public.store_memberships SET revoked_at=clock_timestamp() WHERE store_id=$1 AND user_id=$2', store, owner.A)
                elif mode['action'] == 'metadata':
                    replacement = {**receipt, 'sha256':'b'*64}
                    await admin.execute('UPDATE ad_execution.result_scopes SET receipts=$2::jsonb WHERE job_id=$1', job, json.dumps({'sns_final':replacement}))
                elif mode['action'] == 'unavailable':
                    return httpx.Response(503)
                return httpx.Response(200, content=body, headers={'content-type':'image/png'})
            @asynccontextmanager
            async def empty(_):
                yield
            async with (httpx.AsyncClient(transport=httpx.MockTransport(lambda _:httpx.Response(200,json={'keys':[jwk()]}))) as auth,
                        R2ObjectReader('https://'+'a'*32+'.r2.cloudflarestorage.com','review-results',transport=httpx.MockTransport(r2)) as reader):
                verifier = JwtVerifier(SETTINGS, auth)
                app = result_app(empty)
                app.state.runtime = OwnerRuntime(verifier, result_repository)
                app.state.images = OwnerResultImages(reader, 'A'*20, 'B'*32)
                result_path = RESULT_PATH.format(store_id=store,job_id=job)
                image_path = result_path+'/assets/sns_final'
                member = {'Authorization':'Bearer '+token()}
                outsider = {'Authorization':'Bearer '+token(claims={'sub':str(owner.B)})}
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://review.invalid') as client:
                    async def normal(label):
                        before = len(calls)
                        view = await client.get(result_path,headers=member)
                        image = await client.get(image_path,headers=member)
                        assert view.status_code==image.status_code==200
                        assert view.headers['cache-control']==image.headers['cache-control']=='no-store'
                        assert image.content==body and len(calls)==before+1
                        assert key not in view.text and 'receipts' not in view.text
                        passed(label)
                    await normal('baseline six migrations: signed synthetic JWT, normal result/image HTTP 200/no-store')
                    before = await db_fingerprint(admin)
                    PROOF['fingerprints']['baseline'] = before
                    for label, versions, inject in [
                        ('wrong-dispatch-order',[UPGRADE[1],UPGRADE[0],*UPGRADE[2:]],False),
                        ('wrong-sns-order',[*UPGRADE[:3],UPGRADE[4],UPGRADE[3],UPGRADE[5]],False),
                        ('wrong-calls-order',[UPGRADE[0],UPGRADE[1],UPGRADE[2],UPGRADE[5],UPGRADE[3],UPGRADE[4]],False),
                        ('last-error-rollback',UPGRADE,True),
                    ]:
                        assert await psql_batch(options,certificate,versions,label,fail=inject) != 0
                        after = await db_fingerprint(admin)
                        changed = [name for name in set(before)|set(after) if before.get(name)!=after.get(name)]
                        assert not changed, (label, changed)
                        PROOF['fingerprints'][label] = after
                        passed(label+': failed, original catalog/roles/grants/synthetic data fingerprint unchanged')
                    await normal('HTTP result/image preserved after all rollback cases')
                    assert await psql_batch(options,certificate,UPGRADE,'successful-upgrade') == 0
                    passed('six pending migrations committed in order including 202612140001; original SQL bytes preserved')
                    await normal('upgraded twelve-migration state: normal result/image 200/no-store')
                    for headers, status in [({},401), (outsider,404)]:
                        before_calls = len(calls)
                        responses = [await client.get(path,headers=headers) for path in (result_path,image_path)]
                        assert all(r.status_code==status and r.headers['cache-control']=='no-store' for r in responses)
                        assert all(body not in r.content for r in responses) and len(calls)==before_calls
                    passed('missing JWT 401 and signed nonmember 404/no-store on both GETs; zero R2 reads')
                    mode['action']='metadata'
                    response=await client.get(image_path,headers=member)
                    assert response.status_code==503 and response.headers['cache-control']=='no-store' and body not in response.content
                    await admin.execute('UPDATE ad_execution.result_scopes SET receipts=$2::jsonb WHERE job_id=$1',job,json.dumps({'sns_final':receipt}))
                    mode['action']='unavailable'
                    assert (await client.get(image_path,headers=member)).status_code==503
                    mode['action']='normal'
                    await normal('actual DB metadata changed during R2: body blocked 503; R2 failure allows later normal retry')
                    mode['action']='revoke'
                    first=await client.get(image_path,headers=member)
                    before_calls=len(calls)
                    later=[await client.get(path,headers=member) for path in (result_path,image_path)]
                    assert all(r.status_code==404 and r.headers['cache-control']=='no-store' and body not in r.content for r in [first,*later])
                    assert len(calls)==before_calls
                    passed('actual DB membership revoked during R2: current/next GETs 404/no-store, no private body')
                    await admin.execute('UPDATE public.store_memberships SET revoked_at=NULL WHERE store_id=$1 AND user_id=$2',store,owner.A)
                    mode['action']='normal'

            # Actual restricted LOGIN audits must execute their normal transaction setup.
            ep=await pool('quokka_ad_executor_login')
            sp=await pool('quokka_sns_publisher_login')
            for repo in (ExecutionRepository(ep), PublicationRepository(sp)):
                async with repo.transaction():
                    pass
            from app.services.archive_source import audit as source_audit
            from app.services.archive_dispatch import ArchiveDispatch
            for registrar,role in [(False,'quokka_archive_reader_login'),(True,'quokka_archive_registrar_login')]:
                ap=await pool(role)
                async with ap.acquire() as c:
                    async with c.transaction(readonly=not registrar):
                        if registrar: await c.execute('SET TRANSACTION READ WRITE')
                        await source_audit(c,registrar=registrar,readonly=not registrar)
            for approver,role in [(True,'quokka_archive_approver_login'),(False,'quokka_archive_dispatcher_login')]:
                async with ArchiveDispatch(await pool(role),None,approver=approver).transaction():
                    pass
            passed('integrated real LOGIN exact privilege audits: executor, publisher, Archive reader/registrar/approver/dispatcher')
            await owner.missing(JobWorkerRepository(OwnerDatabase(wp,worker=True)).advance(job,0,'processing'),'VERSION_CONFLICT')
            await owner.denied(admin,'INSERT INTO ad_execution.heads(job_id,store_id,current_revision) VALUES($1,$2,1)',job,store,error_type=asyncpg.CheckViolationError)
            async with rp.acquire() as c:
                async with c.transaction(readonly=True):
                    await c.fetchval("SELECT set_config('quokka.user_id',$1,true)",str(owner.A))
                    await owner.denied(c,'SELECT receipts FROM ad_execution.result_scopes')
            passed('Archive normal worker/head entry blocked; result reader cannot SELECT raw storage receipts')

            # Fresh normal admission must remain usable after upgrade; Archive is not used as SNS source.
            now=datetime.now(timezone.utc)
            sns_session=uuid4()
            await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) VALUES($1,$2,$3,$4,'confirmed','Synthetic current square')",
                sns_session,store,now-timedelta(minutes=1),now+timedelta(hours=2))
            sns_values=JobCreate(menu_ids=[str(menu)],featured_menu_id=str(menu),session_id=str(sns_session))
            normal_record,_=await repository.submit(owner.A,store,'integrated-sns-source',sns_values)
            normal_job=UUID(normal_record.id)
            snapshot=json.loads(await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1',normal_job))
            item=PublicationItem(uuid4(),store,normal_job,1,1,uuid4(),'a'*64,'b'*64,fingerprint(snapshot))
            await admin.execute('INSERT INTO sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,valid_until) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)',
                item.approval_id,'17840000000000001',store,normal_job,1,1,item.asset_id,item.asset_sha256,item.source_png_sha256,item.input_snapshot_sha256,owner.A,now+timedelta(hours=1))
            prep=PreparationRepository(PublicationRepository(sp))
            lease=await prep.begin(PreparationSpec(uuid4(),'17840000000000001',(item,),'e'*64,now+timedelta(minutes=30)))
            ids=await asyncio.gather(*(prep.reserve_call(lease) for _ in range(3)))
            assert len(set(ids))==1 and ids[0]!=lease.token
            assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparation_calls WHERE token=$1',lease.token)==1
            assert await admin.fetchval('SELECT prepare_call_id FROM sns_publish.preparation_calls WHERE token=$1',lease.token)==ids[0]
            for target_pool in (op,rp):
                async with target_pool.acquire() as c:
                    async with c.transaction(readonly=True):
                        await owner.denied(c,'SELECT prepare_call_id FROM sns_publish.preparation_calls')
            passed('latest SNS call reservation works concurrently in integrated schema; committed one ID, owner/result roles denied')

            # SQL-backed HTTP admission and public read regression after every new grant.
            from app.main import create_app
            from app.core.cursor import CursorCodec
            from app.services.public_read_source import PublicReadRuntime
            from app.services.public_read_sql import SQLPublicReadSource
            pp=await pool('quokka_public_reader')
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _:httpx.Response(200,json={'keys':[jwk()]}))) as auth:
                app=create_app(owner_runtime=OwnerRuntime(JwtVerifier(SETTINGS,auth),repository),
                    public_read_runtime=PublicReadRuntime(SQLPublicReadSource(pp,thumbnails=True),
                        CursorCodec(b'K'*32,'local-review','v1',lambda:datetime.now(timezone.utc)),
                        thumbnail_origin='https://review.invalid'))
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://review.invalid') as client:
                    response=await client.post(f'/owner/stores/{owner.STORE}/ad-jobs',headers={'Authorization':'Bearer '+token(),'idempotency-key':'upgrade-http-admission'},json=owner.VALUES.model_dump())
                    assert response.status_code==202 and response.headers['cache-control']=='no-store', response.status_code
                    response=await client.get('/stores')
                    assert response.status_code==200, response.status_code
                    assert await admin.fetchval("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('sns_publish','archive_source','archive_dispatch') AND c.relkind='r'")
            passed('post-upgrade actual SQL/JWT admission HTTP 202, public catalog HTTP 200; SNS/Archive FORCE RLS retained')
            PROOF['fingerprints']['committed'] = await db_fingerprint(admin)
            save()
        finally:
            for p in pools:
                await p.close()
            await admin.close()

    def verify_cleanup():
        clusters = []
        binary = args.bin_dir / ('pg_ctl.exe' if os.name=='nt' else 'pg_ctl')
        for folder in sorted((ROOT/'backend/.venv').glob('public-read-pg-*')):
            flags = subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
            stopped = subprocess.run([str(binary), '-D', str(folder/'data'), 'status'],
                capture_output=True, timeout=10, creationflags=flags)
            assert stopped.returncode == 3, 'Temporary DB is not confirmed stopped'
            assert not (folder/'server.key').exists() and not (folder/'password').exists()
            clusters.append({'folder':folder.name, 'pg_ctl_status':stopped.returncode, 'temporary_key_removed':True})
        assert clusters and not (HERE/'local-only-password').exists()
        for row in source['snapshot_files']:
            assert digest((ROOT/row['path']).read_bytes()) == row['sha256']
        for batch in PROOF['batches']:
            assert digest((HERE/(batch['label']+'.sql')).read_bytes()) == batch['batch_sha256']
        assert digest(Path(__file__).read_bytes()) == PROOF['wrapper_sha256']
        result = {'clusters':clusters, 'wrapper_hash_verified':True, 'snapshot_source_unchanged':True,
            'batch_hashes_verified':True, 'integration_checks':len(PROOF['checks'])}
        (HERE/'cleanup-proof.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
        print('PASS: temporary DBs stopped; private key/password files removed; source/batch/wrapper hashes verified',flush=True)

    PROOF['wrapper_sha256']=digest(Path(__file__).read_bytes())
    owner.launcher.run_database_checks=checks
    previous_argv=sys.argv
    sys.argv=[sys.argv[0], '--bin-dir', str(args.bin_dir)]
    try:
        result=owner.launcher.main()
    finally:
        sys.argv=previous_argv
    PROOF['exit_code']=result
    save()
    if result == 0:
        try:
            verify_cleanup()
        except Exception:
            PROOF['exit_code']=1
            save()
            raise
    return result

if __name__ == '__main__':
    raise SystemExit(main())
