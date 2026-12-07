-- Additive candidate; no shared/production application by this migration file.
BEGIN;
CREATE ROLE quokka_public_image_read NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_public_image_reader LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_public_image_read TO quokka_public_image_reader;
ALTER ROLE quokka_public_image_reader SET default_transaction_read_only = on;
GRANT USAGE ON SCHEMA public TO quokka_public_image_read;
CREATE TABLE public.image_assets (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
 kind text NOT NULL DEFAULT 'store_thumbnail' CHECK (kind = 'store_thumbnail'),
 object_key text GENERATED ALWAYS AS ('stores/' || store_id::text || '/thumbnails/' || id::text || '.jpg') STORED,
 content_type text NOT NULL CHECK (content_type = 'image/jpeg'),
 byte_length bigint NOT NULL CHECK (byte_length BETWEEN 1 AND 2147483647),
 sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
 width integer NOT NULL CHECK (width BETWEEN 1 AND 65535),
 height integer NOT NULL CHECK (height BETWEEN 1 AND 65535),
 stored_at timestamptz,
 is_public_eligible boolean NOT NULL DEFAULT false,
 revoked_at timestamptz,
 deleted_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE (store_id,id), UNIQUE (object_key),
 CHECK (NOT is_public_eligible OR stored_at IS NOT NULL)
);
ALTER TABLE public.stores ADD COLUMN thumbnail_asset_id uuid;
ALTER TABLE public.stores ADD CONSTRAINT stores_thumbnail_same_store
 FOREIGN KEY (id,thumbnail_asset_id) REFERENCES public.image_assets(store_id,id) ON DELETE RESTRICT;
CREATE INDEX image_assets_current ON public.image_assets(store_id,id)
 WHERE stored_at IS NOT NULL AND is_public_eligible AND revoked_at IS NULL AND deleted_at IS NULL;
-- Even privileged maintenance cannot accidentally revive a revoked URL or overwrite its bytes.
CREATE FUNCTION public.quokka_immutable_thumbnail() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Thumbnail tombstones must be retained'; END IF;
 IF (NEW.id,NEW.store_id,NEW.kind,NEW.content_type,NEW.byte_length,NEW.sha256,NEW.width,NEW.height)
    IS DISTINCT FROM
    (OLD.id,OLD.store_id,OLD.kind,OLD.content_type,OLD.byte_length,OLD.sha256,OLD.width,OLD.height)
    OR (OLD.stored_at IS NOT NULL AND NEW.stored_at IS DISTINCT FROM OLD.stored_at)
    OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at)
    OR (OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS DISTINCT FROM OLD.deleted_at)
 THEN RAISE EXCEPTION 'Immutable thumbnail version'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.quokka_immutable_thumbnail() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER immutable_thumbnail BEFORE UPDATE OR DELETE ON public.image_assets
 FOR EACH ROW EXECUTE FUNCTION public.quokka_immutable_thumbnail();
REVOKE ALL ON public.image_assets FROM PUBLIC,anon,authenticated,service_role;
ALTER TABLE public.image_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.image_assets FORCE ROW LEVEL SECURITY;
-- Parent stores policy deliberately never refers back to image_assets.
CREATE POLICY image_parent_store ON public.stores FOR SELECT TO quokka_public_image_read
 USING (is_public AND is_public_eligible AND deleted_at IS NULL);
CREATE POLICY current_public_thumbnail ON public.image_assets FOR SELECT
 TO quokka_public_read,quokka_public_image_read USING (
 stored_at IS NOT NULL AND is_public_eligible AND revoked_at IS NULL AND deleted_at IS NULL
 AND EXISTS (SELECT 1 FROM public.stores s WHERE s.id=image_assets.store_id AND s.thumbnail_asset_id=image_assets.id)
);
GRANT SELECT (thumbnail_asset_id) ON public.stores TO quokka_public_read;
GRANT SELECT (id,store_id) ON public.image_assets TO quokka_public_read;
GRANT SELECT (id,thumbnail_asset_id) ON public.stores TO quokka_public_image_read;
GRANT SELECT (id,store_id,object_key,content_type,byte_length,sha256) ON public.image_assets TO quokka_public_image_read;
-- No owner/system/public writes or Data API grants are introduced.
COMMIT;
