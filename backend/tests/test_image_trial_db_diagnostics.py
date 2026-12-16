"""Diagnostic lifecycle and redaction; no database, credentials or external calls."""
import asyncio
from contextlib import asynccontextmanager, redirect_stderr
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import asyncpg

from app.services.image_trial_db_diagnostics import TrialDBDiagnostics, exception_chain
from app.services import image_trial_runtime


class Connection:
    def __init__(self):
        self.callbacks = set()

    def add_query_logger(self, callback):
        self.callbacks.add(callback)

    def remove_query_logger(self, callback):
        self.callbacks.remove(callback)


class Pool:
    def __init__(self, *, release_delay=0):
        self.connection = Connection()
        self.release_delay = release_delay
        self.release_started = False

    @asynccontextmanager
    async def acquire(self, **kwargs):
        try:
            yield self.connection
        finally:
            self.release_started = True
            await asyncio.sleep(self.release_delay)


class TrialDBDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.records = []
        self.trace = TrialDBDiagnostics("execution", uuid4(), 1, command_timeout_seconds=10,
                                        sink=self.records.append)

    async def test_success_records_acquire_transaction_and_release_in_order(self):
        pool = Pool()
        async with self.trace.wrap_pool(pool).acquire(timeout=10) as connection:
            self.assertEqual(len(connection.callbacks), 1)
        self.assertEqual(connection.callbacks, set())
        self.assertEqual([(r["phase"], r["event"]) for r in self.records], [
            ("acquire", "start"), ("acquire", "finish"),
            ("transaction", "start"), ("transaction", "finish"),
            ("release", "start"), ("release", "finish"),
        ])

    async def test_query_failure_preserves_exception_and_detaches_logger(self):
        pool = Pool()
        error = asyncpg.UndefinedTableError("SYNTHETIC_SECRET must not be logged")
        with self.assertRaises(asyncpg.UndefinedTableError) as caught:
            async with self.trace.wrap_pool(pool).acquire(timeout=10):
                raise error
        self.assertIs(caught.exception, error)
        self.assertEqual(pool.connection.callbacks, set())
        self.assertTrue(pool.release_started)
        event = next(r for r in self.records if r["event"] == "error")
        self.assertEqual(event["phase"], "transaction")
        self.assertEqual(event["causes"][0]["sqlstate"], "42P01")
        self.assertNotIn("SYNTHETIC_SECRET", json.dumps(self.records))

    async def test_release_timeout_is_distinct_from_successful_transaction(self):
        pool = Pool(release_delay=0.05)
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.01):
                async with self.trace.wrap_pool(pool).acquire(timeout=10):
                    pass
        self.assertEqual(pool.connection.callbacks, set())
        self.assertTrue(any(r["phase"] == "transaction" and r["event"] == "finish" for r in self.records))
        event = next(r for r in self.records if r["phase"] == "release" and r["event"] == "error")
        self.assertEqual(event["causes"][0]["type"], "CancelledError")

    async def test_caller_cancellation_releases_connection_and_preserves_cancel(self):
        pool = Pool()
        entered = asyncio.Event()

        async def run():
            async with self.trace.wrap_pool(pool).acquire(timeout=10):
                entered.set()
                await asyncio.Future()

        task = asyncio.create_task(run())
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(pool.connection.callbacks, set())
        self.assertTrue(pool.release_started)

    def test_logged_query_never_reads_args_or_connection_parameters(self):
        class Record:
            query = "SELECT 'SYNTHETIC_SECRET', password FROM secret_table"
            elapsed = 0.1
            exception = asyncpg.UndefinedTableError("SYNTHETIC_SECRET")
            timeout = None

            def __getattr__(self, key):
                raise AssertionError("Private driver field accessed")

        self.trace.query_done(Record())
        rendered = json.dumps(self.records)
        for secret in ("SYNTHETIC_SECRET", "password", "secret_table", "SELECT '"):
            self.assertNotIn(secret, rendered)
        self.assertEqual(self.records[-1]["timeout_seconds"], 10)
        self.assertEqual(self.records[-1]["causes"][0]["sqlstate"], "42P01")

    def test_callback_failure_is_contained_instead_of_exposing_driver_record(self):
        class BrokenRecord:
            @property
            def query(self):
                raise ValueError("SYNTHETIC_SECRET")

        self.trace.query_done(BrokenRecord())
        self.assertEqual(self.records[-1]["phase"], "diagnostic_callback")
        self.assertNotIn("SYNTHETIC_SECRET", json.dumps(self.records))

    def test_driver_transaction_commands_with_semicolon_are_classified(self):
        for command, phase in (("COMMIT;", "commit"), ("ROLLBACK;", "rollback"),
                               ("BEGIN;", "begin"), ("START TRANSACTION;", "begin")):
            self.trace.query_done(SimpleNamespace(query=command, elapsed=0.01, exception=None, timeout=None))
            self.assertEqual(self.records[-1]["phase"], phase)
            self.assertIn("timestamp_utc", self.records[-1])

    def test_exception_with_broken_diagnostic_attribute_preserves_safe_type(self):
        class BrokenAttribute(Exception):
            @property
            def code(self):
                raise ValueError("SYNTHETIC_SECRET")

        self.assertEqual(exception_chain(BrokenAttribute()), [{"type": "BrokenAttribute"}])

    async def test_broken_output_does_not_change_database_body(self):
        def broken(record):
            raise OSError("SYNTHETIC_SECRET")

        trace = TrialDBDiagnostics("source", uuid4(), 1, sink=broken)
        pool = Pool()
        async with trace.wrap_pool(pool).acquire(timeout=10):
            pass
        self.assertTrue(pool.release_started)

    def test_exception_chain_is_bounded_and_omits_messages(self):
        first = TimeoutError("SYNTHETIC_SECRET")
        second = asyncio.CancelledError("SYNTHETIC_SECRET")
        first.__context__ = second
        second.__context__ = first
        self.assertEqual(exception_chain(first), [{"type": "TimeoutError"}, {"type": "CancelledError"}])

    def test_cli_reports_sanitized_original_chain(self):
        error = RuntimeError("SYNTHETIC_SECRET")
        error.__context__ = TimeoutError("postgresql://SYNTHETIC_SECRET")
        output = io.StringIO()
        with (
            patch.object(image_trial_runtime, "import_module", return_value=SimpleNamespace(build=lambda: object())),
            patch.object(image_trial_runtime, "run_trial", new_callable=AsyncMock, side_effect=error),
            redirect_stderr(output),
        ):
            self.assertEqual(image_trial_runtime.main(["--factory", "synthetic:build", "advance"]), 1)
        text = output.getvalue()
        self.assertIn("RuntimeError", text)
        self.assertIn("TimeoutError", text)
        self.assertNotIn("SYNTHETIC_SECRET", text)
