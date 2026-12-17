# Owner selection API

Frontend coordination basis: PR #70 `ace96a4`, local Android integration `80e0484`,
Galaxy Z Fold5. The locally held APK is not modified by this Backend change.

## HTTP contract

- `GET /owner/stores/{store_id}/menus`
- `GET /owner/stores/{store_id}/business-sessions`
- `GET /owner/stores/{store_id}/ad-jobs` (admission history)
- Existing verified app Bearer JWT and active store membership/RLS are required.
  Private stores are supported. Public visibility is not used as authorization.
- Query: `limit` 1..100 (default 20), optional canonical UUID `after`.
  Selection pages use UUID ascending keyset pagination; response
  `{items: [...], next_after: UUID|null}`. History ordering is specified below.
  Keep the same store and endpoint while following `next_after`.
- Empty authorized list: 200 with `items: []`. Missing/invalid JWT: 401.
  Unknown or unauthorized store: the same 404 `STORE_NOT_FOUND`.
  Invalid/duplicate/unknown query: 400 `INVALID_QUERY`. DB/audit failure: 503.
  Every owner response, including errors and 405, has `Cache-Control: no-store`.
- Menu fields: `id`, `name`, `price` (integer KRW or null), `currency`,
  `is_selling`, `is_sold_out`, `ad_selectable`.
- Session fields: `id`, `start_at`, `end_at`, `early_end_at` (nullable),
  `place_name` (nullable), `status`, `is_closed_all`, `ad_selectable`.
  All timestamps are timezone-aware UTC; Android formats them in KST.

`ad_selectable` is an additive Backend-computed selection hint. Menus require
selling=true, sold_out=false and a non-null price (0 is valid). Sessions require
confirmed status, not closed all day, no early end, and an end time in the future.
Future confirmed sessions can be selected before the selling start time.
Unavailable entries remain in the list. Soft-deleted rows remain invisible under
the existing RLS. The hint does not grant generation, cost, publication or store
permissions; admission and execution continue to recheck their own current rules.

The existing admission DTO and saved snapshots are unchanged. Frontend removes
the public-list fallback for owner selection, follows both private pages, disables
unavailable options and submits the chosen IDs to the existing ad-jobs POST.
No test IDs or credentials belong in release application code.

## Advertisement history

The collection GET returns the existing private `JobView` DTO in `items` with
`next_after`. It orders by creation time descending, UUID descending for ties;
the UUID cursor is resolved only within the currently authorized store. A missing
or foreign-store cursor returns the same 400 INVALID_QUERY. Store authorization
is checked first; a revoked/nonmember store remains 404.

The DTO excludes creator, idempotency key and request hash. Its `state` remains
the existing admission state, not a fabricated generation/completion state.
Frontend follows the existing authenticated `/ad-jobs/{job_id}/result` for actual
workflow progress, confirmed revision, copy and images. History does not claim,
regenerate or publish anything and needs no new DB privilege.

## Database and deployment

Existing owner grants cover all fields except `business_sessions.early_end_at`.
Candidate `202612170001_owner_selection_early_end.sql` adds only this column's
SELECT to the existing owner group. It changes no rows, role membership, writes,
schema objects, or RLS policies. Its number must be checked against concurrent
work before shared DB application.

The new binary audits exactly the old baseline or its one-column extension.
This permits the code to be introduced before the grant; session selection fails
closed (503) while the grant is absent. Existing endpoints and menu selection
keep working. Old binaries fail exact privilege audits after the grant is added.

Coordinated transition: deploy the new owner API binary, verify baseline audit and
existing endpoints, apply the reviewed grant, then verify both new paths with a
real owner and nonmember. Do not apply existing migrations again. A rollback to
an old binary requires coordinating removal of this added grant first.

Infra must allow the two GET paths in Gateway routing/CORS if its owner upstream
rules enumerate paths. Keep authentication and private no-store responses.

## Validation scope

Unit tests use generated signed JWTs and mock repositories. The localhost TLS
PostgreSQL harness uses real limited owner LOGIN, existing FORCE RLS, private
stores, cross-store/co-manager/revocation checks, unavailable item preservation,
keyset traversal, early-end grant failure rollback, and real in-process HTTP.
Shared DB application, deployed Gateway and real Android taps are separate checks.
