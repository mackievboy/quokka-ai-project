"""Offline caption handoff probe; run producer and consumer in separate environments.

Producer reads the existing caption vector JSON on stdin. Consumer reads the
producer JSON on stdin. Both write JSON to stdout. Run with network disabled and
without real credentials. Backend DB/authorization/storage are synthetic doubles;
an accepted changed caption is reported as a gap, never as a successful approval.
Consumer exits with status 2 when the pinned Backend caption gap is reproduced.
"""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID


START = datetime(2026, 12, 16, 8, tzinfo=timezone.utc)


def digest(caption):
    return sha256(caption.encode('utf-8')).hexdigest()


def produce(vectors):
    from app.main import app
    from app.publishing import api
    from app.publishing.api import get_instagram_client_factory
    from tests.test_instagram_api import (
        AUTH, SERVICE_TOKEN, _ClosingFakeMeta, http, post_prepare,
        prepare_body, publish_requests, use_preparer,
    )
    from tests.test_instagram import ok_id, status

    os.environ['LLM_SERVICE_TOKEN'] = SERVICE_TOKEN
    def blocked():
        raise AssertionError('Real Meta factory forbidden')
    records = []
    with patch.object(api, '_new_client', blocked):
        try:
            for index, vector in enumerate(vectors['cases']):
                app.dependency_overrides[get_instagram_client_factory] = blocked
                preview = http.post('/instagram/preview', json={'store': vector['store']}, headers=AUTH)
                assert preview.status_code == 200
                caption = preview.json()['caption']
                assert caption == vector['expected_caption']
                assert digest(caption) == vector['caption_sha256']
                meta = use_preparer(_ClosingFakeMeta(ok_id('400'), status('FINISHED')))
                payload = prepare_body(stores=[vector['store']])
                payload.update(request_id=str(UUID(int=100 + index)),
                    prepare_call_id=str(UUID(int=200 + index)),
                    deadline_at=(START + timedelta(seconds=960)).isoformat(),
                    url_expires_at=(START + timedelta(minutes=30)).isoformat(),
                    images=['https://synthetic.invalid/approved.jpg?fixture=1'])
                payload.pop('region', None)  # Match OwnerInstagram's single-store payload.
                prepared = post_prepare(payload)
                assert prepared.status_code == 200
                assert prepared.json()['caption'] == meta.form(0)['caption'] == caption
                assert len(meta.requests) == 2 and not publish_requests(meta)
                records.append(dict(name=vector['name'], payload=payload,
                    preview_caption=caption, caption_sha256=vector['caption_sha256'],
                    response=prepared.json(), meta_calls=2, publish_calls=0))
        finally:
            app.dependency_overrides.clear()
    return dict(scope='mock_meta_no_publication', records=records)


