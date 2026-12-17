"""Actual authenticated R2 GET adapter with synthetic credentials/MockTransport."""
from datetime import datetime,timedelta,timezone
import hashlib
import unittest
from uuid import uuid4

import httpx

from app.security.store_access import OwnerError
from app.services.source_assets import OriginalUpload,original_key
from app.services.storage import R2PrivateStore,WriteCredentials


class Repository:
    def __init__(self):
        self.actor,self.store,self.asset=uuid4(),uuid4(),uuid4()
        self.revoked=False;self.calls=0
        self.body=b'synthetic-original-bytes'
    async def get(self,actor,store,asset,*,completed=False):
        self.calls+=1
        if self.revoked or (actor,store,asset)!=(self.actor,self.store,self.asset):
            raise OwnerError('SOURCE_ASSET_NOT_FOUND')
        return dict(id=self.asset,store_id=self.store,content_type='image/jpeg',byte_length=len(self.body),
            sha256=hashlib.sha256(self.body).hexdigest())


class OriginalDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def check(self,kind):
        repo=Repository();methods=[]
        async def credentials(key,remaining):
            self.assertEqual(key,original_key(repo.store,repo.asset))
            return WriteCredentials(key,'synthetic-id','synthetic-secret','synthetic-session',
                datetime.now(timezone.utc)+timedelta(minutes=1))
        def remote(request):
            methods.append(request.method)
            self.assertTrue(request.headers['authorization'].startswith('AWS4-HMAC-SHA256'))
            if kind=='missing': return httpx.Response(404)
            if kind=='revoked': repo.revoked=True
            body=repo.body if kind!='tampered' else b'other-bytes'
            return httpx.Response(200,content=body,headers={'content-type':'image/jpeg'})
        async with R2PrivateStore('https://'+'a'*32+'.r2.cloudflarestorage.com','synthetic-originals',credentials,
                max_bytes=10485760,transport=httpx.MockTransport(remote)) as storage:
            service=OriginalUpload(repo,storage)
            if kind=='ok':
                self.assertEqual(await service.download(repo.actor,repo.store,repo.asset,remaining=1),repo.body)
                self.assertEqual(repo.calls,2)
            else:
                with self.assertRaises(OwnerError) as failure:
                    await service.download(repo.actor,repo.store,repo.asset,remaining=1)
                self.assertEqual(failure.exception.code,'SOURCE_ASSET_NOT_FOUND' if kind=='revoked' else 'SERVICE_UNAVAILABLE')
        self.assertEqual(methods,['GET'])

    async def test_authenticated_get_matches_hash_without_put(self): await self.check('ok')
    async def test_missing_object_does_not_trigger_put_or_fake_success(self): await self.check('missing')
    async def test_tampered_object_is_not_served(self): await self.check('tampered')
    async def test_revocation_during_get_discards_returned_bytes(self): await self.check('revoked')
