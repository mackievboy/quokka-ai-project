-- Candidate only. Follow all four SNS migrations; no shared DB application.
-- Preserve approval rows, the composite FK identity and once-per-source index.
-- Expired-but-unrevoked rows deliberately remain unique until policy is agreed.
BEGIN;
ALTER TABLE sns_publish.approvals
 DROP CONSTRAINT approvals_account_id_job_id_revision_sns_attempt_key;
CREATE UNIQUE INDEX sns_approval_one_unrevoked
 ON sns_publish.approvals(account_id,job_id,revision,sns_attempt)
 WHERE revoked_at IS NULL;

-- Serialize even direct preparation INSERTs before the existing sns_prepare_guard
-- takes its request-specific lock. A rolled-back INSERT leaves no cutoff.
CREATE FUNCTION sns_publish.lock_prepare_account() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_publish:' || NEW.account_id,0));
 RETURN NEW;
END $$;
CREATE TRIGGER sns_00_prepare_account_lock BEFORE INSERT ON sns_publish.preparations
 FOR EACH ROW EXECUTE FUNCTION sns_publish.lock_prepare_account();

-- Read durable history without granting its contents to approval writers.
-- This guard grants no approval rights; the approver remains closed below.
CREATE OR REPLACE FUNCTION sns_publish.approval_insert_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_TABLE_SCHEMA<>'sns_publish' OR TG_TABLE_NAME<>'approvals' OR TG_OP<>'INSERT' THEN
  RAISE EXCEPTION 'SNS_APPROVAL_SCOPE_REJECTED' USING ERRCODE='42501';
 END IF;
 IF session_user<>'postgres' THEN
  IF session_user<>'quokka_sns_approver_login'
     OR NEW.approved_by IS DISTINCT FROM public.quokka_actor_id()
     OR NOT EXISTS(SELECT 1 FROM public.ad_jobs j
       JOIN public.stores s ON s.id=j.store_id
       JOIN public.store_memberships m ON m.store_id=s.id
       WHERE j.id=NEW.job_id AND j.store_id=NEW.store_id AND s.deleted_at IS NULL
         AND m.user_id=NEW.approved_by AND m.revoked_at IS NULL) THEN
   RAISE EXCEPTION 'SNS_APPROVAL_SCOPE_REJECTED' USING ERRCODE='42501';
  END IF;
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_publish:' || NEW.account_id,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('sns_source:' || NEW.account_id || ':' || NEW.job_id::text,0));
 IF EXISTS(SELECT 1 FROM sns_publish.preparations p
     WHERE p.account_id=NEW.account_id AND p.input_data @>
       jsonb_build_object('items',jsonb_build_array(jsonb_build_object(
         'job_id',NEW.job_id::text,'revision',NEW.revision,'sns_attempt',NEW.sns_attempt))))
    OR EXISTS(SELECT 1 FROM sns_publish.items i JOIN sns_publish.requests r ON r.id=i.request_id
       WHERE r.account_id=NEW.account_id AND i.account_id=NEW.account_id
         AND i.job_id=NEW.job_id AND i.revision=NEW.revision AND i.sns_attempt=NEW.sns_attempt) THEN
  RAISE EXCEPTION 'SNS_REAPPROVAL_AFTER_PREPARE' USING ERRCODE='55000';
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION sns_publish.lock_prepare_account(),sns_publish.approval_insert_guard()
 FROM PUBLIC,anon,authenticated,service_role,quokka_sns_publisher,quokka_sns_publisher_login;

-- Separate capability boundary, closed until issuance/revocation policy review.
-- No publisher inheritance, object ownership, approval write or function grant.
CREATE ROLE quokka_sns_approver NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
 NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_sns_approver_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB
 NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_sns_approver TO quokka_sns_approver_login;
ALTER ROLE quokka_sns_approver_login SET default_transaction_read_only=on;
GRANT USAGE ON SCHEMA sns_publish TO quokka_sns_approver;
REVOKE ALL ON FUNCTION sns_publish.lock_prepare_account(),sns_publish.approval_insert_guard()
 FROM quokka_sns_approver,quokka_sns_approver_login;
COMMIT;
