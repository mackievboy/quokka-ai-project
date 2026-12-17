# SNS approval safety foundation

Local candidate based on PR #114. No HTTP API, JPEG conversion, approval issuer,
live publisher, shared migration application or deployment is activated.

The separate [lifecycle candidate](sns-approval-lifecycle.md) follows this
foundation with scoped internal lookup/revocation/expiry functions and real
restricted-approver regression coverage. The closed-role and expired-NULL
descriptions below refer to migration 005 alone. Migration 006 does not add
HTTP routes or issuance rights, and neither candidate has been applied to a
shared database.

## Candidate migration

`202612170005_sns_approval_foundation.sql` follows the four SNS migrations
`202612110005`, `202612110006`, `202612140001`, `202612150001`. Its number must
be checked against other PRs and the actual deployment catalog before application.
Existing migrations are not edited. The full approval identity UNIQUE used by
item foreign keys and `sns_once_per_approved_source` remain unchanged.

The historical account/job/revision/attempt UNIQUE becomes a partial UNIQUE for
`revoked_at IS NULL`. Revoked rows remain immutable history. Expired rows with a
NULL `revoked_at` are still unique: this migration does not turn expiration into
user revocation or grant a new approval. No old row is deleted or rewritten.
The owner input loader excludes revoked approvals so an older row of the same
attempt cannot hide the current approval after history is retained.

## Reapproval cutoff

A committed preparation start blocks any new approval for the same service
account, job, revision and SNS attempt. The INSERT trigger checks all preparation outcomes,
including input rejection, retryable failure, unknown and successful preparation.
Changing the approval UUID or approved actor does not reopen that attempt.
The agreed scope is `(account_id, job_id, revision, sns_attempt)`: another SNS
attempt is independent for this guard. This is not permission for a caller to
invent attempts; actual confirmed-source validation and the separate approval
process are still required. Public approval writes remain disabled.
Existing materialized request/items history also blocks legacy revisions whose
preparation-start ledger was not recorded. No history is backfilled or rewritten.
A rolled-back preparation establishes no cutoff; a different revision/attempt remains
subject to the existing independent approval and confirmed-result checks.

The approval guard uses SECURITY DEFINER only to inspect protected history. It
has a fixed `pg_catalog` search path, qualified tables, a registration caller/
actor/store-scope check, and no callable grant to publisher/approver/public roles.
The approver remains unable to INSERT or invoke this function. Publisher's exact
table/function grants remain unchanged. No owner HTTP error contract is added.

Both approval and preparation INSERT triggers acquire the same transaction-local
account lock. The preparation trigger runs before its existing request lock,
including direct SQL writers. A registration waiting for a preparation COMMIT
therefore checks the committed history after it wakes.

Separate `quokka_sns_approver` and `quokka_sns_approver_login` roles are created
with no publisher inheritance, no privileged attributes and no table/function
permissions. The login password is NULL and its default is read-only. This is a
closed capability boundary, not a working approval issuance/revocation account.
Writes, actor-scoped RLS and runtime activation require the pending policy/API
review. Existing publisher grants and its exact privilege audit are unchanged.

Do not roll back by deleting history or blindly restoring the old UNIQUE: after
several historical approvals exist, that constraint may no longer be valid.
Keep approval writes closed and use a compatible runtime while reviewing recovery.

## Internal lock order

`lock_publication_account(connection, account_id)` is transaction-local and must
be acquired before preparation, approval/source and publication request row
locks. `PreparationRepository.begin`, publication `save` and `claim` use it.
Claim reads the immutable account ID before locking its request row. Future
approval/revocation writers must use the same helper before locking any row.
This serializes operations even when no request row exists, and no lock spans
HTTP. Existing preparation reply recording does not wait for this account lock.

## Validation

Run `python backend/scripts/test_sns_approval_foundation_postgres.py --bin-dir <existing PostgreSQL binaries>`.
The script creates a new localhost TLS cluster, runs the existing SNS regression,
then verifies migration rollback/history, unchanged publisher privileges, closed
approver permissions, expired NULL revocation, replacement approval duplicate
publication denial, reapproval cutoff for every outcome, rollback/commit races,
direct restricted SQL insertion, both prepare/revoke orders and revoke/claim lock ordering.
It uses synthetic data, administrative fixture writes and real restricted
publisher/owner logins. The revoker is an administrative test fixture, not the
future approver implementation. No external HTTP or Meta request is made.

Agreed follow-up policy, not implemented here: only the approval issuer may
revoke; pre-prepare expiry/user revocation must retain a distinct end history
before reapproval; sending/unknown/published_id_unknown/published cannot be
revoked; failures do not authorize automatic retry or reapproval. A separate
recovery API has not been agreed. Approver write capabilities, lifecycle state
storage and four owner HTTP API contracts still require implementation/review.

## Local result

Earlier foundation validation passed Python 3.12 Linux Backend 769 tests,
ComfyUI Mock 7 tests and `pip check`. The extended candidate passed the full
localhost TLS PostgreSQL script, including all prior SNS regressions, committed
attempt-scoped cutoff outcomes, rollback and both race orders, direct restricted SQL insertion,
and revoke/claim ordering. The temporary server was stopped. Unit tests were not
rerun for this SQL/test/document-only extension. Shared database application,
credentials provisioning, deployment and real Instagram calls were not performed.
