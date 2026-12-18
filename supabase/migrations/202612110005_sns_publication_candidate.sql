-- Backend-only candidate. Requires #66; deliberately independent of unmerged #69.
-- No shared/production application, credentials, approval bootstrap, or live publisher.
BEGIN;
CREATE ROLE quokka_sns_publisher NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_sns_publisher_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_sns_publisher TO quokka_sns_publisher_login;
ALTER ROLE quokka_sns_publisher_login SET default_transaction_read_only=on;
CREATE SCHEMA sns_publish;
REVOKE ALL ON SCHEMA sns_publish FROM PUBLIC,anon,authenticated,service_role;
GRANT USAGE ON SCHEMA sns_publish,public TO quokka_sns_publisher;

-- Only an independently authorized server registration procedure may supply
-- these snapshots. The publisher/owner/public roles cannot insert or approve.
-- This migration does not implement owner approval or infer it from generation.
CREATE TABLE sns_publish.approvals (
 id uuid PRIMARY KEY,
 account_id text NOT NULL CHECK(account_id ~ '^[0-9]{1,32}$'),
 store_id uuid NOT NULL,
 job_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision>0),
 sns_attempt integer NOT NULL CHECK(sns_attempt>0),
 asset_id uuid NOT NULL,
 asset_sha256 text NOT NULL CHECK(asset_sha256 ~ '^[0-9a-f]{64}$'),
 source_png_sha256 text NOT NULL CHECK(source_png_sha256 ~ '^[0-9a-f]{64}$'),
 input_snapshot_sha256 text NOT NULL CHECK(input_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 approved_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 approved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 valid_until timestamptz NOT NULL,
 revoked_at timestamptz,
 CHECK(valid_until>approved_at AND (revoked_at IS NULL OR revoked_at>=approved_at)),
 FOREIGN KEY(store_id,job_id) REFERENCES public.ad_jobs(store_id,id) ON DELETE RESTRICT,
 UNIQUE(account_id,job_id,revision,sns_attempt),
 UNIQUE(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256)
);
CREATE TABLE sns_publish.requests (
 id uuid PRIMARY KEY,
 account_id text NOT NULL CHECK(account_id ~ '^[0-9]{1,32}$'),
 container_id text NOT NULL CHECK(container_id ~ '^[0-9]{1,32}$'),
 plan_hash text NOT NULL CHECK(plan_hash ~ '^[0-9a-f]{64}$'),
 plan jsonb NOT NULL CHECK(jsonb_typeof(plan)='object' AND octet_length(plan::text)<=65536
   AND jsonb_typeof(plan->'caption')='string' AND length(plan->>'caption') BETWEEN 1 AND 2200
   AND jsonb_typeof(plan->'items')='array' AND jsonb_array_length(plan->'items') BETWEEN 1 AND 10
   AND (plan->>'request_id') IS NOT DISTINCT FROM id::text
   AND (plan->>'account_id') IS NOT DISTINCT FROM account_id
   AND (plan->>'container_id') IS NOT DISTINCT FROM container_id),
 expires_at timestamptz NOT NULL,
 state text NOT NULL DEFAULT 'prepared'
   CHECK(state IN ('prepared','sending','unknown','published','published_id_unknown','blocked')),
 send_token uuid,
 media_id text CHECK(media_id ~ '^[0-9]{1,32}$'),
 reason text CHECK(reason IN ('EXPIRED','APPROVAL_REVOKED','NOT_AUTHORIZED','INPUT_CHANGED','STALE_APPROVAL')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(account_id,container_id), UNIQUE(id,account_id),
 CHECK((state IN ('prepared','blocked'))=(send_token IS NULL)),
 CHECK((state='published')=(media_id IS NOT NULL)),
 CHECK((state='blocked')=(reason IS NOT NULL))
);
CREATE TABLE sns_publish.items (
 request_id uuid NOT NULL,
 original_index integer NOT NULL CHECK(original_index BETWEEN 0 AND 9),
 included_order integer CHECK(included_order BETWEEN 0 AND 9),
 excluded_reason text CHECK(excluded_reason IN ('image_rejected','container_error','container_wait_timeout')),
 approval_id uuid NOT NULL,
 account_id text NOT NULL,
 store_id uuid NOT NULL,
 job_id uuid NOT NULL,
 revision integer NOT NULL,
 sns_attempt integer NOT NULL,
 asset_id uuid NOT NULL,
 asset_sha256 text NOT NULL,
 source_png_sha256 text NOT NULL,
 input_snapshot_sha256 text NOT NULL,
 PRIMARY KEY(request_id,original_index),
 UNIQUE(request_id,job_id), UNIQUE(request_id,included_order),
 CHECK((included_order IS NOT NULL AND excluded_reason IS NULL)
    OR (included_order IS NULL AND excluded_reason IS NOT NULL)),
 FOREIGN KEY(request_id,account_id) REFERENCES sns_publish.requests(id,account_id) ON DELETE RESTRICT,
 FOREIGN KEY(approval_id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256)
  REFERENCES sns_publish.approvals(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,source_png_sha256,input_snapshot_sha256)
  ON DELETE RESTRICT
);
-- A different request/container cannot silently republish the same approval.
CREATE UNIQUE INDEX sns_once_per_approved_source
 ON sns_publish.items(account_id,job_id,revision,sns_attempt) WHERE included_order IS NOT NULL;
CREATE TABLE sns_publish.events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 request_id uuid NOT NULL REFERENCES sns_publish.requests(id) ON DELETE RESTRICT,
 previous_state text,
 state text NOT NULL,
 happened_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE FUNCTION sns_publish.immutable_approval() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' OR (to_jsonb(NEW)-'revoked_at') IS DISTINCT FROM (to_jsonb(OLD)-'revoked_at')
    OR OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL THEN
  RAISE EXCEPTION 'SNS_APPROVAL_IMMUTABLE';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER sns_approval_guard BEFORE UPDATE OR DELETE ON sns_publish.approvals
 FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_approval();
CREATE FUNCTION sns_publish.approval_insert_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 -- New approvals serialize only with checks for this account/job. Revocations
 -- use ordinary row locks, so they do not acquire locks in reverse order.
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_source:' || NEW.account_id || ':' || NEW.job_id::text,0));
 RETURN NEW;
END $$;
CREATE TRIGGER sns_approval_insert_guard BEFORE INSERT ON sns_publish.approvals
 FOR EACH ROW EXECUTE FUNCTION sns_publish.approval_insert_guard();

CREATE FUNCTION sns_publish.request_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'SNS_RECORD_IMMUTABLE'; END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.state<>'prepared' OR NEW.send_token IS NOT NULL THEN RAISE EXCEPTION 'SNS_TRANSITION_REJECTED'; END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW)-ARRAY['state','send_token','media_id','reason','updated_at'])
    IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['state','send_token','media_id','reason','updated_at']) THEN
  RAISE EXCEPTION 'SNS_RECORD_IMMUTABLE';
 END IF;
 IF NOT ((OLD.state='prepared' AND NEW.state IN ('sending','blocked'))
   OR (OLD.state IN ('sending','unknown') AND NEW.state IN ('unknown','published','published_id_unknown'))
   OR (OLD.state='published_id_unknown' AND NEW.state='published')) THEN
  RAISE EXCEPTION 'SNS_TRANSITION_REJECTED';
 END IF;
 IF OLD.state<>'prepared' AND NEW.send_token IS DISTINCT FROM OLD.send_token THEN
  RAISE EXCEPTION 'SNS_TOKEN_IMMUTABLE';
 END IF;
 NEW.updated_at=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER sns_request_guard BEFORE INSERT OR UPDATE OR DELETE ON sns_publish.requests
 FOR EACH ROW EXECUTE FUNCTION sns_publish.request_guard();

