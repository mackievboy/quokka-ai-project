"""Exercise the CLI with synthetic identities, a pseudo terminal and no live Auth."""

from contextlib import ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import pty
import tempfile
import termios
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

import issue_owner_otp as otp


USER_ID = '0e84dd52-ae02-405c-8a1e-d2d12803bbc8'
OTHER_ID = 'e5e37410-7975-41d1-aea1-8648d2a7f930'
EMAIL = 'quokka-pr66-smoke-0011223344556677@example.com'
OTHER_EMAIL = 'quokka-pr66-smoke-8899aabbccddeeff@example.com'
IDENTITY = {'user_id': USER_ID, 'email': EMAIL}


class IdentityTest(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        directory = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        self.target, self.approved = directory / 'target.json', directory / 'approved.json'
        contexts.enter_context(patch.multiple(otp, ACCOUNT_FILE=self.target, APPROVED_ACCOUNT_FILE=self.approved))
        original_fstat = os.fstat

        def root_owned(fd):
            return SimpleNamespace(st_mode=original_fstat(fd).st_mode, st_uid=0, st_gid=0)

        contexts.enter_context(patch.object(otp.os, 'fstat', side_effect=root_owned))
        self.write_identity(self.target, IDENTITY)
        self.write_identity(self.approved, IDENTITY)

    @staticmethod
    def write_identity(path, record):
        path.write_text(json.dumps(record), encoding='utf-8')
        path.chmod(0o600)

    def test_check_account_only_looks_up_the_approved_identity(self):
        headers = {'apikey': 'test-only-placeholder'}
        reply = {'id': USER_ID, 'email': EMAIL, 'email_confirmed_at': 'fixture', 'role': 'authenticated',
                 'app_metadata': {'provider': 'email'}}
        with patch.object(otp.os, 'geteuid', return_value=0), \
                patch.object(otp, 'admin_headers', return_value=headers), \
                patch.object(otp, 'auth_request', return_value=reply) as auth, redirect_stdout(io.StringIO()):
            otp.main(['--check-account'])
        auth.assert_called_once_with('/auth/v1/admin/users/' + USER_ID, headers)

    def test_valid_looking_mismatches_never_contact_auth(self):
        with patch.object(otp.os, 'geteuid', return_value=0), patch.object(otp, 'admin_headers') as headers, \
                patch.object(otp, 'auth_request') as auth:
            for other in ({'user_id': OTHER_ID, 'email': EMAIL}, {'user_id': USER_ID, 'email': OTHER_EMAIL}):
                with self.subTest(other=other):
                    self.write_identity(self.target, other)
                    with self.assertRaises(otp.CommandError):
                        otp.main(['--check-account'])
        headers.assert_not_called()
        auth.assert_not_called()

    def test_bad_approval_files_fail_closed(self):
        self.approved.chmod(0o644)
        with self.assertRaises(otp.CommandError):
            otp.read_account()
        self.approved.unlink()
        with self.assertRaises(otp.CommandError):
            otp.read_account()
        self.approved.symlink_to(self.target)
        with self.assertRaises(otp.CommandError):
            otp.read_account()

    def test_issue_uses_approved_pair_before_reading_credentials(self):
        self.write_identity(self.target, {**IDENTITY, 'email': OTHER_EMAIL})
        with patch.object(otp, 'run_private', return_value=b''), \
                patch.object(otp, 'admin_headers') as headers, patch.object(otp, 'issue_code') as issue:
            with self.assertRaises(otp.CommandError):
                otp.encrypt_code(b'0' * 294)
        headers.assert_not_called()
        issue.assert_not_called()


class TerminalTest(unittest.TestCase):
    def test_only_enter_allows_the_command_to_request_the_code(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, slave)
        self.addCleanup(os.close, master)
        previous = termios.tcgetattr(slave)
        code = b'314159'
        for key in (b'x', b'\r'):
            with self.subTest(key=key), patch.object(otp, 'begin_terminal', return_value=os.dup(slave)), \
                    patch.object(otp.os, 'read', return_value=key), \
                    patch.object(otp, 'obtain_code', return_value=code) as obtain, \
                    patch.object(otp, 'display_code') as display:
                if key == b'\r':
                    otp.main([])
                    obtain.assert_called_once_with()
                    display.assert_called_once()
                    self.assertEqual(display.call_args.args[1], code)
                else:
                    with self.assertRaises(otp.CommandError):
                        otp.main([])
                    obtain.assert_not_called()
                    display.assert_not_called()
            self.assertEqual(termios.tcgetattr(slave), previous)
            self.assertNotIn(code, os.read(master, 4096))

    def test_eligible_auth_response_is_scoped_to_one_recovery_request(self):
        headers = {'apikey': 'test-only-placeholder'}
        account = {'id': USER_ID, 'email': EMAIL, 'email_confirmed_at': 'fixture', 'role': 'authenticated',
                   'app_metadata': {'provider': 'email'}}
        reply = {'user': account, 'properties': {'email_otp': '314159'}}
        with patch.object(otp, 'auth_request', side_effect=[account, reply]) as auth:
            self.assertEqual(otp.issue_code(USER_ID, EMAIL, headers), b'314159')
        self.assertEqual(auth.call_args_list, [
            call('/auth/v1/admin/users/' + USER_ID, headers),
            call('/auth/v1/admin/generate_link', headers, {'type': 'recovery', 'email': EMAIL}),
        ])
        with patch.object(otp, 'auth_request', return_value={**account, 'email': OTHER_EMAIL}) as auth:
            with self.assertRaises(otp.CommandError):
                otp.issue_code(USER_ID, EMAIL, headers)
        auth.assert_called_once_with('/auth/v1/admin/users/' + USER_ID, headers)


if __name__ == '__main__':
    unittest.main()
