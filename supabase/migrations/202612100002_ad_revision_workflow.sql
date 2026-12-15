-- Review follow-up to #69. Append-only migration; no shared DB application.
BEGIN;
GRANT SELECT(version) ON public.ad_jobs TO quokka_ad_executor;
CREATE TABLE ad_execution.engines (
 version text NOT NULL CHECK(version ~ '^[A-Za-z0-9._-]{1,80}$'),
 package_sha256 text NOT NULL CHECK(package_sha256 ~ '^[0-9a-f]{64}$'),
 approved boolean NOT NULL DEFAULT false,
 PRIMARY KEY(version,package_sha256)
);
CREATE TABLE ad_execution.workflows (
 job_id uuid NOT NULL,revision integer NOT NULL,store_id uuid NOT NULL,
 image_job_id uuid NOT NULL UNIQUE,image_parent_job_id uuid,image_revision integer NOT NULL CHECK(image_revision>0),
 engine_version text NOT NULL,engine_package_sha256 text NOT NULL,
 brief_seconds integer NOT NULL CHECK(brief_seconds BETWEEN 1 AND 86400),
 image_submit_seconds integer NOT NULL CHECK(image_submit_seconds BETWEEN 1 AND 86400),
 post_seconds integer NOT NULL CHECK(post_seconds BETWEEN 1 AND 86400),
 prepared_input jsonb NOT NULL CHECK(jsonb_typeof(prepared_input)='object' AND octet_length(prepared_input::text)<=32768),
 stage text NOT NULL DEFAULT 'brief' CHECK(stage IN ('brief','image','post')),
 state text NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','running','unknown','held','succeeded')),
 operation_id uuid NOT NULL UNIQUE,lease_token uuid,lease_until timestamptz,
 image_submitted boolean NOT NULL DEFAULT false,
 brief_response jsonb CHECK(brief_response IS NULL OR (jsonb_typeof(brief_response)='object' AND octet_length(brief_response::text)<=65536)),
 post_response jsonb CHECK(post_response IS NULL OR (jsonb_typeof(post_response)='object' AND octet_length(post_response::text)<=65536)),
 post_source_dispatch_id uuid REFERENCES ad_execution.attempts(dispatch_id),
 post_image_sha256 text CHECK(post_image_sha256 IS NULL OR post_image_sha256 ~ '^[0-9a-f]{64}$'),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(job_id,revision),
 FOREIGN KEY(store_id,job_id,revision) REFERENCES ad_execution.runs(store_id,job_id,revision),
 FOREIGN KEY(engine_version,engine_package_sha256) REFERENCES ad_execution.engines(version,package_sha256),
 CHECK(NOT image_submitted OR brief_response IS NOT NULL),
 CHECK(post_response IS NULL OR (post_source_dispatch_id IS NOT NULL AND post_image_sha256 IS NOT NULL)),
 CHECK(state<>'succeeded' OR (stage='post' AND post_response IS NOT NULL))
);
-- No backfill: old executions without a workflow are intentionally non-executable.
ALTER TABLE ad_execution.engines ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.engines FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.workflows ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.workflows FORCE ROW LEVEL SECURITY;
CREATE POLICY executor_engines ON ad_execution.engines FOR SELECT TO quokka_ad_executor USING(true);
CREATE POLICY executor_workflows ON ad_execution.workflows TO quokka_ad_executor USING(true) WITH CHECK(true);
REVOKE ALL ON ad_execution.engines,ad_execution.workflows FROM PUBLIC,anon,authenticated,service_role;
GRANT SELECT(version,package_sha256,approved) ON ad_execution.engines TO quokka_ad_executor;
GRANT SELECT(job_id,revision,store_id,image_job_id,image_parent_job_id,image_revision,engine_version,engine_package_sha256,
 brief_seconds,image_submit_seconds,post_seconds,prepared_input,stage,state,operation_id,lease_token,lease_until,
 image_submitted,brief_response,post_response,post_source_dispatch_id,post_image_sha256,updated_at),
 INSERT(job_id,revision,store_id,image_job_id,image_parent_job_id,image_revision,engine_version,engine_package_sha256,
 brief_seconds,image_submit_seconds,post_seconds,prepared_input,operation_id),
 UPDATE(stage,state,operation_id,lease_token,lease_until,image_submitted,brief_response,post_response,
 post_source_dispatch_id,post_image_sha256,updated_at) ON ad_execution.workflows TO quokka_ad_executor;
