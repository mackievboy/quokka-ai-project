"""Security preflight behavior with synthetic metadata; never contacts a DB."""

import asyncio
import contextlib
import io
import json
import runpy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import asyncpg

from app.security.public_read_db import (ALLOWED_COLUMNS, GROUP, IDENTITY_SQL,
    ROLES_METADATA_SQL, READER,
    audit_public_reader, audit_thumbnail_reader,
    matches_development_project, thumbnail_columns, verify_fixture_visibility)


class Savepoint:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class MetadataConnection:
    def __init__(self, *, thumbnails=False):
        self.calls = []
        self.reader, self.group = READER, GROUP
        self.identity = dict(current_role=READER, session_role=READER, read_only=True, row_security=True)
        self.roles = [dict(rolname=name, rolsuper=False, rolbypassrls=False, rolcreaterole=False,
            rolcreatedb=False, rolreplication=False, rolcanlogin=name == READER) for name in (READER, GROUP)]
        allowed = thumbnail_columns() if thumbnails else ALLOWED_COLUMNS
        self.columns = [dict(schema_name="public", table_name=table, column_name=column,
            can_read=True, can_write=False) for table, columns in allowed.items() for column in columns]
        self.tables = [dict(schema_name="public", table_name=table, relkind="r",
            relrowsecurity=True, relforcerowsecurity=True, table_select=False, can_write=False)
            for table in allowed]
        self.schemas = []
        self.owns = False

    async def fetchrow(self, query, *args):
        self.calls.append(query)
        if query == IDENTITY_SQL:
            assert not args
            return self.identity
        assert query == ROLES_METADATA_SQL and args == (self.reader, self.group)
        allowed = (len(self.roles) == 2 and {r["rolname"] for r in self.roles} == {self.reader, self.group}
            and all(not any(r[k] for k in ("rolsuper", "rolbypassrls", "rolcreaterole", "rolcreatedb", "rolreplication"))
                    and r["rolcanlogin"] == (r["rolname"] == self.reader) for r in self.roles))
        return {"roles": json.dumps(self.roles), "metadata": json.dumps(dict(
            schema_create_allowed=bool(self.schemas), owns_objects=self.owns,
            columns=self.columns, tables=self.tables)) if allowed else None}


class PublicReadRoleAuditTests(unittest.IsolatedAsyncioTestCase):
    def connection(self):
        return MetadataConnection()

    async def audit(self, connection):
        return await audit_public_reader(connection)

    async def test_restricted_role_with_exact_column_grants_passes_preflight(self):
        self.assertTrue((await self.audit(self.connection())).passed)

    async def test_admin_or_set_role_session_is_rejected_before_object_inspection(self):
        for current, session in (("postgres", "postgres"), (READER, "postgres"), (GROUP, READER)):
            connection = self.connection()
            connection.identity.update(current_role=current, session_role=session)
            result = await self.audit(connection)
            self.assertEqual(result.findings, ("RESTRICTED_LOGIN_REQUIRED",))
            self.assertEqual(connection.calls, [IDENTITY_SQL])

    async def test_disabled_read_only_or_rls_context_is_rejected(self):
        for flag in ("read_only", "row_security"):
            connection = self.connection()
            connection.identity[flag] = False
            self.assertFalse((await self.audit(connection)).passed)
            self.assertEqual(connection.calls, [IDENTITY_SQL])

    async def test_direct_or_inherited_privileged_attributes_are_rejected(self):
        for index in (0, 1):
            for flag in ("rolsuper", "rolbypassrls", "rolcreaterole", "rolcreatedb", "rolreplication"):
                connection = self.connection()
                connection.roles[index][flag] = True
                self.assertIn("PRIVILEGED_ROLE", (await self.audit(connection)).findings)
                self.assertEqual(connection.calls, [IDENTITY_SQL, ROLES_METADATA_SQL])

    async def test_membership_allows_no_other_set_role_path(self):
        connection = self.connection()
        connection.roles.append({**connection.roles[1], "rolname": "pg_read_all_data"})
        result = await self.audit(connection)
        self.assertIn("UNEXPECTED_ROLE_MEMBERSHIP", result.findings)

    async def test_group_cannot_be_a_login_role(self):
        connection = self.connection()
        connection.roles[1]["rolcanlogin"] = True
        self.assertIn("UNEXPECTED_LOGIN_ATTRIBUTE", (await self.audit(connection)).findings)

    async def test_effective_public_schema_create_or_ownership_is_rejected(self):
        for attribute, value, finding in (("schemas", [{"nspname": "public"}], "SCHEMA_CREATE_ALLOWED"),
                                           ("owns", True, "OBJECT_OWNERSHIP")):
            connection = self.connection()
            setattr(connection, attribute, value)
            self.assertIn(finding, (await self.audit(connection)).findings)

    async def test_private_column_and_unrelated_schema_access_are_rejected(self):
        for schema, table, column in (("public", "stores", "is_public_eligible"),
                                      ("auth", "users", "id")):
            connection = self.connection()
            connection.columns.append(dict(schema_name=schema, table_name=table,
                column_name=column, can_read=True, can_write=False))
            self.assertIn("UNEXPECTED_COLUMN_READ", (await self.audit(connection)).findings)

    async def test_table_wide_select_is_rejected_even_when_current_columns_match(self):
        connection = self.connection()
        connection.tables[0]["table_select"] = True
        self.assertIn("TABLE_WIDE_SELECT_ALLOWED", (await self.audit(connection)).findings)

    async def test_column_or_table_write_privilege_is_rejected(self):
        for collection, finding in (("columns", "COLUMN_WRITE_ALLOWED"), ("tables", "TABLE_WRITE_ALLOWED")):
            connection = self.connection()
            getattr(connection, collection)[0]["can_write"] = True
            self.assertIn(finding, (await self.audit(connection)).findings)

    async def test_missing_required_column_or_table_is_rejected(self):
        connection = self.connection()
        connection.columns.pop()
        self.assertIn("REQUIRED_COLUMN_READ_MISSING", (await self.audit(connection)).findings)
        connection = self.connection()
        connection.tables.pop()
        self.assertIn("REQUIRED_TABLE_MISSING", (await self.audit(connection)).findings)

    async def test_missing_rls_force_or_substituted_view_is_rejected(self):
        for attribute, value in (("relrowsecurity", False), ("relforcerowsecurity", False), ("relkind", "v")):
            connection = self.connection()
            connection.tables[0][attribute] = value
            self.assertIn("TABLE_RLS_REQUIRED", (await self.audit(connection)).findings)

    async def test_metadata_scan_is_bounded(self):
        connection = self.connection()
        connection.columns *= 10001
        self.assertEqual((await self.audit(connection)).findings, ("METADATA_LIMIT_EXCEEDED",))


