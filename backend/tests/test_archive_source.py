"""Synthetic archive provenance checks; no shared files, APIs or credentials."""
import base64
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from app.services.archive_source import ApprovedFixture, ArchiveSources, FixtureFacts, PrivateJPEGFiles
from app.services.ad_execution import ExecutionError
from test_service_adapters import SNAPSHOT, BINDING, ENGINE

APPROVED={BINDING.store_id:ENGINE}

BODY=b'\xff\xd8\xffsynthetic-jpeg'
SHA=hashlib.sha256(BODY).hexdigest()


def fixture(snapshot=None):
    s=deepcopy(SNAPSHOT if snapshot is None else snapshot)
    m=s['menus'][0]
    facts=FixtureFacts(m['name'],m['price'],datetime.fromisoformat(s['session']['start_at']),
                       datetime.fromisoformat(s['session']['end_at']),s['session']['place_name'])
    start=facts.start_at.astimezone(timezone(timedelta(hours=9)))
    end=facts.end_at.astimezone(timezone(timedelta(hours=9)))
    job=dict(product=facts.product,year=start.year,business=dict(place=facts.place,
        price=f'{facts.price:,}원',date=f'{start.month}월 {start.day}일({"월화수목금토일"[start.weekday()]})',
        time=f'{start:%H:%M}–{end:%H:%M}'),design_brief={'keep':['shape']})
    request=json.dumps(dict(job=job,
        photo_base64=base64.b64encode(BODY).decode(),photo_sha256=SHA)).encode()
    return ApprovedFixture(uuid4(),request,hashlib.sha256(request).hexdigest(),SHA,facts)


class FixtureTests(unittest.TestCase):
    def test_pinned_release_and_exact_facts(self):
        value=fixture()
        self.assertEqual(value.job()['design_brief'],{'keep':['shape']})
        value.facts.check(SNAPSHOT)

    def test_changed_release_hash_photo_or_duplicate_key_rejected(self):
        value=fixture()
        duplicate=value.request_bytes.replace(b'"job":',b'"job":{},"job":',1)
        for changed in (replace(value,request_sha256='0'*64),
                        replace(value,source_sha256='0'*64),
                        replace(value,request_bytes=duplicate,request_sha256=hashlib.sha256(duplicate).hexdigest())):
            with self.subTest(),self.assertRaises((ExecutionError,ValueError)):
                changed.job()

    def test_semantic_changes_do_not_get_repaired(self):
        for area,key,val in [('session','place_name','Other place'),
                             ('session','end_at','2026-12-12T13:00:00Z')]:
            s=deepcopy(SNAPSHOT);s[area][key]=val
            with self.assertRaises(ExecutionError):fixture().facts.check(s)

    def test_reviewed_facts_must_match_release_not_only_snapshot(self):
        value=fixture()
        for key,new in [('product','Other meal'),('year',2027)]:
            data=json.loads(value.request_bytes);data['job'][key]=new
            body=json.dumps(data).encode()
            with self.assertRaises(ExecutionError):
                replace(value,request_bytes=body,request_sha256=hashlib.sha256(body).hexdigest()).job()
        with self.assertRaises(ExecutionError):
            replace(value,facts=replace(value.facts,price=999)).job()
        for key,val in [('price',999),('name','Other meal'),('is_sold_out',True)]:
            s=deepcopy(SNAPSHOT);s['menus'][0][key]=val
            with self.assertRaises(ExecutionError):fixture().facts.check(s)


