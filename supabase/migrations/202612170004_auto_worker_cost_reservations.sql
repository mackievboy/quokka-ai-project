-- Empty, disabled-by-default policy store. No real approval/budget is seeded.
-- Reservation ceilings are integer currency minor units, not reported spend.
BEGIN;
CREATE ROLE quokka_auto_cost_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_auto_cost_call NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_auto_cost_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_auto_cost_call TO quokka_auto_cost_login;
ALTER ROLE quokka_auto_cost_login SET default_transaction_read_only=on;
CREATE SCHEMA ad_auto_cost AUTHORIZATION quokka_auto_cost_owner;
REVOKE ALL ON SCHEMA ad_auto_cost FROM PUBLIC;
GRANT USAGE ON SCHEMA ad_auto_cost TO quokka_auto_cost_call;
GRANT USAGE ON SCHEMA public TO quokka_auto_cost_owner;

CREATE TABLE ad_auto_cost.policies (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL REFERENCES public.stores(id),
 approved boolean NOT NULL DEFAULT false,
 valid_from timestamptz NOT NULL,
 expires_at timestamptz NOT NULL,
 max_executions integer NOT NULL CHECK(max_executions>0),
 max_cost_minor bigint NOT NULL CHECK(max_cost_minor>0 AND max_cost_minor<=9007199254740991),
 per_execution_cost_minor bigint NOT NULL CHECK(per_execution_cost_minor>0 AND per_execution_cost_minor<=max_cost_minor),
 currency text NOT NULL CHECK(currency ~ '^[A-Z]{3}$'),
 budgets jsonb NOT NULL CHECK(jsonb_typeof(budgets)='object'),
 plan jsonb NOT NULL CHECK(jsonb_typeof(plan)='object'),
 CHECK(valid_from<expires_at)
);
CREATE TABLE ad_auto_cost.reservations (
 job_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision>0),
 store_id uuid NOT NULL,
 policy_id uuid NOT NULL REFERENCES ad_auto_cost.policies(id),
 reservation_key uuid NOT NULL UNIQUE,
 reservation_ref uuid NOT NULL UNIQUE,
 input_sha256 text NOT NULL CHECK(input_sha256 ~ '^[0-9a-f]{64}$'),
 cost_minor bigint NOT NULL CHECK(cost_minor>0),
 currency text NOT NULL CHECK(currency ~ '^[A-Z]{3}$'),
 release_requested boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(job_id,revision),
 FOREIGN KEY(job_id,store_id) REFERENCES public.ad_jobs(id,store_id)
);
CREATE INDEX auto_cost_reservations_policy ON ad_auto_cost.reservations(policy_id);
CREATE FUNCTION ad_auto_cost.protect_policy() RETURNS trigger
 LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF (to_jsonb(NEW)-'approved'-'expires_at') IS DISTINCT FROM (to_jsonb(OLD)-'approved'-'expires_at') THEN
   RAISE EXCEPTION 'IMMUTABLE_COST_POLICY'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION ad_auto_cost.protect_policy() FROM PUBLIC;
CREATE TRIGGER immutable_cost_policy BEFORE UPDATE ON ad_auto_cost.policies
 FOR EACH ROW EXECUTE FUNCTION ad_auto_cost.protect_policy();
CREATE FUNCTION ad_auto_cost.protect_reservation() RETURNS trigger
 LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'IMMUTABLE_COST_RESERVATION'; END IF;
 IF (to_jsonb(NEW)-'release_requested') IS DISTINCT FROM (to_jsonb(OLD)-'release_requested')
   OR (OLD.release_requested AND NOT NEW.release_requested) THEN
   RAISE EXCEPTION 'IMMUTABLE_COST_RESERVATION'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION ad_auto_cost.protect_reservation() FROM PUBLIC;
CREATE TRIGGER immutable_cost_reservation BEFORE UPDATE OR DELETE ON ad_auto_cost.reservations
 FOR EACH ROW EXECUTE FUNCTION ad_auto_cost.protect_reservation();
ALTER TABLE ad_auto_cost.policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_auto_cost.policies FORCE ROW LEVEL SECURITY;
ALTER TABLE ad_auto_cost.reservations ENABLE ROW LEVEL SECURITY;
ALTER TABLE ad_auto_cost.reservations FORCE ROW LEVEL SECURITY;
CREATE POLICY cost_policy_owner ON ad_auto_cost.policies TO quokka_auto_cost_owner USING(true) WITH CHECK(true);
CREATE POLICY cost_reservation_owner ON ad_auto_cost.reservations TO quokka_auto_cost_owner USING(true) WITH CHECK(true);
REVOKE ALL ON ALL TABLES IN SCHEMA ad_auto_cost FROM PUBLIC;
GRANT SELECT ON ad_auto_cost.policies,ad_auto_cost.reservations TO quokka_auto_cost_owner;
-- FOR UPDATE serializes total count + money checks for the whole policy.
GRANT UPDATE(id) ON ad_auto_cost.policies TO quokka_auto_cost_owner;
GRANT INSERT ON ad_auto_cost.reservations TO quokka_auto_cost_owner;
GRANT UPDATE(release_requested) ON ad_auto_cost.reservations TO quokka_auto_cost_owner;

