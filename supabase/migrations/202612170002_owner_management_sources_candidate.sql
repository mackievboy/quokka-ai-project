-- REVIEW CANDIDATE ONLY. Existing owner/public/worker LOGIN grants unchanged.
-- Requires public-read, thumbnail and owner-admission migrations. Not applied.
BEGIN;
CREATE ROLE quokka_owner_management NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_owner_management_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_owner_api,quokka_owner_management TO quokka_owner_management_login;
ALTER ROLE quokka_owner_management_login SET default_transaction_read_only=on;
GRANT USAGE ON SCHEMA public TO quokka_owner_management;

CREATE TABLE public.owner_source_assets (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
 created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 idempotency_key varchar(128) NOT NULL CHECK(idempotency_key ~ '^[A-Za-z0-9._:-]{16,128}$'),
 object_key text GENERATED ALWAYS AS ('stores/' || store_id::text || '/sources/' || id::text || '.jpg') STORED,
 content_type text NOT NULL CHECK(content_type='image/jpeg'),
 byte_length integer NOT NULL CHECK(byte_length BETWEEN 1 AND 10485760),
 sha256 text NOT NULL CHECK(sha256 ~ '^[0-9a-f]{64}$'),
 width integer NOT NULL CHECK(width BETWEEN 1 AND 4096),
 height integer NOT NULL CHECK(height BETWEEN 1 AND 4096),
 reservation_expires_at timestamptz NOT NULL,
 stored_at timestamptz,
 state text GENERATED ALWAYS AS (CASE WHEN stored_at IS NULL THEN 'pending' ELSE 'completed' END) STORED,
 revoked_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(store_id,id), UNIQUE(object_key), UNIQUE(store_id,created_by,idempotency_key),
 CHECK(width::bigint*height<=12000000),
 CHECK(reservation_expires_at>created_at),
 CHECK(stored_at IS NULL OR stored_at BETWEEN created_at AND reservation_expires_at),
 CHECK(revoked_at IS NULL OR revoked_at>=created_at)
);

ALTER TABLE public.menus ADD COLUMN description varchar(200)
 CHECK(description IS NULL OR length(btrim(description))>0);
ALTER TABLE public.menus ADD COLUMN is_featured boolean NOT NULL DEFAULT false;
ALTER TABLE public.menus ADD COLUMN image_asset_id uuid;
ALTER TABLE public.menus ADD CONSTRAINT menus_store_identity UNIQUE(store_id,id);
ALTER TABLE public.business_sessions ADD CONSTRAINT sessions_store_identity UNIQUE(store_id,id);
ALTER TABLE public.menus ADD CONSTRAINT menus_source_same_store
 FOREIGN KEY(store_id,image_asset_id) REFERENCES public.owner_source_assets(store_id,id) ON DELETE RESTRICT;
CREATE UNIQUE INDEX menus_one_featured_per_store ON public.menus(store_id)
 WHERE is_featured AND deleted_at IS NULL;

-- Private management photo; existing public thumbnail_asset_id stays independent.
ALTER TABLE public.stores ADD COLUMN photo_asset_id uuid;
ALTER TABLE public.stores ADD CONSTRAINT stores_source_same_store
 FOREIGN KEY(id,photo_asset_id) REFERENCES public.owner_source_assets(store_id,id) ON DELETE RESTRICT;

