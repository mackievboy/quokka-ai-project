-- #74 internal evidence/preparation candidate, after 202612100004.
-- No shared wire states or Meta rejection code list are established here.
BEGIN;
-- Do not silently reclassify old excluded container failures as image defects.
ALTER TABLE sns_publish.items ADD CONSTRAINT sns_confirmed_image_exclusion
 CHECK(excluded_reason IS NULL OR excluded_reason='image_rejected');

CREATE TABLE sns_publish.results (
 id uuid PRIMARY KEY,
 request_id uuid NOT NULL REFERENCES sns_publish.requests(id),
 send_id uuid NOT NULL,
 plan_hash text NOT NULL CHECK(plan_hash ~ '^[0-9a-f]{64}$'),
 outcome text NOT NULL CHECK(outcome IN ('published','already_published','uncertain','not_sent','rejected')),
 media_publish_sent boolean NOT NULL,
 result_hash text NOT NULL CHECK(result_hash ~ '^[0-9a-f]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object' AND octet_length(payload::text)<=4096),
 happened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(send_id,result_hash),
 CHECK(media_publish_sent=(outcome IN ('published','uncertain','rejected'))),
 CHECK((outcome='published' AND payload->>'media_id' ~ '^[0-9]{1,32}$')
    OR (outcome<>'published' AND (payload->'media_id')='null'::jsonb)),
 CHECK((payload->>'send_id') IS NOT DISTINCT FROM send_id::text
   AND (payload->>'plan_hash') IS NOT DISTINCT FROM plan_hash
   AND (payload->>'outcome') IS NOT DISTINCT FROM outcome
   AND (payload->>'media_publish_sent') IS NOT DISTINCT FROM media_publish_sent::text)
);
CREATE TABLE sns_publish.preparations (
 request_id uuid NOT NULL,
 attempt integer NOT NULL CHECK(attempt BETWEEN 1 AND 2),
 token uuid NOT NULL UNIQUE,
 account_id text NOT NULL CHECK(account_id ~ '^[0-9]{1,32}$'),
 input_hash text NOT NULL CHECK(input_hash ~ '^[0-9a-f]{64}$'),
 input_data jsonb NOT NULL CHECK(jsonb_typeof(input_data)='object' AND octet_length(input_data::text)<=65536),
 deadline_at timestamptz NOT NULL,
 timeout_at timestamptz NOT NULL,
 lease_until timestamptz NOT NULL,
 state text NOT NULL DEFAULT 'running' CHECK(state IN ('running','finished','unknown')),
 outcome text CHECK(outcome IN ('prepared','retryable','permanent','unknown')),
 result_hash text CHECK(result_hash ~ '^[0-9a-f]{64}$'),
 ended_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(request_id,attempt), UNIQUE(request_id,attempt,token),
 CHECK((input_data->>'request_id') IS NOT DISTINCT FROM request_id::text
    AND (input_data->>'account_id') IS NOT DISTINCT FROM account_id),
 CHECK(deadline_at>created_at AND timeout_at>deadline_at AND lease_until>timeout_at),
 CHECK((state='running' AND outcome IS NULL AND ended_at IS NULL AND result_hash IS NULL)
    OR (state IN ('finished','unknown') AND outcome IS NOT NULL AND ended_at IS NOT NULL AND result_hash IS NOT NULL)),
 CHECK(state<>'unknown' OR outcome='unknown')
);
CREATE TABLE sns_publish.preparation_observations (
 id uuid PRIMARY KEY,
 request_id uuid NOT NULL,
 attempt integer NOT NULL,
 token uuid NOT NULL,
 payload_hash text NOT NULL CHECK(payload_hash ~ '^[0-9a-f]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object' AND octet_length(payload::text)<=65536),
 happened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(request_id,attempt,token) REFERENCES sns_publish.preparations(request_id,attempt,token),
 UNIQUE(token,payload_hash)
);

CREATE FUNCTION sns_publish.guard_result() RETURNS trigger LANGUAGE plpgsql
 SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM id FROM sns_publish.requests WHERE id=NEW.request_id
 AND send_token=NEW.send_id AND plan_hash=NEW.plan_hash
 AND account_id=NEW.payload->>'account_id' AND container_id=NEW.payload->>'container_id'
 AND state NOT IN ('prepared','blocked') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'SNS_RESULT_BINDING_REJECTED'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER sns_result_bind BEFORE INSERT ON sns_publish.results FOR EACH ROW EXECUTE FUNCTION sns_publish.guard_result();
