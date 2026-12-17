"""Read-only Backend/#121 consumer vectors in separate Python environments.

Run in a network-disabled container. Both Meta and HTTP between services are
in-process doubles; no JPEG registration, owner consent, R2 or publishing occurs.
"""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import AsyncMock
from uuid import uuid4


PRODUCER = r'''
import json,os,sys
for key in list(os.environ):
    if key.startswith(('OPENAI_','IG_')) or key=='LLM_SERVICE_TOKEN':
        os.environ.pop(key,None)
from app.main import app
from app.publishing.api import get_instagram_client_factory
from tests.test_instagram_api import _ClosingFakeMeta,use_preparer,http,AUTH,SERVICE_TOKEN,START,publish_requests
from tests.test_instagram import ok_id,status,meta_error
import httpx2
data=json.load(sys.stdin); case=data['case']; payload=data['payload']
os.environ['LLM_SERVICE_TOKEN']=SERVICE_TOKEN
if case=='prepared':
    meta=use_preparer(_ClosingFakeMeta(ok_id('400'),status('FINISHED')))
elif case=='precheck':
    meta=use_preparer(_ClosingFakeMeta())
elif case=='rejected':
    meta=use_preparer(_ClosingFakeMeta(meta_error(400,190,463)))
elif case=='unknown_none':
    meta=use_preparer(_ClosingFakeMeta(httpx2.ReadError('synthetic body loss')))
elif case=='unknown_id':
    created=httpx2.Response(200,json={'id':'400'},headers={'x-fb-request-id':'actual-wire-id'})
    meta=use_preparer(_ClosingFakeMeta(created,httpx2.ReadError('synthetic status loss')))
elif case=='unbound_internal':
    meta=_ClosingFakeMeta()
    def broken(): raise RuntimeError('synthetic factory failure')
    app.dependency_overrides[get_instagram_client_factory]=lambda:broken
else: raise AssertionError('Unknown synthetic vector')
preview=http.post('/instagram/preview',json={'store':payload['stores'][0]},headers=AUTH)
assert preview.status_code==200
response=http.post('/instagram/prepare',json=payload,headers=AUTH)
assert not publish_requests(meta)
print(json.dumps({'status':response.status_code,'body':response.json(),
                  'preview_caption':preview.json()['caption'],'meta_requests':len(meta.requests)}))
'''