CREATE TABLE public.owner_ad_job_sources (
 job_id uuid PRIMARY KEY,
 store_id uuid NOT NULL,
 source_asset_id uuid NOT NULL,
 created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 store_intro varchar(2000),
 featured_description varchar(200),
 created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(store_id,job_id) REFERENCES public.ad_jobs(store_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(store_id,source_asset_id) REFERENCES public.owner_source_assets(store_id,id) ON DELETE RESTRICT
);

CREATE TABLE public.owner_management_requests (
 store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
 created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 operation text NOT NULL CHECK(operation IN ('create_menu','create_session')),
 idempotency_key varchar(128) NOT NULL CHECK(idempotency_key ~ '^[A-Za-z0-9._:-]{16,128}$'),
 request_sha256 text NOT NULL CHECK(request_sha256 ~ '^[0-9a-f]{64}$'),
 menu_id uuid,
 session_id uuid,
 created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(store_id,created_by,operation,idempotency_key),
 FOREIGN KEY(store_id,menu_id) REFERENCES public.menus(store_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(store_id,session_id) REFERENCES public.business_sessions(store_id,id) ON DELETE RESTRICT,
 CHECK((operation='create_menu' AND menu_id IS NOT NULL AND session_id IS NULL)
    OR (operation='create_session' AND session_id IS NOT NULL AND menu_id IS NULL))
);

CREATE FUNCTION public.quokka_guard_source_asset() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Source tombstones must be retained'; END IF;
 IF (NEW.id,NEW.store_id,NEW.created_by,NEW.idempotency_key,NEW.content_type,
     NEW.byte_length,NEW.sha256,NEW.width,NEW.height,NEW.reservation_expires_at,NEW.created_at)
   IS DISTINCT FROM
    (OLD.id,OLD.store_id,OLD.created_by,OLD.idempotency_key,OLD.content_type,
     OLD.byte_length,OLD.sha256,OLD.width,OLD.height,OLD.reservation_expires_at,OLD.created_at)
   OR (OLD.stored_at IS NOT NULL AND NEW.stored_at IS DISTINCT FROM OLD.stored_at)
   OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at)
 THEN RAISE EXCEPTION 'Immutable original source'; END IF;
 IF NEW.stored_at IS DISTINCT FROM OLD.stored_at
    AND (OLD.revoked_at IS NOT NULL OR CURRENT_TIMESTAMP>OLD.reservation_expires_at)
 THEN RAISE EXCEPTION 'Source reservation cannot be completed'; END IF;
 NEW.updated_at=CURRENT_TIMESTAMP;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_source_asset BEFORE UPDATE OR DELETE ON public.owner_source_assets
 FOR EACH ROW EXECUTE FUNCTION public.quokka_guard_source_asset();

CREATE FUNCTION public.quokka_owner_append_only() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Owner source bindings and request receipts are immutable'; END $$;
CREATE TRIGGER immutable_job_source BEFORE UPDATE OR DELETE ON public.owner_ad_job_sources
 FOR EACH ROW EXECUTE FUNCTION public.quokka_owner_append_only();
CREATE TRIGGER immutable_management_request BEFORE UPDATE OR DELETE ON public.owner_management_requests
 FOR EACH ROW EXECUTE FUNCTION public.quokka_owner_append_only();

CREATE FUNCTION public.quokka_guard_management_row() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE source_id uuid; parent_id uuid; source_changed boolean=false;
BEGIN
 IF TG_OP='UPDATE' THEN
  IF NEW.id IS DISTINCT FROM OLD.id OR NEW.created_at IS DISTINCT FROM OLD.created_at
    OR (OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS DISTINCT FROM OLD.deleted_at)
  THEN RAISE EXCEPTION 'Immutable management identity or tombstone'; END IF;
  IF TG_TABLE_NAME<>'stores' THEN
   IF NEW.store_id IS DISTINCT FROM OLD.store_id THEN RAISE EXCEPTION 'Immutable store association'; END IF;
  END IF;
 END IF;
 IF TG_TABLE_NAME='stores' THEN
  source_id=NEW.photo_asset_id; parent_id=NEW.id;
  source_changed=NEW.photo_asset_id IS DISTINCT FROM OLD.photo_asset_id;
 ELSIF TG_TABLE_NAME='menus' THEN
  source_id=NEW.image_asset_id; parent_id=NEW.store_id;
  IF TG_OP='INSERT' THEN source_changed=true;
  ELSE source_changed=NEW.image_asset_id IS DISTINCT FROM OLD.image_asset_id; END IF;
 END IF;
 IF source_changed AND source_id IS NOT NULL THEN
  IF NOT EXISTS(SELECT 1 FROM public.owner_source_assets a WHERE a.id=source_id AND a.store_id=parent_id
      AND a.stored_at IS NOT NULL AND a.revoked_at IS NULL)
  THEN RAISE EXCEPTION 'A completed current same-store original is required'; END IF;
 END IF;
 NEW.updated_at=CURRENT_TIMESTAMP;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_owner_store BEFORE UPDATE ON public.stores
 FOR EACH ROW EXECUTE FUNCTION public.quokka_guard_management_row();
CREATE TRIGGER guard_owner_menu BEFORE INSERT OR UPDATE ON public.menus
 FOR EACH ROW EXECUTE FUNCTION public.quokka_guard_management_row();
CREATE TRIGGER guard_owner_session BEFORE INSERT OR UPDATE ON public.business_sessions
 FOR EACH ROW EXECUTE FUNCTION public.quokka_guard_management_row();

REVOKE ALL ON FUNCTION public.quokka_guard_source_asset(),public.quokka_owner_append_only(),public.quokka_guard_management_row()
 FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON public.owner_source_assets,public.owner_ad_job_sources,public.owner_management_requests
 FROM PUBLIC,anon,authenticated,service_role;
ALTER TABLE public.owner_source_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.owner_source_assets FORCE ROW LEVEL SECURITY;
ALTER TABLE public.owner_ad_job_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.owner_ad_job_sources FORCE ROW LEVEL SECURITY;
ALTER TABLE public.owner_management_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.owner_management_requests FORCE ROW LEVEL SECURITY;

CREATE POLICY source_manager_read ON public.owner_source_assets FOR SELECT TO quokka_owner_management
 USING(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=owner_source_assets.store_id AND s.deleted_at IS NULL));