CREATE FUNCTION ad_auto_cost.reserve(p_policy uuid,p_store uuid,p_job uuid,p_revision integer,
 p_key uuid,p_input_sha256 text,p_budgets jsonb,p_plan jsonb) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE p ad_auto_cost.policies%ROWTYPE; r ad_auto_cost.reservations%ROWTYPE;
 n bigint; amount numeric; replayed boolean;
BEGIN
 IF p_revision IS NULL OR p_revision<1 OR p_key IS NULL OR p_input_sha256 IS NULL
   OR p_input_sha256 !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'INVALID_COST_RESERVATION'; END IF;
 SELECT * INTO p FROM ad_auto_cost.policies WHERE id=p_policy FOR UPDATE;
 IF NOT FOUND OR NOT p.approved OR p.store_id IS DISTINCT FROM p_store
   OR clock_timestamp()<p.valid_from OR clock_timestamp()>=p.expires_at
   OR p.budgets IS DISTINCT FROM p_budgets OR p.plan IS DISTINCT FROM p_plan THEN RETURN NULL; END IF;
 -- Serialize the same job across policies as well. The PK is the final guard.
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job::text||':'||p_revision::text,0));
 SELECT * INTO r FROM ad_auto_cost.reservations WHERE job_id=p_job AND revision=p_revision;
 replayed:=FOUND;
 IF replayed THEN
   IF r.policy_id<>p.id OR r.store_id<>p_store OR r.reservation_key<>p_key
     OR r.input_sha256<>p_input_sha256 OR r.currency<>p.currency
     OR r.cost_minor<>p.per_execution_cost_minor THEN
     RAISE EXCEPTION 'COST_RESERVATION_CONFLICT'; END IF;
 END IF;
 SELECT count(*),COALESCE(sum(cost_minor),0) INTO n,amount
   FROM ad_auto_cost.reservations WHERE policy_id=p.id;
 IF clock_timestamp()>=p.expires_at THEN RETURN NULL; END IF;
 IF n>p.max_executions OR amount>p.max_cost_minor THEN RETURN NULL; END IF;
 IF NOT replayed THEN
   IF n>=p.max_executions OR amount+p.per_execution_cost_minor>p.max_cost_minor THEN RETURN NULL; END IF;
   INSERT INTO ad_auto_cost.reservations(job_id,revision,store_id,policy_id,reservation_key,
     reservation_ref,input_sha256,cost_minor,currency)
     VALUES(p_job,p_revision,p_store,p.id,p_key,p_key,p_input_sha256,p.per_execution_cost_minor,p.currency)
     RETURNING * INTO r;
   n:=n+1;
 END IF;
 RETURN jsonb_build_object('reservation_ref',r.reservation_ref,'replayed',replayed,
   'used_executions',n,'max_executions',p.max_executions,
   'valid_from',p.valid_from,'expires_at',p.expires_at);
END $$;
ALTER FUNCTION ad_auto_cost.reserve(uuid,uuid,uuid,integer,uuid,text,jsonb,jsonb) OWNER TO quokka_auto_cost_owner;
REVOKE ALL ON FUNCTION ad_auto_cost.reserve(uuid,uuid,uuid,integer,uuid,text,jsonb,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ad_auto_cost.reserve(uuid,uuid,uuid,integer,uuid,text,jsonb,jsonb) TO quokka_auto_cost_call;

-- Conservative release: record the request but retain count + money. A peer
-- may have enqueued after reading the same reservation, or COMMIT may be unknown.
-- No automatic expiry/refund/re-reservation can reopen paid execution capacity.
CREATE FUNCTION ad_auto_cost.request_release(p_policy uuid,p_job uuid,p_revision integer,p_ref uuid)
 RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE ad_auto_cost.reservations SET release_requested=true
 WHERE policy_id=p_policy AND job_id=p_job AND revision=p_revision AND reservation_ref=p_ref;
$$;
ALTER FUNCTION ad_auto_cost.request_release(uuid,uuid,integer,uuid) OWNER TO quokka_auto_cost_owner;
REVOKE ALL ON FUNCTION ad_auto_cost.request_release(uuid,uuid,integer,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ad_auto_cost.request_release(uuid,uuid,integer,uuid) TO quokka_auto_cost_call;
COMMIT;