async def vectors(args):
    sys.path.insert(0,str(args.backend_root))
    import httpx
    from app.services.sns_http import SNSHTTPAdapter
    from app.services.sns_preparation import PreparationSpec,PreparationLease
    from app.services.sns_prepare_response import SNSPrepareResponseDecoder
    from app.services.sns_prepare_trace import PrepareHTTPFailure
    from app.services.sns_publication import PublicationItem,fingerprint

    start=datetime(2026,12,16,8,tzinfo=timezone.utc)
    facts=dict(name='Synthetic truck',place='Synthetic square',
        start_at=start.isoformat(),end_at=(start+timedelta(hours=2)).isoformat(),
        post='Approved sample text',hashtags=[])
    expected={'prepared':('PREPARED',True),'precheck':('PRECHECK_FAILED',False),
              'rejected':('META_REJECTED',True),'unknown_none':('META_UNKNOWN',None),
              'unknown_id':('META_UNKNOWN',True),'unbound_internal':('META_UNKNOWN',None)}
    for case,(outcome,attempted) in expected.items():
        item=PublicationItem(uuid4(),uuid4(),uuid4(),1,1,uuid4(),'a'*64,'b'*64,'c'*64)
        spec=PreparationSpec(uuid4(),'17840000000000001',(item,),fingerprint(facts),start+timedelta(hours=2))
        lease=PreparationLease(spec,1,uuid4(),start+timedelta(seconds=60 if case=='precheck' else 960),
                               start+timedelta(seconds=1020),start+timedelta(seconds=1200))
        call=uuid4();expiry=start+timedelta(minutes=30)
        payload=dict(request_id=str(spec.request_id),prepare_call_id=str(call),
            deadline_at=lease.deadline_at.isoformat(),url_expires_at=expiry.isoformat(),
            images=['https://synthetic.invalid/image.jpg?sig=PRIVATE'],stores=[facts])
        env={k:v for k,v in os.environ.items() if not k.startswith(('OPENAI_','IG_','R2_'))}
        env['PYTHONPATH']=str(args.llm_root)
        producer=subprocess.run([str(args.llm_python),'-B','-c',PRODUCER],
            input=json.dumps(dict(case=case,payload=payload)),text=True,capture_output=True,
            cwd=args.llm_root,env=env,timeout=30)
        if producer.returncode:
            raise AssertionError('LLM synthetic producer failed: '+producer.stderr[-1500:])
        response=json.loads(producer.stdout)
        requests=[]
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self): yield json.dumps(response['body']).encode()
        def transport(request):
            requests.append(request)
            assert json.loads(request.content)==payload
            return httpx.Response(response['status'],headers={'content-type':'application/json'},stream=Stream())
        decoder=SNSPrepareResponseDecoder(clock_policy=AsyncMock(return_value=True),
            clock=lambda:start+timedelta(seconds=20))
        adapter=SNSHTTPAdapter('https://llm.invalid',token_provider=AsyncMock(return_value='x'*32),
            prepare_source=AsyncMock(return_value=payload),validate_prepare_request=AsyncMock(return_value=True),
            decode_prepare_response=decoder,reserve_prepare_call=AsyncMock(return_value=call),
            transport=httpx.MockTransport(transport))
        try:
            reply=await adapter.prepare(lease,url_expires_at=expiry)
        except PrepareHTTPFailure as error:
            assert case!='prepared'
            trace=error.trace
        else:
            assert case=='prepared' and reply.plan.caption==response['preview_caption']
            trace=reply.trace
        assert trace.outcome==outcome and trace.meta_attempted is attempted
        assert trace.request_id==spec.request_id and trace.prepare_call_id==call
        assert len(requests)==1
        if case=='unknown_id':
            assert trace.container_id=='400' and trace.meta_request_id=='actual-wire-id'
        if case=='unknown_none':
            assert trace.container_id is None and trace.meta_request_id is None
        if case=='unbound_internal':
            assert trace.response_bound is False
        print(json.dumps(dict(case=case,http=response['status'],outcome=trace.outcome,
            meta_attempted=trace.meta_attempted,caption_vector_matches=(case=='prepared'),
            backend_http_calls=len(requests),synthetic_meta_calls=response['meta_requests'],publish_calls=0)))


