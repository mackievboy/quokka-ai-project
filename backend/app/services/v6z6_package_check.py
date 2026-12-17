"""Offline package check and optional single LLM health GET. Never generate."""
import argparse
import asyncio
import hashlib
from importlib.metadata import version
from importlib.resources import files
import json
from pathlib import Path
import ssl

from app.services.ad_execution import ExecutionError, digest
from app.services.llm_client import _json
from app.services.service_http import ServiceHTTP, ServiceHTTPSettings, budget
from app.services.v6z6_validation import _image_packages


def verify_packages():
    try:
        import quokka_llm_contracts as contracts
        if (version('quokka-llm-contracts'), contracts.VERSION, contracts.BRIEF_VERSION) != (
                '0.1.0', '0.1.0', 'v6z6'):
            raise ValueError()
        if any(not callable(getattr(contracts, name, None)) for name in (
                'validate_request', 'validate_response', 'post_limits')):
            raise ValueError()
        _image_packages()
    except Exception:
        raise ExecutionError('V6_VALIDATION_PACKAGES_REQUIRED') from None
    return True


def check_image_intake_contracts(manifest_body, approved_sha256):
    """Compare exact installed module bytes; never normalize a producer pin.

    This is contract compatibility only, not verification of the complete Image
    runtime, author package, parent chain, service approval or HTTP handoff.
    """
    modules = ('__init__.py', 'api.py', 'codes.py', 'facts.py', 'limits.py', 'schemas.py', 'text.py')
    try:
        digest(approved_sha256)
        if type(manifest_body) is not bytes or not 0 < len(manifest_body) <= 32768:
            raise ValueError()
        if hashlib.sha256(manifest_body).hexdigest() != approved_sha256:
            raise ValueError()
        manifest = _json(manifest_body)
        hashes = manifest['contract_module_sha256']
        if manifest['contracts_version'] != '0.1.0' or type(hashes) is not dict or set(hashes) != set(modules):
            raise ValueError()
        for value in hashes.values():
            digest(value)
        package = files('quokka_llm_contracts')
        conflicts = tuple(name for name in modules
            if hashlib.sha256((package/name).read_bytes()).hexdigest() != hashes[name])
    except Exception:
        raise ExecutionError('IMAGE_INTAKE_MANIFEST_REJECTED') from None
    if conflicts:
        raise ExecutionError('IMAGE_LLM_MODULE_PIN_MISMATCH', conflicts)
    return True


async def check_llm_contracts(http, remaining):
    """Public health is version diagnostics, not auth or remote termination proof."""
    verify_packages()
    if type(http) is not ServiceHTTP:
        raise ExecutionError('INVALID_SERVICE_CONFIGURATION')
    response = await http.request('GET', '/health', remaining=budget(remaining), limit=4096)
    if (type(response) is not dict or response.get('status') != 'ok'
            or response.get('contracts_version') != '0.1.0'):
        raise ExecutionError('LLM_CONTRACT_VERSION_MISMATCH')
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--llm-origin', help='approved HTTPS origin; no generation is performed')
    parser.add_argument('--ca-file', help='approved TLS CA; certificate checks cannot be disabled')
    parser.add_argument('--image-intake-manifest', help='private approved intake release.json path')
    parser.add_argument('--image-intake-sha256', help='separately approved raw manifest SHA-256')
    args = parser.parse_args(argv)
    packages_verified = False
    checked = False
    image_checked = False
    try:
        verify_packages()
        packages_verified = True
        if args.image_intake_manifest and args.image_intake_sha256:
            path = Path(args.image_intake_manifest)
            if not path.is_absolute():
                raise ValueError()
            with path.open('rb') as stream:
                raw = stream.read(32769)
            image_checked = check_image_intake_contracts(raw, args.image_intake_sha256)
        elif args.image_intake_manifest or args.image_intake_sha256:
            raise ValueError()
        if args.llm_origin:
            tls = ssl.create_default_context(cafile=args.ca_file)
            settings = ServiceHTTPSettings(args.llm_origin, 10, 2, 16384, 4096, 1, tls)
            async def check():
                async with ServiceHTTP(settings) as http:
                    return await check_llm_contracts(http, 10)
            checked = asyncio.run(check())
        elif args.ca_file:
            raise ValueError()
    except Exception as error:
        allowed = {'V6_VALIDATION_PACKAGES_REQUIRED', 'IMAGE_INTAKE_MANIFEST_REJECTED',
            'IMAGE_LLM_MODULE_PIN_MISMATCH', 'LLM_CONTRACT_VERSION_MISMATCH'}
        code = error.code if isinstance(error, ExecutionError) and error.code in allowed else 'V6_PREFLIGHT_REJECTED'
        print(json.dumps({'packages_verified': packages_verified, 'llm_version_checked': checked,
            'image_intake_contracts_verified': image_checked, 'live_generation_ready': False, 'error_code': code}))
        return 1
    print(json.dumps({'packages_verified': True, 'llm_version_checked': checked,
        'image_intake_contracts_verified': image_checked,
        'live_generation_ready': False, 'image_http_handoff_verified': False}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
