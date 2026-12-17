-- Draft layered on owner-ad-jobs #66. NO shared/production application authorization.
-- Dedicated executor only; owner/public/old worker contracts and grants are unchanged.
BEGIN;
CREATE ROLE quokka_ad_executor NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_ad_executor_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_ad_executor TO quokka_ad_executor_login;
ALTER ROLE quokka_ad_executor_login SET default_transaction_read_only=on;
CREATE SCHEMA ad_execution;
REVOKE ALL ON SCHEMA ad_execution FROM PUBLIC,anon,authenticated,service_role;
GRANT USAGE ON SCHEMA public,ad_execution TO quokka_ad_executor;
GRANT SELECT(id,store_id,created_by,input_snapshot,state) ON public.ad_jobs TO quokka_ad_executor;
GRANT SELECT(store_id,user_id,revoked_at) ON public.store_memberships TO quokka_ad_executor;
GRANT SELECT(id,deleted_at) ON public.stores TO quokka_ad_executor;
CREATE POLICY executor_jobs ON public.ad_jobs FOR SELECT TO quokka_ad_executor USING(true);
CREATE POLICY executor_memberships ON public.store_memberships FOR SELECT TO quokka_ad_executor USING(true);
CREATE POLICY executor_stores ON public.stores FOR SELECT TO quokka_ad_executor USING(true);

