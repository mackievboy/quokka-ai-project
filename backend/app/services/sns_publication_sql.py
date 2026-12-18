"""Durable prepare -> one sending intent -> read-only reconciliation candidate."""
import asyncio
from contextlib import asynccontextmanager
import json
import math
from uuid import UUID, uuid4

import asyncpg

from app.services.sns_locking import lock_publication_account
from app.schemas.ad_jobs import InputSnapshot
from app.security.store_access import CONTEXT_SQL, METADATA_SQL
from app.services.sns_publication import (
    TERMINAL_PUBLICATION_ERRORS, PreparedPublication, PublicationError, PublishReceipt,
    SendClaim, fingerprint, identifier, require,
)

APPROVAL_COLUMNS = {'id', 'account_id', 'store_id', 'job_id', 'revision', 'sns_attempt',
    'asset_id', 'asset_sha256', 'source_png_sha256', 'input_snapshot_sha256',
    'approved_by', 'approved_at', 'valid_until', 'revoked_at'}
REQUEST_COLUMNS = {'id', 'account_id', 'container_id', 'plan_hash', 'plan', 'expires_at',
    'state', 'send_token', 'media_id', 'reason', 'created_at', 'updated_at'}
ITEM_COLUMNS = {'request_id', 'original_index', 'included_order', 'excluded_reason',
    'approval_id', 'account_id', 'store_id', 'job_id', 'revision', 'sns_attempt',
    'asset_id', 'asset_sha256', 'source_png_sha256', 'input_snapshot_sha256'}
SELECTS = {
    ('sns_publish', 'preparation_calls'): {'request_id','attempt','token','input_hash','prepare_call_id','created_at'},
    ('sns_publish', 'results'): {'id','request_id','send_id','plan_hash','outcome','media_publish_sent','result_hash','payload','happened_at'},
    ('sns_publish', 'preparations'): {'request_id','attempt','token','account_id','input_hash','input_data','deadline_at','timeout_at','lease_until','state','outcome','result_hash','ended_at','created_at'},
    ('sns_publish', 'preparation_observations'): {'id','request_id','attempt','token','payload_hash','payload','happened_at'},
    ('sns_publish', 'approvals'): APPROVAL_COLUMNS,
    ('sns_publish', 'requests'): REQUEST_COLUMNS,
    ('sns_publish', 'items'): ITEM_COLUMNS,
    ('sns_publish', 'events'): {'id', 'request_id', 'previous_state', 'state', 'happened_at'},
    ('public', 'stores'): {'id', 'name', 'category_code', 'deleted_at'},
    ('public', 'store_categories'): {'code', 'name', 'is_active'},
    ('public', 'menus'): {'id', 'store_id', 'name', 'price', 'currency', 'is_sold_out', 'is_selling', 'deleted_at'},
    ('public', 'business_sessions'): {'id', 'store_id', 'start_at', 'end_at', 'early_end_at', 'status', 'is_closed_all',
                                    'region_code', 'place_name', 'latitude', 'longitude', 'deleted_at'},
    ('public', 'store_memberships'): {'store_id', 'user_id', 'revoked_at'},
    ('public', 'ad_jobs'): {'id', 'store_id', 'input_snapshot'},
}
INSERTS = {'requests': {'id', 'account_id', 'container_id', 'plan_hash', 'plan', 'expires_at'},
           'preparation_calls': {'request_id','attempt','token','input_hash','prepare_call_id'},
           'items': ITEM_COLUMNS,
           'results': {'id','request_id','send_id','plan_hash','outcome','media_publish_sent','result_hash','payload'},
           'preparations': {'request_id','attempt','token','account_id','input_hash','input_data','deadline_at','timeout_at','lease_until'},
           'preparation_observations': {'id','request_id','attempt','token','payload_hash','payload'}}
UPDATES = {'requests': {'state', 'send_token', 'media_id', 'reason'},
           'preparations': {'state','outcome','result_hash','ended_at'}}


