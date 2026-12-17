"""Reject untrusted lock identities before touching the database."""
import unittest
from unittest.mock import AsyncMock

from app.services.sns_locking import lock_publication_account
from app.services.sns_publication import PublicationError


class PublicationAccountLockTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_account_never_reaches_database(self):
        connection = AsyncMock()
        for account in (None, 1, True, '', '1' * 33, '1:other', "1'; SELECT 1", '1\n'):
            with self.subTest(account_type=type(account).__name__), self.assertRaises(PublicationError):
                await lock_publication_account(connection, account)
        connection.execute.assert_not_awaited()
