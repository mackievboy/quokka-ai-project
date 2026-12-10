-- Candidate v1: explicit memberships and durable admission, not an AI executor.
-- Requires the existing public-read schema and Supabase auth.users(id).
-- Do not apply to shared/production DB without a separate application decision.
BEGIN;
CREATE ROLE quokka_owner_api NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_owner_api_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_owner_api TO quokka_owner_api_login;
ALTER ROLE quokka_owner_api_login SET default_transaction_read_only=on;
CREATE ROLE quokka_ad_job_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_ad_job_worker_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_ad_job_worker TO quokka_ad_job_worker_login;
ALTER ROLE quokka_ad_job_worker_login SET default_transaction_read_only=on;
GRANT USAGE ON SCHEMA public TO quokka_owner_api,quokka_ad_job_worker;

CREATE TABLE public.store_memberships (
 store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
 user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 granted_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 revoked_at timestamptz,
 PRIMARY KEY(store_id,user_id),
 CHECK(revoked_at IS NULL OR revoked_at>=granted_at)
);
CREATE INDEX memberships_actor ON public.store_memberships(user_id,store_id) WHERE revoked_at IS NULL;

CREATE FUNCTION public.quokka_actor_id() RETURNS uuid
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
 SELECT NULLIF(current_setting('quokka.user_id',true),'')::uuid
$$;
REVOKE ALL ON FUNCTION public.quokka_actor_id() FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.quokka_actor_id() TO quokka_owner_api;

CREATE TABLE public.ad_jobs (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
 created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 idempotency_key varchar(128) NOT NULL CHECK(idempotency_key ~ '^[A-Za-z0-9._:-]{16,128}$'),
 request_hash text NOT NULL CHECK(request_hash ~ '^[0-9a-f]{64}$'),
 input_snapshot jsonb NOT NULL CHECK(jsonb_typeof(input_snapshot)='object'
     AND (input_snapshot->>'schema_version' IS NOT DISTINCT FROM '1') AND octet_length(input_snapshot::text)<=32768),
 state text NOT NULL DEFAULT 'accepted' CHECK(state IN ('accepted','processing','failed','needs_reconciliation')),
 version integer NOT NULL DEFAULT 0 CHECK(version>=0),
 created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(store_id,id), UNIQUE(store_id,created_by,idempotency_key)
);
CREATE INDEX ad_jobs_store ON public.ad_jobs(store_id,id);
CREATE INDEX ad_jobs_pending ON public.ad_jobs(state,id) WHERE state IN ('accepted','processing','needs_reconciliation');
CREATE TABLE public.ad_job_events (
 job_id uuid NOT NULL,
 store_id uuid NOT NULL,
 version integer NOT NULL CHECK(version>=0),
 previous_state text CHECK(previous_state IN ('accepted','processing','needs_reconciliation')),
 state text NOT NULL CHECK(state IN ('accepted','processing','failed','needs_reconciliation')),
 happened_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(job_id,version),
 FOREIGN KEY(store_id,job_id) REFERENCES public.ad_jobs(store_id,id) ON DELETE RESTRICT
);

REVOKE ALL ON public.store_memberships,public.ad_jobs,public.ad_job_events FROM PUBLIC,anon,authenticated,service_role;
ALTER TABLE public.store_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.store_memberships FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ad_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_jobs FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ad_job_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ad_job_events FORCE ROW LEVEL SECURITY;
CREATE POLICY own_active_memberships ON public.store_memberships FOR SELECT TO quokka_owner_api
 USING(user_id=public.quokka_actor_id() AND revoked_at IS NULL);
CREATE POLICY worker_memberships ON public.store_memberships FOR SELECT TO quokka_ad_job_worker USING(true);
CREATE POLICY owner_stores ON public.stores FOR SELECT TO quokka_owner_api
 USING(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.store_memberships m WHERE m.store_id=stores.id));
CREATE POLICY worker_stores ON public.stores FOR SELECT TO quokka_ad_job_worker USING(true);
CREATE POLICY owner_categories ON public.store_categories FOR SELECT TO quokka_owner_api USING(true);
CREATE POLICY owner_menus ON public.menus FOR SELECT TO quokka_owner_api
 USING(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=menus.store_id));
CREATE POLICY owner_sessions ON public.business_sessions FOR SELECT TO quokka_owner_api
 USING(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=business_sessions.store_id));
CREATE POLICY owner_jobs_read ON public.ad_jobs FOR SELECT TO quokka_owner_api
 USING(EXISTS(SELECT 1 FROM public.stores s WHERE s.id=ad_jobs.store_id));
CREATE POLICY owner_jobs_insert ON public.ad_jobs FOR INSERT TO quokka_owner_api
 WITH CHECK(created_by=public.quokka_actor_id() AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=ad_jobs.store_id));
CREATE POLICY owner_job_events ON public.ad_job_events FOR SELECT TO quokka_owner_api
 USING(EXISTS(SELECT 1 FROM public.ad_jobs j WHERE j.id=ad_job_events.job_id AND j.store_id=ad_job_events.store_id));
