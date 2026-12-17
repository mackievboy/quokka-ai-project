-- X-024 review results share the owner reader, but never enter executable heads.
BEGIN;

CREATE ROLE quokka_ad_archive_importer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA ad_execution TO quokka_ad_archive_importer;

CREATE TABLE ad_execution.result_scopes (
    job_id uuid PRIMARY KEY,
    store_id uuid NOT NULL,
    mode text NOT NULL CHECK (mode IN ('live', 'archive')),
    provenance jsonb,
    snapshot_sha256 text CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    reviewed_post jsonb,
    receipts jsonb,
    confirmed_at timestamptz,
    FOREIGN KEY (store_id, job_id) REFERENCES public.ad_jobs(store_id, id),
    CHECK ((mode = 'archive') = (provenance IS NOT NULL)),
    CHECK ((confirmed_at IS NULL AND snapshot_sha256 IS NULL AND reviewed_post IS NULL AND receipts IS NULL)
        OR (mode = 'archive' AND confirmed_at IS NOT NULL AND snapshot_sha256 IS NOT NULL
            AND reviewed_post IS NOT NULL AND receipts IS NOT NULL))
);
ALTER TABLE ad_execution.result_scopes ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.result_scopes FORCE ROW LEVEL SECURITY;
REVOKE ALL ON ad_execution.result_scopes FROM PUBLIC, anon, authenticated, service_role,
    quokka_owner_api, quokka_ad_executor, quokka_ad_job_worker, quokka_ad_result_reader, quokka_ad_archive_importer;

LOCK TABLE ad_execution.heads IN SHARE ROW EXCLUSIVE MODE;
INSERT INTO ad_execution.result_scopes (job_id, store_id, mode)
SELECT job_id, store_id, 'live' FROM ad_execution.heads;

CREATE FUNCTION ad_execution.claim_live_result_scope() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    target_job uuid;
BEGIN
    IF TG_TABLE_SCHEMA = 'public' THEN
        target_job := NEW.id;
    ELSE
        target_job := NEW.job_id;
    END IF;
    INSERT INTO ad_execution.result_scopes (job_id, store_id, mode)
    VALUES (target_job, NEW.store_id, 'live') ON CONFLICT (job_id) DO NOTHING;
    IF NOT EXISTS (SELECT FROM ad_execution.result_scopes s
                   WHERE s.job_id = target_job AND s.store_id = NEW.store_id AND s.mode = 'live') THEN
        RAISE EXCEPTION USING ERRCODE = '23514', CONSTRAINT = 'archive_review_is_not_executable',
            MESSAGE = 'Archive review cannot enter execution.';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER claim_live_result_scope BEFORE INSERT ON ad_execution.heads
FOR EACH ROW EXECUTE FUNCTION ad_execution.claim_live_result_scope();

-- The older intake worker can update admission state without creating a head.
-- Claim the same mutually exclusive scope if it attempts to change that state.
CREATE TRIGGER quokka_archive_scope_before_admission_transition
BEFORE UPDATE OF state, version ON public.ad_jobs FOR EACH ROW
WHEN (OLD.state IS DISTINCT FROM NEW.state OR OLD.version IS DISTINCT FROM NEW.version)
EXECUTE FUNCTION ad_execution.claim_live_result_scope();

