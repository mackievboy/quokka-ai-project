-- REVIEW CANDIDATE, NOT APPLIED. See ../policies/owner-registration-deduplication.md before execution.
-- Requires 202612020001_public_read_candidate.sql, 202612080001_owner_ad_jobs.sql, and Supabase auth.users(id).
-- Do not apply to shared/production DB without explicit team approval and Infra key/role setup.
BEGIN;

-- Dedicated least-privilege roles (no service_role, no BYPASSRLS, read-only by default).
CREATE ROLE quokka_verification_api NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_verification_api_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_verification_api TO quokka_verification_api_login;
ALTER ROLE quokka_verification_api_login SET default_transaction_read_only = on;

CREATE ROLE quokka_owner_registration_api NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_owner_registration_api_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_owner_registration_api TO quokka_owner_registration_api_login;
ALTER ROLE quokka_owner_registration_api_login SET default_transaction_read_only = on;

CREATE ROLE quokka_owner_reviewer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_owner_reviewer_login LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_owner_reviewer TO quokka_owner_reviewer_login;
ALTER ROLE quokka_owner_reviewer_login SET default_transaction_read_only = on;

GRANT USAGE ON SCHEMA public TO quokka_verification_api, quokka_owner_registration_api, quokka_owner_reviewer;
GRANT EXECUTE ON FUNCTION public.quokka_actor_id() TO quokka_verification_api, quokka_owner_registration_api, quokka_owner_reviewer;