class PublicThumbnailRoleAuditTests(PublicReadRoleAuditTests):
    def connection(self):
        return MetadataConnection(thumbnails=True)

    async def audit(self, connection):
        return await audit_public_reader(connection, thumbnails=True)

    async def test_thumbnail_grants_are_required_and_not_accepted_by_legacy_mode(self):
        connection = self.connection()
        self.assertIn("UNEXPECTED_COLUMN_READ", (await audit_public_reader(connection)).findings)
        for table, column in (("stores", "thumbnail_asset_id"), ("image_assets", "id"), ("image_assets", "store_id")):
            connection = self.connection()
            connection.columns = [row for row in connection.columns
                                  if (row["table_name"], row["column_name"]) != (table, column)]
            self.assertIn("REQUIRED_COLUMN_READ_MISSING", (await self.audit(connection)).findings)

    async def test_permissions_are_rechecked_and_each_metadata_scan_is_bounded(self):
        connection = self.connection()
        self.assertTrue((await self.audit(connection)).passed)
        connection.tables[0]["relforcerowsecurity"] = False
        self.assertIn("TABLE_RLS_REQUIRED", (await self.audit(connection)).findings)
        self.assertEqual(connection.calls, [IDENTITY_SQL, ROLES_METADATA_SQL] * 2)
        for collection in ("roles", "columns", "tables"):
            connection = self.connection()
            rows = getattr(connection, collection)
            setattr(connection, collection, [rows[0]] * 10001)
            self.assertEqual((await self.audit(connection)).findings, ("METADATA_LIMIT_EXCEEDED",))


class ImageMetadataConnection(MetadataConnection):
    def __init__(self):
        super().__init__()
        self.reader, self.group = "quokka_public_image_reader", "quokka_public_image_read"
        self.identity.update(current_role=self.reader, session_role=self.reader)
        self.roles[0]["rolname"], self.roles[1]["rolname"] = self.reader, self.group
        allowed = {"stores": {"id", "thumbnail_asset_id"},
            "image_assets": {"id", "store_id", "object_key", "content_type", "byte_length", "sha256"}}
        self.columns = [dict(schema_name="public", table_name=table, column_name=column,
            can_read=True, can_write=False) for table, columns in allowed.items() for column in columns]
        self.tables = [{**self.tables[0], "table_name": name} for name in allowed]


class ImageRoleAuditTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_queries_for_each_reader_and_thumbnail_mode(self):
        connection = ImageMetadataConnection()
        self.assertTrue((await audit_thumbnail_reader(connection)).passed)
        self.assertEqual(connection.calls, [IDENTITY_SQL, ROLES_METADATA_SQL])
        for thumbnails in (False, True):
            public = MetadataConnection(thumbnails=thumbnails)
            self.assertTrue((await audit_public_reader(public, thumbnails=thumbnails)).passed)
            self.assertEqual(public.calls, [IDENTITY_SQL, ROLES_METADATA_SQL])

    async def test_identity_and_transaction_context_reject_before_combined_query(self):
        for values in (dict(current_role="postgres", session_role="postgres"),
                       dict(session_role="postgres"), dict(current_role="quokka_public_image_read"),
                       dict(read_only=False), dict(row_security=False)):
            connection = ImageMetadataConnection()
            connection.identity.update(values)
            self.assertFalse((await audit_thumbnail_reader(connection)).passed)
            self.assertEqual(connection.calls, [IDENTITY_SQL])

    async def test_bad_roles_reject_without_decoding_suppressed_metadata(self):
        for index in (0, 1):
            for flag in ("rolsuper", "rolbypassrls", "rolcreaterole", "rolcreatedb", "rolreplication"):
                connection = ImageMetadataConnection()
                connection.roles[index][flag] = True
                self.assertIn("PRIVILEGED_ROLE", (await audit_thumbnail_reader(connection)).findings)
        connection = ImageMetadataConnection()
        connection.roles.append({**connection.roles[1], "rolname": "quokka_public_read"})
        self.assertIn("UNEXPECTED_ROLE_MEMBERSHIP", (await audit_thumbnail_reader(connection)).findings)
        for index in (0, 1):
            connection = ImageMetadataConnection()
            connection.roles[index]["rolcanlogin"] = not connection.roles[index]["rolcanlogin"]
            self.assertIn("UNEXPECTED_LOGIN_ATTRIBUTE", (await audit_thumbnail_reader(connection)).findings)

    async def test_metadata_privilege_and_rls_failures_keep_existing_categories(self):
        cases = (("columns", "can_write", True, "COLUMN_WRITE_ALLOWED"),
                 ("tables", "can_write", True, "TABLE_WRITE_ALLOWED"),
                 ("tables", "table_select", True, "TABLE_WIDE_SELECT_ALLOWED"),
                 ("tables", "relrowsecurity", False, "TABLE_RLS_REQUIRED"),
                 ("tables", "relforcerowsecurity", False, "TABLE_RLS_REQUIRED"),
                 ("tables", "relkind", "v", "TABLE_RLS_REQUIRED"))
        for collection, field, value, finding in cases:
            connection = ImageMetadataConnection()
            getattr(connection, collection)[0][field] = value
            self.assertIn(finding, (await audit_thumbnail_reader(connection)).findings)
        connection = ImageMetadataConnection()
        connection.columns.append(dict(schema_name="public", table_name="stores", column_name="name",
                                       can_read=True, can_write=False))
        self.assertIn("UNEXPECTED_COLUMN_READ", (await audit_thumbnail_reader(connection)).findings)

    async def test_role_and_individual_metadata_scan_bounds_are_preserved(self):
        for collection in ("roles", "columns", "tables"):
            connection = ImageMetadataConnection()
            rows = getattr(connection, collection)
            setattr(connection, collection, [rows[0]] * 10001)
            self.assertEqual((await audit_thumbnail_reader(connection)).findings, ("METADATA_LIMIT_EXCEEDED",))
            self.assertEqual(connection.calls, [IDENTITY_SQL, ROLES_METADATA_SQL])

    async def test_combined_missing_metadata_findings_are_sorted_and_fail_closed(self):
        connection = ImageMetadataConnection()
        connection.schemas, connection.owns = [{}], True
        connection.columns, connection.tables = [], []
        self.assertEqual((await audit_thumbnail_reader(connection)).findings,
            ("OBJECT_OWNERSHIP", "REQUIRED_COLUMN_READ_MISSING", "REQUIRED_TABLE_MISSING", "SCHEMA_CREATE_ALLOWED"))

    async def test_second_audit_rechecks_permissions_instead_of_using_positive_cache(self):
        connection = ImageMetadataConnection()
        self.assertTrue((await audit_thumbnail_reader(connection)).passed)
        connection.tables[0]["relforcerowsecurity"] = False
        self.assertIn("TABLE_RLS_REQUIRED", (await audit_thumbnail_reader(connection)).findings)
        self.assertEqual(connection.calls, [IDENTITY_SQL, ROLES_METADATA_SQL] * 2)


class FixtureConnection:
    def __init__(self):
        self.empty = False
        self.leak = False
        self.deny = True
        self.calls = []

    def transaction(self):
        return Savepoint()

    async def fetch(self, query, *args):
        self.calls.append((query, args))
        if "LIMIT 0" in query:
            if self.deny:
                raise asyncpg.InsufficientPrivilegeError("synthetic SQL detail must not escape CLI")
            return []
        if "SELECT price" in query:
            return [dict(price=0, is_sold_out=False), dict(price=None, is_sold_out=True)]
        ids = args[0]
        if self.empty:
            return []
        count = 1 if ".stores " in query else 2 if ".menus " in query else 3
        return [dict(id=value) for value in (ids if self.leak else ids[:count])]


class PublicReadFixtureCheckTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_rows_null_zero_false_and_private_column_denials(self):
        connection = FixtureConnection()
        await verify_fixture_visibility(connection)
        self.assertEqual(sum("LIMIT 0" in query for query, _ in connection.calls), 3)
        self.assertTrue(all(query.startswith("SELECT ") for query, _ in connection.calls))

    async def test_empty_database_cannot_pass_behavioral_check(self):
        connection = FixtureConnection()
        connection.empty = True
        with self.assertRaisesRegex(ValueError, "FIXTURE_VISIBILITY_FAILED"):
            await verify_fixture_visibility(connection)

    async def test_private_parent_or_hidden_child_leak_is_detected(self):
        connection = FixtureConnection()
        connection.leak = True
        with self.assertRaisesRegex(ValueError, "FIXTURE_VISIBILITY_FAILED"):
            await verify_fixture_visibility(connection)

    async def test_successful_private_column_query_is_a_failure(self):
        connection = FixtureConnection()
        connection.deny = False
        with self.assertRaisesRegex(ValueError, "PRIVATE_COLUMN_NOT_DENIED"):
            await verify_fixture_visibility(connection)


class DevelopmentProjectGuardTests(unittest.TestCase):
    def test_exact_direct_host_and_pooler_user_suffix(self):
        ref = "dqigijwlalqspzffvrfh"
        for host, user, expected in ((f"db.{ref}.supabase.co", READER, True),
            ("aws-0-example.pooler.supabase.com", f"{READER}.{ref}", True),
            ("aws-0-example.pooler.supabase.com", f"{READER}.different", False),
            (f"db.{ref}.supabase.co.attacker.invalid", READER, False),
            ("pooler.supabase.com.attacker.invalid", f"{READER}.{ref}", False)):
            self.assertEqual(matches_development_project(SimpleNamespace(host=host, user=user)), expected)


class PublicReadCheckCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "check_public_read_db.py"))
        self.check = self.module["check"]

    async def test_wrong_project_never_opens_a_connection(self):
        opened = AsyncMock()
        with patch.dict(self.check.__globals__, load_database_settings=lambda: object(),
                        matches_development_project=lambda _: False, open_database=opened):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(await self.check(fixtures=False), 1)
        opened.assert_not_awaited()
        self.assertIn("DEVELOPMENT_PROJECT_MISMATCH", output.getvalue())

    async def test_failed_audit_closes_pool_and_does_not_read_fixtures(self):
        connection = MetadataConnection()
        connection.identity["session_role"] = "postgres"
        connection.transaction = lambda **kwargs: Savepoint()

        @contextlib.asynccontextmanager
        async def acquire(**kwargs):
            yield connection

        pool = SimpleNamespace(acquire=acquire)
        closed, fixtures = AsyncMock(), AsyncMock()
        with patch.dict(self.check.__globals__, load_database_settings=lambda: SimpleNamespace(connect_timeout=1),
                        matches_development_project=lambda _: True, open_database=AsyncMock(return_value=pool),
                        close_database=closed, verify_fixture_visibility=fixtures):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(await self.check(fixtures=True), 1)
        closed.assert_awaited_once_with(pool, 1)
        fixtures.assert_not_awaited()

    async def test_cancellation_propagates_and_closes_pool(self):
        @contextlib.asynccontextmanager
        async def acquire(**kwargs):
            raise asyncio.CancelledError()
            yield  # pragma: no cover -- make this an async context manager

        pool = SimpleNamespace(acquire=acquire)
        closed = AsyncMock()
        with patch.dict(self.check.__globals__, load_database_settings=lambda: SimpleNamespace(connect_timeout=1),
                        matches_development_project=lambda _: True, open_database=AsyncMock(return_value=pool),
                        close_database=closed):
            with self.assertRaises(asyncio.CancelledError):
                await self.check(fixtures=False)
        closed.assert_awaited_once_with(pool, 1)

    async def test_main_does_not_print_raw_driver_errors(self):
        main = self.module["main"]
        with patch.dict(main.__globals__, check=AsyncMock(side_effect=RuntimeError("synthetic-private-DSN"))):
            with patch("sys.argv", ["check", "--project-ref", "dqigijwlalqspzffvrfh"]):
                # main uses asyncio.run; execute off this test's running event loop.
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(await asyncio.to_thread(main), 1)
        self.assertIn("DATABASE_VERIFICATION_FAILED", output.getvalue())
        self.assertNotIn("synthetic-private-DSN", output.getvalue())
