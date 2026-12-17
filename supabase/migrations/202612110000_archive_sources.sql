-- Internal Archive input candidate. Requires #66, not the execution worker.
-- No shared environment application is authorized by this file.
BEGIN;
CREATE ROLE quokka_archive_registrar NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_archive_registrar_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_archive_registrar TO quokka_archive_registrar_login;
CREATE ROLE quokka_archive_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_archive_reader_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_archive_reader TO quokka_archive_reader_login;
ALTER ROLE quokka_archive_reader_login SET default_transaction_read_only=on;
ALTER ROLE quokka_archive_registrar_login SET default_transaction_read_only=on;
CREATE SCHEMA archive_source AUTHORIZATION postgres;
REVOKE ALL ON SCHEMA archive_source FROM PUBLIC;
GRANT USAGE ON SCHEMA archive_source,public TO quokka_archive_reader,quokka_archive_registrar;

CREATE TABLE archive_source.assets (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL REFERENCES public.stores(id),
 registered_by uuid NOT NULL REFERENCES auth.users(id),
 blob_id uuid NOT NULL UNIQUE,
 sha256 text NOT NULL CHECK(sha256 ~ '^[0-9a-f]{64}$'),
 byte_length integer NOT NULL CHECK(byte_length BETWEEN 1 AND 10485760),
 width integer NOT NULL CHECK(width>0), height integer NOT NULL CHECK(height>0),
 release_id uuid NOT NULL,
 revoked_at timestamptz,
 UNIQUE(id,store_id), CHECK(width::bigint*height<=40000000)
);
CREATE TABLE archive_source.bindings (
 job_id uuid NOT NULL,
 store_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision=1),
 asset_id uuid NOT NULL,
 actor_id uuid NOT NULL REFERENCES auth.users(id),
 image_job_id uuid NOT NULL UNIQUE,
 image_revision integer NOT NULL CHECK(image_revision=1),
 engine_version text NOT NULL CHECK(engine_version ~ '^[A-Za-z0-9._-]{1,80}$'),
 engine_sha256 text NOT NULL CHECK(engine_sha256 ~ '^[0-9a-f]{64}$'),
 handler_id uuid NOT NULL REFERENCES auth.users(id),
 release_id uuid NOT NULL,
 request_sha256 text NOT NULL CHECK(request_sha256 ~ '^[0-9a-f]{64}$'),
 snapshot_sha256 text NOT NULL CHECK(snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 submission_sha256 text NOT NULL CHECK(submission_sha256 ~ '^[0-9a-f]{64}$'),
 fixture_job jsonb NOT NULL CHECK(jsonb_typeof(fixture_job)='object' AND octet_length(fixture_job::text)<=262144),
 fixture_facts jsonb NOT NULL CHECK(jsonb_typeof(fixture_facts)='object' AND octet_length(fixture_facts::text)<=32768),
 revoked_at timestamptz,
 PRIMARY KEY(job_id,revision),
 FOREIGN KEY(job_id,store_id) REFERENCES public.ad_jobs(id,store_id),
 FOREIGN KEY(asset_id,store_id) REFERENCES archive_source.assets(id,store_id)
);
ALTER TABLE archive_source.assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE archive_source.assets FORCE ROW LEVEL SECURITY;
ALTER TABLE archive_source.bindings ENABLE ROW LEVEL SECURITY;
ALTER TABLE archive_source.bindings FORCE ROW LEVEL SECURITY;

-- Existing policies and grants are unchanged for all existing roles.
GRANT SELECT(store_id,user_id,revoked_at) ON public.store_memberships TO quokka_archive_reader,quokka_archive_registrar;
GRANT SELECT(id,deleted_at) ON public.stores TO quokka_archive_reader,quokka_archive_registrar;
GRANT SELECT(id,store_id,created_by,input_snapshot) ON public.ad_jobs TO quokka_archive_reader,quokka_archive_registrar;
GRANT EXECUTE ON FUNCTION public.quokka_actor_id() TO quokka_archive_reader,quokka_archive_registrar;
CREATE POLICY archive_memberships ON public.store_memberships FOR SELECT TO quokka_archive_reader,quokka_archive_registrar
 USING(user_id=public.quokka_actor_id() AND revoked_at IS NULL);
CREATE POLICY archive_stores ON public.stores FOR SELECT TO quokka_archive_reader,quokka_archive_registrar
 USING(deleted_at IS NULL AND EXISTS(SELECT 1 FROM public.store_memberships m WHERE m.store_id=id AND m.user_id=public.quokka_actor_id() AND m.revoked_at IS NULL));