async def audit_publisher(connection,*,caption_consents=False):
    require(type(caption_consents) is bool,'INVALID_PUBLICATION_CONFIGURATION')
    selects=dict(SELECTS)
    if caption_consents:
        selects[('sns_publish','caption_consents')]={'approval_id','caption','caption_sha256',
            'carousel_allowed','content_hash','preview_hash','source_data'}
    identity = await connection.fetchrow(CONTEXT_SQL)
    group, login = 'quokka_sns_publisher', 'quokka_sns_publisher_login'
    roles = json.loads(identity['roles'])
    require(identity['current_role'] == login and identity['session_role'] == login
            and identity['row_security'] and not identity['read_only']
            and len(roles) == 2 and {r['rolname'] for r in roles} == {group, login}
            and all(not any(r[k] for k in ('rolsuper', 'rolbypassrls', 'rolcreaterole',
                                          'rolcreatedb', 'rolreplication'))
                    and r['rolcanlogin'] == (r['rolname'] == login) for r in roles),
            'PUBLICATION_DATABASE_UNAVAILABLE')
    metadata = await connection.fetchrow(METADATA_SQL)
    columns, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    require(not metadata['schema_create'] and not metadata['owns_objects']
            and len(columns) <= 10000 and len(tables) <= 10000,
            'PUBLICATION_DATABASE_UNAVAILABLE')
    found = set()
    for column in columns:
        key, name = (column['schema_name'], column['table_name']), column['column_name']
        selected = name in selects.get(key, ())
        inserted = key[0] == 'sns_publish' and name in INSERTS.get(key[1], ())
        updated = key[0] == 'sns_publish' and name in UPDATES.get(key[1], ())
        require((column['can_select'], column['can_insert'], column['can_update'], column['can_reference'])
                == (selected, inserted, updated, False), 'PUBLICATION_DATABASE_UNAVAILABLE')
        if selected:
            found.add((*key, name))
    require(found == {(*key, name) for key, names in selects.items() for name in names},
            'PUBLICATION_DATABASE_UNAVAILABLE')
    for table in tables:
        key = table['schema_name'], table['table_name']
        require(not table['can_write'] and table['table_select'] == (key[0] == 'sns_publish' and key in selects),
                'PUBLICATION_DATABASE_UNAVAILABLE')
        if key in selects:
            require(table['relkind'] == 'r' and table['relrowsecurity'] and table['relforcerowsecurity'],
                    'PUBLICATION_DATABASE_UNAVAILABLE')
    functions = await connection.fetch("SELECT p.proname,p.prosecdef,p.proconfig,r.rolname "
        "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_roles r ON r.oid=p.proowner "
        "WHERE n.nspname='sns_publish' AND has_function_privilege(session_user,p.oid,'EXECUTE')")
    expected={'lock_sources'} | ({'caption_consent_is_current'} if caption_consents else set())
    require(len(functions)==len(expected) and {f['proname'] for f in functions}==expected
            and all(f['prosecdef'] and f['proconfig']==['search_path=pg_catalog']
                    and f['rolname']=='postgres' for f in functions),'PUBLICATION_DATABASE_UNAVAILABLE')


def saved(row):
    require(row is not None, 'PUBLICATION_NOT_FOUND')
    result = dict(row)
    result['plan'] = json.loads(result['plan']) if isinstance(result['plan'], str) else result['plan']
    plan = PreparedPublication.from_data(result['plan'])
    require(plan.sha256 == result['plan_hash'] and plan.request_id == result['id']
            and plan.account_id == result['account_id'] and plan.container_id == result['container_id']
            and plan.expires_at == result['expires_at'], 'INVALID_SAVED_PUBLICATION')
    return result