CREATE FUNCTION sns_publish.immutable_history() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'SNS_RECORD_IMMUTABLE'; END $$;
CREATE TRIGGER sns_item_guard BEFORE UPDATE OR DELETE ON sns_publish.items
 FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_history();
CREATE TRIGGER sns_event_guard BEFORE UPDATE OR DELETE ON sns_publish.events
 FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_history();
CREATE FUNCTION sns_publish.item_insert_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM id FROM sns_publish.requests WHERE id=NEW.request_id AND state='prepared' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'SNS_RECORD_IMMUTABLE'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER sns_item_insert_guard BEFORE INSERT ON sns_publish.items
 FOR EACH ROW EXECUTE FUNCTION sns_publish.item_insert_guard();
CREATE FUNCTION sns_publish.record_event() RETURNS trigger
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO sns_publish.events(request_id,previous_state,state)
 VALUES(NEW.id,CASE WHEN TG_OP='UPDATE' THEN OLD.state ELSE NULL END,NEW.state);
 RETURN NEW;
END $$;
CREATE TRIGGER sns_event AFTER INSERT OR UPDATE ON sns_publish.requests
 FOR EACH ROW EXECUTE FUNCTION sns_publish.record_event();

-- A narrowly scoped lock capability avoids giving the publisher UPDATE rights
-- merely to use SELECT FOR SHARE. It returns no data and touches no external
-- service. No triggers are added to any existing public business table.
CREATE FUNCTION sns_publish.lock_sources(approval_ids uuid[]) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a record; snapshot jsonb;
BEGIN
 IF session_user<>'quokka_sns_publisher_login' OR approval_ids IS NULL OR cardinality(approval_ids) NOT BETWEEN 1 AND 10
    OR cardinality(approval_ids)<>(SELECT count(DISTINCT value) FROM unnest(approval_ids) value) THEN
  RAISE EXCEPTION 'SNS_LOCK_SCOPE_REJECTED';
 END IF;
 FOR a IN SELECT account_id,job_id FROM sns_publish.approvals WHERE id=ANY(approval_ids) ORDER BY account_id,job_id LOOP
  PERFORM pg_advisory_xact_lock(hashtextextended('sns_source:' || a.account_id || ':' || a.job_id::text,0));
 END LOOP;
 FOR a IN SELECT * FROM sns_publish.approvals WHERE id=ANY(approval_ids) ORDER BY id FOR SHARE LOOP
  PERFORM id FROM public.stores WHERE id=a.store_id FOR SHARE;
  PERFORM store_id FROM public.store_memberships WHERE store_id=a.store_id AND user_id=a.approved_by FOR SHARE;
  SELECT input_snapshot INTO snapshot FROM public.ad_jobs WHERE id=a.job_id AND store_id=a.store_id FOR SHARE;
  IF snapshot IS NULL OR jsonb_typeof(snapshot->'menus') IS DISTINCT FROM 'array' THEN
   RAISE EXCEPTION 'SNS_LOCK_SCOPE_REJECTED';
  END IF;
  IF jsonb_array_length(snapshot->'menus') NOT BETWEEN 1 AND 10 THEN
   RAISE EXCEPTION 'SNS_LOCK_SCOPE_REJECTED';
  END IF;
  PERFORM code FROM public.store_categories WHERE code=(snapshot#>>'{store,category_code}') FOR SHARE;
  PERFORM id FROM public.business_sessions WHERE id=(snapshot#>>'{session,id}')::uuid FOR SHARE;
  PERFORM id FROM public.menus WHERE id IN (
   SELECT (value->>'id')::uuid FROM jsonb_array_elements(snapshot->'menus') value
  ) ORDER BY id FOR SHARE;
 END LOOP;
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA sns_publish FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA sns_publish FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA sns_publish FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher;
GRANT EXECUTE ON FUNCTION sns_publish.lock_sources(uuid[]) TO quokka_sns_publisher;
GRANT SELECT ON sns_publish.approvals,sns_publish.requests,sns_publish.items,sns_publish.events TO quokka_sns_publisher;
GRANT INSERT(id,account_id,container_id,plan_hash,plan,expires_at) ON sns_publish.requests TO quokka_sns_publisher;
GRANT UPDATE(state,send_token,media_id,reason) ON sns_publish.requests TO quokka_sns_publisher;
GRANT INSERT ON sns_publish.items TO quokka_sns_publisher;
GRANT SELECT(id,name,category_code,deleted_at) ON public.stores TO quokka_sns_publisher;
GRANT SELECT(code,name,is_active) ON public.store_categories TO quokka_sns_publisher;
GRANT SELECT(id,store_id,name,price,currency,is_sold_out,is_selling,deleted_at) ON public.menus TO quokka_sns_publisher;
GRANT SELECT(id,store_id,start_at,end_at,early_end_at,status,is_closed_all,region_code,place_name,latitude,longitude,deleted_at)
 ON public.business_sessions TO quokka_sns_publisher;
GRANT SELECT(store_id,user_id,revoked_at) ON public.store_memberships TO quokka_sns_publisher;
GRANT SELECT(id,store_id,input_snapshot) ON public.ad_jobs TO quokka_sns_publisher;
ALTER TABLE sns_publish.approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.approvals FORCE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.requests FORCE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.items ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.items FORCE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.events FORCE ROW LEVEL SECURITY;
-- Dedicated system worker, never an owner/JWT request path. Historical reads
-- survive revocation for reconciliation. Admission/claim recheck authorization.
CREATE POLICY sns_system_read ON sns_publish.approvals FOR SELECT TO quokka_sns_publisher USING(true);
CREATE POLICY sns_system_requests ON sns_publish.requests TO quokka_sns_publisher USING(true) WITH CHECK(true);
CREATE POLICY sns_system_items ON sns_publish.items TO quokka_sns_publisher USING(true) WITH CHECK(true);
CREATE POLICY sns_system_events ON sns_publish.events TO quokka_sns_publisher,postgres USING(true) WITH CHECK(true);
CREATE POLICY sns_stores_read ON public.stores FOR SELECT TO quokka_sns_publisher USING(true);
CREATE POLICY sns_categories_read ON public.store_categories FOR SELECT TO quokka_sns_publisher USING(true);
CREATE POLICY sns_menus_read ON public.menus FOR SELECT TO quokka_sns_publisher USING(true);
CREATE POLICY sns_sessions_read ON public.business_sessions FOR SELECT TO quokka_sns_publisher USING(true);
CREATE POLICY sns_memberships_read ON public.store_memberships FOR SELECT TO quokka_sns_publisher USING(true);
CREATE POLICY sns_jobs_read ON public.ad_jobs FOR SELECT TO quokka_sns_publisher USING(true);
COMMIT;