async def captured_fixtures(args):
    """Replay envelopes with only the producer's sample request ID mapped to UUID.

    The literal prep-0001 is an LLM sample, not a Backend-issued request UUID.
    Call IDs, trace fields, malformed values and timestamps remain unchanged.
    This is schema/correlation testing, not owner authorization or clock approval.
    """
    from copy import deepcopy
    from uuid import UUID
    import httpx
    from app.services.sns_http import SNSHTTPAdapter
    from app.services.sns_preparation import PreparationSpec, PreparationLease
    from app.services.sns_prepare_response import SNSPrepareResponseDecoder
    from app.services.sns_prepare_trace import PrepareHTTPFailure
    from app.services.sns_publication import PublicationItem, PublicationError, fingerprint

    directory=args.llm_root/'tests/fixtures/instagram_prepare'
    positive=json.loads((directory/'responses.json').read_text(encoding='utf-8'))
    negative=json.loads((directory/'decoder-negative.json').read_text(encoding='utf-8'))
    start=datetime(2026,12,16,8,tzinfo=timezone.utc)
    for name,record in list(positive.items())+list(negative.items()):
        is_negative=name in negative
        body=deepcopy(record['response_json'])
        request_id=uuid4()
        assert body['request_id']==record['request_identifiers']['request_id']=='prep-0001'
        body['request_id']=str(request_id)
        call=UUID(record['request_identifiers']['prepare_call_id'])
        item=PublicationItem(uuid4(),uuid4(),uuid4(),1,1,uuid4(),'a'*64,'b'*64,'c'*64)
        spec=PreparationSpec(request_id,'17840000000000001',(item,),fingerprint({'synthetic':True}),
                             start+timedelta(hours=2))
        lease=PreparationLease(spec,1,uuid4(),start+timedelta(seconds=960),
                               start+timedelta(seconds=1020),start+timedelta(seconds=1200))
        expiry=start+timedelta(minutes=30)
        payload=dict(request_id=str(request_id),prepare_call_id=str(call),
            deadline_at=lease.deadline_at.isoformat(),url_expires_at=expiry.isoformat(),
            images=['https://synthetic.invalid/image.jpg?sig=PRIVATE'])
        calls=[]
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self): yield json.dumps(body).encode()
        def transport(request):
            calls.append(request)
            return httpx.Response(record['http_status'],headers={'content-type':'application/json'},stream=Stream())
        adapter=SNSHTTPAdapter('https://llm.invalid',token_provider=AsyncMock(return_value='x'*32),
            prepare_source=AsyncMock(return_value=payload),validate_prepare_request=AsyncMock(return_value=True),
            decode_prepare_response=SNSPrepareResponseDecoder(clock_policy=AsyncMock(return_value=True),
                clock=lambda:start+timedelta(seconds=20)),
            reserve_prepare_call=AsyncMock(return_value=call),transport=httpx.MockTransport(transport),
            max_response_bytes=65536)
        rejected=False
        try:
            reply=await adapter.prepare(lease,url_expires_at=expiry)
        except PrepareHTTPFailure as error:
            assert not is_negative
            trace=error.trace
        except PublicationError:
            assert is_negative and name!='unregistered_field'
            rejected=True
        else:
            assert name in ('prepared','unregistered_field')
            assert reply.plan.caption==body['caption']
            trace=reply.trace
            assert 'unexpected_field' not in reply.data()
        if not rejected:
            assert trace.outcome==body['outcome'] and trace.meta_attempted is body['meta_attempted']
            assert trace.container_id==body['container_id'] and trace.meta_request_id==body['meta_request_id']
        assert len(calls)==1
        print(json.dumps(dict(fixture=name,source=record['source'],rejected=rejected,
            request_id_mapping='prep-0001 to synthetic Backend UUID',backend_http_calls=1,publish_calls=0)))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--llm-python',type=Path,required=True)
    parser.add_argument('--llm-root',type=Path,required=True)
    parser.add_argument('--backend-root',type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args()
    asyncio.run(vectors(args))
    asyncio.run(captured_fixtures(args))
    asyncio.run(jpeg_fixture(args))


async def jpeg_fixture(args):
    """#123 adapter replay of actual #121 JPEG request/response bytes."""
    import base64
    import hashlib
    import httpx
    from app.services.sns_publish_jpeg import LLMPublishJPEGClient,PublishJPEGProcessor
    fixture=json.loads((args.llm_root/'tests/fixtures/sns_jpeg.json').read_text(encoding='utf-8'))['normal']
    request=fixture['request_json']
    png=base64.b64decode(request['png_base64'],validate=True)
    calls=[]
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):yield json.dumps(fixture['response_json']).encode()
    def transport(message):
        calls.append(message)
        assert json.loads(message.content)==request
        return httpx.Response(fixture['http_status'],headers={'content-type':'application/json'},stream=Stream())
    client=LLMPublishJPEGClient('https://llm.invalid',convert_path='/instagram/convert-jpeg',
        token_provider=AsyncMock(return_value='x'*32),transport=httpx.MockTransport(transport))
    processor=PublishJPEGProcessor(client,concurrency=1)
    try:
        jpeg=await processor.convert(png,expected_png_sha256=request['expected_png_sha256'])
        assert jpeg.asset_sha256==fixture['response_json']['jpeg_sha256']==hashlib.sha256(jpeg.body).hexdigest()
        assert (jpeg.width,jpeg.height)==(80,100) and len(calls)==1
        print(json.dumps({'jpeg_fixture':'actual_121_normal','backend_adapter_calls':1,
                          'sha256_verified':True,'dimensions_verified':True,'publish_calls':0}))
    finally:await processor.aclose()


if __name__=='__main__':main()
