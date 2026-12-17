"""Owner/worker capability checks. Actor identity must come from verified JWTs."""
import json

from app.security.public_read_db import ROLES_SQL, OWNERSHIP_SQL, SCHEMAS_SQL, TABLES_SQL


class OwnerError(Exception):
    def __init__(self, code, fields=()):
        self.code, self.fields = code, tuple(fields)
        super().__init__('Owner operation could not be completed.')


class OwnerUnavailable(OwnerError):
    def __init__(self):
        super().__init__('SERVICE_UNAVAILABLE')


OWNER_COLUMNS = {
 'store_memberships': {'store_id','user_id','granted_at','revoked_at'},
 'stores': {'id','name','category_code'},
 'store_categories': {'code','name','is_active'},
 'menus': {'id','store_id','name','price','currency','is_sold_out','is_selling'},
 'business_sessions': {'id','store_id','start_at','end_at','status','is_closed_all','region_code','place_name','latitude','longitude'},
 'ad_jobs': {'id','store_id','created_by','idempotency_key','request_hash','input_snapshot','state','version','created_at','updated_at'},
 'ad_job_events': {'job_id','store_id','version','previous_state','state','happened_at'},
}
WORKER_COLUMNS = {
 'store_memberships': {'store_id','user_id','revoked_at'},
 'stores': {'id','deleted_at'},
 'ad_jobs': {'id','store_id','created_by','input_snapshot','state','version','created_at','updated_at'},
 'ad_job_events': OWNER_COLUMNS['ad_job_events'],
}
OWNER_INSERT = {'id','store_id','created_by','idempotency_key','request_hash','input_snapshot'}

CONTEXT_SQL = f"""
SELECT current_user AS current_role,session_user AS session_role,
 current_setting('row_security')='on' AS row_security,
 current_setting('transaction_read_only')='on' AS read_only,
 (SELECT jsonb_agg(to_jsonb(r)) FROM ({ROLES_SQL}) r) AS roles
"""
COLUMNS_SQL = """
SELECT n.nspname AS schema_name,c.relname AS table_name,a.attname AS column_name,
 (has_schema_privilege(session_user,n.oid,'USAGE') AND has_column_privilege(session_user,c.oid,a.attnum,'SELECT')) AS can_select,
 (has_schema_privilege(session_user,n.oid,'USAGE') AND has_column_privilege(session_user,c.oid,a.attnum,'INSERT')) AS can_insert,
 (has_schema_privilege(session_user,n.oid,'USAGE') AND has_column_privilege(session_user,c.oid,a.attnum,'UPDATE')) AS can_update,
 (has_schema_privilege(session_user,n.oid,'USAGE') AND has_column_privilege(session_user,c.oid,a.attnum,'REFERENCES')) AS can_reference
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
WHERE n.nspname<>'information_schema' AND n.nspname !~ '^pg_' AND c.relkind IN ('r','p','v','m','f') LIMIT 10001
"""
METADATA_SQL = f"""
SELECT EXISTS(SELECT 1 FROM ({SCHEMAS_SQL}) s) AS schema_create,
 ({OWNERSHIP_SQL}) AS owns_objects,
 COALESCE((SELECT jsonb_agg(to_jsonb(c)) FROM ({COLUMNS_SQL}) c),'[]'::jsonb) AS columns,
 COALESCE((SELECT jsonb_agg(to_jsonb(t)) FROM ({TABLES_SQL}) t),'[]'::jsonb) AS tables
"""


async def audit_owner_connection(connection, *, worker=False, readonly=True):
    group = 'quokka_ad_job_worker' if worker else 'quokka_owner_api'
    login = group + '_login'
    identity = await connection.fetchrow(CONTEXT_SQL)
    if (identity['current_role'] != login or identity['session_role'] != login
            or not identity['row_security'] or identity['read_only'] != readonly):
        raise OwnerUnavailable()
    roles = json.loads(identity['roles'])
    if len(roles) != 2 or {r['rolname'] for r in roles} != {group, login}:
        raise OwnerUnavailable()
    if any(any(r[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication'))
           or r['rolcanlogin'] != (r['rolname']==login) for r in roles):
        raise OwnerUnavailable()
    metadata = await connection.fetchrow(METADATA_SQL)
    columns, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    if metadata['schema_create'] or metadata['owns_objects'] or len(columns)>10000 or len(tables)>10000:
        raise OwnerUnavailable()
    allowed = WORKER_COLUMNS if worker else OWNER_COLUMNS
    # Rolling upgrade: accept exactly the established baseline or its single
    # reviewed early-end column extension. Other grants still fail the audit.
    if not worker and any(c['schema_name']=='public' and c['table_name']=='business_sessions'
            and c['column_name']=='early_end_at' and c['can_select'] for c in columns):
        allowed = {**OWNER_COLUMNS, 'business_sessions': OWNER_COLUMNS['business_sessions'] | {'early_end_at'}}
    found = set()
    for column in columns:
        table, name = column['table_name'], column['column_name']
        public = column['schema_name']=='public'
        expected_select = public and name in allowed.get(table, ())
        expected_insert = not worker and public and table=='ad_jobs' and name in OWNER_INSERT
        expected_update = worker and public and table=='ad_jobs' and name in {'state','version'}
        if (column['can_select'] != expected_select or column['can_insert'] != expected_insert
                or column['can_update'] != expected_update or column['can_reference']):
            raise OwnerUnavailable()
        if expected_select:
            found.add((table,name))
    if found != {(table,name) for table,names in allowed.items() for name in names}:
        raise OwnerUnavailable()
    found_tables = set()
    for table in tables:
        if table['table_select'] or table['can_write']:
            raise OwnerUnavailable()
        if table['schema_name']=='public' and table['table_name'] in allowed:
            if table['relkind']!='r' or not table['relrowsecurity'] or not table['relforcerowsecurity']:
                raise OwnerUnavailable()
            found_tables.add(table['table_name'])
    if found_tables != set(allowed):
        raise OwnerUnavailable()
