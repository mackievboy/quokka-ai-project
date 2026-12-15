"""CLI/config guards; test archives contain only synthetic, inert Python code."""
from contextlib import redirect_stderr,redirect_stdout
from datetime import datetime,timedelta,timezone
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import ssl
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch
import zipfile

from app.services.ad_execution import ExecutionError
from app.services.image_readiness_only import ENGINE_VERSION,ENGINE_SHA256,RUNTIME_REVISION,RUNTIME_SHA256

SCRIPT=Path(__file__).resolve().parents[1]/'scripts/check_image_readiness_only.py'
spec=importlib.util.spec_from_file_location('_readiness_cli_under_test',SCRIPT)
cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)


class ReadinessOnlyCLITests(unittest.TestCase):
    def setUp(self):
        parent=SCRIPT.parents[1]/'.venv';parent.mkdir(exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(prefix='readiness-test-',dir=parent)
        self.root=Path(self.temporary.name).resolve()
        self.assertTrue(self.root.is_relative_to(parent.resolve()))
        self.addCleanup(self.temporary.cleanup)
        self.token=self.root/'token';self.token.write_text('synthetic-test-token\n',encoding='ascii')
        self.profile=self.root/'private.json'
        self.value=dict(origin='https://readiness.invalid',ca_file=str(self.root/'ca.pem'),token_file=str(self.token),
            token_expires_at=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat(),store_id='10000000-0000-4000-a000-000000000001',
            scope='test-scope',engine_version=ENGINE_VERSION,engine_sha256=ENGINE_SHA256,runtime_revision=RUNTIME_REVISION,
            runtime_sha256=RUNTIME_SHA256,timeout_seconds=2,connect_seconds=1,max_response_bytes=4096)

    def write_profile(self,value=None):
        self.profile.write_text(json.dumps(self.value if value is None else value),encoding='utf-8')

    def test_explicit_profile_uses_verified_tls_and_private_file_credential(self):
        self.write_profile()
        context=ssl.create_default_context()
        with patch.object(cli.ssl,'create_default_context',return_value=context) as ca:
            settings,route,credential=cli.load_profile(self.profile)
        ca.assert_called_once_with(cafile=self.value['ca_file'])
        self.assertTrue(settings.tls_context.check_hostname)
        self.assertEqual(settings.tls_context.verify_mode,ssl.CERT_REQUIRED)
        self.assertEqual(route.scope,'test-scope')
        self.assertEqual(credential.token,'synthetic-test-token')
        self.assertNotIn(credential.token,repr(credential))

    def test_duplicate_unknown_oversized_profile_keys_rejected(self):
        for data in [b'{"origin":"first","origin":"second"}',json.dumps({**self.value,'extra':'private'}).encode(),b'x'*16385]:
            self.profile.write_bytes(data)
            with self.subTest(data_length=len(data)),self.assertRaises((ValueError,ExecutionError)):cli.load_profile(self.profile)

    def test_relative_paths_http_bad_pin_expired_or_multiline_token_rejected(self):
        for change in [dict(token_file='relative-token'),dict(ca_file='relative-ca'),dict(origin='http://readiness.invalid'),
                dict(runtime_revision='x051-ocr-service-rc2'),dict(token_expires_at='2020-01-01T00:00:00Z')]:
            self.write_profile({**self.value,**change})
            with patch.object(cli.ssl,'create_default_context',return_value=ssl.create_default_context()):
                with self.subTest(change=change),self.assertRaises((ValueError,ExecutionError)):cli.load_profile(self.profile)
        self.write_profile();self.token.write_text('first\nsecond',encoding='ascii')
        with patch.object(cli.ssl,'create_default_context',return_value=ssl.create_default_context()):
            with self.assertRaises((ValueError,ExecutionError)):cli.load_profile(self.profile)

    def make_archive(self,extra=None):
        content={'readiness_contract.py':b'from release_pin import verify_release\nasync def check_readiness(*args, **kwargs): return {}\n',
            'release_pin.py':b'def verify_release(value): pass\n',
            'serve_readiness.py':b'raise AssertionError("must never import the server")\n',
            'requirements.txt':b'# synthetic\n','../local-design/engine_policy.py':b'# synthetic policy\n'}
        manifest=dict(runtime=RUNTIME_REVISION,files={name:hashlib.sha256(data).hexdigest() for name,data in content.items()})
        release=json.dumps(manifest).encode()
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            for name,data in content.items():
                resolved='local-design/engine_policy.py' if name.startswith('../') else RUNTIME_REVISION+'/'+name
                archive.writestr(resolved,data)
            archive.writestr(RUNTIME_REVISION+'/release.json',release)
            if extra:
                for name,data in extra.items():archive.writestr(name,data)
        # Preserve the production pinned size while testing synthetic trusted bytes.
        raw=stream.getvalue()
        with zipfile.ZipFile(stream,'a') as archive:archive.comment=b'p'*(11177-len(raw))
        raw=stream.getvalue();self.assertEqual(len(raw),11177)
        package=self.root/'synthetic.zip';package.write_bytes(raw)
        return package,hashlib.sha256(raw).hexdigest(),hashlib.sha256(release).hexdigest()

    def test_only_manifest_verified_contract_imports_and_module_cache_cleans_up(self):
        package,digest,runtime=self.make_archive()
        before=set((SCRIPT.parents[1]/'.venv').glob('ready-only-package-*'))
        with patch.object(cli,'PACKAGE_SHA256',digest),patch.object(cli,'RUNTIME_SHA256',runtime):
            with cli.load_checker(package) as checker:self.assertTrue(callable(checker))
        self.assertNotIn('_approved_readiness_only_contract',sys.modules)
        self.assertNotIn('release_pin',sys.modules)
        self.assertEqual(set((SCRIPT.parents[1]/'.venv').glob('ready-only-package-*')),before)

    def test_zip_tampering_and_path_traversal_fail_before_import(self):
        package,digest,runtime=self.make_archive()
        with self.assertRaises(ValueError):
            with cli.load_checker(package):pass  # Production digest rejects synthetic ZIP.
        package,digest,runtime=self.make_archive({'../escape.py':b'raise AssertionError()'})
        with patch.object(cli,'PACKAGE_SHA256',digest),patch.object(cli,'RUNTIME_SHA256',runtime):
            with self.assertRaises(ValueError):
                with cli.load_checker(package):pass
        self.assertFalse((SCRIPT.parents[1]/'.venv/escape.py').exists())

    def test_existing_release_pin_cache_is_never_reused_or_overwritten(self):
        package,digest,runtime=self.make_archive();existing=ModuleType('release_pin')
        with patch.dict(sys.modules,{'release_pin':existing}),patch.object(cli,'PACKAGE_SHA256',digest):
            with self.assertRaises(ValueError):
                with cli.load_checker(package):pass
            self.assertIs(sys.modules['release_pin'],existing)

    def test_cli_failure_never_echoes_private_values(self):
        out,err=io.StringIO(),io.StringIO()
        with redirect_stdout(out),redirect_stderr(err),patch.object(cli,'load_profile',side_effect=ValueError('secret-token private-origin')):
            result=cli.main(['--profile',str(self.profile),'--approved-package-zip',str(self.root/'private.zip')])
        self.assertEqual(result,1)
        self.assertEqual(out.getvalue(),'')
        self.assertNotIn('secret-token',err.getvalue());self.assertNotIn('private-origin',err.getvalue())