class SourceTests(unittest.IsolatedAsyncioTestCase):
    def test_engine_approval_is_explicit_independent_and_immutable(self):
        from app.services.ad_execution import EnginePin
        config=dict(APPROVED)
        source=ArchiveSources(None,approved_engines=config,read_blob=AsyncMock(),verify_bytes=lambda *a,**k:True)
        bad=EnginePin(ENGINE.version,'f'*64)
        config[BINDING.store_id]=bad
        source._require_engine(BINDING.store_id,ENGINE)
        with self.assertRaises(ExecutionError):source._require_engine(BINDING.store_id,bad)
        with self.assertRaises(ExecutionError):source._require_engine(uuid4(),ENGINE)
        for invalid in ({},None,{BINDING.store_id:'not a pin'}):
            with self.assertRaises(ValueError):
                ArchiveSources(None,approved_engines=invalid,read_blob=AsyncMock(),verify_bytes=lambda *a,**k:True)

    async def test_submission_requires_authorization_not_only_handler_uuid(self):
        source=ArchiveSources(None,approved_engines=APPROVED,read_blob=AsyncMock(),verify_bytes=lambda *a,**k:True)
        handler=uuid4()
        row={'handler_id':handler,'submission_sha256':'a'*64,'image_job_id':uuid4()}
        prepared=__import__('types').SimpleNamespace(submission_sha256='a'*64,submission={'job':{'fixture':True}})
        source.resolver=lambda actor:AsyncMock(return_value=prepared)
        source._row=AsyncMock(return_value=row)
        with self.assertRaises(ExecutionError):
            await source.authorized_submission(uuid4(),BINDING.revision_binding(),handler_id=handler,
                authorize=AsyncMock(return_value=False),remaining=1)
        with self.assertRaises(ExecutionError):
            await source.authorized_submission(uuid4(),BINDING.revision_binding(),handler_id=uuid4(),
                authorize=AsyncMock(return_value=True),remaining=1)
        result=await source.authorized_submission(uuid4(),BINDING.revision_binding(),handler_id=handler,
            authorize=AsyncMock(return_value=True),remaining=1)
        self.assertEqual(result['submission'],prepared.submission)
        self.assertEqual(result['image_job_id'],str(row['image_job_id']))

    async def test_private_file_reader_uses_uuid_only_and_bounded_real_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            key=uuid4();path=Path(folder)/(str(key)+'.jpg');path.write_bytes(BODY)
            reader=PrivateJPEGFiles(folder)
            self.assertEqual(await reader(key,remaining=2),BODY)
            self.assertEqual(path.read_bytes(),BODY)
            with self.assertRaises(ExecutionError):await reader('../outside',remaining=2)
            with self.assertRaises(ExecutionError):await reader(uuid4(),remaining=2)
            path.write_bytes(b'')
            with self.assertRaises(ExecutionError):await reader(key,remaining=2)

    async def test_decoder_is_mandatory_and_integrity_precedes_decoder(self):
        calls=[]
        sources=ArchiveSources(None,approved_engines=APPROVED,read_blob=AsyncMock(),verify_bytes=lambda *a,**k:calls.append(True))
        asset=dict(sha256=SHA,byte_length=len(BODY),width=2,height=2)
        await sources._decode(asset,BODY)
        self.assertEqual(calls,[True])
        for body in (b'bad',BODY+b'x'):
            with self.assertRaises(ExecutionError):await sources._decode(asset,body)
        self.assertEqual(calls,[True])
        for invalid in (None,False):
            with self.assertRaises(ValueError):ArchiveSources(None,approved_engines=APPROVED,read_blob=AsyncMock(),verify_bytes=invalid)

    async def test_false_or_async_decoder_fails_closed(self):
        asset=dict(sha256=SHA,byte_length=len(BODY))
        for decoder in (lambda *a,**k:False,AsyncMock(return_value=True)):
            sources=ArchiveSources(None,approved_engines=APPROVED,read_blob=AsyncMock(),verify_bytes=decoder)
            with self.assertRaises(ExecutionError):await sources._decode(asset,BODY)

    async def test_archive_never_allows_generation_or_reader_registration(self):
        sources=ArchiveSources(None,approved_engines=APPROVED,read_blob=AsyncMock(),verify_bytes=lambda *a,**k:True)
        resolve=sources.resolver(uuid4())
        with self.assertRaises(ExecutionError) as error:
            await resolve(None,purpose='generate',remaining=1)
        self.assertEqual(error.exception.code,'ARCHIVE_EXECUTION_DISABLED')
        with self.assertRaises(ExecutionError):
            async with sources.transaction(uuid4(),write=True):self.fail()
        sources.read_blob.assert_not_called()

    async def test_revocation_during_blob_read_prevents_handoff(self):
        sources=ArchiveSources(None,approved_engines=APPROVED,read_blob=AsyncMock(return_value=BODY),verify_bytes=lambda *a,**k:True)
        sources._row=AsyncMock(side_effect=[dict(blob_id=uuid4(),sha256=SHA,byte_length=len(BODY)),
                                             ExecutionError('ARCHIVE_SOURCE_REJECTED')])
        with self.assertRaises(ExecutionError):
            await sources.resolver(uuid4())(None,purpose='read',remaining=1)
        self.assertEqual(sources._row.await_count,2)
