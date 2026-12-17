-- Apply with the owner-selection API binary. No new role, write grant or RLS bypass.
-- The new binary also audits the old grant set during a rolling transition.
BEGIN;
GRANT SELECT(early_end_at) ON public.business_sessions TO quokka_owner_api;
COMMIT;