CREATE FUNCTION public.quokka_worker_job_is_live(target_store uuid, target_job uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT NOT EXISTS (SELECT FROM ad_execution.result_scopes r
        WHERE r.job_id = target_job AND r.store_id = target_store AND r.mode = 'archive')
$$;
ALTER FUNCTION public.quokka_worker_job_is_live(uuid, uuid) OWNER TO postgres;
REVOKE ALL ON FUNCTION public.quokka_worker_job_is_live(uuid, uuid)
    FROM PUBLIC, anon, authenticated, service_role, quokka_owner_api, quokka_ad_executor, quokka_ad_result_reader;
GRANT EXECUTE ON FUNCTION public.quokka_worker_job_is_live(uuid, uuid) TO quokka_ad_job_worker;

CREATE POLICY archive_hidden_from_intake_worker ON public.ad_jobs AS RESTRICTIVE
    FOR ALL TO quokka_ad_job_worker USING (public.quokka_worker_job_is_live(store_id, id))
    WITH CHECK (public.quokka_worker_job_is_live(store_id, id));
CREATE POLICY archive_events_hidden_from_intake_worker ON public.ad_job_events AS RESTRICTIVE
    FOR SELECT TO quokka_ad_job_worker USING (public.quokka_worker_job_is_live(store_id, job_id));

CREATE FUNCTION ad_execution.register_x024_review(
    target_store uuid, target_job uuid, actor uuid, frozen_snapshot text, post_payload text, storage_receipts jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    input_snapshot jsonb;
    scope_record ad_execution.result_scopes%ROWTYPE;
    proof jsonb := '{"fixture_id":"x024-bindae-pair","fixture_scope":"lab","image_job_id":"306ba061-f952-4ce6-9404-f363e4add30c",
      "image_revision":1,"engine_version":"X-024-art1-rc1","engine_sha256":"29b68738499696a107f186358a6974b1f0332f181678423f0fa1fdeea72e8a9d",
      "source_sha256":"53fa888447ee481adb4361a15f3bd164e19eb72225f5fe35e7c31c6c75984aee",
      "sealed_owner_sha256":"28fb42c5e940997fc65466944263673e7916f025f26500d170465d2710608860",
      "post_sha256":"4bca60be5f2ba702c853618cefd541a9063921b240447c908c4d8482f7a68cd8",
      "post_image_sha256":"d87d2f4f1a76e17c36b3ec50ecd0111972d28d7c567a511d8b4d62a72813f04e",
      "brief_applied":false,"publish_eligible":false}'::jsonb;
BEGIN
    SELECT j.input_snapshot INTO input_snapshot
    FROM public.ad_jobs j
    JOIN public.store_memberships m ON m.store_id = j.store_id AND m.user_id = actor AND m.revoked_at IS NULL
    JOIN public.stores s ON s.id = j.store_id AND s.deleted_at IS NULL
    WHERE j.id = target_job AND j.store_id = target_store AND j.created_by = actor AND j.state = 'accepted';
    IF NOT FOUND OR (input_snapshot #>> '{store,id}') IS DISTINCT FROM target_store::text
       OR (input_snapshot #>> '{store,name}') IS DISTINCT FROM 'X024 archive fixture'
       OR (input_snapshot #>> '{session,place_name}') IS DISTINCT FROM '한빛공원 입구'
       OR (input_snapshot #>> '{session,start_at}')::timestamptz IS DISTINCT FROM timestamptz '2026-12-12 17:00:00+09'
       OR (input_snapshot #>> '{session,end_at}')::timestamptz IS DISTINCT FROM timestamptz '2026-12-12 21:00:00+09'
       OR jsonb_array_length(input_snapshot->'menus') IS DISTINCT FROM 1
       OR (input_snapshot->>'featured_menu_id') IS NULL
       OR (input_snapshot #>> '{menus,0,id}') IS DISTINCT FROM (input_snapshot->>'featured_menu_id')
       OR (input_snapshot #>> '{menus,0,name}') IS DISTINCT FROM '빈대떡'
       OR (input_snapshot #> '{menus,0,price}') IS DISTINCT FROM '5000'::jsonb
       OR (input_snapshot #>> '{menus,0,currency}') IS DISTINCT FROM 'KRW'
       OR (input_snapshot #> '{menus,0,is_sold_out}') IS DISTINCT FROM 'false'::jsonb
    THEN
        RAISE EXCEPTION USING ERRCODE = '23514', CONSTRAINT = 'x024_fixture_not_authorized',
            MESSAGE = 'Archive review input is unavailable.';
    END IF;

    INSERT INTO ad_execution.result_scopes (job_id, store_id, mode, provenance)
    VALUES (target_job, target_store, 'archive', proof) ON CONFLICT (job_id) DO NOTHING;
    SELECT * INTO scope_record FROM ad_execution.result_scopes s WHERE s.job_id = target_job FOR UPDATE;
    IF NOT FOUND OR scope_record.mode <> 'archive' OR scope_record.store_id <> target_store THEN
        RAISE EXCEPTION USING ERRCODE = '23514', CONSTRAINT = 'x024_fixture_scope_conflict',
            MESSAGE = 'Archive review cannot replace an executable result.';
    END IF;

    IF storage_receipts IS NULL AND frozen_snapshot IS NULL AND post_payload IS NULL THEN
        RETURN jsonb_build_object('snapshot', input_snapshot, 'confirmed', scope_record.confirmed_at IS NOT NULL);
    END IF;

    IF frozen_snapshot::jsonb IS DISTINCT FROM input_snapshot
        OR encode(sha256(convert_to(post_payload, 'UTF8')), 'hex') IS DISTINCT FROM (proof->>'post_sha256')
        OR jsonb_typeof(storage_receipts) IS DISTINCT FROM 'object'
        OR NOT (storage_receipts ?& ARRAY['sns_final','app_thumbnail','landing_image'])
        OR (storage_receipts - ARRAY['sns_final','app_thumbnail','landing_image']) <> '{}'::jsonb
        OR EXISTS (
            SELECT FROM (VALUES
                ('sns_final','sns','image/png','png',3121538,proof->>'post_image_sha256'),
                ('app_thumbnail','sns','image/jpeg','jpg',76154,'4e67ee542c6be591c46187f1d623b97050b20bb1b5924e068e88080f04435f77'),
                ('landing_image','landing','image/png','png',2877659,'f63a844cd76ea5c3951dba7b9312eefd713622ec63b71448ebf4b2abdb0f5ca5')
            ) AS a(name, channel, mime, extension, bytes, digest)
            CROSS JOIN LATERAL (SELECT storage_receipts->a.name AS receipt) r
            WHERE (r.receipt->>'content_type') IS DISTINCT FROM a.mime
                OR (r.receipt->'byte_length') IS DISTINCT FROM to_jsonb(a.bytes)
                OR (r.receipt->>'sha256') IS DISTINCT FROM a.digest
                OR jsonb_typeof(r.receipt->'verified_at') IS DISTINCT FROM 'string'
                OR (r.receipt->>'verified_at')::timestamptz > clock_timestamp()
                OR ((r.receipt->>'object_key') ~ (format('^stores/%s/ad-jobs/%s/revisions/1/%s/1/',target_store,target_job,a.channel)
                    || '[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]' || a.extension || '$'))
                    IS DISTINCT FROM true
        ) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', CONSTRAINT = 'x024_fixture_evidence_mismatch',
            MESSAGE = 'Archive review evidence did not match.';
    END IF;

    UPDATE ad_execution.result_scopes s SET
        snapshot_sha256 = encode(sha256(convert_to(frozen_snapshot, 'UTF8')), 'hex'),
        reviewed_post = post_payload::jsonb, receipts = storage_receipts, confirmed_at = clock_timestamp()
    WHERE s.job_id = target_job AND s.confirmed_at IS NULL;
    RETURN jsonb_build_object('confirmed', true, 'replayed', scope_record.confirmed_at IS NOT NULL);
END $$;

CREATE FUNCTION ad_execution.owner_x024_review(target_store uuid, target_job uuid)
RETURNS TABLE(fixture_id text, brief_applied boolean, publish_eligible boolean,
              instagram_caption text, landing_intro text, hashtags jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT r.provenance->>'fixture_id', (r.provenance->>'brief_applied')::boolean,
           (r.provenance->>'publish_eligible')::boolean,
           r.reviewed_post #>> '{content,instagram_caption}', r.reviewed_post #>> '{content,landing_intro}',
           r.reviewed_post #> '{content,hashtags}'
    FROM ad_execution.result_scopes r
    JOIN public.stores s ON s.id = r.store_id AND s.deleted_at IS NULL
    JOIN public.store_memberships m ON m.store_id = s.id
        AND m.user_id = public.quokka_actor_id() AND m.revoked_at IS NULL
    WHERE r.store_id = target_store AND r.job_id = target_job AND r.mode = 'archive' AND r.confirmed_at IS NOT NULL
$$;

CREATE FUNCTION ad_execution.owner_x024_review_assets(target_store uuid, target_job uuid)
RETURNS TABLE(asset_name text, object_key text, content_type text, byte_length integer, sha256 text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT a.key, a.value->>'object_key', a.value->>'content_type',
           (a.value->>'byte_length')::integer, a.value->>'sha256'
    FROM ad_execution.owner_x024_review(target_store, target_job) allowed
    JOIN ad_execution.result_scopes r ON r.store_id = target_store AND r.job_id = target_job
    CROSS JOIN LATERAL jsonb_each(r.receipts) a
$$;

ALTER FUNCTION ad_execution.claim_live_result_scope() OWNER TO postgres;
ALTER FUNCTION ad_execution.register_x024_review(uuid, uuid, uuid, text, text, jsonb) OWNER TO postgres;
ALTER FUNCTION ad_execution.owner_x024_review(uuid, uuid) OWNER TO postgres;
ALTER FUNCTION ad_execution.owner_x024_review_assets(uuid, uuid) OWNER TO postgres;
REVOKE ALL ON FUNCTION ad_execution.claim_live_result_scope(),
    ad_execution.register_x024_review(uuid, uuid, uuid, text, text, jsonb),
    ad_execution.owner_x024_review(uuid, uuid), ad_execution.owner_x024_review_assets(uuid, uuid)
    FROM PUBLIC, anon, authenticated, service_role, quokka_owner_api, quokka_ad_executor, quokka_ad_job_worker;
REVOKE ALL ON FUNCTION ad_execution.register_x024_review(uuid, uuid, uuid, text, text, jsonb)
    FROM quokka_ad_result_reader, quokka_ad_result_reader_login, quokka_owner_api_login, quokka_ad_executor_login, quokka_ad_job_worker_login;
REVOKE ALL ON FUNCTION ad_execution.owner_x024_review(uuid, uuid), ad_execution.owner_x024_review_assets(uuid, uuid)
    FROM quokka_ad_archive_importer, quokka_owner_api_login, quokka_ad_executor_login, quokka_ad_job_worker_login;
GRANT EXECUTE ON FUNCTION ad_execution.register_x024_review(uuid, uuid, uuid, text, text, jsonb) TO quokka_ad_archive_importer;
GRANT EXECUTE ON FUNCTION ad_execution.owner_x024_review(uuid, uuid), ad_execution.owner_x024_review_assets(uuid, uuid)
    TO quokka_ad_result_reader;

COMMIT;
