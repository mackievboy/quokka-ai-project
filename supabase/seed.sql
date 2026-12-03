-- Synthetic development fixtures only; verify the project before execution.
-- SET quokka.allow_fixture_seed = 'development-only'; is an acknowledgement,
-- NOT proof of project identity. One-shot INSERTs; no reset or overwrite.
BEGIN;
DO $$ BEGIN
    IF current_setting('quokka.allow_fixture_seed', true) IS DISTINCT FROM 'development-only' THEN
        RAISE EXCEPTION 'Explicit development fixture acknowledgement required';
    END IF;
END $$;
INSERT INTO public.store_categories(code, name) VALUES ('fixture-food', '가상 음식');
INSERT INTO public.regions(code, name, level, parent_code) VALUES
    ('fixture-sido', '가상 시도', 'sido', NULL),
    ('fixture-sigungu', '가상 시군구', 'sigungu', 'fixture-sido');
-- 1 public, 2 private, 3 ineligible, 4 deleted; no real owner/Auth data.
INSERT INTO public.stores(id, name, category_code, base_region_code,
                          is_public, is_public_eligible, deleted_at) VALUES
    ('00000000-0000-4000-8000-000000000001', '가상 공개 매장', 'fixture-food', 'fixture-sigungu', true, true, NULL),
    ('00000000-0000-4000-8000-000000000002', '가상 비공개 매장', 'fixture-food', 'fixture-sigungu', false, true, NULL),
    ('00000000-0000-4000-8000-000000000003', '가상 자격 미충족 매장', 'fixture-food', 'fixture-sigungu', true, false, NULL),
    ('00000000-0000-4000-8000-000000000004', '가상 삭제 매장', 'fixture-food', 'fixture-sigungu', true, true, CURRENT_TIMESTAMP);
INSERT INTO public.menus(id, store_id, name, price, is_public, is_selling, is_sold_out, deleted_at) VALUES
    ('00000000-0000-4000-8000-000000000101', '00000000-0000-4000-8000-000000000001', '가상 무료 메뉴', 0, true, true, false, NULL),
    ('00000000-0000-4000-8000-000000000102', '00000000-0000-4000-8000-000000000001', '가상 가격 미정 메뉴', NULL, true, true, true, NULL),
    ('00000000-0000-4000-8000-000000000103', '00000000-0000-4000-8000-000000000002', '가상 비공개 부모 메뉴', 1000, true, true, false, NULL),
    ('00000000-0000-4000-8000-000000000104', '00000000-0000-4000-8000-000000000001', '가상 숨김 메뉴', 1000, false, true, false, NULL),
    ('00000000-0000-4000-8000-000000000105', '00000000-0000-4000-8000-000000000001', '가상 판매 중단 메뉴', 1000, true, false, false, NULL),
    ('00000000-0000-4000-8000-000000000106', '00000000-0000-4000-8000-000000000001', '가상 삭제 메뉴', 1000, true, true, false, CURRENT_TIMESTAMP);
-- Cancelled/closed public sessions remain visible to the state calculator.
INSERT INTO public.business_sessions(id, store_id, start_at, end_at, status, is_public, is_closed_all) VALUES
    ('00000000-0000-4000-8000-000000000201', '00000000-0000-4000-8000-000000000001', '2026-12-02 00:00:00+00', '2026-12-02 01:00:00+00', 'confirmed', true, false),
    ('00000000-0000-4000-8000-000000000202', '00000000-0000-4000-8000-000000000001', '2026-12-03 00:00:00+00', '2026-12-03 01:00:00+00', 'cancelled', true, false),
    ('00000000-0000-4000-8000-000000000203', '00000000-0000-4000-8000-000000000001', '2026-12-04 00:00:00+00', '2026-12-04 01:00:00+00', 'confirmed', true, true),
    ('00000000-0000-4000-8000-000000000204', '00000000-0000-4000-8000-000000000002', '2026-12-02 00:00:00+00', '2026-12-02 01:00:00+00', 'confirmed', true, false),
    ('00000000-0000-4000-8000-000000000205', '00000000-0000-4000-8000-000000000001', '2026-12-05 00:00:00+00', '2026-12-05 01:00:00+00', 'draft', true, false),
    ('00000000-0000-4000-8000-000000000206', '00000000-0000-4000-8000-000000000001', '2026-12-06 00:00:00+00', '2026-12-06 01:00:00+00', 'confirmed', false, false);
COMMIT;
