-- Candidate after SNS migration 202612170006. Confirm number/catalog with Infra.
-- No publisher permission changes, activation, credentials or shared DB application.
BEGIN;
CREATE TABLE sns_publish.publish_assets (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL,
 job_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision > 0),
 sns_attempt integer NOT NULL CHECK(sns_attempt > 0),
 source_png_sha256 text NOT NULL CHECK(source_png_sha256 ~ '^[0-9a-f]{64}$'),
 asset_sha256 text NOT NULL CHECK(asset_sha256 ~ '^[0-9a-f]{64}$'),
 object_key text GENERATED ALWAYS AS (
  'stores/' || store_id::text || '/publish-jpegs/' || id::text || '/' || asset_sha256 || '.jpg'
 ) STORED,
 content_type text NOT NULL CHECK(content_type = 'image/jpeg'),
 byte_length integer NOT NULL CHECK(byte_length BETWEEN 1 AND 8000000),
 width integer NOT NULL CHECK(width BETWEEN 1 AND 4096),
 height integer NOT NULL CHECK(height BETWEEN 1 AND 4096),
 reservation_expires_at timestamptz NOT NULL,
 stored_at timestamptz,
 state text GENERATED ALWAYS AS (
  CASE WHEN stored_at IS NULL THEN 'pending' ELSE 'completed' END
 ) STORED,
 revoked_at timestamptz,
 created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(width::bigint * height <= 12000000),
 CHECK(width::bigint * 5 >= height::bigint * 4 AND width::bigint * 100 <= height::bigint * 191),
 CHECK(reservation_expires_at > created_at),
 CHECK(stored_at IS NULL OR stored_at >= created_at),
 CHECK(revoked_at IS NULL OR revoked_at >= created_at),
 FOREIGN KEY(store_id, job_id) REFERENCES public.ad_jobs(store_id, id) ON DELETE RESTRICT,
 UNIQUE(id, store_id, job_id, revision, sns_attempt, asset_sha256, source_png_sha256)
);

CREATE UNIQUE INDEX sns_publish_assets_one_active
 ON sns_publish.publish_assets(store_id, job_id, revision, sns_attempt, source_png_sha256)
 WHERE revoked_at IS NULL;

CREATE FUNCTION sns_publish.publish_asset_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF TG_OP = 'INSERT' THEN
  PERFORM pg_advisory_xact_lock(
   hashtextextended('sns_publish_asset:' || NEW.store_id::text || ':' || NEW.job_id::text, 0)
  );
  IF NEW.stored_at IS NOT NULL OR NEW.revoked_at IS NOT NULL THEN
   RAISE EXCEPTION 'SNS_PUBLISH_ASSET_REJECTED';
  END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW) - ARRAY['object_key', 'stored_at', 'state', 'revoked_at', 'updated_at'])
    IS DISTINCT FROM
    (to_jsonb(OLD) - ARRAY['object_key', 'stored_at', 'state', 'revoked_at', 'updated_at']) THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF OLD.stored_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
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
     OR clock_timestamp() > OLD.reservation_expires_at THEN
   RAISE EXCEPTION 'SNS_PUBLISH_ASSET_EXPIRED';
  END IF;
 END IF;
 NEW.updated_at := clock_timestamp();
 RETURN NEW;
END $$;

CREATE TRIGGER sns_publish_asset_guard
 BEFORE INSERT OR UPDATE OR DELETE ON sns_publish.publish_assets
 FOR EACH ROW EXECUTE FUNCTION sns_publish.publish_asset_guard();

REVOKE ALL ON TABLE sns_publish.publish_assets FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher,quokka_sns_publisher_login,quokka_sns_approver,quokka_sns_approver_login;
REVOKE ALL ON FUNCTION sns_publish.publish_asset_guard() FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher,quokka_sns_publisher_login,quokka_sns_approver,quokka_sns_approver_login;

GRANT SELECT (id, store_id, job_id, revision, sns_attempt, source_png_sha256, asset_sha256,
              object_key, content_type, byte_length, width, height, reservation_expires_at,
              stored_at, state, revoked_at, created_by, created_at, updated_at),
      INSERT (id, store_id, job_id, revision, sns_attempt, source_png_sha256, asset_sha256,
              content_type, byte_length, width, height, reservation_expires_at, created_by),
      UPDATE (stored_at, revoked_at, updated_at)
 ON sns_publish.publish_assets TO quokka_sns_approver;

ALTER TABLE sns_publish.publish_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.publish_assets FORCE ROW LEVEL SECURITY;

-- No broad business-table grant. Scope is checked inside this fixed-path helper.
CREATE FUNCTION sns_publish.publish_asset_scope(p_store uuid,p_job uuid) RETURNS boolean
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT session_user='quokka_sns_approver_login'
  AND current_setting('quokka.publish_asset_store_id',true)=p_store::text
  AND EXISTS(SELECT 1 FROM public.ad_jobs j
    JOIN public.stores s ON s.id=j.store_id
    JOIN public.store_memberships m ON m.store_id=s.id
    WHERE j.id=p_job AND j.store_id=p_store AND s.deleted_at IS NULL
      AND m.user_id=public.quokka_actor_id() AND m.revoked_at IS NULL)
$$;
REVOKE ALL ON FUNCTION sns_publish.publish_asset_scope(uuid,uuid)
 FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher,quokka_sns_publisher_login,
      quokka_sns_approver,quokka_sns_approver_login;
GRANT EXECUTE ON FUNCTION sns_publish.publish_asset_scope(uuid,uuid) TO quokka_sns_approver;
CREATE POLICY sns_publish_assets_read ON sns_publish.publish_assets FOR SELECT TO quokka_sns_approver
 USING(sns_publish.publish_asset_scope(store_id,job_id));
CREATE POLICY sns_publish_assets_insert ON sns_publish.publish_assets FOR INSERT TO quokka_sns_approver
 WITH CHECK(sns_publish.publish_asset_scope(store_id,job_id)
            AND created_by::text=current_setting('quokka.user_id',true));
CREATE POLICY sns_publish_assets_update ON sns_publish.publish_assets FOR UPDATE TO quokka_sns_approver
 USING(sns_publish.publish_asset_scope(store_id,job_id)
       AND created_by::text=current_setting('quokka.user_id',true))
 WITH CHECK(sns_publish.publish_asset_scope(store_id,job_id)
            AND created_by::text=current_setting('quokka.user_id',true));
COMMIT;
