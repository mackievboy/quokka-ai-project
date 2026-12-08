-- One-shot synthetic DEVELOPMENT fixture. Existing category 'fixture-food' required.
-- Upload the checked-in JPEG first and independently verify its bytes at the R2 key.
-- Acknowledgements are NOT evidence of the target project or an actual R2 upload.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '15s';
DO $$ BEGIN
    IF current_setting('quokka.allow_thumbnail_fixture', true) IS DISTINCT FROM 'development-only'
       OR current_setting('quokka.thumbnail_fixture_verified_sha256', true) IS DISTINCT FROM
          'dc841fdd93f8a01190a5e889c1156f6c97296e914ad5cfe5c6061a0f50c7cba1' THEN
        RAISE EXCEPTION 'Explicit development fixture and verified JPEG acknowledgement required';
    END IF;
END $$;
-- No upsert/reset: any store/asset UUID collision rolls back the whole operation.
INSERT INTO public.stores(id, name, category_code)
VALUES ('00000000-0000-4000-8000-000000005201', '가상 썸네일 검증 매장 #52', 'fixture-food');
INSERT INTO public.image_assets(id, store_id, content_type, byte_length, sha256,
                                width, height, stored_at, is_public_eligible)
VALUES ('00000000-0000-4000-8000-000000005281', '00000000-0000-4000-8000-000000005201',
        'image/jpeg', 4726, 'dc841fdd93f8a01190a5e889c1156f6c97296e914ad5cfe5c6061a0f50c7cba1',
        512, 512, CURRENT_TIMESTAMP, true);
UPDATE public.stores SET thumbnail_asset_id = '00000000-0000-4000-8000-000000005281',
                         is_public = true, is_public_eligible = true
WHERE id = '00000000-0000-4000-8000-000000005201';
COMMIT;
