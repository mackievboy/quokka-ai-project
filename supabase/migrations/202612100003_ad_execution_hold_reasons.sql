-- #69 deterministic rejection is distinct from unknown remote execution.
-- Candidate only: does not authorize applying to shared or production DBs.
BEGIN;
ALTER TABLE ad_execution.attempts ADD COLUMN hold_reason text
 CHECK(hold_reason IS NULL OR (state='held' AND hold_reason IN ('ARTIFACT_INTEGRITY_MISMATCH')));
ALTER TABLE ad_execution.workflows ADD COLUMN hold_reason text
 CHECK(hold_reason IS NULL OR (state='held' AND hold_reason IN (
   'POST_IMAGE_NOT_ELIGIBLE','ARTIFACT_INTEGRITY_MISMATCH','INVALID_LLM_RESULT',
   'LLM_RESULT_TOO_LARGE','BRIEF_NOT_POST_COMPATIBLE')));
GRANT SELECT(hold_reason),UPDATE(hold_reason) ON ad_execution.attempts,ad_execution.workflows TO quokka_ad_executor;
-- Existing FORCE RLS, append-only events and owner/public isolation are retained.
-- No reset/retry of held outputs, no object mutation, no replay/backfill.
COMMIT;
