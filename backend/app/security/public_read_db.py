"""Read-only preflight for the proposed public-reader role, not an RLS proof.

No SET ROLE: checks must run through the actual restricted login. All failures
use fixed codes; database object names and raw exceptions are not public output.
"""

from dataclasses import dataclass
import json
from uuid import UUID

import asyncpg

READER = "quokka_public_reader"
GROUP = "quokka_public_read"
DEVELOPMENT_PROJECT_REF = "dqigijwlalqspzffvrfh"
ALLOWED_COLUMNS = {
    "store_categories": frozenset({"code", "name", "is_active"}),
    "regions": frozenset({"code", "name", "level", "parent_code", "is_active"}),
    "public_read_catalog": frozenset({"version"}),
    "stores": frozenset({"id", "name", "description", "category_code", "base_region_code", "created_at"}),
    "menus": frozenset({"id", "store_id", "name", "price", "currency", "is_sold_out", "display_order"}),
    "business_sessions": frozenset({"id", "store_id", "start_at", "end_at", "early_end_at",
        "status", "is_closed_all", "region_code", "place_name", "latitude", "longitude"}),
}
MAX_METADATA_ROWS = 10000

IDENTITY_SQL = """
SELECT current_user AS current_role, session_user AS session_role,
       current_setting('transaction_read_only') = 'on' AS read_only,
       current_setting('row_security') = 'on' AS row_security
"""
ROLES_SQL = """
WITH RECURSIVE reachable(oid) AS (
    SELECT oid FROM pg_roles WHERE rolname = session_user
    UNION
    SELECT m.roleid FROM pg_auth_members m JOIN reachable r ON m.member = r.oid
)
SELECT p.rolname, p.rolsuper, p.rolbypassrls, p.rolcreaterole, p.rolcreatedb,
       p.rolreplication, p.rolcanlogin
FROM pg_roles p JOIN reachable r ON p.oid = r.oid
LIMIT 10001
"""
SCHEMAS_SQL = """
SELECT nspname FROM pg_namespace
WHERE nspname <> 'information_schema' AND nspname !~ '^pg_'
  AND has_schema_privilege(session_user, oid, 'CREATE') LIMIT 10001
"""
OWNERSHIP_SQL = """
SELECT EXISTS (
    SELECT 1 FROM pg_class WHERE pg_has_role(session_user, relowner, 'MEMBER')
    UNION ALL
    SELECT 1 FROM pg_namespace WHERE pg_has_role(session_user, nspowner, 'MEMBER')
    UNION ALL
    SELECT 1 FROM pg_proc WHERE pg_has_role(session_user, proowner, 'MEMBER')
    UNION ALL
    SELECT 1 FROM pg_database WHERE datname = current_database()
        AND pg_has_role(session_user, datdba, 'MEMBER')
) AS owns_objects
"""
COLUMNS_SQL = """
SELECT n.nspname AS schema_name, c.relname AS table_name, a.attname AS column_name,
       (has_schema_privilege(session_user, n.oid, 'USAGE') AND
        has_column_privilege(session_user, c.oid, a.attnum, 'SELECT')) AS can_read,
       (has_schema_privilege(session_user, n.oid, 'USAGE') AND
        has_column_privilege(session_user, c.oid, a.attnum, 'INSERT,UPDATE,REFERENCES')) AS can_write
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE n.nspname <> 'information_schema' AND n.nspname !~ '^pg_'
  AND c.relkind IN ('r','p','v','m','f') LIMIT 10001
"""
TABLES_SQL = """
SELECT n.nspname AS schema_name, c.relname AS table_name,
       c.relkind::text AS relkind, c.relrowsecurity, c.relforcerowsecurity,
       (has_schema_privilege(session_user, n.oid, 'USAGE') AND
        has_table_privilege(session_user, c.oid, 'SELECT')) AS table_select,
       (has_schema_privilege(session_user, n.oid, 'USAGE') AND
        has_table_privilege(session_user, c.oid, 'DELETE,TRUNCATE,TRIGGER')) AS can_write
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname <> 'information_schema' AND n.nspname !~ '^pg_'
  AND c.relkind IN ('r','p','v','m','f') LIMIT 10001
"""

