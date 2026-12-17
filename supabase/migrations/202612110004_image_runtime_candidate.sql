-- Backend-only opt-in runtime pin persistence, after #69's execution migrations.
-- No shared application or candidate deployment authorization.
BEGIN;
CREATE TABLE ad_execution.image_runtime_pins (
 job_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision=1),
 pin_hash text NOT NULL CHECK(pin_hash ~ '^[0-9a-f]{64}$'),
 pin jsonb NOT NULL CHECK(jsonb_typeof(pin)='object' AND octet_length(pin::text)<=32768),
 PRIMARY KEY(job_id,revision),
 FOREIGN KEY(job_id,revision) REFERENCES ad_execution.workflows(job_id,revision)
);
ALTER TABLE ad_execution.image_runtime_pins ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_execution.image_runtime_pins FORCE ROW LEVEL SECURITY;
GRANT SELECT(job_id,revision,pin_hash,pin),INSERT(job_id,revision,pin_hash,pin)
 ON ad_execution.image_runtime_pins TO quokka_ad_executor;
CREATE POLICY candidate_runtime_read ON ad_execution.image_runtime_pins FOR SELECT TO quokka_ad_executor USING(true);
CREATE POLICY candidate_runtime_insert ON ad_execution.image_runtime_pins FOR INSERT TO quokka_ad_executor WITH CHECK(true);
CREATE FUNCTION ad_execution.keep_image_runtime_pin() RETURNS trigger LANGUAGE plpgsql
 SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Image runtime pin is immutable'; END $$;
REVOKE ALL ON FUNCTION ad_execution.keep_image_runtime_pin() FROM PUBLIC;
CREATE TRIGGER keep_image_runtime_pin BEFORE UPDATE OR DELETE ON ad_execution.image_runtime_pins
 FOR EACH ROW EXECUTE FUNCTION ad_execution.keep_image_runtime_pin();
COMMIT;
