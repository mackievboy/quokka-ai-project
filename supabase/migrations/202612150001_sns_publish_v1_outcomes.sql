-- Backend-internal v1 publish outcomes. Preserve existing requests and result evidence.
BEGIN;

ALTER TABLE sns_publish.requests DROP CONSTRAINT requests_state_check;
ALTER TABLE sns_publish.requests ADD CONSTRAINT requests_state_check
 CHECK(state IN ('prepared','sending','unknown','published','published_id_unknown','blocked','not_sent','rejected'));

CREATE OR REPLACE FUNCTION sns_publish.request_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'SNS_RECORD_IMMUTABLE'; END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.state<>'prepared' OR NEW.send_token IS NOT NULL THEN RAISE EXCEPTION 'SNS_TRANSITION_REJECTED'; END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW)-ARRAY['state','send_token','media_id','reason','updated_at'])
    IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['state','send_token','media_id','reason','updated_at']) THEN
  RAISE EXCEPTION 'SNS_RECORD_IMMUTABLE';
 END IF;
 IF NOT ((OLD.state='prepared' AND NEW.state IN ('sending','blocked'))
   OR (OLD.state IN ('sending','unknown') AND NEW.state IN ('unknown','published','published_id_unknown'))
   OR (OLD.state='sending' AND NEW.state IN ('not_sent','rejected'))
   OR (OLD.state IN ('not_sent','rejected') AND NEW.state IN ('unknown','published_id_unknown'))
   OR (OLD.state='published_id_unknown' AND NEW.state='published')) THEN
  RAISE EXCEPTION 'SNS_TRANSITION_REJECTED';
 END IF;
 IF OLD.state<>'prepared' AND NEW.send_token IS DISTINCT FROM OLD.send_token THEN
  RAISE EXCEPTION 'SNS_TOKEN_IMMUTABLE';
 END IF;
 IF NEW.state IN ('not_sent','rejected') THEN
  IF NOT EXISTS (SELECT 1 FROM sns_publish.results r WHERE r.request_id=NEW.id
      AND r.send_id=NEW.send_token AND r.plan_hash=NEW.plan_hash AND r.outcome=NEW.state
      AND jsonb_typeof(r.payload->'http_status')='number'
      AND r.payload->>'error_code'<>'PUBLISH_IN_PROGRESS')
     OR EXISTS (SELECT 1 FROM sns_publish.results r WHERE r.request_id=NEW.id
      AND r.send_id=NEW.send_token AND r.outcome='not_sent' AND r.payload ? 'http_status'
      AND r.payload->>'error_code'='PUBLISH_IN_PROGRESS') THEN
   RAISE EXCEPTION 'SNS_TRANSITION_REJECTED';
  END IF;
 END IF;
 -- A PUBLISHED lookup is recorded by the transition to published_id_unknown.
 IF OLD.state IN ('not_sent','rejected') AND NEW.state='unknown' AND NOT EXISTS (
     SELECT 1 FROM sns_publish.results r WHERE r.request_id=OLD.id
     AND r.send_id=OLD.send_token AND r.plan_hash=OLD.plan_hash
     AND (r.outcome IN ('published','already_published','uncertain')
          OR (jsonb_typeof(r.payload->'http_status')='number'
              AND (r.outcome<>OLD.state OR r.payload->>'error_code'='PUBLISH_IN_PROGRESS')))
 ) THEN
  RAISE EXCEPTION 'SNS_TRANSITION_REJECTED';
 END IF;
 NEW.updated_at=clock_timestamp();
 RETURN NEW;
END $$;

COMMIT;