CREATE TABLE ad_execution.workflow_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 job_id uuid NOT NULL,revision integer NOT NULL,stage text NOT NULL,state text NOT NULL,operation_id uuid NOT NULL,
 happened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(job_id,revision) REFERENCES ad_execution.workflows(job_id,revision)
);
ALTER TABLE ad_execution.workflow_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.workflow_events FORCE ROW LEVEL SECURITY;
CREATE POLICY executor_workflow_events ON ad_execution.workflow_events FOR SELECT TO quokka_ad_executor USING(true);
CREATE POLICY append_workflow_events ON ad_execution.workflow_events FOR INSERT TO postgres WITH CHECK(true);
REVOKE ALL ON ad_execution.workflow_events FROM PUBLIC,anon,authenticated,service_role;
GRANT SELECT(id,job_id,revision,stage,state,operation_id,happened_at) ON ad_execution.workflow_events TO quokka_ad_executor;
CREATE FUNCTION ad_execution.record_workflow() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO ad_execution.workflow_events(job_id,revision,stage,state,operation_id)
 VALUES(NEW.job_id,NEW.revision,NEW.stage,NEW.state,NEW.operation_id);
 RETURN NEW;
END $$;
ALTER FUNCTION ad_execution.record_workflow() OWNER TO postgres;
CREATE FUNCTION ad_execution.guard_workflow() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Workflow history must be retained'; END IF;
 IF (OLD.job_id,OLD.revision,OLD.store_id,OLD.image_job_id,OLD.image_parent_job_id,OLD.image_revision,
     OLD.engine_version,OLD.engine_package_sha256,OLD.prepared_input,OLD.brief_seconds,OLD.image_submit_seconds,OLD.post_seconds)
    IS DISTINCT FROM
    (NEW.job_id,NEW.revision,NEW.store_id,NEW.image_job_id,NEW.image_parent_job_id,NEW.image_revision,
     NEW.engine_version,NEW.engine_package_sha256,NEW.prepared_input,NEW.brief_seconds,NEW.image_submit_seconds,NEW.post_seconds)
    OR (OLD.brief_response IS NOT NULL AND OLD.brief_response IS DISTINCT FROM NEW.brief_response)
    OR (OLD.post_response IS NOT NULL AND OLD.post_response IS DISTINCT FROM NEW.post_response)
 THEN RAISE EXCEPTION 'Immutable workflow provenance or LLM result'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION ad_execution.record_workflow(),ad_execution.guard_workflow() FROM PUBLIC,anon,authenticated,service_role,quokka_ad_executor;
CREATE TRIGGER record_workflow AFTER INSERT OR UPDATE ON ad_execution.workflows FOR EACH ROW EXECUTE FUNCTION ad_execution.record_workflow();
CREATE TRIGGER guard_workflow BEFORE UPDATE OR DELETE ON ad_execution.workflows FOR EACH ROW EXECUTE FUNCTION ad_execution.guard_workflow();
CREATE TRIGGER keep_workflow_event BEFORE UPDATE OR DELETE ON ad_execution.workflow_events FOR EACH ROW EXECUTE FUNCTION ad_execution.keep_event();
REVOKE ALL ON ALL SEQUENCES IN SCHEMA ad_execution FROM PUBLIC,anon,authenticated,service_role,quokka_ad_executor;
COMMIT;
