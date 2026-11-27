"""Mock SQL connectivity, TLS enforcement and cleanup; never connect to a database."""

import asyncio
import ssl
import traceback
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg

from app.core.config import ConfigurationError, load_database_settings
from app.core.database import close_database, open_database


def fake_pool():
    connection = MagicMock()
    connection.fetchval = AsyncMock(return_value=1)
    transaction = MagicMock()
    transaction.__aenter__ = AsyncMock()
    transaction.__aexit__ = AsyncMock(return_value=False)
    connection.transaction.return_value = transaction
    lease = MagicMock()
    lease.__aenter__ = AsyncMock(return_value=connection)
    lease.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value = lease
    pool.close = AsyncMock()
    return pool, connection, lease, transaction


class DatabaseConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = load_database_settings(
            None, {"DATABASE_URL": "postgresql://fake:fake_password@db.example.invalid/fake_db?pgbouncer=true"}
        )

    async def test_probe_uses_verified_tls_and_only_readonly_select_one(self):
        pool, connection, lease, transaction = fake_pool()
        with patch("app.core.database.asyncpg.create_pool", AsyncMock(return_value=pool)) as create:
            self.assertIs(await open_database(self.settings), pool)
        kwargs = create.call_args.kwargs
        self.assertTrue(kwargs["ssl"].check_hostname)
        self.assertEqual(kwargs["ssl"].verify_mode, ssl.CERT_REQUIRED)
        self.assertGreaterEqual(kwargs["ssl"].minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertEqual(kwargs["min_size"], 0)
        self.assertEqual(kwargs["max_size"], 5)
        self.assertEqual(kwargs["statement_cache_size"], 0)
        self.assertEqual(kwargs["server_settings"]["default_transaction_read_only"], "on")
        self.assertNotIn("pgbouncer", kwargs)
        self.assertNotIn("dsn", kwargs)
        pool.acquire.assert_called_once_with(timeout=10.0)
        connection.transaction.assert_called_once_with(readonly=True)
        connection.fetchval.assert_awaited_once_with("SELECT 1")
        lease.__aexit__.assert_awaited_once()
        transaction.__aexit__.assert_awaited_once()
        pool.terminate.assert_not_called()

    async def test_connection_failure_does_not_expose_credentials_in_traceback(self):
        errors = (
            asyncpg.InvalidPasswordError("fake_password"),
            OSError("fake_password"),
            ssl.SSLCertVerificationError("fake_password"),
            TimeoutError("fake_password"),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with patch("app.core.database.asyncpg.create_pool", AsyncMock(side_effect=error)):
                    with self.assertRaises(RuntimeError) as caught:
                        await open_database(self.settings)
                self.assertNotIn("fake_password", "".join(traceback.format_exception(caught.exception)))

    async def test_failed_probe_releases_connection_and_terminates_pool(self):
        for outcome in ("exception", "wrong_result"):
            with self.subTest(outcome=outcome):
                pool, connection, lease, transaction = fake_pool()
                if outcome == "exception":
                    connection.fetchval.side_effect = asyncpg.PostgresError("fake_password")
                else:
                    connection.fetchval.return_value = None
                with patch("app.core.database.asyncpg.create_pool", AsyncMock(return_value=pool)):
                    with self.assertRaises(RuntimeError) as caught:
                        await open_database(self.settings)
                self.assertNotIn("fake_password", str(caught.exception))
                pool.terminate.assert_called_once()
                lease.__aexit__.assert_awaited_once()
                transaction.__aexit__.assert_awaited_once()

    async def test_cancelled_probe_cleans_up_and_propagates_cancellation(self):
        pool, connection, lease, transaction = fake_pool()
        connection.fetchval.side_effect = asyncio.CancelledError()
        with patch("app.core.database.asyncpg.create_pool", AsyncMock(return_value=pool)):
            with self.assertRaises(asyncio.CancelledError):
                await open_database(self.settings)
        pool.terminate.assert_called_once()
        lease.__aexit__.assert_awaited_once()

    async def test_invalid_ca_file_fails_before_network_without_path_leak(self):
        settings = load_database_settings(
            None,
            {"DATABASE_URL": "postgresql://fake:fake_password@db.example.invalid/fake_db",
             "DATABASE_SSL_ROOT_CERT": str(Path("fake_password") / "missing.pem")},
        )
        with patch("app.core.database.asyncpg.create_pool", AsyncMock()) as create:
            with self.assertRaises(ConfigurationError) as caught:
                await open_database(settings)
        create.assert_not_awaited()
        self.assertNotIn("fake_password", str(caught.exception))

    async def test_graceful_shutdown(self):
        pool, *_ = fake_pool()
        await close_database(pool, 0.1)
        pool.close.assert_awaited_once()
        pool.terminate.assert_not_called()

    async def test_shutdown_timeout_or_error_forces_cleanup_without_secret_logs(self):
        for error in (TimeoutError("fake_password"), OSError("fake_password")):
            with self.subTest(error=type(error).__name__):
                pool, *_ = fake_pool()
                pool.close.side_effect = error
                with self.assertLogs("app.core.database", level="WARNING") as logs:
                    await close_database(pool, 0.1)
                pool.terminate.assert_called_once()
                self.assertNotIn("fake_password", "".join(logs.output))

    async def test_real_shutdown_deadline_cancels_wait_and_terminates(self):
        pool, *_ = fake_pool()

        async def blocked_close():
            await asyncio.Event().wait()

        pool.close.side_effect = blocked_close
        with self.assertLogs("app.core.database", level="WARNING"):
            await close_database(pool, 0.01)
        pool.terminate.assert_called_once()

    async def test_shutdown_cancellation_is_not_swallowed(self):
        pool, *_ = fake_pool()
        pool.close.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await close_database(pool, 0.1)
        pool.terminate.assert_called_once()