CREATE POLICY archive_jobs ON public.ad_jobs FOR SELECT TO quokka_archive_reader,quokka_archive_registrar
 USING(created_by=public.quokka_actor_id() AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=store_id AND s.deleted_at IS NULL));

GRANT SELECT(id,store_id,registered_by,blob_id,sha256,byte_length,width,height,release_id,revoked_at)
 ON archive_source.assets TO quokka_archive_reader,quokka_archive_registrar;
GRANT INSERT(id,store_id,registered_by,blob_id,sha256,byte_length,width,height,release_id,revoked_at)
 ON archive_source.assets TO quokka_archive_registrar;
GRANT SELECT(job_id,store_id,revision,asset_id,actor_id,image_job_id,image_revision,engine_version,engine_sha256,handler_id,release_id,request_sha256,snapshot_sha256,submission_sha256,fixture_job,fixture_facts,revoked_at)
 ON archive_source.bindings TO quokka_archive_reader,quokka_archive_registrar;
GRANT INSERT(job_id,store_id,revision,asset_id,actor_id,image_job_id,image_revision,engine_version,engine_sha256,handler_id,release_id,request_sha256,snapshot_sha256,submission_sha256,fixture_job,fixture_facts,revoked_at)
 ON archive_source.bindings TO quokka_archive_registrar;
GRANT UPDATE(revoked_at) ON archive_source.assets,archive_source.bindings TO quokka_archive_registrar;

CREATE POLICY archive_asset_read ON archive_source.assets FOR SELECT TO quokka_archive_reader,quokka_archive_registrar
 USING(registered_by=public.quokka_actor_id() AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=store_id AND s.deleted_at IS NULL));
CREATE POLICY archive_asset_insert ON archive_source.assets FOR INSERT TO quokka_archive_registrar
 WITH CHECK(revoked_at IS NULL AND registered_by=public.quokka_actor_id() AND EXISTS(SELECT 1 FROM public.stores s WHERE s.id=store_id AND s.deleted_at IS NULL));
CREATE POLICY archive_asset_revoke ON archive_source.assets FOR UPDATE TO quokka_archive_registrar
 USING(registered_by=public.quokka_actor_id()) WITH CHECK(registered_by=public.quokka_actor_id());
CREATE POLICY archive_binding_read ON archive_source.bindings FOR SELECT TO quokka_archive_reader,quokka_archive_registrar
 USING(actor_id=public.quokka_actor_id() AND EXISTS(SELECT 1 FROM public.ad_jobs j WHERE (j.id,j.store_id)=(archive_source.bindings.job_id,archive_source.bindings.store_id) AND j.created_by=archive_source.bindings.actor_id));
CREATE POLICY archive_binding_insert ON archive_source.bindings FOR INSERT TO quokka_archive_registrar
 WITH CHECK(revoked_at IS NULL AND actor_id=public.quokka_actor_id()
 AND EXISTS(SELECT 1 FROM public.ad_jobs j WHERE (j.id,j.store_id)=(archive_source.bindings.job_id,archive_source.bindings.store_id) AND j.created_by=archive_source.bindings.actor_id)
 AND EXISTS(SELECT 1 FROM archive_source.assets a WHERE (a.id,a.store_id)=(archive_source.bindings.asset_id,archive_source.bindings.store_id)
 AND a.registered_by=archive_source.bindings.actor_id AND a.release_id=archive_source.bindings.release_id AND a.revoked_at IS NULL));
CREATE POLICY archive_binding_revoke ON archive_source.bindings FOR UPDATE TO quokka_archive_registrar
 USING(actor_id=public.quokka_actor_id()) WITH CHECK(actor_id=public.quokka_actor_id());

-- Only new tables receive immutable/tombstone guards; no business-table trigger.
CREATE FUNCTION archive_source.keep_input() RETURNS trigger LANGUAGE plpgsql
 SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Archive provenance is retained'; END IF;
 IF (to_jsonb(NEW)-'revoked_at') IS DISTINCT FROM (to_jsonb(OLD)-'revoked_at')
 OR OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL THEN
   RAISE EXCEPTION 'Archive input is immutable';
 END IF;
 NEW.revoked_at:=CURRENT_TIMESTAMP;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION archive_source.keep_input() FROM PUBLIC;
CREATE TRIGGER keep_asset BEFORE UPDATE OR DELETE ON archive_source.assets FOR EACH ROW EXECUTE FUNCTION archive_source.keep_input();
CREATE TRIGGER keep_binding BEFORE UPDATE OR DELETE ON archive_source.bindings FOR EACH ROW EXECUTE FUNCTION archive_source.keep_input();
COMMIT;
