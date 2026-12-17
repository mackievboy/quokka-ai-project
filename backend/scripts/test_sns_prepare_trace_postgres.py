"""Fresh localhost TLS, actual restricted publisher; all HTTP is synthetic."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import ssl
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import asyncpg
import httpx

import test_sns_approval_lifecycle_postgres as lifecycle
from app.core.owner_database import OwnerDatabase
from app.schemas.ad_jobs import JobCreate
from app.services.ad_jobs_sql import OwnerRepository
from app.services.sns_http import SNSHTTPAdapter
from app.services.sns_preparation import PreparationRepository, PreparationService, PreparationSpec
from app.services.sns_prepare_response import SNSPrepareResponseDecoder
from app.services.sns_prepare_trace import prepare_trace
from app.services.sns_publication import PublicationItem, fingerprint
from app.services.sns_publication_sql import PublicationRepository, audit_publisher

ACCOUNT = '17840000000000004'


class CapturedPreparation(PreparationRepository):
    async def begin(self, *args, **kwargs):
        self.lease = await super().begin(*args, **kwargs)
        return self.lease


async def run(port, password, certificate):
    await lifecycle.run(port, password, certificate)
    previous = lifecycle.foundation.previous
    checks = previous.owner_checks
    options = dict(host='127.0.0.1', port=port, database='postgres', password=password,
                   ssl=ssl.create_default_context(cafile=str(certificate)))
    admin = await asyncpg.connect(user='postgres', **options)
    pools = []
    try:
        publisher_pool = await asyncpg.create_pool(user='quokka_sns_publisher_login', min_size=0, max_size=2, **options)
        owner_pool = await asyncpg.create_pool(user='quokka_owner_api_login', min_size=0, max_size=1, **options)
        pools.extend((publisher_pool, owner_pool))
        publications = PublicationRepository(publisher_pool)
        async with publications.transaction() as c:
            await audit_publisher(c)
        owner = OwnerRepository(OwnerDatabase(owner_pool))
        store, menu, session = uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        await admin.execute("INSERT INTO public.stores(id,name,category_code) VALUES($1,'Synthetic prepare trace','fixture-food')", store)
        await admin.execute('INSERT INTO public.store_memberships(store_id,user_id) VALUES($1,$2)', store, checks.A)
        await admin.execute("INSERT INTO public.menus(id,store_id,name,price,is_selling) VALUES($1,$2,'Synthetic meal',5000,true)", menu, store)
        await admin.execute("INSERT INTO public.business_sessions(id,store_id,start_at,end_at,status,place_name) VALUES($1,$2,$3,$4,'confirmed','Synthetic square')", session, store, now-timedelta(minutes=1), now+timedelta(hours=2))
        values = JobCreate(menu_ids=[str(menu)], featured_menu_id=str(menu), session_id=str(session))

        async def source():
            job, _ = await owner.submit(checks.A, store, 'trace-'+str(uuid4()), values)
            job_id = UUID(job.id)
            snapshot = json.loads(await admin.fetchval('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1', job_id))
            item = PublicationItem(uuid4(), store, job_id, 1, 1, uuid4(), 'a'*64, 'b'*64, fingerprint(snapshot))
            await admin.execute('INSERT INTO sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,valid_until) VALUES($1,$2,$3,$4,1,1,$5,$6,$7,$8,$9,$10)', item.approval_id, ACCOUNT, store, job_id, item.asset_id, item.asset_sha256, item.source_png_sha256, item.input_snapshot_sha256, checks.A, now+timedelta(hours=1))
            return item, PreparationSpec(uuid4(), ACCOUNT, (item,), 'c'*64, now+timedelta(hours=1))

        async def exercise(outcome, attempted, *, unbound=False, legacy=False, success=False):
            item, spec = await source()
            repository = CapturedPreparation(publications)
            calls, sent_payload, raw_trace = [], {}, {}

            async def payload(lease, *, url_expires_at):
                return dict(request_id=str(spec.request_id), deadline_at=lease.deadline_at.isoformat(),
                    url_expires_at=url_expires_at.isoformat(), images=['https://images.invalid/synthetic?sig=PRIVATE_URL'])

            class Stream(httpx.AsyncByteStream):
                def __init__(self, body): self.body = body
                async def __aiter__(self): yield json.dumps(self.body).encode()

            def respond(request):
                calls.append(request.url.path)
                sent = json.loads(request.content)
                sent_payload.update(sent)
                code = {'PRECHECK_FAILED':'DEADLINE_TOO_CLOSE', 'META_REJECTED':'META_REJECTED',
                        'META_UNKNOWN':'META_UNAVAILABLE', 'PREPARED':None}[outcome]
                status = 200 if success else 409 if outcome=='PRECHECK_FAILED' else 424
                body = dict(request_id=sent['request_id'], prepare_call_id=sent['prepare_call_id'],
                    prepare_request_id=str(uuid4()), outcome=outcome, meta_attempted=attempted,
                    meta_request_id='received-before-body-loss' if attempted is True else None,
                    container_id='400' if attempted is True else None, error_code=code)
                if success:
                    stamp = datetime.now(timezone.utc)
                    body.update(result='prepared', account_id=ACCOUNT, included_indexes=[0],
                        excluded_images=[], single_image_fallback=False, caption='Synthetic approved caption',
                        prepared_at=stamp.isoformat(), execution_finished_at=stamp.isoformat(),
                        expires_at=(stamp+timedelta(hours=24)).isoformat())
                else:
                    if unbound:
                        del body['request_id'];del body['prepare_call_id']
                        status = 401 if outcome=='PRECHECK_FAILED' else 500
                        code = 'UNAUTHORIZED' if status==401 else 'INTERNAL_ERROR'
                        body['error_code'] = code
                    body['error'] = dict(code=code, message='PRIVATE_ERROR_URL', fields=['PRIVATE_FIELD'])
                    body['private_extra'] = 'PRIVATE_WIRE_BODY'
                if legacy:
                    status, body = 503, dict(error=dict(code='SERVICE_UNAVAILABLE',message='PRIVATE',fields=[]))
                raw_trace.update(body)
                return httpx.Response(status,headers={'content-type':'application/json'},stream=Stream(body))

            decoder = SNSPrepareResponseDecoder(clock_policy=AsyncMock(return_value=True))
            adapter = SNSHTTPAdapter('https://llm.invalid', token_provider=AsyncMock(return_value='x'*32),
                prepare_source=payload, validate_prepare_request=AsyncMock(return_value=True),
                decode_prepare_response=decoder, reserve_prepare_call=repository.reserve_call,
                transport=httpx.MockTransport(respond))
            service = PreparationService(repository, adapter, recheck=AsyncMock(return_value=True),
                retry_validator=AsyncMock(return_value=False), validate_reply=AsyncMock(return_value=True))
            if success:
                await service.execute(spec,url_expires_at=now+timedelta(minutes=30))
            else:
                await previous.rejects(service.execute(spec,url_expires_at=now+timedelta(minutes=30)),
                                       'PREPARATION_RESULT_UNCONFIRMED')
            assert calls == ['/instagram/prepare']
            lease = repository.lease
            row = await admin.fetchrow('SELECT * FROM sns_publish.preparations WHERE request_id=$1',spec.request_id)
            observations = await admin.fetch('SELECT payload_hash,payload FROM sns_publish.preparation_observations WHERE token=$1',lease.token)
            if legacy:
                assert (row['state'],row['outcome']) == ('unknown','unknown') and not observations
            else:
                assert len(observations)==1
                body=json.loads(observations[0]['payload'])
                assert fingerprint(body)==observations[0]['payload_hash']==row['result_hash']
                assert 'PRIVATE' not in observations[0]['payload']
                assert body['trace']['meta_attempted'] is attempted
                assert body['trace']['outcome']==outcome
                assert body['trace']['prepare_call_id']==sent_payload['prepare_call_id']
                assert body['trace']['response_bound'] is not unbound
                expected = ('finished','prepared') if success else ('finished','permanent') if outcome=='PRECHECK_FAILED' else ('unknown','unknown')
                assert (row['state'],row['outcome'])==expected
                if not success:
                    trace=prepare_trace(lease,sent_payload,body['trace']['http_status'],raw_trace)
                    assert await repository.record_failure(lease,trace) is False
                    assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparation_observations WHERE token=$1',lease.token)==1
                    assert await admin.fetchval('SELECT result_hash FROM sns_publish.preparations WHERE request_id=$1',spec.request_id)==row['result_hash']
            if not success:
                assert not await admin.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.requests WHERE id=$1)',spec.request_id)
                await previous.rejects(repository.begin(spec,retry=True),'PREPARATION_RESTART_FORBIDDEN')
                await admin.execute('UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() WHERE id=$1',item.approval_id)
                try:
                    await admin.execute('INSERT INTO sns_publish.approvals SELECT $2,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256,approved_by,clock_timestamp(),clock_timestamp()+interval \'1 hour\',NULL FROM sns_publish.approvals WHERE id=$1',item.approval_id,uuid4())
                except asyncpg.PostgresError as error:
                    assert error.message=='SNS_REAPPROVAL_AFTER_PREPARE'
                else:
                    raise AssertionError('A failed preparation reopened approval')
            return repository,lease,sent_payload,raw_trace,row

        for outcome,attempted in (('PRECHECK_FAILED',False),('META_REJECTED',True),
                                  ('META_UNKNOWN',True),('META_UNKNOWN',None)):
            await exercise(outcome,attempted)
        await exercise('PRECHECK_FAILED',False,unbound=True)
        await exercise('META_UNKNOWN',None,unbound=True)
        await exercise('META_UNKNOWN',None,legacy=True)
        print('PASS: real SQL reserved-call traces preserve null/IDs and redact wire secrets; failures never retry, materialize or reapprove',flush=True)

        repository,lease,payload,response,before = await exercise('PREPARED',True,success=True)
        saved = await publications.get(lease.spec.request_id)
        assert saved['state']=='prepared' and saved['send_token'] is None
        assert json.loads(await admin.fetchval('SELECT payload FROM sns_publish.preparation_observations WHERE token=$1',lease.token))['trace']['container_id']=='400'
        failure={**response,'outcome':'META_UNKNOWN','error_code':'META_UNAVAILABLE',
                 'error':dict(code='META_UNAVAILABLE',message='PRIVATE',fields=[])}
        trace=prepare_trace(lease,payload,424,failure)
        assert await repository.record_failure(lease,trace) is False
        after=await admin.fetchrow('SELECT state,outcome,result_hash FROM sns_publish.preparations WHERE request_id=$1',lease.spec.request_id)
        assert (after['state'],after['outcome'],after['result_hash'])==(before['state'],before['outcome'],before['result_hash'])
        assert await admin.fetchval('SELECT count(*) FROM sns_publish.preparation_observations WHERE token=$1',lease.token)==2
        wrong={**failure,'prepare_call_id':str(uuid4())}
        try:
            prepare_trace(lease,payload,424,wrong)
        except Exception as error:
            assert getattr(error,'code',None)=='PREPARATION_REPLY_MISMATCH'
        else:
            raise AssertionError('Foreign call evidence was accepted')
        print('PASS: successful traces survive SQL rehydration; duplicate/late failure evidence cannot rewrite accepted plans or authorize publish',flush=True)
    finally:
        for pool in pools: await pool.close()
        await admin.close()


if __name__=='__main__':
    lifecycle.foundation.previous.launcher.run_database_checks=run
    raise SystemExit(lifecycle.foundation.previous.launcher.main())