CREATE TRIGGER sns_result_immutable BEFORE UPDATE OR DELETE ON sns_publish.results FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_history();
CREATE TRIGGER sns_prepare_observation_immutable BEFORE UPDATE OR DELETE ON sns_publish.preparation_observations FOR EACH ROW EXECUTE FUNCTION sns_publish.immutable_history();
CREATE FUNCTION sns_publish.guard_preparation() RETURNS trigger LANGUAGE plpgsql
 SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE prior record;
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'SNS_PREPARATION_IMMUTABLE'; END IF;
 IF TG_OP='INSERT' THEN
  PERFORM pg_advisory_xact_lock(hashtextextended('sns_prepare:'||NEW.request_id::text,0));
  IF NEW.state<>'running' OR NEW.outcome IS NOT NULL THEN RAISE EXCEPTION 'SNS_PREPARATION_REJECTED'; END IF;
  SELECT * INTO prior FROM sns_publish.preparations WHERE request_id=NEW.request_id ORDER BY attempt DESC LIMIT 1;
  IF NEW.attempt=1 AND prior.request_id IS NOT NULL THEN RAISE EXCEPTION 'SNS_PREPARATION_REJECTED'; END IF;
  IF NEW.attempt=2 AND (prior.attempt IS DISTINCT FROM 1 OR prior.state IS DISTINCT FROM 'finished'
    OR prior.outcome IS DISTINCT FROM 'retryable' OR prior.input_hash IS DISTINCT FROM NEW.input_hash
    OR prior.account_id IS DISTINCT FROM NEW.account_id OR prior.input_data IS DISTINCT FROM NEW.input_data) THEN
    RAISE EXCEPTION 'SNS_PREPARATION_REJECTED';
  END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW)-ARRAY['state','outcome','result_hash','ended_at']) IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['state','outcome','result_hash','ended_at'])
 OR OLD.state<>'running' OR NEW.state NOT IN ('finished','unknown') THEN
  RAISE EXCEPTION 'SNS_PREPARATION_IMMUTABLE';
 END IF;
 NEW.ended_at:=clock_timestamp(); RETURN NEW;
END $$;
CREATE TRIGGER sns_prepare_guard BEFORE INSERT OR UPDATE OR DELETE ON sns_publish.preparations FOR EACH ROW EXECUTE FUNCTION sns_publish.guard_preparation();

REVOKE ALL ON FUNCTION sns_publish.guard_result(),sns_publish.guard_preparation() FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher;
REVOKE ALL ON sns_publish.results,sns_publish.preparations,sns_publish.preparation_observations FROM PUBLIC,anon,authenticated,service_role;
GRANT SELECT ON sns_publish.results,sns_publish.preparations,sns_publish.preparation_observations TO quokka_sns_publisher;
GRANT INSERT(id,request_id,send_id,plan_hash,outcome,media_publish_sent,result_hash,payload) ON sns_publish.results TO quokka_sns_publisher;
GRANT INSERT(request_id,attempt,token,account_id,input_hash,input_data,deadline_at,timeout_at,lease_until) ON sns_publish.preparations TO quokka_sns_publisher;
GRANT UPDATE(state,outcome,result_hash,ended_at) ON sns_publish.preparations TO quokka_sns_publisher;
GRANT INSERT(id,request_id,attempt,token,payload_hash,payload) ON sns_publish.preparation_observations TO quokka_sns_publisher;
ALTER TABLE sns_publish.results ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.results FORCE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.preparations ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.preparations FORCE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.preparation_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.preparation_observations FORCE ROW LEVEL SECURITY;
CREATE POLICY sns_results_system ON sns_publish.results TO quokka_sns_publisher USING(true) WITH CHECK(true);
CREATE POLICY sns_prepare_system ON sns_publish.preparations TO quokka_sns_publisher USING(true) WITH CHECK(true);
CREATE POLICY sns_prepare_observe_system ON sns_publish.preparation_observations TO quokka_sns_publisher USING(true) WITH CHECK(true);
COMMIT;
