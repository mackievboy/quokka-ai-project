"""Run the real harness cleanup with fake binaries/processes, no DB or sockets."""

import importlib.util
import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/test_public_read_postgres.py"
spec = importlib.util.spec_from_file_location("postgres_cleanup_check", SCRIPT)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class PostgreSQLHarnessCleanupTests(unittest.TestCase):
    def run_harness(self, *, stop_fails):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "backend").mkdir()
            binary = root / "bin"
            binary.mkdir()
            suffix = ".exe" if os.name == "nt" else ""
            for name in ("initdb", "pg_ctl"):
                (binary / (name + suffix)).touch()
            commands = []

            def command(arguments, **kwargs):
                commands.append(arguments)
                if Path(arguments[0]).stem == "initdb":
                    Path(arguments[arguments.index("-D") + 1]).mkdir()
                return SimpleNamespace(returncode=1 if stop_fails and "stop" in arguments else 0)

            def tls_material(folder):
                (folder / "server.key").write_text("synthetic-not-a-real-key", encoding="ascii")
                certificate = folder / "server.crt"
                certificate.touch()
                return certificate

            with (
                patch.object(harness, "ROOT", root),
                patch.object(harness.subprocess, "run", side_effect=command),
                patch.object(harness, "create_local_tls_material", side_effect=tls_material),
                patch.object(harness, "run_database_checks", new=lambda *args: None),
                patch.object(harness.asyncio, "run", return_value=None),
                patch.object(harness.socket, "socket") as probe,
                patch("sys.argv", [str(SCRIPT), "--bin-dir", str(binary)]),
                patch("sys.stdout", io.StringIO()),
            ):
                probe.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 54321)
                if stop_fails:
                    with self.assertRaisesRegex(RuntimeError, "^LOCAL_POSTGRES_COMMAND_FAILED$"):
                        harness.main()
                else:
                    self.assertEqual(harness.main(), 0)

            self.assertTrue(any("stop" in arguments for arguments in commands))
            folders = list((root / "backend/.venv").glob("public-read-pg-*"))
            self.assertEqual(len(folders), 1)
            self.assertFalse((folders[0] / "server.key").exists())
            self.assertFalse((folders[0] / "password").exists())

    def test_normal_stop_removes_temporary_key(self):
        self.run_harness(stop_fails=False)

    def test_failed_stop_still_removes_key_and_propagates_stop_failure(self):
        self.run_harness(stop_fails=True)
