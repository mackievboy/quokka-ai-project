"""Explicit private profile + verified Image package; GET /readyz only, no .env."""
import argparse
import asyncio
from datetime import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import ssl
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ad_execution import EnginePin
from app.services.image_client import ImageRoute
from app.services.image_ready_check import check_image_ready
from app.services.llm_client import _json
from app.services.service_http import ServiceCredential, ServiceHTTP, ServiceHTTPSettings


def load_profile(path):
    with path.open('rb') as stream:
        raw = stream.read(16385)
    if len(raw) > 16384: raise ValueError()
    value = _json(raw)
    expected = {'origin', 'ca_file', 'token_file', 'token_expires_at',
                'store_id', 'scope', 'engine_version', 'engine_sha256',
                'runtime_revision', 'runtime_sha256', 'timeout_seconds',
                'connect_seconds', 'max_response_bytes'}
    if type(value) is not dict or set(value) != expected: raise ValueError()
    # Paths are deliberately absolute: working-directory changes cannot swap profiles.
    for key in ('ca_file', 'token_file'):
        if not isinstance(value[key], str) or not Path(value[key]).is_absolute(): raise ValueError()
    context = ssl.create_default_context(cafile=value['ca_file'])
    settings = ServiceHTTPSettings(value['origin'], value['timeout_seconds'],
        value['connect_seconds'], 1, value['max_response_bytes'], 1, context)
    route = ImageRoute(UUID(value['store_id']), value['scope'],
        EnginePin(value['engine_version'], value['engine_sha256']), 'live', 1)
    with Path(value['token_file']).open('rb') as stream:
        token_bytes = stream.read(8195)
    if len(token_bytes) > 8194: raise ValueError()
    credential = ServiceCredential(token_bytes.decode('ascii').rstrip('\r\n'),
        datetime.fromisoformat(value['token_expires_at']))
    return value, settings, route, credential


def load_validator(root, store_id, scope):
    root = root.resolve(strict=True)
    manifest = root / 'RC2_HANDOFF_SHA256SUMS'
    lines = manifest.read_text(encoding='utf-8').splitlines()
    if not 1 <= len(lines) <= 100: raise ValueError()
    seen = set()
    for line in lines:
        digest, name = line.split(maxsplit=1)
        name = name.lstrip('*')
        source = (root / name).resolve(strict=True)
        if (not source.is_relative_to(root) or source in seen
                or not source.is_file() or source.stat().st_size > 100*1024*1024):
            raise ValueError()
        seen.add(source)
        with source.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest: raise ValueError()
    file = root / 'pipeline-c/engine-host/x051-ocr-service-rc2/readback_validation.py'
    if file.resolve(strict=True) not in seen: raise ValueError()
    # root is operator-supplied, trusted, complete extracted handoff. The manifest
    # checks integrity, not authorship: verify the ZIP against the approved digest first.
    spec = importlib.util.spec_from_file_location('_approved_rc2_readback', file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ReadbackValidation(store_id, scope).ready_validator


async def run(profile, package):
    value, settings, route, credential = load_profile(profile)
    validator = load_validator(package, route.store_id, route.scope)
    async with ServiceHTTP(settings) as http:
        return await check_image_ready(http, route, credential,
            runtime_revision=value['runtime_revision'], runtime_sha256=value['runtime_sha256'],
            ready_validator=validator, timeout_seconds=value['timeout_seconds'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--verified-handoff-root', type=Path, required=True)
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        print('Python 3.12 is required.', file=sys.stderr)
        return 2
    try:
        result = asyncio.run(run(args.profile, args.verified_handoff_root))
    except Exception:
        print('Image ready check failed; verify approved configuration and package privately.', file=sys.stderr)
        return 1
    print(json.dumps({'checks': result}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
