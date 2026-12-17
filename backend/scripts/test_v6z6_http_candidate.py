"""Linux-only compatibility with the checksum-pinned supplied HTTP server.

Uses synthetic engine/receipt/PNG, in-process ASGI and private temporary SQLite.
No worker adapter, launcher, CLI, model, shared DB, R2 or network is executed.
Run in an isolated preparation container with --network none and readonly ZIP.
"""
import asyncio
import base64
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
from zipfile import ZipFile


ZIP_SHA = 'c5c06a4ceb3c68d90bd38d023944c8f88dcab49b37e29472a3a1a352e5f95531'
RELEASE_SHA = 'daceae41e15af672f9360cc83c957b4797e974fd95d5443928886f041f0b4c5f'
SERVER_SHA = '92f9535ed33d4ce25b12896600334a439cb38941833144f6b94d382f0abbaee3'
WORKER_SHA = '475c6e715d8ebb241df6b2004fe07ea65296aaa4c9117879c3b675518f786bf9'
PREFIX = 'v6z6-http-service-20261216/'


async def check(server, root):
    import httpx
    from PIL import Image
    from quokka_image_validation import verify_bytes
    from app.services.ad_execution import Artifact, EnginePin, prepare_input
    from app.services.image_client import ImageAccess
    from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPError
    from app.services.v6z6_image_http import NativeHTTPRoute, PROFILE, V6ImageHTTP
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tests'))
    from test_llm_ad_execution import lease, result
    from test_service_adapters import BINDING, SNAPSHOT, settings

    stream = BytesIO()
    Image.new('RGB', (2, 3), (210, 70, 30)).save(stream, format='PNG')
    photo = stream.getvalue()
    photo_sha = hashlib.sha256(photo).hexdigest()
    binding = replace(BINDING.revision_binding(), source_sha256=photo_sha,
        engine=EnginePin(server.ENGINE, server.ENGINE_SHA))
    route = NativeHTTPRoute(binding, 'synthetic-http-test', RELEASE_SHA, WORKER_SHA)
    prepared = prepare_input(SNAPSHOT)
    saved = result(replace(lease(), binding=binding))
    saved = replace(saved, request_sha256=saved.prepared_sha256)
    request = dict(binding=route.input_binding, snapshot=SNAPSHOT, prepared=prepared,
        job=dict(product='Synthetic', facts='Synthetic', year=2026, state='ready',
            business=dict(mark='Synthetic', place='Synthetic', price='0', date='Synthetic', time='Synthetic')),
        photo_base64=base64.b64encode(photo).decode())
    artifact = Artifact('sns_final', 'image/png', len(photo), photo_sha, 2, 3)
    metadata = dict(content_type='image/png', byte_length=len(photo), sha256=photo_sha, width=2, height=3)
    token = 'SYNTHETIC_TEST_ONLY_TOKEN_NEVER_A_REAL_CREDENTIAL'
    expires = datetime.now(timezone.utc)+timedelta(minutes=5)
    admission = root/'admission'
    admission.write_bytes(b'closed\n')
    admission.chmod(0o600)
    config = server.Config(root/'state', str(binding.store_id), route.scope, str(binding.image_job_id),
        1, token, expires, RELEASE_SHA, admission, 'personal-live')
    view = dict(status='rendered', binding=route.input_binding, rendition=PROFILE,
        runtime_sha256=WORKER_SHA, simulated_transport=False, native_sns_sha256=photo_sha,
        receipt={'assets': {'final.png': metadata}}, brief_body_sha256=hashlib.sha256(saved.body).hexdigest())
    class SyntheticEngine:
        launcher_ready = True
        generation_ready = False
        runs = 0
        def admission_ready(self): return True
        def stage(self, received, brief):
            assert received == request and brief == saved.body
            work = config.state/'synthetic-work'
            (work/'results').mkdir(parents=True)
            (work/'results'/'final.png').write_bytes(photo)
            return work
        def run(self, work): self.runs += 1
        def view(self, work): return view
    engine = SyntheticEngine()
    app = server.create_app(config, engine)
    sends = []
    inner = httpx.ASGITransport(app=app)
    class LostAcceptedResponse(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            sends.append((req.method, req.url.path))
            response = await inner.handle_async_request(req)
            if req.method == 'POST' and response.status_code == 202:
                await response.aclose()
                raise httpx.ReadTimeout('SYNTHETIC_LOST_202', request=req)
            return response
        async def aclose(self): await inner.aclose()
    async def credentials(bound, purpose, remaining):
        assert bound == binding
        return ImageAccess(binding.store_id, route.scope, ServiceCredential(token, expires))
    def validate(bound, response):
        # Synthetic fixture only, not a production native receipt validator.
        return bound == binding and response == {**view, 'image_job_id':str(binding.image_job_id),
            'image_revision':1, 'retry_safe':False}
    async with app.router.lifespan_context(app):
        async with ServiceHTTP(settings(), transport=LostAcceptedResponse()) as http:
            client = V6ImageHTTP(http, route, credentials, validate, verify_bytes)
            await client.ready(binding, 3)
            print('PASS supplied server: closed scoped readiness / six request+response pins')
            admission.write_bytes(b'open\n')
            try:
                await client.submit(binding, request, saved, 3)
                raise AssertionError('expected simulated response loss')
            except Exception as error:
                assert getattr(error, 'request_state', None) == 'unknown', type(error).__name__
            # Wait for the local synthetic thread, never retry POST.
            for _ in range(100):
                if engine.runs: break
                await asyncio.sleep(.01)
            for _ in range(100):
                try:
                    await client.lookup(binding, 3)
                    break
                except Exception:
                    await asyncio.sleep(.01)
            else: raise AssertionError('synthetic result not available')
            assert engine.runs == 1 and sum(m == 'POST' for m,p in sends) == 1
            print('PASS supplied server: exact Brief / durable POST 202 loss / same-ID GET / no resubmit')
            # Explicit duplicate requests below exercise only rejection paths;
            # they are not automatic retries by the worker or transport.
            payload = dict(request=request, brief_body_base64=base64.b64encode(saved.body).decode())
            duplicate = await client._request(binding, 'submit', 'POST', client.path, 3,
                payload=payload, statuses=(409,))
            assert duplicate['error'] == 'LOOKUP_ONLY'
            payload['brief_body_base64'] = base64.b64encode(saved.body+b' ').decode()
            conflict = await client._request(binding, 'submit', 'POST', client.path, 3,
                payload=payload, statuses=(409,))
            assert conflict['error'] == 'JOB_INPUT_CONFLICT' and engine.runs == 1
            print('PASS supplied server: duplicate/conflicting input rejected / no second synthetic run')
            try:
                await client._request(binding, 'reconcile', 'GET', client.path+'-foreign', 3)
                raise AssertionError('foreign ID accepted')
            except ServiceHTTPError as error:
                assert error.status == 404
            print('PASS supplied server: foreign Image ID is not addressable')
            assert await client.asset(binding, artifact, 3) == (photo, 'image/png')
            print('PASS supplied server: asset MIME / length / ETag / SHA / actual PNG decoder')
            await client.ready(binding, 3)
            print('PASS supplied server: admission automatically closed after durable acceptance')
    # Verify persisted result survives server reconstruction without engine rerun.
    restarted = server.create_app(config, engine)
    async with restarted.router.lifespan_context(restarted):
        async with ServiceHTTP(settings(), transport=httpx.ASGITransport(app=restarted)) as http:
            client = V6ImageHTTP(http, route, credentials, validate, verify_bytes)
            await client.lookup(binding, 3)
            assert engine.runs == 1
            print('PASS supplied server: restart / same-ID persisted lookup / no regeneration')


def main(path):
    if sys.platform != 'linux': raise SystemExit('Linux isolation required')
    archive = Path(path).read_bytes()
    assert hashlib.sha256(archive).hexdigest() == ZIP_SHA, 'candidate ZIP mismatch'
    with TemporaryDirectory(prefix='quokka-http-conformance-') as temp:
        root = Path(temp)
        with ZipFile(BytesIO(archive)) as package:
            source = package.read(PREFIX+'serve_http.py')
            assert hashlib.sha256(source).hexdigest() == SERVER_SHA, 'server mismatch'
            assert hashlib.sha256(package.read(PREFIX+'release.json')).hexdigest() == RELEASE_SHA
            wheels = []
            for name in package.namelist():
                if name.startswith(PREFIX+'http-wheels/') and name.endswith('.whl'):
                    wheel = root/Path(name).name
                    wheel.write_bytes(package.read(name))
                    wheels.append(str(wheel))
            assert len(wheels) == 5
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-index', '--no-deps', '--root-user-action=ignore',
            '--disable-pip-version-check', '--target', str(root/'http-deps'), *wheels],
            check=True, stdout=subprocess.DEVNULL)
        sys.path.insert(0, str(root/'http-deps'))
        server = ModuleType('supplied_v6_http_candidate')
        sys.modules[server.__name__] = server
        exec(compile(source, 'checksum-pinned-serve_http.py', 'exec'), server.__dict__)
        asyncio.run(check(server, root))
        print('Synthetic conformance only; live generation / DB / R2 / Frontend NOT tested.')


if __name__ == '__main__': main(sys.argv[1])