-- Administrator must explicitly configure limits. Absence fails closed.
CREATE TABLE ad_execution.control (
 id boolean PRIMARY KEY DEFAULT true CHECK(id),
 max_active integer NOT NULL CHECK(max_active BETWEEN 1 AND 32),
 max_pending integer NOT NULL CHECK(max_pending BETWEEN 1 AND 10000)
);
CREATE TABLE ad_execution.heads (
 job_id uuid PRIMARY KEY, store_id uuid NOT NULL,
 current_revision integer NOT NULL CHECK(current_revision>0),
 confirmed_revision integer CHECK(confirmed_revision>0 AND confirmed_revision<=current_revision),
 FOREIGN KEY(store_id,job_id) REFERENCES public.ad_jobs(store_id,id) ON DELETE RESTRICT
);
CREATE TABLE ad_execution.runs (
 job_id uuid NOT NULL, revision integer NOT NULL CHECK(revision>0), store_id uuid NOT NULL,
 request_key uuid NOT NULL, request_hash text NOT NULL CHECK(request_hash ~ '^[0-9a-f]{64}$'),
 snapshot_sha256 text NOT NULL CHECK(snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 source_asset_id uuid NOT NULL, source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 total_seconds integer NOT NULL CHECK(total_seconds BETWEEN 1 AND 86400),
 generation_seconds integer NOT NULL CHECK(generation_seconds BETWEEN 1 AND total_seconds),
 storage_seconds integer NOT NULL CHECK(storage_seconds BETWEEN 1 AND total_seconds),
 max_attempts integer NOT NULL CHECK(max_attempts BETWEEN 1 AND 5),
 deadline timestamptz, cancel_requested boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(job_id,revision), UNIQUE(store_id,job_id,revision), UNIQUE(job_id,request_key),
 FOREIGN KEY(store_id,job_id) REFERENCES public.ad_jobs(store_id,id) ON DELETE RESTRICT
);
CREATE TABLE ad_execution.attempts (
 job_id uuid NOT NULL, revision integer NOT NULL, store_id uuid NOT NULL,
 channel text NOT NULL CHECK(channel IN ('sns','landing')),
 attempt integer NOT NULL CHECK(attempt BETWEEN 1 AND 5), dispatch_id uuid NOT NULL UNIQUE,
 state text NOT NULL CHECK(state IN ('queued','running','unknown','failed','held','stored','cancelled')),
 phase text NOT NULL DEFAULT 'generation' CHECK(phase IN ('generation','storage')),
 retry_safe boolean NOT NULL DEFAULT false,
 retry_key uuid, lease_token uuid, lease_until timestamptz,
 observation jsonb CHECK(observation IS NULL OR (jsonb_typeof(observation)='object' AND octet_length(observation::text)<=16384)),
 storage_receipt jsonb CHECK(storage_receipt IS NULL OR (jsonb_typeof(storage_receipt)='array' AND octet_length(storage_receipt::text)<=16384)),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(job_id,revision,channel,attempt),
 UNIQUE(job_id,revision,channel,retry_key),
 FOREIGN KEY(store_id,job_id,revision) REFERENCES ad_execution.runs(store_id,job_id,revision) ON DELETE RESTRICT,
 CHECK(NOT retry_safe OR state='failed'),
 CHECK(state<>'stored' OR (observation IS NOT NULL AND storage_receipt IS NOT NULL))
);
CREATE INDEX execution_queue ON ad_execution.attempts(created_at,dispatch_id) WHERE state='queued';
CREATE INDEX execution_unresolved ON ad_execution.attempts(state,lease_until) WHERE state IN ('running','unknown');
CREATE TABLE ad_execution.events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 dispatch_id uuid NOT NULL REFERENCES ad_execution.attempts(dispatch_id),
 previous_state text, state text NOT NULL, phase text NOT NULL,
 happened_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- Explicit SELECT columns (no table-level SELECT) keep existing privilege audits valid.
GRANT SELECT(id,max_active,max_pending),UPDATE(id) ON ad_execution.control TO quokka_ad_executor;
GRANT SELECT(job_id,store_id,current_revision,confirmed_revision),INSERT(job_id,store_id,current_revision),
 UPDATE(current_revision,confirmed_revision) ON ad_execution.heads TO quokka_ad_executor;
GRANT SELECT(job_id,revision,store_id,request_key,request_hash,snapshot_sha256,source_asset_id,source_sha256,total_seconds,generation_seconds,
 storage_seconds,max_attempts,deadline,cancel_requested,created_at),
 INSERT(job_id,revision,store_id,request_key,request_hash,snapshot_sha256,source_asset_id,source_sha256,total_seconds,generation_seconds,storage_seconds,max_attempts),
 UPDATE(deadline,cancel_requested) ON ad_execution.runs TO quokka_ad_executor;
GRANT SELECT(job_id,revision,store_id,channel,attempt,dispatch_id,state,phase,retry_safe,retry_key,lease_token,
 lease_until,observation,storage_receipt,created_at,updated_at),
 INSERT(job_id,revision,store_id,channel,attempt,dispatch_id,state,retry_key),
 UPDATE(state,phase,retry_safe,lease_token,lease_until,observation,storage_receipt,updated_at)
 ON ad_execution.attempts TO quokka_ad_executor;
GRANT SELECT(id,dispatch_id,previous_state,state,phase,happened_at) ON ad_execution.events TO quokka_ad_executor;

ALTER TABLE ad_execution.control ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.control FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.heads ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.heads FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.runs FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.attempts FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.events FORCE ROW LEVEL SECURITY;
CREATE POLICY executor_control ON ad_execution.control TO quokka_ad_executor USING(true) WITH CHECK(true);
CREATE POLICY executor_heads ON ad_execution.heads TO quokka_ad_executor USING(true) WITH CHECK(true);
CREATE POLICY executor_runs ON ad_execution.runs TO quokka_ad_executor USING(true) WITH CHECK(true);
CREATE POLICY executor_attempts ON ad_execution.attempts TO quokka_ad_executor USING(true) WITH CHECK(true);
CREATE POLICY executor_events ON ad_execution.events FOR SELECT TO quokka_ad_executor USING(true);
CREATE POLICY append_events ON ad_execution.events FOR INSERT TO postgres WITH CHECK(true);
CREATE FUNCTION ad_execution.record_event() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO ad_execution.events(dispatch_id,previous_state,state,phase)
 VALUES(NEW.dispatch_id,CASE WHEN TG_OP='INSERT' THEN NULL ELSE OLD.state END,NEW.state,NEW.phase);
 RETURN NEW;
END $$;
ALTER FUNCTION ad_execution.record_event() OWNER TO postgres;
CREATE FUNCTION ad_execution.keep_event() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Execution events are append only'; END $$;
REVOKE ALL ON FUNCTION ad_execution.record_event(),ad_execution.keep_event() FROM PUBLIC,anon,authenticated,service_role,quokka_ad_executor;
CREATE TRIGGER record_attempt AFTER INSERT OR UPDATE ON ad_execution.attempts FOR EACH ROW EXECUTE FUNCTION ad_execution.record_event();
CREATE TRIGGER keep_event BEFORE UPDATE OR DELETE ON ad_execution.events FOR EACH ROW EXECUTE FUNCTION ad_execution.keep_event();
REVOKE ALL ON ALL TABLES IN SCHEMA ad_execution FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA ad_execution FROM PUBLIC,anon,authenticated,service_role,quokka_ad_executor;
COMMIT;
