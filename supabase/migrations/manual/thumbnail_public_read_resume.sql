-- MANUAL DEVELOPMENT RE-ENTRY ONLY, after thumbnail_public_read_fallback.sql.
-- Stop public_read_dev first. Do not reapply the original CREATE ROLE/TABLE migration.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '15s';
DO $$ BEGIN
    IF current_setting('quokka.allow_thumbnail_maintenance', true) IS DISTINCT FROM 'development-only' THEN
        RAISE EXCEPTION 'Explicit development thumbnail maintenance acknowledgement required';
    END IF;
END $$;
GRANT SELECT (thumbnail_asset_id) ON public.stores TO quokka_public_read;
GRANT SELECT (id, store_id) ON public.image_assets TO quokka_public_read;
COMMIT;
