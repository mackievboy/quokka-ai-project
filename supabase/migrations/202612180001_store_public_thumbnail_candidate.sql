-- Additive candidate; no shared/production application by this migration file.
-- Grants scoped store-thumbnail publication privileges to quokka_owner_management
-- while preserving immutability of image_assets and keeping stores.is_public_eligible read-only.
BEGIN;

CREATE POLICY manager_image_asset_read ON public.image_assets FOR SELECT TO quokka_owner_management
 USING (
  EXISTS (SELECT 1 FROM public.stores s WHERE s.id = image_assets.store_id AND s.deleted_at IS NULL)
 );

CREATE POLICY manager_image_asset_insert ON public.image_assets FOR INSERT TO quokka_owner_management
 WITH CHECK (
  kind = 'store_thumbnail'
  AND deleted_at IS NULL
  AND revoked_at IS NULL
  AND EXISTS (SELECT 1 FROM public.stores s WHERE s.id = image_assets.store_id AND s.deleted_at IS NULL)
 );

CREATE POLICY manager_image_asset_update ON public.image_assets FOR UPDATE TO quokka_owner_management
 USING (
  deleted_at IS NULL
  AND EXISTS (SELECT 1 FROM public.stores s WHERE s.id = image_assets.store_id AND s.deleted_at IS NULL)
 )
 WITH CHECK (
  deleted_at IS NULL
  AND EXISTS (SELECT 1 FROM public.stores s WHERE s.id = image_assets.store_id AND s.deleted_at IS NULL)
 );

GRANT SELECT (id, store_id, kind, object_key, content_type, byte_length, sha256, width, height, stored_at, is_public_eligible, revoked_at, deleted_at, created_at)
 ON public.image_assets TO quokka_owner_management;
GRANT INSERT (id, store_id, kind, content_type, byte_length, sha256, width, height, stored_at, is_public_eligible)
 ON public.image_assets TO quokka_owner_management;
GRANT UPDATE (stored_at, is_public_eligible, revoked_at)
 ON public.image_assets TO quokka_owner_management;

GRANT UPDATE (thumbnail_asset_id) ON public.stores TO quokka_owner_management;

COMMIT;