class PublicationRepository:
    """Internal system role only. Never pass an owner/service_role pool here."""
    def __init__(self, pool, *, db_timeout=5,caption_consents=False):
        require(type(db_timeout) in (int, float) and math.isfinite(db_timeout) and 0 < db_timeout <= 10,
                'INVALID_PUBLICATION_CONFIGURATION')
        self.pool, self.db_timeout = pool, db_timeout
        require(type(caption_consents) is bool,'INVALID_PUBLICATION_CONFIGURATION')
        self.caption_consents=caption_consents

    @asynccontextmanager
    async def transaction(self):
        try:
            async with asyncio.timeout(self.db_timeout):
                async with self.pool.acquire(timeout=self.db_timeout) as connection:
                    async with connection.transaction():
                        await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_publisher(connection,caption_consents=self.caption_consents)
                        yield connection
        except PublicationError:
            raise
        except asyncpg.UniqueViolationError:
            raise PublicationError('DUPLICATE_PUBLICATION') from None
        except Exception:
            raise PublicationError('PUBLICATION_DATABASE_UNAVAILABLE') from None

    async def _sources(self, c, plan,*,check_caption=True):
        now = await c.fetchval('SELECT clock_timestamp()')
        if plan.expires_at <= now:
            return 'EXPIRED'
        # lock_sources has locked only this bounded approval/source set.
        sources = {}
        for item in sorted(plan.items, key=lambda v: v.approval_id.int):
            approval = await c.fetchrow('SELECT * FROM sns_publish.approvals WHERE id=$1', item.approval_id)
            if approval is None or approval['account_id'] != plan.account_id:
                return 'NOT_AUTHORIZED'
            expected = item.data()
            actual = {key: str(approval['id'] if key == 'approval_id' else approval[key])
                      if key.endswith('_id') else approval[key] for key in expected}
            if actual != expected:
                return 'INPUT_CHANGED'
            if self.caption_consents:
                consent=await c.fetchrow('SELECT caption,caption_sha256,carousel_allowed,source_data FROM sns_publish.caption_consents '
                    'WHERE approval_id=$1',item.approval_id)
                from app.services.sns_caption_consent import caption_digest
                consent_source=(json.loads(consent['source_data']) if isinstance(consent['source_data'],str)
                    else consent['source_data']) if consent is not None else {}
                if (consent is None or caption_digest(consent['caption'])!=consent['caption_sha256']
                        or (len(plan.items)>1 and (not consent['carousel_allowed']
                            or not consent_source.get('short_post')
                            or not consent_source.get('region_code')))
                        or (check_caption and len(plan.items)==1 and plan.caption!=consent['caption'])):
                    return 'INPUT_CHANGED'
            sources[item.approval_id] = approval
        for index in plan.included_indexes:
            item = plan.items[index]
            a = sources[item.approval_id]
            if a['revoked_at'] is not None or a['approved_at'] > now:
                return 'APPROVAL_REVOKED'
            if a['valid_until'] <= now or plan.expires_at > a['valid_until']:
                return 'EXPIRED'
            store = await c.fetchrow('SELECT id,name,category_code,deleted_at FROM public.stores WHERE id=$1', item.store_id)
            member = await c.fetchrow('SELECT revoked_at FROM public.store_memberships '
                                     'WHERE store_id=$1 AND user_id=$2', item.store_id, a['approved_by'])
            job = await c.fetchrow('SELECT input_snapshot FROM public.ad_jobs WHERE id=$1 AND store_id=$2',
                                  item.job_id, item.store_id)
            if store is None or store['deleted_at'] is not None or member is None or member['revoked_at'] is not None or job is None:
                return 'NOT_AUTHORIZED'
            raw = json.loads(job['input_snapshot']) if isinstance(job['input_snapshot'], str) else job['input_snapshot']
            if fingerprint(raw) != item.input_snapshot_sha256:
                return 'INPUT_CHANGED'
            snapshot = InputSnapshot.model_validate_json(json.dumps(raw, allow_nan=False))
            category = await c.fetchrow('SELECT name,is_active FROM public.store_categories WHERE code=$1',
                                        store['category_code'])
            if (snapshot.store.id != str(item.store_id) or snapshot.store.name != store['name']
                    or snapshot.store.category_code != store['category_code'] or category is None
                    or not category['is_active'] or category['name'] != snapshot.store.category_name):
                return 'INPUT_CHANGED'
            session = await c.fetchrow('SELECT id,store_id,start_at,end_at,early_end_at,status,is_closed_all,region_code,'
                'place_name,latitude,longitude,deleted_at FROM public.business_sessions WHERE id=$1',
                UUID(snapshot.session.id))
            if (session is None or session['store_id'] != item.store_id or session['deleted_at'] is not None
                    or session['status'] != 'confirmed' or session['is_closed_all']
                    or any(getattr(snapshot.session, key) != session[key]
                           for key in ('start_at', 'end_at', 'region_code', 'place_name', 'latitude', 'longitude'))):
                return 'INPUT_CHANGED'
            menus = await c.fetch('SELECT id,store_id,name,price,currency,is_sold_out,is_selling,deleted_at '
                'FROM public.menus WHERE id=ANY($1::uuid[]) ORDER BY id',
                [UUID(m.id) for m in snapshot.menus])
            by_id = {str(m['id']): m for m in menus}
            if len(menus) != len(snapshot.menus) or any(
                    by_id[m.id]['store_id'] != item.store_id or by_id[m.id]['deleted_at'] is not None
                    or not by_id[m.id]['is_selling'] or by_id[m.id]['is_sold_out']
                    or any(getattr(m, key) != by_id[m.id][key] for key in ('name', 'price', 'currency', 'is_sold_out'))
                    for m in snapshot.menus):
                return 'INPUT_CHANGED'
            effective_end = session['early_end_at'] or snapshot.session.end_at
            if effective_end <= now or plan.expires_at > effective_end:
                return 'EXPIRED'
            newer = await c.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.approvals '
                'WHERE account_id=$1 AND job_id=$2 AND (revision,sns_attempt)>($3,$4))',
                plan.account_id, item.job_id, item.revision, item.sns_attempt)
            if newer:
                return 'STALE_APPROVAL'
            if self.caption_consents and await c.fetchval(
                    'SELECT sns_publish.caption_consent_is_current($1)',item.approval_id) is not True:
                return 'INPUT_CHANGED'
        return None

    async def save(self, plan):
        require(type(plan) is PreparedPublication)
        plan.__post_init__()
        async with self.transaction() as c:
            await lock_publication_account(c, plan.account_id)
            if self.caption_consents and len(plan.items)>1:
                prepared=await c.fetchrow("SELECT input_data FROM sns_publish.preparations WHERE request_id=$1 "
                    "AND state='finished' AND outcome='prepared' ORDER BY attempt DESC LIMIT 1",plan.request_id)
                input_data=(json.loads(prepared['input_data']) if isinstance(prepared['input_data'],str)
                    else prepared['input_data']) if prepared is not None else {}
                require(prepared is not None and input_data.get('expected_caption')==plan.caption
                    and input_data.get('items')==[item.data() for item in plan.items]
                    and plan.included_indexes==tuple(range(len(plan.items))) and not plan.excluded_images,
                    'INPUT_CHANGED')
            row = await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1', plan.request_id)
            if row:
                require(row['plan_hash'] == plan.sha256, 'IDEMPOTENCY_CONFLICT')
                return saved(row)
            await c.execute('SELECT sns_publish.lock_sources($1::uuid[])', [i.approval_id for i in plan.items])
            reason = await self._sources(c, plan)
            require(reason is None, reason)
            await c.execute('INSERT INTO sns_publish.requests(id,account_id,container_id,plan_hash,plan,expires_at) '
                            'VALUES($1,$2,$3,$4,$5::jsonb,$6)', plan.request_id, plan.account_id,
                            plan.container_id, plan.sha256, canonical_text(plan), plan.expires_at)
            excluded = {v.index: v.reason for v in plan.excluded_images}
            for index, item in enumerate(plan.items):
                order = plan.included_indexes.index(index) if index in plan.included_indexes else None
                await c.execute('INSERT INTO sns_publish.items(request_id,original_index,included_order,excluded_reason,'
                    'approval_id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256) '
                    'VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)',
                    plan.request_id, index, order, excluded.get(index), item.approval_id, plan.account_id,
                    item.store_id, item.job_id, item.revision, item.sns_attempt, item.asset_id,
                    item.asset_sha256, item.source_png_sha256, item.input_snapshot_sha256)
            return saved(await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1', plan.request_id))

    async def get(self, request_id):
        require(isinstance(request_id, UUID))
        async with self.transaction() as c:
            value=saved(await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1', request_id))
            evidence=await c.fetchval('SELECT payload FROM sns_publish.results WHERE request_id=$1 '
                'ORDER BY happened_at DESC,id DESC LIMIT 1',request_id)
            value['last_call_result']=json.loads(evidence) if evidence is not None else None
            return value

    async def get_by_approval(self, approval_id):
        require(isinstance(approval_id, UUID))
        async with self.transaction() as c:
            request_id = await c.fetchval(
                'SELECT request_id FROM sns_publish.items WHERE approval_id=$1 '
                'AND included_order IS NOT NULL', approval_id)
        require(request_id is not None, 'PUBLICATION_NOT_FOUND')
        return await self.get(request_id)

    async def claim(self, request_id, *, allowed_accounts=None):
        require(isinstance(request_id, UUID))
        async with self.transaction() as c:
            account = await c.fetchval('SELECT account_id FROM sns_publish.requests WHERE id=$1', request_id)
            require(account is not None, 'PUBLICATION_NOT_FOUND')
            # Account identity is immutable. Resolve it without a row lock, then
            # serialize with preparation/revocation BEFORE locking the request.
            await lock_publication_account(c, account)
            row = saved(await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1 FOR UPDATE', request_id))
            require(row['account_id'] == account, 'INVALID_SAVED_PUBLICATION')
            if row['state'] != 'prepared':
                return None  # sending/unknown are NOT automatically reclaimed after restart.
            plan = PreparedPublication.from_data(row['plan'])
            if allowed_accounts is not None and plan.account_id not in allowed_accounts:
                await c.execute("UPDATE sns_publish.requests SET state='blocked',reason='NOT_AUTHORIZED' WHERE id=$1",request_id)
                return None
            await c.execute('SELECT sns_publish.lock_sources($1::uuid[])', [i.approval_id for i in plan.items])
            items = await c.fetch('SELECT original_index,included_order,excluded_reason,approval_id '
                                 'FROM sns_publish.items WHERE request_id=$1 ORDER BY original_index', request_id)
            omitted = {v.index: v.reason for v in plan.excluded_images}
            require(len(items) == len(plan.items) and all(
                (r['original_index'], r['approval_id'], r['included_order'], r['excluded_reason']) ==
                (i, plan.items[i].approval_id,
                 plan.included_indexes.index(i) if i in plan.included_indexes else None, omitted.get(i))
                for i, r in enumerate(items)), 'INVALID_SAVED_PUBLICATION')
            reason = await self._sources(c, plan)
            if reason is not None:
                await c.execute("UPDATE sns_publish.requests SET state='blocked',reason=$2 WHERE id=$1", request_id, reason)
                return None
            token = uuid4()
            await c.execute("UPDATE sns_publish.requests SET state='sending',send_token=$2 WHERE id=$1", request_id, token)
            return SendClaim(plan, token)

    async def uncertain(self, claim):
        async with self.transaction() as c:
            await c.execute("UPDATE sns_publish.requests SET state='unknown' "
                "WHERE id=$1 AND send_token=$2 AND state='sending'", claim.plan.request_id, claim.token)

    async def complete(self, claim, media_id):
        identifier(media_id)
        async with self.transaction() as c:
            row = saved(await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1 FOR UPDATE', claim.plan.request_id))
            await self._complete_locked(c,row,claim,media_id)

    async def _complete_locked(self,c,row,claim,media_id):
        """Caller holds the request row lock and owns the transaction."""
        identifier(media_id)
        require(row['send_token']==claim.token and row['plan_hash']==claim.plan.sha256,'PUBLICATION_CLAIM_CONFLICT')
        if row['state']=='published':
            require(row['media_id']==media_id,'PUBLICATION_RESULT_CONFLICT')
            return
        require(row['state'] in ('sending','unknown','published_id_unknown'),'PUBLICATION_CLAIM_CONFLICT')
        await c.execute("UPDATE sns_publish.requests SET state='published',media_id=$2 WHERE id=$1",claim.plan.request_id,media_id)

    async def record_result(self, claim, receipt):
        receipt.check_claim(claim)
        body=receipt.data()
        async with self.transaction() as c:
            row=saved(await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1 FOR UPDATE',claim.plan.request_id))
            require(row['send_token']==claim.token and row['plan_hash']==claim.plan.sha256,
                    'PUBLICATION_CLAIM_CONFLICT')
            await c.execute('INSERT INTO sns_publish.results(id,request_id,send_id,plan_hash,outcome,'
                'media_publish_sent,result_hash,payload) VALUES($1,$2,$3,$4,$5,$6,$7,$8::jsonb) '
                'ON CONFLICT(send_id,result_hash) DO NOTHING',uuid4(),claim.plan.request_id,claim.token,
                claim.plan.sha256,receipt.outcome,receipt.media_publish_sent,fingerprint(body),json.dumps(body))
            await self._reopen_conflicting_terminal(c, row)
            if receipt.outcome=='published':
                # Evidence and known media ID commit together. A failure or crash
                # before COMMIT rolls both back; a lost COMMIT reply is recoverable.
                await self._complete_locked(c,row,claim,receipt.media_id)
            elif receipt.outcome=='already_published' and row['state'] in ('sending','unknown'):
                await c.execute("UPDATE sns_publish.requests SET state='published_id_unknown' WHERE id=$1",claim.plan.request_id)
            elif receipt.outcome in ('not_sent','rejected','uncertain') and row['state']=='sending':
                if receipt.http_status is not None and receipt.error_code == 'PUBLISH_IN_PROGRESS':
                    return  # Another call may still be posting this container.
                state = 'unknown'
                if receipt.http_status is not None and not await c.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM sns_publish.results WHERE request_id=$1 AND send_id=$2 "
                    "AND outcome='not_sent' AND payload->>'error_code'='PUBLISH_IN_PROGRESS' "
                    "AND payload ? 'http_status')", claim.plan.request_id, claim.token,
                ):
                    state = receipt.outcome
                await c.execute('UPDATE sns_publish.requests SET state=$2 WHERE id=$1', claim.plan.request_id, state)

    async def _reopen_conflicting_terminal(self, c, row):
        """Under the request lock, reopen a terminal error with conflicting evidence."""
        if row['state'] not in TERMINAL_PUBLICATION_ERRORS:
            return
        state = await c.fetchval("""
            UPDATE sns_publish.requests q SET state='unknown' WHERE q.id=$1
            AND EXISTS (
                SELECT 1 FROM sns_publish.results r WHERE r.request_id=q.id
                AND r.send_id=q.send_token AND r.plan_hash=q.plan_hash
                AND (r.outcome IN ('published','already_published','uncertain')
                     OR (jsonb_typeof(r.payload->'http_status')='number'
                         AND (r.outcome<>q.state OR r.payload->>'error_code'='PUBLISH_IN_PROGRESS')))
            ) RETURNING q.state
            """, row['id'])
        if state is not None:
            row['state'] = state

    async def _recover_locked(self,c,row):
        """Recover durable publication evidence with or without a known media ID."""
        if row['state']=='published':
            return True
        await self._reopen_conflicting_terminal(c, row)
        if row['state'] not in ('sending','unknown','published_id_unknown'):
            return False
        evidence=await c.fetch('SELECT outcome,payload,result_hash FROM sns_publish.results '
            'WHERE request_id=$1 AND send_id=$2 AND plan_hash=$3 '
            "AND outcome IN ('published','already_published') "
            "ORDER BY (outcome='published') DESC,happened_at,id LIMIT 2",
            row['id'],row['send_token'],row['plan_hash'])
        if not evidence:
            return False
        outcome = evidence[0]['outcome']
        plan=PreparedPublication.from_data(row['plan'])
        claim=SendClaim(plan,row['send_token'])
        media_ids=set()
        for result in evidence:
            if result['outcome'] != outcome:
                break  # A known media ID takes precedence over evidence without an ID.
            try:
                body=json.loads(result['payload'])
                require(fingerprint(body)==result['result_hash'],'INVALID_SAVED_PUBLICATION_RESULT')
                receipt=PublishReceipt(**{**body,'send_id':UUID(body['send_id'])})
                receipt.check_claim(claim)
                require(receipt.outcome==outcome,'INVALID_SAVED_PUBLICATION_RESULT')
                media_ids.add(receipt.media_id)
            except PublicationError:
                raise
            except Exception:
                raise PublicationError('INVALID_SAVED_PUBLICATION_RESULT') from None
        if outcome == 'already_published':
            if row['state'] != 'published_id_unknown':
                await c.execute("UPDATE sns_publish.requests SET state='published_id_unknown' WHERE id=$1", row['id'])
            return True
        require(len(media_ids)==1,'PUBLICATION_RESULT_CONFLICT')
        await self._complete_locked(c,row,claim,next(iter(media_ids)))
        return True

    async def recover(self,request_id):
        require(isinstance(request_id,UUID))
        async with self.transaction() as c:
            row=saved(await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1 FOR UPDATE',request_id))
            return await self._recover_locked(c,row)

    async def reconcile(self, request_id, plan_hash, status):
        async with self.transaction() as c:
            row = saved(await c.fetchrow('SELECT * FROM sns_publish.requests WHERE id=$1 FOR UPDATE', request_id))
            require(row['plan_hash'] == plan_hash, 'PUBLICATION_CLAIM_CONFLICT')
            if await self._recover_locked(c,row):
                return
            # A lookup may have started before a negative publish receipt committed.
            observed_published = status == 'PUBLISHED'
            if row['state'] not in ('sending', 'unknown') and not (
                observed_published and row['state'] in TERMINAL_PUBLICATION_ERRORS
            ):
                return
            state = 'published_id_unknown' if observed_published else 'unknown'
            await c.execute('UPDATE sns_publish.requests SET state=$2 WHERE id=$1', request_id, state)


def canonical_text(plan):
    from app.services.sns_publication import canonical
    return canonical(plan.data()).decode('utf-8')