# Image requests audit twice within one cumulative DB budget. Preserve the
# separate identity gate, then collect bounded role/metadata rows in one trip.
# Metadata is produced only for the exact, unprivileged image LOGIN/group pair.
IMAGE_ROLES_METADATA_SQL = f"""
WITH audited_roles AS MATERIALIZED ({ROLES_SQL}),
role_gate AS MATERIALIZED (
    SELECT count(*) = 2 AND COALESCE(bool_and(
        rolname IN ($1, $2)
        AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
        AND rolcanlogin = (rolname = $1)
    ), false) AS allowed
    FROM audited_roles
)
SELECT COALESCE((SELECT jsonb_agg(to_jsonb(r)) FROM audited_roles r), '[]'::jsonb) AS roles,
       CASE WHEN (SELECT allowed FROM role_gate) THEN jsonb_build_object(
           'schema_create_allowed', EXISTS (SELECT 1 FROM ({SCHEMAS_SQL}) s),
           'owns_objects', ({OWNERSHIP_SQL}),
           'columns', COALESCE((SELECT jsonb_agg(to_jsonb(c)) FROM ({COLUMNS_SQL}) c), '[]'::jsonb),
           'tables', COALESCE((SELECT jsonb_agg(to_jsonb(t)) FROM ({TABLES_SQL}) t), '[]'::jsonb)
       ) ELSE NULL END AS metadata
"""


@dataclass(frozen=True)
class RoleAudit:
    findings: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.findings


def matches_development_project(settings) -> bool:
    """Compare known connection coordinates without exposing credentials."""
    ref = DEVELOPMENT_PROJECT_REF
    return (settings.host.lower() == f"db.{ref}.supabase.co" or
            (settings.host.lower().endswith(".pooler.supabase.com")
             and settings.user.endswith("." + ref)))


def thumbnail_columns():
    columns = dict(ALLOWED_COLUMNS)
    columns["stores"] = columns["stores"] | {"thumbnail_asset_id"}
    columns["image_assets"] = frozenset({"id", "store_id"})
    return columns

async def audit_public_reader(connection, *, thumbnails=False):
    return await _audit_reader(connection, READER, GROUP,
                              thumbnail_columns() if thumbnails else ALLOWED_COLUMNS)

async def audit_thumbnail_reader(connection):
    return await _audit_reader(connection, "quokka_public_image_reader", "quokka_public_image_read", {
        "stores": frozenset({"id", "thumbnail_asset_id"}),
        "image_assets": frozenset({"id","store_id","object_key","content_type","byte_length","sha256"})},
        image_metadata=True)

