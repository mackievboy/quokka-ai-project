-- MANUAL DEVELOPMENT RECOVERY ONLY. Never include in automatic migration discovery.
-- Stop thumbnail_dev first. Preserve tables, references, policies, roles and tombstones.
-- Check the target and original ACL snapshot before acknowledging this operation.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '15s';
DO $$ BEGIN
    IF current_setting('quokka.allow_thumbnail_maintenance', true) IS DISTINCT FROM 'development-only' THEN
        RAISE EXCEPTION 'Explicit development thumbnail maintenance acknowledgement required';
    END IF;
END $$;
REVOKE SELECT (thumbnail_asset_id) ON public.stores FROM quokka_public_read;
REVOKE SELECT (id, store_id) ON public.image_assets FROM quokka_public_read;
COMMIT;
