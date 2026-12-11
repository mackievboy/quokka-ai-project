-- Internal single-dispatch authority; apply only after archive_sources.
-- No shared DB application or actual Image/R2 operation is authorized here.
BEGIN;
CREATE ROLE quokka_archive_approver NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_archive_approver_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_archive_approver TO quokka_archive_approver_login;
CREATE ROLE quokka_archive_dispatcher NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_archive_dispatcher_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_archive_dispatcher TO quokka_archive_dispatcher_login;
ALTER ROLE quokka_archive_approver_login SET default_transaction_read_only=on;
ALTER ROLE quokka_archive_dispatcher_login SET default_transaction_read_only=on;
CREATE SCHEMA archive_dispatch AUTHORIZATION postgres;
REVOKE ALL ON SCHEMA archive_dispatch FROM PUBLIC;
GRANT USAGE ON SCHEMA archive_dispatch TO quokka_archive_approver,quokka_archive_dispatcher;

CREATE TABLE archive_dispatch.approvals (
 image_job_id uuid PRIMARY KEY REFERENCES archive_source.bindings(image_job_id),
 job_id uuid NOT NULL UNIQUE,
 actor_id uuid NOT NULL REFERENCES auth.users(id),
 handler_id uuid NOT NULL REFERENCES auth.users(id),
 submission_sha256 text NOT NULL CHECK(submission_sha256 ~ '^[0-9a-f]{64}$'),
 expires_at timestamptz NOT NULL,
 approved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(expires_at>approved_at)
);
CREATE TABLE archive_dispatch.consumptions (
 image_job_id uuid PRIMARY KEY REFERENCES archive_dispatch.approvals(image_job_id),
 consumed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE archive_dispatch.approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE archive_dispatch.approvals FORCE ROW LEVEL SECURITY;
ALTER TABLE archive_dispatch.consumptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE archive_dispatch.consumptions FORCE ROW LEVEL SECURITY;
-- No direct table grants/policies: only the fixed, bounded system functions below.
CREATE FUNCTION archive_dispatch.keep_record() RETURNS trigger LANGUAGE plpgsql
 SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Archive dispatch records are immutable'; END $$;
REVOKE ALL ON FUNCTION archive_dispatch.keep_record() FROM PUBLIC;
CREATE TRIGGER keep_approval BEFORE UPDATE OR DELETE ON archive_dispatch.approvals FOR EACH ROW EXECUTE FUNCTION archive_dispatch.keep_record();
CREATE TRIGGER keep_consumption BEFORE UPDATE OR DELETE ON archive_dispatch.consumptions FOR EACH ROW EXECUTE FUNCTION archive_dispatch.keep_record();

-- Serializes revocation/source changes against the consumption COMMIT. No remote
-- I/O is allowed while these locks are held. postgres owns this narrow helper;
-- application roles cannot execute it or bypass RLS themselves.
CREATE FUNCTION archive_dispatch.lock_input(p_actor uuid,p_job uuid,p_handler uuid,p_image uuid,p_sha text)
 RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM 1 FROM archive_source.bindings b
 JOIN archive_source.assets a ON (a.id,a.store_id)=(b.asset_id,b.store_id)
 JOIN public.ad_jobs j ON (j.id,j.store_id)=(b.job_id,b.store_id)
 JOIN public.stores s ON s.id=b.store_id
 JOIN public.store_memberships m ON (m.store_id,m.user_id)=(b.store_id,p_actor)
 WHERE b.job_id=p_job AND b.revision=1 AND b.actor_id=p_actor AND j.created_by=p_actor
 AND a.registered_by=p_actor AND b.handler_id=p_handler AND b.image_job_id=p_image
 AND b.submission_sha256=p_sha AND a.revoked_at IS NULL AND b.revoked_at IS NULL
 AND s.deleted_at IS NULL AND m.revoked_at IS NULL
 FOR SHARE OF b,a,j,s,m;
 IF NOT FOUND THEN RAISE EXCEPTION 'Archive dispatch input rejected'; END IF;
END $$;
REVOKE ALL ON FUNCTION archive_dispatch.lock_input(uuid,uuid,uuid,uuid,text) FROM PUBLIC;

CREATE FUNCTION archive_dispatch.approve(p_actor uuid,p_job uuid,p_handler uuid,p_image uuid,p_sha text,p_expires timestamptz)
 RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE saved archive_dispatch.approvals;
BEGIN
 PERFORM archive_dispatch.lock_input(p_actor,p_job,p_handler,p_image,p_sha);
 IF p_expires IS NULL OR p_expires<=clock_timestamp() THEN RAISE EXCEPTION 'Archive approval expired'; END IF;
 INSERT INTO archive_dispatch.approvals(image_job_id,job_id,actor_id,handler_id,submission_sha256,expires_at)
 VALUES(p_image,p_job,p_actor,p_handler,p_sha,p_expires) ON CONFLICT(image_job_id) DO NOTHING;
 SELECT * INTO STRICT saved FROM archive_dispatch.approvals WHERE image_job_id=p_image;
 IF (saved.job_id,saved.actor_id,saved.handler_id,saved.submission_sha256,saved.expires_at)
 IS DISTINCT FROM (p_job,p_actor,p_handler,p_sha,p_expires) THEN RAISE EXCEPTION 'Archive approval conflict'; END IF;
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION archive_dispatch.approve(uuid,uuid,uuid,uuid,text,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION archive_dispatch.approve(uuid,uuid,uuid,uuid,text,timestamptz) TO quokka_archive_approver;

CREATE FUNCTION archive_dispatch.consume(p_actor uuid,p_job uuid,p_handler uuid,p_image uuid,p_sha text)
 RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE saved archive_dispatch.approvals; won boolean;
BEGIN
 PERFORM archive_dispatch.lock_input(p_actor,p_job,p_handler,p_image,p_sha);
 SELECT * INTO STRICT saved FROM archive_dispatch.approvals WHERE image_job_id=p_image FOR UPDATE;
 IF (saved.job_id,saved.actor_id,saved.handler_id,saved.submission_sha256)
 IS DISTINCT FROM (p_job,p_actor,p_handler,p_sha) THEN RAISE EXCEPTION 'Archive approval conflict'; END IF;
 -- Previously consumed IDs remain lookup-only even after approval expiry.
 IF EXISTS(SELECT 1 FROM archive_dispatch.consumptions WHERE image_job_id=p_image) THEN RETURN false; END IF;
 IF saved.expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'Archive approval expired'; END IF;
 INSERT INTO archive_dispatch.consumptions(image_job_id) VALUES(p_image) ON CONFLICT DO NOTHING;
 won:=FOUND;
 RETURN won;
END $$;
REVOKE ALL ON FUNCTION archive_dispatch.consume(uuid,uuid,uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION archive_dispatch.consume(uuid,uuid,uuid,uuid,text) TO quokka_archive_dispatcher;
COMMIT;
