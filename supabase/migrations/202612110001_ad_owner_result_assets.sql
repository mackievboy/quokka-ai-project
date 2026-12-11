-- Return only the object metadata needed to serve confirmed images. The
-- result-reader keeps its existing direct column privileges and FORCE RLS.
BEGIN;

CREATE FUNCTION ad_execution.owner_result_assets(target_store uuid, target_job uuid)
RETURNS TABLE(asset_name text, object_key text, content_type text, byte_length integer, sha256 text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    WITH authorized AS MATERIALIZED (
        SELECT h.store_id, h.job_id, h.confirmed_revision, w.post_source_dispatch_id, w.post_image_sha256
        FROM ad_execution.heads h
        JOIN public.ad_jobs j ON (j.store_id, j.id) = (h.store_id, h.job_id)
        JOIN public.stores s ON s.id = j.store_id AND s.deleted_at IS NULL
        JOIN public.store_memberships m ON m.store_id = s.id
            AND m.user_id = public.quokka_actor_id() AND m.revoked_at IS NULL
        JOIN ad_execution.workflows w ON (w.store_id, w.job_id, w.revision) =
            (h.store_id, h.job_id, h.confirmed_revision)
        WHERE h.store_id = target_store AND h.job_id = target_job
          AND w.stage = 'post' AND w.state = 'succeeded' AND w.post_response IS NOT NULL
    ), selected AS (
        SELECT DISTINCT ON (a.channel) a.store_id, a.job_id, a.revision, a.channel, a.attempt,
               a.state, a.observation, a.storage_receipt, h.post_image_sha256
        FROM authorized h
        JOIN ad_execution.attempts a ON (a.store_id, a.job_id, a.revision) =
            (h.store_id, h.job_id, h.confirmed_revision)
        WHERE a.channel = 'landing' OR (a.channel = 'sns' AND a.dispatch_id = h.post_source_dispatch_id)
        ORDER BY a.channel, a.attempt DESC
    ), matched AS (
        SELECT artifact.value->>'name' AS name,
               receipt.value->>'object_key' AS key,
               receipt.value->>'content_type' AS mime,
               CASE WHEN receipt.value->>'byte_length' ~ '^[1-9][0-9]{0,7}$'
                    THEN (receipt.value->>'byte_length')::integer END AS bytes,
               receipt.value->>'sha256' AS digest,
               format('stores/%s/ad-jobs/%s/revisions/%s/%s/%s/',
                      a.store_id, a.job_id, a.revision, a.channel, a.attempt) AS prefix
        FROM selected a
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE WHEN jsonb_typeof(a.observation->'artifacts') = 'array' THEN a.observation->'artifacts' END
        ) WITH ORDINALITY artifact(value, position)
        JOIN LATERAL jsonb_array_elements(a.storage_receipt) WITH ORDINALITY receipt(value, position)
            ON receipt.position = artifact.position
        WHERE a.state = 'stored' AND a.observation->>'outcome' = 'rendered'
          AND jsonb_typeof(receipt.value->'verified_at') = 'string'
          AND receipt.value->'byte_length' = artifact.value->'byte_length'
          AND receipt.value->>'content_type' = artifact.value->>'content_type'
          AND receipt.value->>'sha256' = artifact.value->>'sha256'
          AND ((a.channel = 'sns' AND (
                  (artifact.value->>'name' = 'sns_final' AND receipt.value->>'content_type' = 'image/png'
                   AND receipt.value->>'sha256' = a.post_image_sha256)
                  OR (artifact.value->>'name' = 'app_thumbnail' AND receipt.value->>'content_type' = 'image/jpeg')
               )) OR (a.channel = 'landing' AND artifact.value->>'name' = 'landing_image'
                   AND receipt.value->>'content_type' = 'image/png'))
    ), validated AS (
        SELECT *, count(*) OVER (PARTITION BY name) AS occurrences
        FROM matched
        WHERE bytes BETWEEN 1 AND 33554432 AND digest ~ '^[0-9a-f]{64}$'
          AND starts_with(key, prefix)
          AND substr(key, length(prefix) + 1) ~ (
              '^[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]'
              || CASE mime WHEN 'image/png' THEN 'png' ELSE 'jpg' END || '$')
    )
    SELECT name, key, mime, bytes, digest FROM validated WHERE occurrences = 1
$$;

-- The function reads internal receipts under the migration owner's authority
-- and checks active membership explicitly even when that owner bypasses RLS.
ALTER FUNCTION ad_execution.owner_result_assets(uuid, uuid) OWNER TO postgres;
REVOKE ALL ON FUNCTION ad_execution.owner_result_assets(uuid, uuid)
    FROM PUBLIC, anon, authenticated, service_role, quokka_owner_api, quokka_ad_job_worker, quokka_ad_executor;
GRANT EXECUTE ON FUNCTION ad_execution.owner_result_assets(uuid, uuid) TO quokka_ad_result_reader;

COMMIT;