CREATE POLICY source_manager_insert ON public.owner_source_assets FOR INSERT TO quokka_owner_management
 WITH CHECK(created_by=public.quokka_actor_id() AND stored_at IS NULL AND revoked_at IS NULL
  AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=owner_source_assets.store_id AND s.deleted_at IS NULL));
CREATE POLICY source_manager_update ON public.owner_source_assets FOR UPDATE TO quokka_owner_management
 USING(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=owner_source_assets.store_id AND s.deleted_at IS NULL))
 WITH CHECK(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=owner_source_assets.store_id AND s.deleted_at IS NULL));
CREATE POLICY job_source_manager_read ON public.owner_ad_job_sources FOR SELECT TO quokka_owner_management
 USING(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=owner_ad_job_sources.store_id AND s.deleted_at IS NULL));
CREATE POLICY job_source_manager_insert ON public.owner_ad_job_sources FOR INSERT TO quokka_owner_management
 WITH CHECK(created_by=public.quokka_actor_id()
  AND EXISTS(SELECT 1 FROM public.ad_jobs j WHERE j.id=owner_ad_job_sources.job_id
      AND j.store_id=owner_ad_job_sources.store_id AND j.created_by=public.quokka_actor_id())
  AND EXISTS(SELECT 1 FROM public.owner_source_assets a WHERE a.id=owner_ad_job_sources.source_asset_id
      AND a.store_id=owner_ad_job_sources.store_id AND a.stored_at IS NOT NULL AND a.revoked_at IS NULL));
CREATE POLICY request_manager_read ON public.owner_management_requests FOR SELECT TO quokka_owner_management
 USING(created_by=public.quokka_actor_id() AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=owner_management_requests.store_id AND s.deleted_at IS NULL));
CREATE POLICY request_manager_insert ON public.owner_management_requests FOR INSERT TO quokka_owner_management
 WITH CHECK(created_by=public.quokka_actor_id() AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=owner_management_requests.store_id AND s.deleted_at IS NULL));

CREATE POLICY manager_store_update ON public.stores FOR UPDATE TO quokka_owner_management
 USING(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.store_memberships m WHERE m.store_id=stores.id))
 WITH CHECK(EXISTS(SELECT 1 FROM public.store_memberships m WHERE m.store_id=stores.id));
-- Tombstones are readable by this trusted API role for replay/CAS, not by the
-- old owner/public roles. HTTP repositories must exclude deleted rows explicitly.
CREATE POLICY manager_store_read ON public.stores FOR SELECT TO quokka_owner_management
 USING(EXISTS(SELECT 1 FROM public.store_memberships m WHERE m.store_id=stores.id));
CREATE POLICY manager_menu_read ON public.menus FOR SELECT TO quokka_owner_management
 USING(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=menus.store_id AND s.deleted_at IS NULL));
CREATE POLICY manager_session_read ON public.business_sessions FOR SELECT TO quokka_owner_management
 USING(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=business_sessions.store_id AND s.deleted_at IS NULL));
CREATE POLICY manager_menu_insert ON public.menus FOR INSERT TO quokka_owner_management
 WITH CHECK(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=menus.store_id AND s.deleted_at IS NULL));
CREATE POLICY manager_menu_update ON public.menus FOR UPDATE TO quokka_owner_management
 USING(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=menus.store_id AND s.deleted_at IS NULL))
 WITH CHECK(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=menus.store_id AND s.deleted_at IS NULL));
CREATE POLICY manager_session_insert ON public.business_sessions FOR INSERT TO quokka_owner_management
 WITH CHECK(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=business_sessions.store_id AND s.deleted_at IS NULL));
CREATE POLICY manager_session_update ON public.business_sessions FOR UPDATE TO quokka_owner_management
 USING(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=business_sessions.store_id AND s.deleted_at IS NULL))
 WITH CHECK(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=business_sessions.store_id AND s.deleted_at IS NULL));
CREATE POLICY manager_regions ON public.regions FOR SELECT TO quokka_owner_management USING(is_active);

GRANT SELECT(id,name,description,category_code,base_region_code,thumbnail_asset_id,photo_asset_id,is_public,is_public_eligible,deleted_at,created_at,updated_at)
 ON public.stores TO quokka_owner_management;
GRANT UPDATE(name,description,category_code,base_region_code,photo_asset_id,is_public,deleted_at)
 ON public.stores TO quokka_owner_management;
GRANT SELECT(id,store_id,name,price,currency,is_sold_out,is_selling,is_public,display_order,description,is_featured,image_asset_id,deleted_at,created_at,updated_at)
 ON public.menus TO quokka_owner_management;
