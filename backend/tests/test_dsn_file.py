import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from app.core.config import ConfigurationError
from app.core.dsn_file import _allowed, read_dsn_file


class DsnPermissionsTests(TestCase):
    def info(self, *, uid=0, gid=1008, mode=0o440, links=1):
        return SimpleNamespace(st_uid=uid, st_gid=gid, st_mode=stat.S_IFREG | mode,
                               st_nlink=links, st_size=100)

    def test_root_group_read_only_and_owner_private_are_accepted(self):
        self.assertTrue(_allowed(self.info(), 1007, {1008}))
        self.assertTrue(_allowed(self.info(uid=1007, mode=0o600), 1007, {1008}))
        self.assertTrue(_allowed(self.info(uid=1007, mode=0o400), 1007, {1008}))

    def test_other_group_world_read_group_write_foreign_owner_hardlink_are_denied(self):
        for info, groups in [(self.info(), {1007}), (self.info(mode=0o444), {1008}),
                             (self.info(mode=0o460), {1008}), (self.info(uid=1009), {1008}),
                             (self.info(links=2), {1008})]:
            self.assertFalse(_allowed(info, 1007, groups))

    @skipUnless(os.name == 'posix', 'POSIX file security is required for live DSN reading')
    def test_real_file_rejects_symlink_prefix_multiline_and_hardlink_without_values(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'dsn'
            secret = 'postgresql://example:synthetic@localhost/postgres?sslmode=verify-full'
            file.write_text(secret + '\n')
            file.chmod(0o600)
            self.assertEqual(read_dsn_file(file), secret)
            link = Path(directory) / 'link'
            link.symlink_to(file)
            with self.assertRaises(ConfigurationError):
                read_dsn_file(link)
            for value in ('DATABASE_URL=' + secret, secret + '\n' + secret):
                file.write_text(value)
                with self.assertRaises(ConfigurationError) as caught:
                    read_dsn_file(file)
                self.assertNotIn('synthetic', str(caught.exception))
            link.unlink()
            os.link(file, link)
            with self.assertRaises(ConfigurationError):
                read_dsn_file(file)
