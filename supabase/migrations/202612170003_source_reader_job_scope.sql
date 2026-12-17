-- Follow #115; no source metadata/content is rewritten. Worker-only context,
-- set transaction-locally by SourceReaderDatabase, never supplied by public HTTP.
BEGIN;
REVOKE SELECT(created_by,created_at) ON public.owner_ad_job_sources FROM quokka_owner_source_read;
DROP POLICY source_reader_stores ON public.stores;
CREATE POLICY source_reader_stores ON public.stores FOR SELECT TO quokka_owner_source_read
 USING(id=NULLIF(current_setting('quokka.source_store_id',true),'')::uuid AND deleted_at IS NULL);
DROP POLICY source_reader_jobs ON public.ad_jobs;
CREATE POLICY source_reader_jobs ON public.ad_jobs FOR SELECT TO quokka_owner_source_read
 USING(id=NULLIF(current_setting('quokka.source_job_id',true),'')::uuid
   AND store_id=NULLIF(current_setting('quokka.source_store_id',true),'')::uuid);
DROP POLICY source_reader_memberships ON public.store_memberships;
CREATE POLICY source_reader_memberships ON public.store_memberships FOR SELECT TO quokka_owner_source_read
 USING(store_id=NULLIF(current_setting('quokka.source_store_id',true),'')::uuid
   AND revoked_at IS NULL
   AND EXISTS(SELECT 1 FROM public.ad_jobs j WHERE j.created_by=store_memberships.user_id
     AND j.store_id=store_memberships.store_id));
DROP POLICY source_reader_bindings ON public.owner_ad_job_sources;
CREATE POLICY source_reader_bindings ON public.owner_ad_job_sources FOR SELECT TO quokka_owner_source_read
 USING(job_id=NULLIF(current_setting('quokka.source_job_id',true),'')::uuid
   AND store_id=NULLIF(current_setting('quokka.source_store_id',true),'')::uuid
   AND EXISTS(SELECT 1 FROM public.ad_jobs j JOIN public.stores s ON s.id=j.store_id
     JOIN public.store_memberships m ON m.store_id=j.store_id AND m.user_id=j.created_by
     WHERE j.id=owner_ad_job_sources.job_id AND j.store_id=owner_ad_job_sources.store_id
       AND s.deleted_at IS NULL AND m.revoked_at IS NULL));
-- Existing source_reader_assets policy follows visible immutable job bindings.
COMMIT;