GRANT INSERT(id,store_id,name,price,currency,is_sold_out,is_selling,is_public,display_order,description,is_featured,image_asset_id)
 ON public.menus TO quokka_owner_management;
GRANT UPDATE(name,price,is_sold_out,is_selling,is_public,display_order,description,is_featured,image_asset_id,deleted_at)
 ON public.menus TO quokka_owner_management;
GRANT SELECT(id,store_id,start_at,end_at,early_end_at,status,is_closed_all,is_public,region_code,place_name,latitude,longitude,deleted_at,created_at,updated_at)
 ON public.business_sessions TO quokka_owner_management;
GRANT INSERT(id,store_id,start_at,end_at,early_end_at,status,is_closed_all,is_public,region_code,place_name,latitude,longitude)
 ON public.business_sessions TO quokka_owner_management;
GRANT UPDATE(start_at,end_at,early_end_at,status,is_closed_all,is_public,region_code,place_name,latitude,longitude,deleted_at)
 ON public.business_sessions TO quokka_owner_management;
GRANT SELECT(code,name,level,parent_code,is_active) ON public.regions TO quokka_owner_management;
GRANT SELECT(id,store_id,created_by,idempotency_key,object_key,content_type,byte_length,sha256,width,height,reservation_expires_at,stored_at,state,revoked_at,created_at,updated_at)
 ON public.owner_source_assets TO quokka_owner_management;
GRANT INSERT(id,store_id,created_by,idempotency_key,content_type,byte_length,sha256,width,height,reservation_expires_at)
 ON public.owner_source_assets TO quokka_owner_management;
GRANT UPDATE(stored_at,revoked_at) ON public.owner_source_assets TO quokka_owner_management;
GRANT SELECT(job_id,store_id,source_asset_id,created_by,store_intro,featured_description,created_at) ON public.owner_ad_job_sources TO quokka_owner_management;
GRANT INSERT(job_id,store_id,source_asset_id,created_by,store_intro,featured_description) ON public.owner_ad_job_sources TO quokka_owner_management;
GRANT SELECT(store_id,created_by,operation,idempotency_key,request_sha256,menu_id,session_id,created_at)
 ON public.owner_management_requests TO quokka_owner_management;
GRANT INSERT(store_id,created_by,operation,idempotency_key,request_sha256,menu_id,session_id)
 ON public.owner_management_requests TO quokka_owner_management;

-- Worker gets a distinct read-only LOGIN, never the management write credential.
CREATE ROLE quokka_owner_source_read NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_owner_source_reader LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_owner_source_read TO quokka_owner_source_reader;
ALTER ROLE quokka_owner_source_reader SET default_transaction_read_only=on;
GRANT USAGE ON SCHEMA public TO quokka_owner_source_read;
CREATE POLICY source_reader_stores ON public.stores FOR SELECT TO quokka_owner_source_read USING(true);
CREATE POLICY source_reader_memberships ON public.store_memberships FOR SELECT TO quokka_owner_source_read USING(true);
CREATE POLICY source_reader_jobs ON public.ad_jobs FOR SELECT TO quokka_owner_source_read USING(true);
CREATE POLICY source_reader_bindings ON public.owner_ad_job_sources FOR SELECT TO quokka_owner_source_read
 USING(EXISTS(SELECT 1 FROM public.ad_jobs j JOIN public.stores s ON s.id=j.store_id
  JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by
  WHERE j.id=owner_ad_job_sources.job_id AND j.store_id=owner_ad_job_sources.store_id
   AND s.deleted_at IS NULL AND m.revoked_at IS NULL));
CREATE POLICY source_reader_assets ON public.owner_source_assets FOR SELECT TO quokka_owner_source_read
 USING(stored_at IS NOT NULL AND revoked_at IS NULL
  AND EXISTS(SELECT 1 FROM public.owner_ad_job_sources b WHERE b.store_id=owner_source_assets.store_id
   AND b.source_asset_id=owner_source_assets.id));
GRANT SELECT(id,deleted_at) ON public.stores TO quokka_owner_source_read;
GRANT SELECT(store_id,user_id,revoked_at) ON public.store_memberships TO quokka_owner_source_read;
GRANT SELECT(id,store_id,created_by) ON public.ad_jobs TO quokka_owner_source_read;
GRANT SELECT(job_id,store_id,source_asset_id,created_by,store_intro,featured_description,created_at) ON public.owner_ad_job_sources TO quokka_owner_source_read;
GRANT SELECT(id,store_id,object_key,content_type,byte_length,sha256,width,height,stored_at,revoked_at,state)
 ON public.owner_source_assets TO quokka_owner_source_read;
COMMIT;
