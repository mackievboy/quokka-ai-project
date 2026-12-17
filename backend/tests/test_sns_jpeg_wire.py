"""#121 wire metadata is evidence to verify, not a substitute for server hashes."""
import base64
import hashlib
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

import httpx

from app.services.sns_publish_jpeg import LLMPublishJPEGClient,PublishJPEGError,PublishJPEGProcessor
from test_sns_publish_jpeg import make_png,make_jpeg,_streaming_transport


class JPEGWireTests(IsolatedAsyncioTestCase):
    async def test_self_consistent_smaller_jpeg_is_rejected_against_original_png_dimensions(self):
        png=make_png(80,100)
        sha=hashlib.sha256(png).hexdigest()
        # All upstream claims match its actual output bytes. The additional
        # invariant is exact equality with the authorized PNG's raster dimensions.
        for width,height in ((40,50),(79,99),(79,100),(80,99)):
            jpeg=make_jpeg(width,height)
            calls=[]
            def respond(request):
                calls.append(request)
                return httpx.Response(200,json=dict(jpeg_base64=base64.b64encode(jpeg).decode(),
                    jpeg_sha256=hashlib.sha256(jpeg).hexdigest(),source_png_sha256=sha,
                    width=width,height=height,byte_length=len(jpeg)))
            client=LLMPublishJPEGClient('https://llm.invalid',convert_path='/instagram/convert-jpeg',
                token_provider=AsyncMock(return_value='x'*32),transport=_streaming_transport(respond))
            processor=PublishJPEGProcessor(client,concurrency=1)
            try:
                with self.subTest(size=(width,height)),self.assertRaises(PublishJPEGError) as error:
                    await processor.convert(png,expected_png_sha256=sha)
                self.assertEqual(error.exception.code,'PUBLISH_IMAGE_UNSUPPORTED')
                self.assertEqual(len(calls),1)
            finally:await processor.aclose()

    async def test_required_hash_size_and_dimensions_must_match_actual_jpeg(self):
        png,jpeg=make_png(80,100),make_jpeg(80,100)
        sha=hashlib.sha256(png).hexdigest()
        envelope=dict(jpeg_base64=base64.b64encode(jpeg).decode(),jpeg_sha256=hashlib.sha256(jpeg).hexdigest(),
                      source_png_sha256=sha,width=80,height=100,byte_length=len(jpeg))
        for mutation in ({'jpeg_sha256':'0'*64},{'source_png_sha256':'0'*64},{'width':81},
                         {'height':True},{'byte_length':len(jpeg)+1},{'jpeg_sha256':None}):
            calls=[]
            def respond(request):
                calls.append(request)
                self.assertEqual(set(json.loads(request.content)),{'png_base64','expected_png_sha256'})
                return httpx.Response(200,json={**envelope,**mutation})
            client=LLMPublishJPEGClient('https://llm.invalid',convert_path='/instagram/convert-jpeg',
                token_provider=AsyncMock(return_value='x'*32),transport=_streaming_transport(respond))
            with self.subTest(mutation=tuple(mutation)),self.assertRaises(PublishJPEGError):
                await client.convert_png_to_jpeg(png,source_png_sha256=sha)
            self.assertEqual(len(calls),1)

    async def test_invalid_source_hash_or_producer_input_limit_blocks_before_http(self):
        calls=[]
        def respond(request):calls.append(request);raise AssertionError('Must not call HTTP')
        client=LLMPublishJPEGClient('https://llm.invalid',convert_path='/instagram/convert-jpeg',
            token_provider=AsyncMock(return_value='x'*32),transport=_streaming_transport(respond))
        for png,sha in ((b'bad','x'),(b'bad','0'*64),(b'x'*(5*1024*1024+1),'0'*64)):
            with self.assertRaises(PublishJPEGError):
                await client.convert_png_to_jpeg(png,source_png_sha256=sha)
        self.assertEqual(calls,[])
