-- DEVELOPMENT fixture only. Keep the revoked version; never delete/revive it.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '15s';
DO $$ BEGIN
    IF current_setting('quokka.allow_thumbnail_fixture', true) IS DISTINCT FROM 'development-only' THEN
        RAISE EXCEPTION 'Explicit development thumbnail fixture acknowledgement required';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.stores s JOIN public.image_assets a ON a.store_id = s.id
        WHERE s.id = '00000000-0000-4000-8000-000000005201'
          AND s.name = '가상 썸네일 검증 매장 #52'
          AND a.id = '00000000-0000-4000-8000-000000005281'
          AND a.sha256 = 'dc841fdd93f8a01190a5e889c1156f6c97296e914ad5cfe5c6061a0f50c7cba1'
    ) THEN
        RAISE EXCEPTION 'Expected synthetic thumbnail fixture is required';
    END IF;
END $$;
UPDATE public.image_assets SET revoked_at = COALESCE(revoked_at, CURRENT_TIMESTAMP),
                               is_public_eligible = false
WHERE id = '00000000-0000-4000-8000-000000005281'
  AND store_id = '00000000-0000-4000-8000-000000005201';
-- A later replacement reference must not be cleared by revoking this old fixture.
UPDATE public.stores SET thumbnail_asset_id = NULL
WHERE id = '00000000-0000-4000-8000-000000005201'
  AND thumbnail_asset_id = '00000000-0000-4000-8000-000000005281';
COMMIT;
