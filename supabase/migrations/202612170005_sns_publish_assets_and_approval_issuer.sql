-- Backend-internal Instagram publish JPEG assets and explicit owner approval issuer.
-- Requires 202612080001 and 202612110005..202612150001.
-- Does not modify existing migrations, grant publisher approval writes, or touch owner source assets.
BEGIN;

CREATE ROLE quokka_sns_approver NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_sns_approver_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_sns_approver TO quokka_sns_approver_login;
ALTER ROLE quokka_sns_approver_login SET default_transaction_read_only=on;
GRANT USAGE ON SCHEMA sns_publish,public TO quokka_sns_approver;

CREATE TABLE sns_publish.publish_assets (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL,
 job_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision>0),
 sns_attempt integer NOT NULL CHECK(sns_attempt>0),
 source_png_sha256 text NOT NULL CHECK(source_png_sha256 ~ '^[0-9a-f]{64}$'),
 asset_sha256 text NOT NULL CHECK(asset_sha256 ~ '^[0-9a-f]{64}$'),
 object_key text GENERATED ALWAYS AS (
  'stores/' || store_id::text || '/publish-jpegs/' || id::text || '/' || asset_sha256 || '.jpg'
 ) STORED,
 content_type text NOT NULL CHECK(content_type='image/jpeg'),
 byte_length integer NOT NULL CHECK(byte_length BETWEEN 1 AND 8000000),
 width integer NOT NULL CHECK(width>0),
 height integer NOT NULL CHECK(height>0),
 reservation_expires_at timestamptz NOT NULL,
 stored_at timestamptz,
 state text GENERATED ALWAYS AS (
  CASE WHEN stored_at IS NULL THEN 'pending' ELSE 'completed' END
 ) STORED,
 revoked_at timestamptz,
 created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(reservation_expires_at>created_at),
 CHECK(stored_at IS NULL OR stored_at>=created_at),
 CHECK(revoked_at IS NULL OR revoked_at>=created_at),
 FOREIGN KEY(store_id,job_id) REFERENCES public.ad_jobs(store_id,id) ON DELETE RESTRICT,
 UNIQUE(id,store_id,job_id,revision,sns_attempt,asset_sha256,source_png_sha256)
);

CREATE UNIQUE INDEX sns_publish_assets_one_active
 ON sns_publish.publish_assets(store_id,job_id,revision,sns_attempt,source_png_sha256)
 WHERE revoked_at IS NULL;

CREATE FUNCTION sns_publish.publish_asset_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF TG_OP='INSERT' THEN
  PERFORM pg_advisory_xact_lock(
   hashtextextended('sns_publish_asset:' || NEW.store_id::text || ':' || NEW.job_id::text,0)
  );
  IF NEW.stored_at IS NOT NULL OR NEW.revoked_at IS NOT NULL THEN
   RAISE EXCEPTION 'SNS_PUBLISH_ASSET_REJECTED';
  END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW)-ARRAY['object_key','stored_at','state','revoked_at','updated_at'])
    IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['object_key','stored_at','state','revoked_at','updated_at']) THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF OLD.stored_at IS NOT NULL AND NEW.stored_at IS DISTINCT FROM OLD.stored_at THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF OLD.stored_at IS NULL AND NEW.stored_at IS NOT NULL THEN
  IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NOT NULL
     OR clock_timestamp()>OLD.reservation_expires_at THEN
   RAISE EXCEPTION 'SNS_PUBLISH_ASSET_EXPIRED';
  END IF;
 END IF;
 NEW.updated_at:=clock_timestamp();
 RETURN NEW;
END $$;

CREATE TRIGGER sns_publish_asset_guard BEFORE INSERT OR UPDATE OR DELETE ON sns_publish.publish_assets
 FOR EACH ROW EXECUTE FUNCTION sns_publish.publish_asset_guard();

-- Replace unconditional uniqueness on approvals with active-only partial uniqueness
-- so explicit revocation can be followed by a legitimate re-approval while keeping
-- at most one active approval per (account_id, job_id, revision, sns_attempt).
ALTER TABLE sns_publish.approvals
 DROP CONSTRAINT approvals_account_id_job_id_revision_sns_attempt_key;
CREATE UNIQUE INDEX sns_approvals_one_active_per_attempt
 ON sns_publish.approvals(account_id,job_id,revision,sns_attempt)
 WHERE revoked_at IS NULL;

-- Revoke default privileges; never expand quokka_sns_publisher privileges.
REVOKE ALL ON FUNCTION sns_publish.publish_asset_guard()
 FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher,quokka_sns_approver;
REVOKE ALL ON sns_publish.publish_assets
 FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher;