async def _audit_reader(connection, reader, group, allowed_columns, *, image_metadata=False) -> RoleAudit:
    """Caller owns a verified-TLS, repeatable-read, read-only transaction."""
    identity = await connection.fetchrow(IDENTITY_SQL)
    findings = set()
    if identity["current_role"] != reader or identity["session_role"] != reader:
        # Do not inspect application objects using an administrative identity.
        return RoleAudit(("RESTRICTED_LOGIN_REQUIRED",))
    if not identity["read_only"] or not identity["row_security"]:
        return RoleAudit(("READ_ONLY_RLS_CONTEXT_REQUIRED",))
    combined = None
    if image_metadata:
        combined = await connection.fetchrow(IMAGE_ROLES_METADATA_SQL, reader, group)
        roles = json.loads(combined["roles"])
    else:
        roles = await connection.fetch(ROLES_SQL)
    if len(roles) > MAX_METADATA_ROWS:
        return RoleAudit(("METADATA_LIMIT_EXCEEDED",))
    if {r["rolname"] for r in roles} != {reader, group}:
        findings.add("UNEXPECTED_ROLE_MEMBERSHIP")
    for role in roles:
        if any(role[key] for key in ("rolsuper", "rolbypassrls", "rolcreaterole", "rolcreatedb", "rolreplication")):
            findings.add("PRIVILEGED_ROLE")
        if role["rolcanlogin"] != (role["rolname"] == reader):
            findings.add("UNEXPECTED_LOGIN_ATTRIBUTE")
    if findings:
        return RoleAudit(tuple(sorted(findings)))
    if image_metadata:
        metadata = json.loads(combined["metadata"])
        if metadata["schema_create_allowed"]:
            findings.add("SCHEMA_CREATE_ALLOWED")
        if metadata["owns_objects"]:
            findings.add("OBJECT_OWNERSHIP")
        columns, tables = metadata["columns"], metadata["tables"]
    else:
        if await connection.fetch(SCHEMAS_SQL):
            findings.add("SCHEMA_CREATE_ALLOWED")
        if await connection.fetchval(OWNERSHIP_SQL):
            findings.add("OBJECT_OWNERSHIP")
        columns = await connection.fetch(COLUMNS_SQL)
        tables = await connection.fetch(TABLES_SQL)
    if len(columns) > MAX_METADATA_ROWS or len(tables) > MAX_METADATA_ROWS:
        return RoleAudit(("METADATA_LIMIT_EXCEEDED",))
    found = set()
    for column in columns:
        key = (column["schema_name"], column["table_name"], column["column_name"])
        allowed = key[0] == "public" and key[2] in allowed_columns.get(key[1], ())
        if column["can_read"]:
            found.add(key)
            if not allowed:
                findings.add("UNEXPECTED_COLUMN_READ")
        if column["can_write"]:
            findings.add("COLUMN_WRITE_ALLOWED")
    required = {("public", table, column) for table, columns in allowed_columns.items() for column in columns}
    if not required <= found:
        findings.add("REQUIRED_COLUMN_READ_MISSING")
    expected_tables = set()
    for table in tables:
        if table["can_write"]:
            findings.add("TABLE_WRITE_ALLOWED")
        if table["table_select"]:
            findings.add("TABLE_WIDE_SELECT_ALLOWED")
        if table["schema_name"] == "public" and table["table_name"] in allowed_columns:
            expected_tables.add(table["table_name"])
            if table["relkind"] != "r" or not table["relrowsecurity"] or not table["relforcerowsecurity"]:
                findings.add("TABLE_RLS_REQUIRED")
    if expected_tables != set(allowed_columns):
        findings.add("REQUIRED_TABLE_MISSING")
    return RoleAudit(tuple(sorted(findings)))


async def verify_fixture_visibility(connection) -> None:
    """Behavioral sample, only after a successful audit; never writes fixture data.

    A missing fixture is a failure, so an empty DB cannot pass this check.
    This is not the owner-transition/concurrency/API integration test suite.
    """
    expected = {"stores": {1}, "menus": {101, 102}, "business_sessions": {201, 202, 203}}
    # Identifiers come only from this fixed allowlist, never HTTP/user input.
    ranges = {"stores": range(1, 5), "menus": range(101, 107), "business_sessions": range(201, 207)}
    for table, visible in expected.items():
        ids = [UUID(f"00000000-0000-4000-8000-{i:012d}") for i in ranges[table]]
        rows = await connection.fetch(f"SELECT id FROM public.{table} WHERE id = ANY($1::uuid[])", ids)
        wanted = {UUID(f"00000000-0000-4000-8000-{i:012d}") for i in visible}
        if {row["id"] for row in rows} != wanted:
            raise ValueError("FIXTURE_VISIBILITY_FAILED")
    rows = await connection.fetch("SELECT price, is_sold_out FROM public.menus WHERE id = ANY($1::uuid[]) ORDER BY id",
        [UUID("00000000-0000-4000-8000-000000000101"), UUID("00000000-0000-4000-8000-000000000102")])
    if [tuple(row.values()) for row in rows] != [(0, False), (None, True)]:
        raise ValueError("FIXTURE_NULL_SEMANTICS_FAILED")
    # Savepoints keep the surrounding read-only transaction usable after denial.
    for query in ("SELECT is_public_eligible FROM public.stores LIMIT 0",
                  "SELECT deleted_at FROM public.menus LIMIT 0",
                  "SELECT deleted_at FROM public.business_sessions LIMIT 0"):
        try:
            async with connection.transaction():
                await connection.fetch(query)
        except asyncpg.InsufficientPrivilegeError:
            continue
        raise ValueError("PRIVATE_COLUMN_NOT_DENIED")
