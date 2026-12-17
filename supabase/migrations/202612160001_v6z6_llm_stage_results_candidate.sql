-- Backend-private provenance beside the unmodified Brief/Post JSON values.
-- Candidate only. Requires the matching version-aware Backend; no shared DB application.
BEGIN;
CREATE TABLE ad_execution.llm_stage_results (
 job_id uuid NOT NULL, revision integer NOT NULL,
 stage text NOT NULL CHECK(stage IN ('brief','post')),
 operation_id uuid NOT NULL UNIQUE,
 response_body bytea NOT NULL CHECK(octet_length(response_body) BETWEEN 1 AND 65536),
 record jsonb NOT NULL CHECK(jsonb_typeof(record)='object'
   AND octet_length(record::text)<=16384
   AND record @> '{"format":"v6z6","contracts_version":"0.1.0"}'::jsonb),
 PRIMARY KEY(job_id,revision,stage),
 FOREIGN KEY(job_id,revision) REFERENCES ad_execution.workflows(job_id,revision)
);
ALTER TABLE ad_execution.llm_stage_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.llm_stage_results FORCE ROW LEVEL SECURITY;
CREATE POLICY executor_v6_llm_results ON ad_execution.llm_stage_results
 TO quokka_ad_executor USING(true) WITH CHECK(true);
REVOKE ALL ON ad_execution.llm_stage_results FROM PUBLIC,anon,authenticated,service_role;
GRANT SELECT(job_id,revision,stage,operation_id,record,response_body),
 INSERT(job_id,revision,stage,operation_id,record,response_body)
 ON ad_execution.llm_stage_results TO quokka_ad_executor;
CREATE TRIGGER keep_llm_stage_result BEFORE UPDATE OR DELETE ON ad_execution.llm_stage_results
 FOR EACH ROW EXECUTE FUNCTION ad_execution.keep_event();
COMMIT;
