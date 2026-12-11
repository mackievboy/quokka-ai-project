-- PR #69 candidate: a separate backend-only read path for owner results.
-- Apply after the execution and revision migrations. No existing role grants change.
BEGIN;

CREATE ROLE quokka_ad_result_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_ad_result_reader_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE
    INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_ad_result_reader TO quokka_ad_result_reader_login;
ALTER ROLE quokka_ad_result_reader_login SET default_transaction_read_only = on;

GRANT USAGE ON SCHEMA public, ad_execution TO quokka_ad_result_reader;
GRANT EXECUTE ON FUNCTION public.quokka_actor_id() TO quokka_ad_result_reader;
GRANT SELECT (store_id, user_id, revoked_at) ON public.store_memberships TO quokka_ad_result_reader;
GRANT SELECT (id, deleted_at) ON public.stores TO quokka_ad_result_reader;
GRANT SELECT (id, store_id, state, version) ON public.ad_jobs TO quokka_ad_result_reader;
GRANT SELECT (job_id, store_id, current_revision, confirmed_revision)
    ON ad_execution.heads TO quokka_ad_result_reader;
GRANT SELECT (job_id, store_id, revision, max_attempts, deadline, cancel_requested)
    ON ad_execution.runs TO quokka_ad_result_reader;
GRANT SELECT (job_id, store_id, revision, channel, attempt, state, retry_safe, hold_reason)
    ON ad_execution.attempts TO quokka_ad_result_reader;
GRANT SELECT (job_id, store_id, revision, stage, state, hold_reason, post_response)
    ON ad_execution.workflows TO quokka_ad_result_reader;

CREATE POLICY result_reader_memberships ON public.store_memberships FOR SELECT TO quokka_ad_result_reader
    USING (user_id = public.quokka_actor_id() AND revoked_at IS NULL);
CREATE POLICY result_reader_stores ON public.stores FOR SELECT TO quokka_ad_result_reader
    USING (deleted_at IS NULL AND EXISTS (
        SELECT 1 FROM public.store_memberships m WHERE m.store_id = stores.id
    ));
CREATE POLICY result_reader_jobs ON public.ad_jobs FOR SELECT TO quokka_ad_result_reader
    USING (EXISTS (SELECT 1 FROM public.stores s WHERE s.id = ad_jobs.store_id));

CREATE POLICY result_reader_heads ON ad_execution.heads FOR SELECT TO quokka_ad_result_reader
    USING (EXISTS (SELECT 1 FROM public.ad_jobs j WHERE j.id = heads.job_id AND j.store_id = heads.store_id));
CREATE POLICY result_reader_runs ON ad_execution.runs FOR SELECT TO quokka_ad_result_reader
    USING (EXISTS (SELECT 1 FROM public.ad_jobs j WHERE j.id = runs.job_id AND j.store_id = runs.store_id));
CREATE POLICY result_reader_attempts ON ad_execution.attempts FOR SELECT TO quokka_ad_result_reader
    USING (EXISTS (SELECT 1 FROM public.ad_jobs j WHERE j.id = attempts.job_id AND j.store_id = attempts.store_id));
CREATE POLICY result_reader_workflows ON ad_execution.workflows FOR SELECT TO quokka_ad_result_reader
    USING (EXISTS (SELECT 1 FROM public.ad_jobs j WHERE j.id = workflows.job_id AND j.store_id = workflows.store_id));

COMMIT;