-- 1. Businesses: one canonical record per normalized 10-digit business number.
CREATE TABLE public.businesses (
    id uuid PRIMARY KEY,
    business_number_ciphertext bytea NOT NULL CHECK (octet_length(business_number_ciphertext) BETWEEN 38 AND 256),
    enc_key_version varchar(32) NOT NULL CHECK (enc_key_version ~ '^[A-Za-z0-9._-]{1,32}$'),
    masked_business_number varchar(16) NOT NULL CHECK (masked_business_number ~ '^[0-9]{3}-\*\*-[0-9]{5}$'),
    verified_state text NOT NULL CHECK (verified_state IN ('active', 'suspended', 'closed')),
    verified_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. Versioned HMAC lookup digests supporting dual-write zero-duplicate key rotation.
CREATE TABLE public.business_number_hmacs (
    hmac_key_version varchar(32) NOT NULL CHECK (hmac_key_version ~ '^[A-Za-z0-9._-]{1,32}$'),
    hmac_digest bytea NOT NULL CHECK (octet_length(hmac_digest) = 32),
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (hmac_key_version, hmac_digest),
    UNIQUE (business_id, hmac_key_version)
);
CREATE INDEX business_number_hmacs_business ON public.business_number_hmacs(business_id);

-- 3. Server-side NTS verification proofs tied to actor, purpose, expiration, and one-time consumption.
-- Never stores representative_name, opening_date, raw NTS response, or plaintext verification_ref.
CREATE TABLE public.business_verification_proofs (
    id uuid PRIMARY KEY,
    ref_hash bytea NOT NULL UNIQUE CHECK (octet_length(ref_hash) = 32),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    purpose text NOT NULL DEFAULT 'owner_registration' CHECK (purpose IN ('owner_registration')),
    idempotency_key varchar(128) CHECK (idempotency_key IS NULL OR idempotency_key ~ '^[A-Za-z0-9._:-]{16,128}$'),
    request_hash text CHECK (request_hash IS NULL OR request_hash ~ '^[0-9a-f]{64}$'),
    business_number_ciphertext bytea NOT NULL CHECK (octet_length(business_number_ciphertext) BETWEEN 38 AND 256),
    enc_key_version varchar(32) NOT NULL CHECK (enc_key_version ~ '^[A-Za-z0-9._-]{1,32}$'),
    business_number_hmac bytea NOT NULL CHECK (octet_length(business_number_hmac) = 32),
    hmac_key_version varchar(32) NOT NULL CHECK (hmac_key_version ~ '^[A-Za-z0-9._-]{1,32}$'),
    secondary_business_number_hmac bytea CHECK (secondary_business_number_hmac IS NULL OR octet_length(secondary_business_number_hmac) = 32),
    secondary_hmac_key_version varchar(32) CHECK (secondary_hmac_key_version IS NULL OR secondary_hmac_key_version ~ '^[A-Za-z0-9._-]{1,32}$'),
    masked_business_number varchar(16) NOT NULL CHECK (masked_business_number ~ '^[0-9]{3}-\*\*-[0-9]{5}$'),
    verified_state text NOT NULL CHECK (verified_state IN ('active', 'suspended', 'closed')),
    verified_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    consumed_by_application_id uuid,
    CHECK (expires_at > verified_at),
    CHECK ((secondary_business_number_hmac IS NULL) = (secondary_hmac_key_version IS NULL)),
    CHECK ((consumed_at IS NULL) = (consumed_by_application_id IS NULL))
);
CREATE UNIQUE INDEX verification_proofs_user_idempotency
    ON public.business_verification_proofs(user_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX verification_proofs_user_expires
    ON public.business_verification_proofs(user_id, expires_at DESC);

-- 4. One business -> many stores relationship (allows legitimate multi-foodtruck operation).
CREATE TABLE public.business_stores (
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE RESTRICT,
    store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
    linked_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    unlinked_at timestamptz,
    PRIMARY KEY (business_id, store_id),
    CHECK (unlinked_at IS NULL OR unlinked_at >= linked_at)
);
CREATE UNIQUE INDEX business_stores_active_store
    ON public.business_stores(store_id)
    WHERE unlinked_at IS NULL;

-- 5. Business-level user relationship (separate from per-store store_memberships).
CREATE TABLE public.business_memberships (
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE RESTRICT,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    role text NOT NULL DEFAULT 'owner' CHECK (role IN ('owner', 'manager')),
    granted_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at timestamptz,
    PRIMARY KEY (business_id, user_id),
    CHECK (revoked_at IS NULL OR revoked_at >= granted_at)
);
CREATE INDEX business_memberships_user ON public.business_memberships(user_id, business_id)
    WHERE revoked_at IS NULL;

-- 6. Owner registration applications (applicant-scoped via RLS, atomic proof consumption).
CREATE TABLE public.owner_applications (
    id uuid PRIMARY KEY,
    applicant_user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    verification_proof_id uuid NOT NULL UNIQUE REFERENCES public.business_verification_proofs(id) ON DELETE RESTRICT,
    idempotency_key varchar(128) NOT NULL CHECK (idempotency_key ~ '^[A-Za-z0-9._:-]{16,128}$'),
    request_hash text NOT NULL CHECK (request_hash ~ '^[0-9a-f]{64}$'),
    application_type text NOT NULL CHECK (application_type IN ('new_business_store', 'additional_store', 'existing_store_access')),
    -- Intentionally no FK to public.stores at submission time to prevent a store-UUID existence oracle.
    -- Reviewer validates store existence, non-deletion, and business_stores ownership atomically on approval.
    target_store_id uuid,
    business_id uuid REFERENCES public.businesses(id) ON DELETE RESTRICT,
    duplicate_business_detected boolean NOT NULL DEFAULT false,
    requested_store_name varchar(100) NOT NULL CHECK (length(btrim(requested_store_name)) > 0),
    requested_category_code varchar(64) NOT NULL REFERENCES public.store_categories(code) ON DELETE RESTRICT,
    requested_operating_area varchar(200) NOT NULL CHECK (length(btrim(requested_operating_area)) > 0),
    requested_description varchar(50) CHECK (requested_description IS NULL OR length(btrim(requested_description)) > 0),
    masked_business_number varchar(16) NOT NULL CHECK (masked_business_number ~ '^[0-9]{3}-\*\*-[0-9]{5}$'),
    status text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted', 'under_review', 'approved', 'rejected', 'withdrawn')),
    version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
    safe_reason_code varchar(64) CHECK (safe_reason_code IS NULL OR safe_reason_code ~ '^[A-Z0-9_]{1,64}$'),
    approved_store_id uuid REFERENCES public.stores(id) ON DELETE RESTRICT,
    reviewed_by uuid REFERENCES auth.users(id) ON DELETE RESTRICT,
    reviewed_at timestamptz,
    review_idempotency_key varchar(128) CHECK (review_idempotency_key IS NULL OR review_idempotency_key ~ '^[A-Za-z0-9._:-]{16,128}$'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (applicant_user_id, idempotency_key),
    CHECK ((application_type = 'existing_store_access' AND target_store_id IS NOT NULL)
           OR (application_type <> 'existing_store_access' AND target_store_id IS NULL))
);
CREATE INDEX owner_applications_applicant ON public.owner_applications(applicant_user_id, created_at DESC, id DESC);
CREATE INDEX owner_applications_status ON public.owner_applications(status, created_at ASC, id ASC);

-- 7. Append-only application & review audit events (zero PII/BN/HMAC/verification_ref).
CREATE TABLE public.owner_application_events (
    application_id uuid NOT NULL REFERENCES public.owner_applications(id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version >= 0),
    previous_status text CHECK (previous_status IS NULL OR previous_status IN ('submitted', 'under_review', 'approved', 'rejected', 'withdrawn')),
    status text NOT NULL CHECK (status IN ('submitted', 'under_review', 'approved', 'rejected', 'withdrawn')),
    actor_type text NOT NULL CHECK (actor_type IN ('applicant', 'reviewer', 'system')),
    actor_id uuid REFERENCES auth.users(id) ON DELETE RESTRICT,
    action text NOT NULL CHECK (action IN ('submitted', 'review_started', 'approved', 'rejected', 'withdrawn', 'membership_revoked')),
    safe_reason_code varchar(64) CHECK (safe_reason_code IS NULL OR safe_reason_code ~ '^[A-Z0-9_]{1,64}$'),
    request_id varchar(128) CHECK (request_id IS NULL OR request_id ~ '^[A-Za-z0-9._:-]{1,128}$'),
    happened_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (application_id, version)
);

-- A store membership can predate owner applications. Keep its audit independent of them.
CREATE TABLE public.owner_store_membership_revocations (
    store_id uuid NOT NULL,
    user_id uuid NOT NULL,
    reviewer_id uuid NOT NULL,
    revoked_at timestamptz NOT NULL,
    safe_reason_code varchar(64) NOT NULL CHECK (safe_reason_code ~ '^[A-Z0-9_]{1,64}$'),
    request_id varchar(128) CHECK (request_id IS NULL OR request_id ~ '^[A-Za-z0-9._:-]{1,128}$'),
    PRIMARY KEY (store_id, user_id, revoked_at)
);

-- Strict revoke & FORCE RLS on all new tables.
REVOKE ALL ON public.businesses, public.business_number_hmacs, public.business_verification_proofs,
    public.business_stores, public.business_memberships, public.owner_applications, public.owner_application_events,
    public.owner_store_membership_revocations
    FROM PUBLIC, anon, authenticated, service_role, quokka_public_read, quokka_owner_api, quokka_ad_job_worker;

ALTER TABLE public.businesses ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.businesses FORCE ROW LEVEL SECURITY;
ALTER TABLE public.business_number_hmacs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_number_hmacs FORCE ROW LEVEL SECURITY;
ALTER TABLE public.business_verification_proofs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_verification_proofs FORCE ROW LEVEL SECURITY;
ALTER TABLE public.business_stores ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_stores FORCE ROW LEVEL SECURITY;
ALTER TABLE public.business_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_memberships FORCE ROW LEVEL SECURITY;
ALTER TABLE public.owner_applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.owner_applications FORCE ROW LEVEL SECURITY;
ALTER TABLE public.owner_application_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.owner_application_events FORCE ROW LEVEL SECURITY;
ALTER TABLE public.owner_store_membership_revocations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.owner_store_membership_revocations FORCE ROW LEVEL SECURITY;

-- RLS Policies: Verification runtime (actor-scoped proofs only).
CREATE POLICY verification_proofs_insert ON public.business_verification_proofs
    FOR INSERT TO quokka_verification_api
    WITH CHECK (user_id = public.quokka_actor_id() AND consumed_at IS NULL AND consumed_by_application_id IS NULL);
CREATE POLICY verification_proofs_select ON public.business_verification_proofs
    FOR SELECT TO quokka_verification_api
    USING (user_id = public.quokka_actor_id());

-- RLS Policies: Registration API runtime (applicant-scoped only; ZERO access to businesses, HMACs, ciphertext, or store_memberships).
CREATE POLICY registration_proofs_select ON public.business_verification_proofs
    FOR SELECT TO quokka_owner_registration_api
    USING (user_id = public.quokka_actor_id());
CREATE POLICY registration_proofs_consume ON public.business_verification_proofs
    FOR UPDATE TO quokka_owner_registration_api
    USING (user_id = public.quokka_actor_id() AND consumed_at IS NULL)
    WITH CHECK (user_id = public.quokka_actor_id() AND consumed_at IS NOT NULL AND consumed_by_application_id IS NOT NULL);
CREATE POLICY registration_applications_select ON public.owner_applications
    FOR SELECT TO quokka_owner_registration_api
    USING (applicant_user_id = public.quokka_actor_id());
CREATE POLICY registration_applications_insert ON public.owner_applications
    FOR INSERT TO quokka_owner_registration_api
    WITH CHECK (
        applicant_user_id = public.quokka_actor_id()
        AND business_id IS NULL
        AND duplicate_business_detected = false
        AND approved_store_id IS NULL
        AND reviewed_by IS NULL
    );
CREATE POLICY registration_events_select ON public.owner_application_events
    FOR SELECT TO quokka_owner_registration_api
    USING (EXISTS (
        SELECT 1 FROM public.owner_applications a
        WHERE a.id = owner_application_events.application_id
          AND a.applicant_user_id = public.quokka_actor_id()
    ));
CREATE POLICY registration_events_insert ON public.owner_application_events
    FOR INSERT TO quokka_owner_registration_api
    WITH CHECK (
        actor_type = 'applicant'
        AND actor_id = public.quokka_actor_id()
        AND action = 'submitted'
        AND EXISTS (
            SELECT 1 FROM public.owner_applications a
            WHERE a.id = owner_application_events.application_id
              AND a.applicant_user_id = public.quokka_actor_id()
        )
    );
CREATE POLICY registration_categories_select ON public.store_categories
    FOR SELECT TO quokka_owner_registration_api USING (is_active);

-- RLS Policies: Dedicated reviewer role (explicitly isolated; no BYPASSRLS; cannot publish stores).
CREATE POLICY reviewer_businesses_select ON public.businesses
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_businesses_insert ON public.businesses
    FOR INSERT TO quokka_owner_reviewer WITH CHECK (true);
CREATE POLICY reviewer_businesses_update ON public.businesses
    FOR UPDATE TO quokka_owner_reviewer USING (true) WITH CHECK (true);
CREATE POLICY reviewer_hmacs_select ON public.business_number_hmacs
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_hmacs_insert ON public.business_number_hmacs
    FOR INSERT TO quokka_owner_reviewer WITH CHECK (true);
CREATE POLICY reviewer_proofs_select ON public.business_verification_proofs
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_business_stores_select ON public.business_stores
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_business_stores_insert ON public.business_stores
    FOR INSERT TO quokka_owner_reviewer WITH CHECK (unlinked_at IS NULL);
CREATE POLICY reviewer_business_memberships_select ON public.business_memberships
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_business_memberships_insert ON public.business_memberships
    FOR INSERT TO quokka_owner_reviewer
    WITH CHECK (
        revoked_at IS NULL
        AND user_id <> public.quokka_actor_id()
        AND EXISTS (
            SELECT 1 FROM public.owner_applications a
            WHERE a.applicant_user_id = business_memberships.user_id
              AND a.business_id = business_memberships.business_id
              AND a.status = 'approved'
              AND a.reviewed_by = public.quokka_actor_id()
              AND a.reviewed_by <> a.applicant_user_id
        )
    );
CREATE POLICY reviewer_business_memberships_update ON public.business_memberships
    FOR UPDATE TO quokka_owner_reviewer
    USING (revoked_at IS NULL)
    WITH CHECK (revoked_at IS NOT NULL);
CREATE POLICY reviewer_applications_select ON public.owner_applications
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_applications_update ON public.owner_applications
    FOR UPDATE TO quokka_owner_reviewer
    USING (true)
    WITH CHECK (
        (status = 'under_review' AND reviewed_by IS NULL)
        OR (
            status IN ('approved', 'rejected')
            AND reviewed_by = public.quokka_actor_id()
            AND reviewed_by <> applicant_user_id
        )
    );
CREATE POLICY reviewer_events_select ON public.owner_application_events
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_events_insert ON public.owner_application_events
    FOR INSERT TO quokka_owner_reviewer
    WITH CHECK (actor_type = 'reviewer' AND actor_id = public.quokka_actor_id());
CREATE POLICY reviewer_stores_select ON public.stores
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_stores_insert ON public.stores
    FOR INSERT TO quokka_owner_reviewer WITH CHECK (is_public = false AND is_public_eligible = false);
CREATE POLICY reviewer_categories_select ON public.store_categories
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_store_memberships_select ON public.store_memberships
    FOR SELECT TO quokka_owner_reviewer USING (true);
CREATE POLICY reviewer_store_memberships_insert ON public.store_memberships
    FOR INSERT TO quokka_owner_reviewer
    WITH CHECK (
        revoked_at IS NULL
        AND user_id <> public.quokka_actor_id()
        AND EXISTS (
            SELECT 1 FROM public.owner_applications a
            WHERE a.applicant_user_id = store_memberships.user_id
              AND a.approved_store_id = store_memberships.store_id
              AND a.status = 'approved'
              AND a.reviewed_by = public.quokka_actor_id()
              AND a.reviewed_by <> a.applicant_user_id
        )
    );
CREATE POLICY reviewer_store_memberships_update ON public.store_memberships
    FOR UPDATE TO quokka_owner_reviewer
    USING (revoked_at IS NULL)
    WITH CHECK (revoked_at IS NOT NULL);
CREATE POLICY reviewer_store_membership_revocations_insert ON public.owner_store_membership_revocations
    FOR INSERT TO quokka_owner_reviewer
    WITH CHECK (
        reviewer_id = public.quokka_actor_id()
        AND EXISTS (
            SELECT 1 FROM public.store_memberships m
            WHERE m.store_id = owner_store_membership_revocations.store_id
              AND m.user_id = owner_store_membership_revocations.user_id
              AND m.revoked_at = owner_store_membership_revocations.revoked_at
        )
    );

-- Explicit standalone column-level least-privilege grants (never combine privilege types with one column list).
GRANT INSERT (id, ref_hash, user_id, purpose, idempotency_key, request_hash,
              business_number_ciphertext, enc_key_version, business_number_hmac, hmac_key_version,
              secondary_business_number_hmac, secondary_hmac_key_version, masked_business_number,
              verified_state, verified_at, expires_at)
    ON public.business_verification_proofs TO quokka_verification_api;
GRANT SELECT (id, user_id, purpose, idempotency_key, request_hash, verified_state, verified_at, expires_at, consumed_at)
    ON public.business_verification_proofs TO quokka_verification_api;

-- Registration API CANNOT read business_number_ciphertext, business_number_hmac, businesses, or business_number_hmacs!
GRANT SELECT (id, ref_hash, user_id, purpose, masked_business_number, verified_state, verified_at, expires_at,
              consumed_at, consumed_by_application_id, hmac_key_version, secondary_hmac_key_version)
    ON public.business_verification_proofs TO quokka_owner_registration_api;
GRANT UPDATE (consumed_at, consumed_by_application_id)
    ON public.business_verification_proofs TO quokka_owner_registration_api;
GRANT SELECT (code, name, is_active) ON public.store_categories TO quokka_owner_registration_api;
GRANT SELECT (id, applicant_user_id, verification_proof_id, idempotency_key, request_hash, application_type,
              target_store_id, requested_store_name, requested_category_code, requested_operating_area,
              requested_description, masked_business_number, status, version, safe_reason_code,
              approved_store_id, created_at, updated_at)
    ON public.owner_applications TO quokka_owner_registration_api;
GRANT INSERT (id, applicant_user_id, verification_proof_id, idempotency_key, request_hash, application_type,
              target_store_id, requested_store_name, requested_category_code, requested_operating_area,
              requested_description, masked_business_number)
    ON public.owner_applications TO quokka_owner_registration_api;
GRANT SELECT (application_id, version, previous_status, status, actor_type, action, safe_reason_code, happened_at)
    ON public.owner_application_events TO quokka_owner_registration_api;
GRANT INSERT (application_id, version, previous_status, status, actor_type, actor_id, action, safe_reason_code, request_id)
    ON public.owner_application_events TO quokka_owner_registration_api;

-- Reviewer grants (strictly separated SELECT/INSERT/UPDATE column grants; no DELETE; cannot publish stores).
GRANT SELECT (id, business_number_ciphertext, enc_key_version, masked_business_number, verified_state, verified_at, created_at, updated_at)
    ON public.businesses TO quokka_owner_reviewer;
GRANT INSERT (id, business_number_ciphertext, enc_key_version, masked_business_number, verified_state, verified_at)
    ON public.businesses TO quokka_owner_reviewer;
GRANT UPDATE (verified_state, verified_at, updated_at)
    ON public.businesses TO quokka_owner_reviewer;
GRANT SELECT (hmac_key_version, hmac_digest, business_id, created_at)
    ON public.business_number_hmacs TO quokka_owner_reviewer;
GRANT INSERT (hmac_key_version, hmac_digest, business_id)
    ON public.business_number_hmacs TO quokka_owner_reviewer;
GRANT SELECT (id, user_id, purpose, business_number_ciphertext, enc_key_version,
              business_number_hmac, hmac_key_version, secondary_business_number_hmac, secondary_hmac_key_version,
              masked_business_number, verified_state, verified_at, expires_at, consumed_at, consumed_by_application_id)
    ON public.business_verification_proofs TO quokka_owner_reviewer;
GRANT SELECT (business_id, store_id, linked_at, unlinked_at)
    ON public.business_stores TO quokka_owner_reviewer;
GRANT INSERT (business_id, store_id)
    ON public.business_stores TO quokka_owner_reviewer;
GRANT SELECT (business_id, user_id, role, granted_at, revoked_at)
    ON public.business_memberships TO quokka_owner_reviewer;
GRANT INSERT (business_id, user_id, role)
    ON public.business_memberships TO quokka_owner_reviewer;
GRANT UPDATE (revoked_at)
    ON public.business_memberships TO quokka_owner_reviewer;
GRANT SELECT (id, name, category_code, is_public, is_public_eligible, deleted_at)
    ON public.stores TO quokka_owner_reviewer;
GRANT INSERT (id, name, description, category_code, is_public, is_public_eligible)
    ON public.stores TO quokka_owner_reviewer;
GRANT SELECT (code, is_active)
    ON public.store_categories TO quokka_owner_reviewer;
GRANT SELECT (store_id, user_id, granted_at, revoked_at)
    ON public.store_memberships TO quokka_owner_reviewer;
GRANT INSERT (store_id, user_id)
    ON public.store_memberships TO quokka_owner_reviewer;
GRANT UPDATE (revoked_at)
    ON public.store_memberships TO quokka_owner_reviewer;
GRANT INSERT (store_id, user_id, reviewer_id, revoked_at, safe_reason_code, request_id)
    ON public.owner_store_membership_revocations TO quokka_owner_reviewer;
GRANT SELECT (id, applicant_user_id, verification_proof_id, idempotency_key, request_hash, application_type,
              target_store_id, business_id, duplicate_business_detected, requested_store_name, requested_category_code,
              requested_operating_area, requested_description, masked_business_number, status, version, safe_reason_code,
              approved_store_id, reviewed_by, reviewed_at, review_idempotency_key, created_at, updated_at)
    ON public.owner_applications TO quokka_owner_reviewer;
GRANT UPDATE (status, version, business_id, duplicate_business_detected, safe_reason_code, approved_store_id,
              reviewed_by, reviewed_at, review_idempotency_key, updated_at)
    ON public.owner_applications TO quokka_owner_reviewer;
GRANT SELECT (application_id, version, previous_status, status, actor_type, actor_id, action, safe_reason_code, request_id, happened_at)
    ON public.owner_application_events TO quokka_owner_reviewer;
GRANT INSERT (application_id, version, previous_status, status, actor_type, actor_id, action, safe_reason_code, request_id)
    ON public.owner_application_events TO quokka_owner_reviewer;

-- Immutability, anti-self-approval, audit-presence, and append-only triggers (all SECURITY INVOKER + fixed search_path).
CREATE FUNCTION public.quokka_guard_verification_proof() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Verification proof records cannot be deleted directly';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF (NEW.id, NEW.ref_hash, NEW.user_id, NEW.purpose, NEW.business_number_ciphertext, NEW.enc_key_version,
            NEW.business_number_hmac, NEW.hmac_key_version, NEW.verified_state, NEW.verified_at, NEW.expires_at)
           IS DISTINCT FROM
           (OLD.id, OLD.ref_hash, OLD.user_id, OLD.purpose, OLD.business_number_ciphertext, OLD.enc_key_version,
            OLD.business_number_hmac, OLD.hmac_key_version, OLD.verified_state, OLD.verified_at, OLD.expires_at) THEN
            RAISE EXCEPTION 'Verification proof attributes are immutable';
        END IF;
        -- Permit one-time offline HMAC key-rotation backfill of secondary_* on unreviewed proofs
        -- without altering consumption state.
        IF OLD.secondary_business_number_hmac IS NULL
           AND NEW.secondary_business_number_hmac IS NOT NULL
           AND NEW.secondary_hmac_key_version IS NOT NULL
           AND NEW.secondary_hmac_key_version <> OLD.hmac_key_version
           AND (NEW.consumed_at, NEW.consumed_by_application_id)
               IS NOT DISTINCT FROM
               (OLD.consumed_at, OLD.consumed_by_application_id) THEN
            RETURN NEW;
        END IF;
        IF OLD.consumed_at IS NOT NULL THEN
            RAISE EXCEPTION 'Verification proof was already consumed';
        END IF;
        IF (NEW.secondary_business_number_hmac, NEW.secondary_hmac_key_version)
           IS DISTINCT FROM
           (OLD.secondary_business_number_hmac, OLD.secondary_hmac_key_version) THEN
            RAISE EXCEPTION 'Secondary HMAC cannot be altered during consumption';
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION public.quokka_guard_owner_application() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Owner application history must be retained';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'submitted' OR NEW.version <> 0 THEN
            RAISE EXCEPTION 'Invalid initial application state';
        END IF;
        NEW.created_at := CURRENT_TIMESTAMP;
        NEW.updated_at := CURRENT_TIMESTAMP;
        RETURN NEW;
    END IF;
    IF (NEW.id, NEW.applicant_user_id, NEW.verification_proof_id, NEW.idempotency_key, NEW.request_hash,
        NEW.application_type, NEW.target_store_id, NEW.requested_store_name, NEW.requested_category_code,
        NEW.requested_operating_area, NEW.requested_description, NEW.masked_business_number, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.applicant_user_id, OLD.verification_proof_id, OLD.idempotency_key, OLD.request_hash,
        OLD.application_type, OLD.target_store_id, OLD.requested_store_name, OLD.requested_category_code,
        OLD.requested_operating_area, OLD.requested_description, OLD.masked_business_number, OLD.created_at)
       OR NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'Immutable application field or invalid version';
    END IF;
    IF NOT (
        (OLD.status = 'submitted' AND NEW.status IN ('under_review', 'approved', 'rejected', 'withdrawn'))
        OR (OLD.status = 'under_review' AND NEW.status IN ('approved', 'rejected', 'withdrawn'))
    ) THEN
        RAISE EXCEPTION 'Invalid application status transition';
    END IF;
    IF NEW.status IN ('approved', 'rejected') THEN
        IF NEW.reviewed_by IS NULL OR NEW.reviewed_by = OLD.applicant_user_id OR NEW.reviewed_at IS NULL THEN
            RAISE EXCEPTION 'Distinct reviewer and timestamp are required for decision';
        END IF;
    END IF;
    IF NEW.status = 'approved' AND (NEW.business_id IS NULL OR NEW.approved_store_id IS NULL) THEN
        RAISE EXCEPTION 'Approved application requires business and store links';
    END IF;
    IF NEW.status = 'approved' THEN
        IF NOT EXISTS (
            SELECT 1
            FROM public.business_verification_proofs p
            JOIN public.business_number_hmacs h
              ON h.business_id = NEW.business_id
             AND (
                 (h.hmac_key_version = p.hmac_key_version AND h.hmac_digest = p.business_number_hmac)
                 OR (
                     p.secondary_hmac_key_version IS NOT NULL
                     AND p.secondary_business_number_hmac IS NOT NULL
                     AND h.hmac_key_version = p.secondary_hmac_key_version
                     AND h.hmac_digest = p.secondary_business_number_hmac
                 )
             )
            WHERE p.id = OLD.verification_proof_id
              AND p.user_id = OLD.applicant_user_id
              AND p.verified_state = 'active'
        ) THEN
            RAISE EXCEPTION 'Approved business must match application verification proof HMAC';
        END IF;
        IF NOT EXISTS (
            SELECT 1
            FROM public.business_stores bs
            JOIN public.stores s ON s.id = bs.store_id
            WHERE bs.business_id = NEW.business_id
              AND bs.store_id = NEW.approved_store_id
              AND bs.unlinked_at IS NULL
              AND s.deleted_at IS NULL
        ) THEN
            RAISE EXCEPTION 'Approved store must be actively linked to approved business';
        END IF;
        IF OLD.application_type = 'existing_store_access'
           AND NEW.approved_store_id IS DISTINCT FROM OLD.target_store_id THEN
            RAISE EXCEPTION 'Existing-store approval must match requested target_store_id';
        END IF;
    END IF;
    IF NEW.status = 'rejected' AND NEW.approved_store_id IS NOT NULL THEN
        RAISE EXCEPTION 'Rejected application cannot link an approved store';
    END IF;
    NEW.updated_at := CURRENT_TIMESTAMP;
    RETURN NEW;
END $$;

CREATE FUNCTION public.quokka_require_owner_application_audit() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    IF NEW.status IN ('approved', 'rejected') THEN
        IF NOT EXISTS (
            SELECT 1 FROM public.owner_application_events e
            WHERE e.application_id = NEW.id
              AND e.version = NEW.version
              AND e.status = NEW.status
              AND e.action = NEW.status
              AND e.actor_type = 'reviewer'
              AND e.actor_id = NEW.reviewed_by
        ) THEN
            RAISE EXCEPTION 'Application decision requires matching audit event in same transaction';
        END IF;
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION public.quokka_keep_owner_application_event() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    RAISE EXCEPTION 'Owner application events are append only';
END $$;

REVOKE ALL ON FUNCTION public.quokka_guard_verification_proof(),
    public.quokka_guard_owner_application(),
    public.quokka_require_owner_application_audit(),
    public.quokka_keep_owner_application_event()
    FROM PUBLIC, anon, authenticated, service_role,
         quokka_verification_api, quokka_owner_registration_api, quokka_owner_reviewer;

CREATE TRIGGER guard_verification_proof
    BEFORE UPDATE OR DELETE ON public.business_verification_proofs
    FOR EACH ROW EXECUTE FUNCTION public.quokka_guard_verification_proof();
CREATE TRIGGER guard_owner_application
    BEFORE INSERT OR UPDATE OR DELETE ON public.owner_applications
    FOR EACH ROW EXECUTE FUNCTION public.quokka_guard_owner_application();
CREATE CONSTRAINT TRIGGER require_owner_application_audit_event
    AFTER UPDATE ON public.owner_applications
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION public.quokka_require_owner_application_audit();
CREATE TRIGGER keep_owner_application_event
    BEFORE UPDATE OR DELETE ON public.owner_application_events
    FOR EACH ROW EXECUTE FUNCTION public.quokka_keep_owner_application_event();

COMMIT;