-- Minimal privileges for quokka_sns_approver (approval & publish-asset issuance only;
-- zero write privileges on requests, items, events, results, preparations, or calls).
GRANT SELECT ON sns_publish.publish_assets TO quokka_sns_approver;
GRANT INSERT(id,store_id,job_id,revision,sns_attempt,source_png_sha256,asset_sha256,
             content_type,byte_length,width,height,reservation_expires_at,created_by)
 ON sns_publish.publish_assets TO quokka_sns_approver;
GRANT UPDATE(stored_at,revoked_at,updated_at) ON sns_publish.publish_assets TO quokka_sns_approver;

GRANT SELECT ON sns_publish.approvals TO quokka_sns_approver;
GRANT INSERT(id,account_id,store_id,job_id,revision,sns_attempt,asset_id,asset_sha256,
             source_png_sha256,input_snapshot_sha256,approved_by,valid_until)
 ON sns_publish.approvals TO quokka_sns_approver;
GRANT UPDATE(revoked_at) ON sns_publish.approvals TO quokka_sns_approver;

GRANT SELECT(id,account_id,state) ON sns_publish.requests TO quokka_sns_approver;
GRANT SELECT(request_id,approval_id,account_id,store_id,job_id,revision,sns_attempt,included_order)
 ON sns_publish.items TO quokka_sns_approver;
GRANT SELECT(id,store_id,input_snapshot) ON public.ad_jobs TO quokka_sns_approver;
GRANT SELECT(id,deleted_at) ON public.stores TO quokka_sns_approver;
GRANT SELECT(store_id,user_id,revoked_at) ON public.store_memberships TO quokka_sns_approver;

ALTER TABLE sns_publish.publish_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.publish_assets FORCE ROW LEVEL SECURITY;

-- Actor- and store-scoped Fail-Closed RLS policies for quokka_sns_approver.
CREATE POLICY sns_approver_memberships ON public.store_memberships FOR SELECT TO quokka_sns_approver
 USING(
  current_setting('app.current_actor_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND user_id=current_setting('app.current_actor_id',true)::uuid
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND revoked_at IS NULL
 );

CREATE POLICY sns_approver_stores ON public.stores FOR SELECT TO quokka_sns_approver
 USING(
  current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND id=current_setting('app.current_store_id',true)::uuid
  AND deleted_at IS NULL
  AND EXISTS(SELECT 1 FROM public.store_memberships m WHERE m.store_id=stores.id)
 );

CREATE POLICY sns_approver_jobs ON public.ad_jobs FOR SELECT TO quokka_sns_approver
 USING(
  current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=ad_jobs.store_id)
 );

CREATE POLICY sns_approver_publish_assets_select ON sns_publish.publish_assets FOR SELECT TO quokka_sns_approver
 USING(
  current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=publish_assets.store_id)
 );

CREATE POLICY sns_approver_publish_assets_insert ON sns_publish.publish_assets FOR INSERT TO quokka_sns_approver
 WITH CHECK(
  current_setting('app.current_actor_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND created_by=current_setting('app.current_actor_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=publish_assets.store_id)
 );

CREATE POLICY sns_approver_publish_assets_update ON sns_publish.publish_assets FOR UPDATE TO quokka_sns_approver
 USING(
  current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=publish_assets.store_id)
 )
 WITH CHECK(
  current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=publish_assets.store_id)
 );

CREATE POLICY sns_approver_approvals_select ON sns_publish.approvals FOR SELECT TO quokka_sns_approver
 USING(
  current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=approvals.store_id)
 );

CREATE POLICY sns_approver_approvals_insert ON sns_publish.approvals FOR INSERT TO quokka_sns_approver
 WITH CHECK(
  current_setting('app.current_actor_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND approved_by=current_setting('app.current_actor_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=approvals.store_id)
 );

CREATE POLICY sns_approver_approvals_update ON sns_publish.approvals FOR UPDATE TO quokka_sns_approver
 USING(
  current_setting('app.current_actor_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND approved_by=current_setting('app.current_actor_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=approvals.store_id)
 )
 WITH CHECK(
  current_setting('app.current_actor_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND approved_by=current_setting('app.current_actor_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=approvals.store_id)
 );

CREATE POLICY sns_approver_items_select ON sns_publish.items FOR SELECT TO quokka_sns_approver
 USING(
  current_setting('app.current_store_id',true) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  AND store_id=current_setting('app.current_store_id',true)::uuid
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=items.store_id)
 );

CREATE POLICY sns_approver_requests_select ON sns_publish.requests FOR SELECT TO quokka_sns_approver
 USING(
  EXISTS(SELECT 1 FROM sns_publish.items i WHERE i.request_id=requests.id)
 );

COMMIT;
