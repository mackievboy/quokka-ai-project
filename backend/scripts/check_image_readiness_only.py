"""Pinned read-only Image package + private profile; one GET only, no server start."""
import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import ssl
import stat
import sys
import tempfile
import zipfile
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.image_readiness_only import (PACKAGE_SHA256, RUNTIME_REVISION, RUNTIME_SHA256,
    ReadinessOnlyRoute, check_readiness_only)
from app.services.llm_client import _json
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPSettings


def load_profile(path):
    with path.open('rb') as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError()
    value = _json(raw)
    keys = {'origin','ca_file','token_file','token_expires_at','store_id','scope','engine_version',
            'engine_sha256','runtime_revision','runtime_sha256','timeout_seconds','connect_seconds','max_response_bytes'}
    if type(value) is not dict or set(value) != keys:
        raise ValueError()
    for key in ('ca_file','token_file'):
        if type(value[key]) is not str or not Path(value[key]).is_absolute():
            raise ValueError()
    route = ReadinessOnlyRoute(UUID(value['store_id']), value['scope'], value['engine_version'],
        value['engine_sha256'], value['runtime_revision'], value['runtime_sha256'])
    context = ssl.create_default_context(cafile=value['ca_file'])
    settings = ServiceHTTPSettings(value['origin'], value['timeout_seconds'], value['connect_seconds'],
                                   1, value['max_response_bytes'], 1, context)
    with Path(value['token_file']).open('rb') as stream:
        token_bytes = stream.read(8195)
    if len(token_bytes) > 8194:
        raise ValueError()
    credential = ServiceCredential(token_bytes.decode('ascii').rstrip('\r\n'),
        datetime.fromisoformat(value['token_expires_at']))
    credential.remaining(datetime.now(timezone.utc))
    return settings, route, credential


@contextmanager
def load_checker(package_zip):
    """Import only the approved immutable ZIP; never import/start the server.

    The full ZIP digest is pinned to the reviewed #69 handoff, not provided by
    the private profile. Manifest verification includes transitive local policy.
    """
    with package_zip.open('rb') as stream:
        raw = stream.read(11178)
    if len(raw) != 11177 or hashlib.sha256(raw).hexdigest() != PACKAGE_SHA256:
        raise ValueError()
    if 'release_pin' in sys.modules:
        raise ValueError()  # Never reuse another candidate's import cache.
    parent = Path(__file__).resolve().parents[1] / '.venv'
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ready-only-package-', dir=parent) as temporary:
        root = Path(temporary).resolve()
        if not root.is_relative_to(parent.resolve()):
            raise ValueError()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            files = archive.infolist()
            if not 1 <= len(files) <= 32 or sum(f.file_size for f in files) > 256*1024:
                raise ValueError()
            seen = set()
            for item in files:
                name = PurePosixPath(item.filename)
                target = (root / item.filename).resolve()
                if (name.is_absolute() or '..' in name.parts or '\\' in item.filename
                        or not target.is_relative_to(root) or item.filename.lower() in seen
                        or stat.S_ISLNK(item.external_attr >> 16)):
                    raise ValueError()
                seen.add(item.filename.lower())
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.read(item))
        source = root / RUNTIME_REVISION
        release_bytes = (source/'release.json').read_bytes()
        if hashlib.sha256(release_bytes).hexdigest() != RUNTIME_SHA256:
            raise ValueError()
        manifest = _json(release_bytes)
        required = {'readiness_contract.py','release_pin.py','serve_readiness.py','requirements.txt',
                    '../local-design/engine_policy.py'}
        if (set(manifest) != {'runtime','files'} or manifest['runtime'] != RUNTIME_REVISION
                or type(manifest['files']) is not dict or set(manifest['files']) != required):
            raise ValueError()
        for name, expected in manifest['files'].items():
            target = (source/name).resolve(strict=True)
            if not target.is_relative_to(root) or hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                raise ValueError()
        module_name = '_approved_readiness_only_contract'
        if module_name in sys.modules:
            raise ValueError()
        sys.path.insert(0, str(source))
        try:
            spec = importlib.util.spec_from_file_location(module_name, source/'readiness_contract.py')
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            module.verify_release(RUNTIME_SHA256)
            yield module.check_readiness
        finally:
            sys.path.remove(str(source))
            sys.modules.pop(module_name, None)
            loaded = sys.modules.get('release_pin')
            if loaded is not None and Path(loaded.__file__).resolve().is_relative_to(root):
                sys.modules.pop('release_pin')


async def run(profile, package):
    settings, route, credential = load_profile(profile)
    with load_checker(package) as checker:
        async with ServiceHTTP(settings) as http:
            return await check_readiness_only(http, route, credential, checker=checker,
                                             timeout_seconds=settings.timeout_seconds)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--approved-package-zip', type=Path, required=True)
    args = parser.parse_args(argv)
    if sys.version_info[:2] != (3, 12):
        print('Python 3.12 is required.', file=sys.stderr)
        return 2
    try:
        result = asyncio.run(run(args.profile, args.approved_package_zip))
    except Exception:
        print('Readiness-only check failed; verify the approved handoff and private configuration.', file=sys.stderr)
        return 1
    print(json.dumps({'checks':result}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