CREATE POLICY worker_jobs_read ON public.ad_jobs FOR SELECT TO quokka_ad_job_worker USING(true);
CREATE POLICY worker_jobs_update ON public.ad_jobs FOR UPDATE TO quokka_ad_job_worker USING(true) WITH CHECK(true);
CREATE POLICY worker_events ON public.ad_job_events FOR SELECT TO quokka_ad_job_worker USING(true);
-- The narrowly scoped event trigger is owned by the migration administrator.
-- This policy also works when that owner does not bypass FORCE RLS.
CREATE POLICY system_event_append ON public.ad_job_events FOR INSERT TO postgres WITH CHECK(true);

GRANT SELECT(store_id,user_id,granted_at,revoked_at) ON public.store_memberships TO quokka_owner_api;
GRANT SELECT(id,name,category_code) ON public.stores TO quokka_owner_api;
GRANT SELECT(code,name,is_active) ON public.store_categories TO quokka_owner_api;
GRANT SELECT(id,store_id,name,price,currency,is_sold_out,is_selling) ON public.menus TO quokka_owner_api;
GRANT SELECT(id,store_id,start_at,end_at,status,is_closed_all,region_code,place_name,latitude,longitude)
 ON public.business_sessions TO quokka_owner_api;
GRANT SELECT(id,store_id,created_by,idempotency_key,request_hash,input_snapshot,state,version,created_at,updated_at)
 ON public.ad_jobs TO quokka_owner_api;
GRANT INSERT(id,store_id,created_by,idempotency_key,request_hash,input_snapshot) ON public.ad_jobs TO quokka_owner_api;
GRANT SELECT(job_id,store_id,version,previous_state,state,happened_at) ON public.ad_job_events TO quokka_owner_api,quokka_ad_job_worker;
GRANT SELECT(store_id,user_id,revoked_at) ON public.store_memberships TO quokka_ad_job_worker;
GRANT SELECT(id,deleted_at) ON public.stores TO quokka_ad_job_worker;
GRANT SELECT(id,store_id,created_by,input_snapshot,state,version,created_at,updated_at) ON public.ad_jobs TO quokka_ad_job_worker;
GRANT UPDATE(state,version) ON public.ad_jobs TO quokka_ad_job_worker;

CREATE FUNCTION public.quokka_guard_ad_job() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Job history must be retained'; END IF;
 IF TG_OP='INSERT' THEN
   IF NEW.state<>'accepted' OR NEW.version<>0 THEN RAISE EXCEPTION 'Invalid initial job state'; END IF;
   NEW.created_at:=CURRENT_TIMESTAMP; NEW.updated_at:=CURRENT_TIMESTAMP;
   RETURN NEW;
 END IF;
 IF (NEW.id,NEW.store_id,NEW.created_by,NEW.idempotency_key,NEW.request_hash,NEW.input_snapshot,NEW.created_at)
    IS DISTINCT FROM
    (OLD.id,OLD.store_id,OLD.created_by,OLD.idempotency_key,OLD.request_hash,OLD.input_snapshot,OLD.created_at)
    OR NEW.version<>OLD.version+1 THEN RAISE EXCEPTION 'Immutable job input or invalid version'; END IF;
 IF NOT ((OLD.state='accepted' AND NEW.state IN ('processing','failed'))
      OR (OLD.state='processing' AND NEW.state IN ('failed','needs_reconciliation'))
      OR (OLD.state='needs_reconciliation' AND NEW.state='failed')) THEN
   RAISE EXCEPTION 'Invalid job state transition';
 END IF;
 IF NEW.state='processing' AND NOT EXISTS (
   SELECT 1 FROM public.store_memberships m JOIN public.stores s ON s.id=m.store_id
   WHERE m.store_id=NEW.store_id AND m.user_id=NEW.created_by AND m.revoked_at IS NULL AND s.deleted_at IS NULL
 ) THEN RAISE EXCEPTION 'Job submitter no longer has store access'; END IF;
 NEW.updated_at:=CURRENT_TIMESTAMP;
 RETURN NEW;
END $$;
-- Narrow definer trigger: append a fixed event in the same transaction. No
-- dynamic SQL, external calls, user-supplied function names, or direct EXECUTE.
CREATE FUNCTION public.quokka_record_ad_job_event() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO public.ad_job_events(job_id,store_id,version,previous_state,state)
 VALUES(NEW.id,NEW.store_id,NEW.version,CASE WHEN TG_OP='INSERT' THEN NULL ELSE OLD.state END,NEW.state);
 RETURN NEW;
END $$;
ALTER FUNCTION public.quokka_record_ad_job_event() OWNER TO postgres;
CREATE FUNCTION public.quokka_keep_ad_job_event() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Job events are append only'; END $$;
REVOKE ALL ON FUNCTION public.quokka_guard_ad_job(),public.quokka_record_ad_job_event(),public.quokka_keep_ad_job_event()
 FROM PUBLIC,anon,authenticated,service_role,quokka_owner_api,quokka_ad_job_worker;
CREATE TRIGGER guard_ad_job BEFORE INSERT OR UPDATE OR DELETE ON public.ad_jobs
 FOR EACH ROW EXECUTE FUNCTION public.quokka_guard_ad_job();
CREATE TRIGGER record_ad_job AFTER INSERT OR UPDATE ON public.ad_jobs
 FOR EACH ROW EXECUTE FUNCTION public.quokka_record_ad_job_event();
CREATE TRIGGER keep_ad_job_event BEFORE UPDATE OR DELETE ON public.ad_job_events
 FOR EACH ROW EXECUTE FUNCTION public.quokka_keep_ad_job_event();
COMMIT;
