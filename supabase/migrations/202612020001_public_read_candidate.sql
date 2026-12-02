-- REVIEW CANDIDATE, NOT APPLIED. See ../policies/public-read.md before execution.
-- No passwords, Auth users, automatic application, or API activation.
BEGIN;

-- Fail instead of adopting an existing role/table with unknown grants.
CREATE ROLE quokka_public_read NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE quokka_public_reader LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB
    NOCREATEROLE INHERIT NOREPLICATION NOBYPASSRLS;
GRANT quokka_public_read TO quokka_public_reader;
ALTER ROLE quokka_public_reader SET default_transaction_read_only = on;
GRANT USAGE ON SCHEMA public TO quokka_public_read;

CREATE TABLE public.store_categories (
    code varchar(64) PRIMARY KEY CHECK (code ~ '^[a-z0-9][a-z0-9_-]*$'),
    name varchar(100) NOT NULL CHECK (length(btrim(name)) > 0),
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE public.regions (
    code varchar(64) PRIMARY KEY CHECK (code ~ '^[a-z0-9][a-z0-9_-]*$'),
    name varchar(100) NOT NULL CHECK (length(btrim(name)) > 0),
    level text NOT NULL CHECK (level IN ('sido', 'sigungu')),
    parent_code varchar(64) REFERENCES public.regions(code) ON DELETE RESTRICT,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((level = 'sido' AND parent_code IS NULL) OR
           (level = 'sigungu' AND parent_code IS NOT NULL AND parent_code <> code))
);
CREATE INDEX regions_parent ON public.regions(parent_code, code);
-- Cross-row level/activation validation remains a source/catalog acceptance gate.

CREATE TABLE public.public_read_catalog (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    version uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO public.public_read_catalog(singleton) VALUES (true);
-- Invoker rights; only the catalog writer can update the version row.
CREATE FUNCTION public.quokka_bump_catalog_version() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
    UPDATE public.public_read_catalog SET version = gen_random_uuid() WHERE singleton;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Public-read catalog metadata is missing';
    END IF;
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.quokka_bump_catalog_version() FROM PUBLIC;
CREATE TRIGGER store_categories_version
AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON public.store_categories
FOR EACH STATEMENT EXECUTE FUNCTION public.quokka_bump_catalog_version();
CREATE TRIGGER regions_version
AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON public.regions
FOR EACH STATEMENT EXECUTE FUNCTION public.quokka_bump_catalog_version();

CREATE TABLE public.stores (
    id uuid PRIMARY KEY,
    name varchar(100) NOT NULL CHECK (length(btrim(name)) > 0),
    description varchar(2000) CHECK (description IS NULL OR length(btrim(description)) > 0),
    category_code varchar(64) NOT NULL REFERENCES public.store_categories(code) ON DELETE RESTRICT,
    base_region_code varchar(64) REFERENCES public.regions(code) ON DELETE RESTRICT,
    is_public boolean NOT NULL DEFAULT false,
    is_public_eligible boolean NOT NULL DEFAULT false,
    deleted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX stores_public_newest ON public.stores(created_at DESC, id DESC)
WHERE is_public AND is_public_eligible AND deleted_at IS NULL;
CREATE TABLE public.menus (
    id uuid PRIMARY KEY,
    store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
    name varchar(100) NOT NULL CHECK (length(btrim(name)) > 0),
    price bigint CHECK (price BETWEEN 0 AND 100000000),
    currency char(3) NOT NULL DEFAULT 'KRW' CHECK (currency = 'KRW'),
    is_sold_out boolean NOT NULL DEFAULT false,
    is_public boolean NOT NULL DEFAULT false,
    is_selling boolean NOT NULL DEFAULT false,
    display_order bigint NOT NULL DEFAULT 0 CHECK (display_order BETWEEN 0 AND 10000000000000000),
    deleted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX menus_public_page ON public.menus(store_id, display_order, id)
WHERE is_public AND is_selling AND deleted_at IS NULL;
CREATE TABLE public.business_sessions (
    id uuid PRIMARY KEY,
    store_id uuid NOT NULL REFERENCES public.stores(id) ON DELETE RESTRICT,
    start_at timestamptz NOT NULL,
    end_at timestamptz NOT NULL CHECK (end_at > start_at),
    early_end_at timestamptz CHECK (early_end_at > start_at AND early_end_at <= end_at),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'confirmed', 'cancelled')),
    is_public boolean NOT NULL DEFAULT false,
    is_closed_all boolean NOT NULL DEFAULT false,
    region_code varchar(64) REFERENCES public.regions(code) ON DELETE RESTRICT,
    place_name varchar(200) CHECK (place_name IS NULL OR length(btrim(place_name)) > 0),
    latitude double precision,
    longitude double precision,
    deleted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((latitude IS NULL AND longitude IS NULL) OR
           (latitude IS NOT NULL AND longitude IS NOT NULL AND
            latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180))
);
CREATE INDEX sessions_public_state ON public.business_sessions(store_id, start_at, id)
WHERE is_public AND deleted_at IS NULL;

-- Only new objects; do not change global Supabase default grants.
REVOKE ALL ON TABLE public.store_categories, public.regions, public.public_read_catalog,
    public.stores, public.menus, public.business_sessions
    FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON FUNCTION public.quokka_bump_catalog_version()
    FROM anon, authenticated, service_role, quokka_public_read, quokka_public_reader;
ALTER TABLE public.store_categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.store_categories FORCE ROW LEVEL SECURITY;
ALTER TABLE public.regions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.regions FORCE ROW LEVEL SECURITY;
ALTER TABLE public.public_read_catalog ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.public_read_catalog FORCE ROW LEVEL SECURITY;
ALTER TABLE public.stores ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stores FORCE ROW LEVEL SECURITY;
ALTER TABLE public.menus ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.menus FORCE ROW LEVEL SECURITY;
ALTER TABLE public.business_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_sessions FORCE ROW LEVEL SECURITY;

-- Internal catalog metadata includes inactive entries for hierarchy validation.
-- It is NOT an HTTP catalog API, nor permission to expose inactive entries.
CREATE POLICY source_catalog ON public.store_categories FOR SELECT TO quokka_public_read USING (true);
CREATE POLICY source_catalog ON public.regions FOR SELECT TO quokka_public_read USING (true);
CREATE POLICY source_catalog ON public.public_read_catalog FOR SELECT TO quokka_public_read USING (true);
CREATE POLICY public_stores ON public.stores FOR SELECT TO quokka_public_read
    USING (is_public AND is_public_eligible AND deleted_at IS NULL);
CREATE POLICY public_menus ON public.menus FOR SELECT TO quokka_public_read
    USING (is_public AND is_selling AND deleted_at IS NULL AND
           EXISTS (SELECT 1 FROM public.stores parent WHERE parent.id = menus.store_id));
CREATE POLICY public_sessions ON public.business_sessions FOR SELECT TO quokka_public_read
    USING (is_public AND deleted_at IS NULL AND status <> 'draft' AND
           EXISTS (SELECT 1 FROM public.stores parent WHERE parent.id = business_sessions.store_id));

-- No table-level SELECT. Policy columns need not be granted to the caller.
GRANT SELECT (code, name, is_active) ON public.store_categories TO quokka_public_read;
GRANT SELECT (code, name, level, parent_code, is_active) ON public.regions TO quokka_public_read;
GRANT SELECT (version) ON public.public_read_catalog TO quokka_public_read;
GRANT SELECT (id, name, description, category_code, base_region_code, created_at)
    ON public.stores TO quokka_public_read;
GRANT SELECT (id, store_id, name, price, currency, is_sold_out, display_order)
    ON public.menus TO quokka_public_read;
GRANT SELECT (id, store_id, start_at, end_at, early_end_at, status, is_closed_all,
              region_code, place_name, latitude, longitude)
    ON public.business_sessions TO quokka_public_read;
COMMIT;
