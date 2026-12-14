-- Backend-internal #74 call correlation. Candidate only; no shared DB apply.
-- Requires 202612110005 and 202612110006. Existing rows/hashes are unchanged.
BEGIN;

CREATE TABLE sns_publish.preparation_calls (
 request_id uuid NOT NULL,
 attempt integer NOT NULL CHECK(attempt BETWEEN 1 AND 2),
 token uuid NOT NULL UNIQUE,
 input_hash text NOT NULL CHECK(input_hash ~ '^[0-9a-f]{64}$'),
 prepare_call_id uuid NOT NULL UNIQUE,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(request_id,attempt),
 FOREIGN KEY(request_id,attempt,token) REFERENCES sns_publish.preparations(request_id,attempt,token),
 CHECK(prepare_call_id<>token)
);

CREATE FUNCTION sns_publish.guard_preparation_call() RETURNS trigger LANGUAGE plpgsql
 SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE source record;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_prepare:'||NEW.request_id::text,0));
 SELECT * INTO source FROM sns_publish.preparations
 WHERE request_id=NEW.request_id AND attempt=NEW.attempt FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'SNS_PREPARATION_CALL_REJECTED'; END IF;
 IF source.token IS DISTINCT FROM NEW.token OR source.input_hash IS DISTINCT FROM NEW.input_hash
    OR source.state<>'running' OR clock_timestamp()>=source.deadline_at
    OR EXISTS(SELECT 1 FROM sns_publish.preparations
              WHERE request_id=NEW.request_id AND attempt>NEW.attempt) THEN
  RAISE EXCEPTION 'SNS_PREPARATION_CALL_REJECTED';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER sns_preparation_call_bind BEFORE INSERT ON sns_publish.preparation_calls
 FOR EACH ROW EXECUTE FUNCTION sns_publish.guard_preparation_call();
CREATE TRIGGER sns_preparation_call_immutable BEFORE UPDATE OR DELETE ON sns_publish.preparation_calls
 FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_history();

REVOKE ALL ON FUNCTION sns_publish.guard_preparation_call() FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher;
REVOKE ALL ON sns_publish.preparation_calls FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher;
GRANT SELECT ON sns_publish.preparation_calls TO quokka_sns_publisher;
GRANT INSERT(request_id,attempt,token,input_hash,prepare_call_id) ON sns_publish.preparation_calls TO quokka_sns_publisher;
ALTER TABLE sns_publish.preparation_calls ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.preparation_calls FORCE ROW LEVEL SECURITY;
CREATE POLICY sns_prepare_calls_system ON sns_publish.preparation_calls
 TO quokka_sns_publisher USING(true) WITH CHECK(true);
COMMIT;
