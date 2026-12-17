# SNS approval lifecycle candidate

Backend-only follow-up to PR #120 (`0240000`), based on PR #114 (`74ff886`).
This implements internal lookup/revocation/expiry of already registered approvals.
It does not mount owner HTTP APIs, create approvals, provision credentials or
activate publishing. JPEG validation, LLM conversion, asset registration and R2
storage belong to Vincent's implementation and are not duplicated here.

## Migration and permissions

Apply candidate `202612170006_sns_approval_lifecycle_candidate.sql` only after
`202612170005_sns_approval_foundation.sql` and the four preceding SNS migrations.
Infra must check number collisions and the actual schema/deployment history
before shared application. This candidate has only been applied to a fresh local
TLS PostgreSQL cluster with synthetic rows.

`approval_endings` records one immutable terminal event per approval: `kind`
(`revoked` or `expired`), original issuer in `ended_by`, and `ended_at`.
The existing `revoked_at` closes the publisher grant and partial unique slot for
both kinds; `kind` distinguishes user revocation from expiry. Existing rows are
not backfilled or altered during migration. Legacy revocations without a new
event remain readable as revoked. No historical row is deleted or overwritten.

The separate approver LOGIN remains password NULL/default read-only in SQL.
It inherits no publisher role and has no direct table access, approval INSERT,
UPDATE, DELETE, or arbitrary helper execution. It can call exactly two scoped
SECURITY DEFINER functions with a fixed `pg_catalog` search path:

- `get_owner_approval(account, store, job, approval)` returns an internal view.
- `end_owner_approval(account, store, job, approval, kind)` ends that grant.

The functions require the exact approver session login, a transaction-local
verified actor, active store membership, an undeleted store, the matching job,
and the original approval issuer. Another active manager cannot read/revoke this
approval through this boundary. Account identity is server configuration, not an
owner body field. Public roles, owner roles and publisher cannot call these
functions. The new event table has FORCE RLS and no request-role table grants;
the scoped functions enforce issuer/store predicates without exposing unrelated
business or preparation tables. Existing publisher grants and its exact audit
remain unchanged.

`ApprovalLifecycle` takes a separate approver pool. Each transaction audits its
actual session/reachable roles, object privileges and callable functions; sets
the actor locally; uses a bounded deadline; and clears context by ending the
transaction before pool return. Cancellation propagates and rolls back writes.
No DB lock or transaction spans an external HTTP request.

## State and concurrency

GET is read-only. It derives elapsed validity as `approval_state=expired` without
closing the grant or inserting an event. Explicit `expire()` atomically appends
the distinct expiry event and closes a validly expired grant. It rejects early
expiry; `revoke()` rejects an already elapsed grant rather than mislabeling it as
a user revocation. Repeated calls for the same ending are idempotent.

The end operation acquires account advisory lock, source advisory lock, approval
row, store/membership/job locks, then repeats the authority check. This matches
the account-first preparation/claim boundary even if no request row exists.

Publication `sending`, `unknown`, `published_id_unknown` and `published` deny
revocation with state-specific codes. An in-flight preparation denies revocation
as `PREPARATION_IN_PROGRESS`; an accepted preparation with no materialized
request is conservatively unknown. These internal errors include the current
view, not a claim that a real post was cancelled. HTTP 409 mapping is a pending
owner DTO/router integration, not implemented here.

A failed preparation may stop consent through revocation, but it never permits
another approval for that SNS attempt. The existing durable cutoff still blocks
new approval UUIDs for `(account_id, job_id, revision, sns_attempt)` after a
committed prepare start, including PRECHECK_FAILED. There is no automatic retry,
manual recovery API, new SNS attempt allocation or reconciliation network call
in this service. Published facts and missing-media-ID facts are preserved.

Pre-prepare expiry/revocation frees the partial unique slot while retaining the
old approval and event. The test's replacement approval uses an administrative
fixture; it does not prove a production issuance API exists. Future issuance
must atomically close eligible expired history, recheck the durable cutoff and
register the approved caption/JPEG binding under the same account lock.

## Required contract coordination

PR #114 currently has three routes under
`/owner/stores/{store_id}/ad-jobs/{job_id}/instagram`: POST `/prepare`, GET the
base path, and POST `/approve`. Its `/prepare` creates the Meta container from a
pre-existing grant, and `/approve` sends the prepared publication. This differs
from the agreed preview-before-consent / Meta-prepare-after-consent flow. Do not
silently remount these routes with different meanings.

Use these three existing owner paths and their DTOs as the starting point,
as Frontend requested. Before changing their behavior, review the transition to
Meta preparation after consent, the fourth revocation route and its error DTO,
and JPEG asset identifiers with Frontend/LLM. The consent snapshot
needs the exact approved caption and its binding to account/store/job/revision/
SNS attempt, the registered JPEG asset ID/hash and the confirmed PNG hash.
Vincent supplies the validated/registered JPEG integration; owner input cannot
assert arbitrary asset IDs, hashes or URLs. No public DTO or common schema is
established by this document or the internal SQL JSON view.

LLM's proposed PRECHECK_FAILED/META_REJECTED/META_UNKNOWN/PREPARED outcome fields
still require the final producer contract and fixtures. Do not infer a safe
retry or invent Meta IDs from the older response contract. Both old and new
histories must remain intact during transition.

## Validation and deployment boundary

Run `python backend/scripts/test_sns_approval_lifecycle_postgres.py --bin-dir
<existing PostgreSQL binaries>`. It creates/stops its own localhost TLS cluster,
runs the existing publisher and foundation regressions, then uses real restricted
approver/publisher logins to verify issuer/account/store/job isolation, expiry
and revocation history, closed direct grants, blocked publication states,
prepare/revoke and claim/revoke races in both orders, interrupted writes,
timeouts/cancellation, context cleanup, privilege drift and membership withdrawal.
All authority/JPEG registrations are synthetic fixtures; no Meta/R2/model/VM
or shared DB calls are made.

The final local lifecycle script passed with real restricted LOGINs, including
future-dated approval denial and caller cancellation/deadline cleanup. The
Python runtime change also passed Backend 769/769, ComfyUI Mock 7/7 and pip check
in a network-disabled, read-only Python 3.12 Linux CPU container. This unit count
is for the PR #114/#120 branch, not the later main/#117 combined tree. The last
SQL/test-only extension was verified by the complete fresh PostgreSQL script.

Do not deploy the new LOGIN or API merely because this migration passes. API
contracts, issuance/consent binding, separate TLS DSN/CA/credentials and Infra
review must be completed first. Rollback keeps approval/event history and closes
new writes; do not restore the previous full UNIQUE by deleting historical rows.