async def consume(data):
    import httpx
    from app.services import sns_preparation
    from app.services.sns_http import SNSHTTPAdapter
    from app.services.sns_owner import ApprovedInput, OwnerInstagram
    from app.services.sns_preparation import PreparationLease, PreparationSpec
    from app.services.sns_prepare_response import SNSPrepareResponseDecoder
    from app.services.sns_publication import PublicationError, PublicationItem, fingerprint

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return START if tz is not None else START.replace(tzinfo=None)

    results = []
    for index, record in enumerate(data['records']):
        item = PublicationItem(UUID(int=1), UUID(int=2), UUID(int=3), 1, 1,
            UUID(int=4), 'a' * 64, 'b' * 64, 'c' * 64)
        spec = PreparationSpec(UUID(record['payload']['request_id']), '17840000000000001',
            (item,), fingerprint(record['payload']['stores'][0]), START + timedelta(hours=2))
        lease = PreparationLease(spec, 1, UUID(int=300 + index),
            START + timedelta(seconds=960), START + timedelta(seconds=1020),
            START + timedelta(seconds=1200))
        source = ApprovedInput(spec, record['payload']['stores'][0])
        caption = record['preview_caption']
        mutations = {'original': caption, 'trailing_space': caption + ' ',
            'crlf': caption.replace('\n', '\r\n'), 'changed_text': caption + '\nUNAPPROVED'}
        original_hash = None
        for mutation, changed in mutations.items():
            saved = {}
            calls = []
            response = deepcopy(record['response'])
            response['caption'] = changed

            class Stream(httpx.AsyncByteStream):
                def __init__(self, body):
                    self.body = body

                async def __aiter__(self):
                    yield json.dumps(self.body).encode('utf-8')

            def transport(request):
                calls.append(request.url.path)
                if request.url.path == '/instagram/limit':
                    return httpx.Response(200, headers={'content-type': 'application/json'},
                        stream=Stream(dict(used=0, total=1, remaining=1, window_seconds=86400)))
                assert request.url.path == '/instagram/prepare', 'Publish must never be called'
                assert json.loads(request.content) == record['payload']
                return httpx.Response(200, headers={'content-type': 'application/json'}, stream=Stream(response))

            def adapter(**kwargs):
                decoder = kwargs['decode_prepare_response']
                assert isinstance(decoder, SNSPrepareResponseDecoder)
                decoder.clock = lambda: START + timedelta(seconds=20)
                return SNSHTTPAdapter('https://llm.invalid',
                    token_provider=AsyncMock(return_value='x' * 32),
                    transport=httpx.MockTransport(transport), **kwargs)

            async def get(_):
                if not saved:
                    raise PublicationError('PUBLICATION_NOT_FOUND')
                return saved

            async def materialize(_lease, plan):
                saved.update(plan=plan.data(), state='prepared', plan_hash=plan.sha256, media_id=None)
                return saved

            transaction = MagicMock()
            transaction.return_value.__aenter__.return_value = SimpleNamespace(
                fetchval=AsyncMock(return_value=spec.sha256))
            publications = SimpleNamespace(get=get, transaction=transaction)
            service = OwnerInstagram(publications, AsyncMock(return_value=source), spec.account_id,
                SimpleNamespace(adapter=adapter),
                AsyncMock(return_value=(record['payload']['images'][0],
                    START + timedelta(minutes=30), item.asset_sha256)), AsyncMock(return_value=True))
            service.preparations = SimpleNamespace(begin=AsyncMock(return_value=lease),
                reserve_call=AsyncMock(return_value=UUID(record['payload']['prepare_call_id'])),
                finish=AsyncMock(return_value=True), materialize=materialize,
                uncertain=AsyncMock(), record_failure=AsyncMock())
            with patch.object(sns_preparation, 'datetime', FrozenDatetime):
                result = await service.prepare(UUID(int=5), item.store_id, item.job_id)
            assert result['caption'] == changed
            assert calls == ['/instagram/limit', '/instagram/prepare']
            if mutation == 'original':
                assert digest(result['caption']) == record['caption_sha256']
                original_hash = result['plan_hash']
            stale_hash_blocked = None
            if mutation != 'original':
                assert digest(changed) != record['caption_sha256']
                try:
                    await service.approve(UUID(int=5), item.store_id, item.job_id, original_hash)
                except PublicationError as error:
                    assert error.code == 'INPUT_CHANGED'
                    stale_hash_blocked = True
                else:
                    raise AssertionError('Original plan hash must reject changed prepared plan')
            results.append(dict(vector=record['name'], mutation=mutation,
                matches_preview=changed == caption, caption_sha256=digest(changed),
                backend_prepare_accepted=True, original_plan_hash_blocks_approve=stale_hash_blocked,
                publish_calls=0))
    return dict(scope='real_owner_prepare_and_decoder_with_mock_authorization_and_persistence',
        approval_database_verified=False, results=results,
        caption_binding_gap=any(not row['matches_preview'] for row in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('producer', 'consumer'))
    parser.add_argument('--root', type=Path, required=True, help='LLM or Backend root for this phase')
    args = parser.parse_args()
    sys.path.insert(0, str(args.root.resolve()))
    for key in list(os.environ):
        if key.startswith(('OPENAI_', 'IG_', 'R2_')) or key == 'LLM_SERVICE_TOKEN':
            os.environ.pop(key, None)
    data = json.load(sys.stdin)
    output = produce(data) if args.phase == 'producer' else asyncio.run(consume(data))
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if output.get('caption_binding_gap'):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
