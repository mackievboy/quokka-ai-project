# #121 prepare trace consumption

Backend-only follow-up to #120 (`0ba5c96`), checked with #121 `2591dcd`.
The owner HTTP routes/DTOs, LLM producer, JPEG conversion/storage and shared
contracts are not changed. This is internal evidence consumption, not approval
issuance, deployment or a permission to call Meta.

## Transport and correlation

The existing authenticated, verified-TLS, bounded HTTP client now reads prepare
error JSON for the producer's 400/401/409/422/424/500/503 statuses. It still sends
at most one request. Redirects, malformed/non-JSON/oversized replies and transport
loss remain unknown; no retry or alternate endpoint is added.

New producer traces must include prepare_request_id, outcome, meta_attempted,
meta_request_id, container_id and error_code. request_id and prepare_call_id
must match the frozen request and durable call reservation. The producer's
prepare_request_id is bounded diagnostic evidence, not an identity, authorization
or locally derived idempotency key. IDs are never synthesized from HTTP status.

The documented unbound validation/authentication/configuration errors may omit
both echo IDs, and an unbound 500 INTERNAL_ERROR must remain META_UNKNOWN with
meta_attempted=null and no Meta IDs. These are recorded with response_bound=false
and the local reserved call identity; the wire did not provide echo proof. A
single missing/wrong echo ID is rejected. Partial or inconsistent traces are not
retained as verified evidence. Bodies without new trace fields retain legacy
behavior; the old success record/hash format is unchanged.

meta_attempted is strict true/false/null. Integers and strings are rejected;
null is never converted to false. PREPARED requires true and a real numeric
container ID. PRECHECK_FAILED requires false, no Meta IDs and the documented
error/status combinations. A false marker cannot coexist with Meta IDs.

Only bounded trace IDs/codes/statuses are retained. Messages, arbitrary error
fields, URLs, raw HTTP JSON and unknown producer fields are discarded. The DB
record is private, not an owner response DTO. HTTP/private-log protections and
cookie/redirect/TLS behavior remain unchanged.

## Persistence and state

Success retains the validated trace with the existing accepted plan and clock
evidence. Both trace and clock evidence must refer to the durable prepare call.
Legacy success without new trace fields remains supported.

For a failed response, PreparationRepository.record_failure verifies the request,
attempt, fencing token, account, frozen input hash and reserved wire call before
appending sanitized JSONB to preparation_observations. Its hash and the terminal
preparation state commit together under the existing restricted publisher role.
No Migration or extra database privilege is required.

- A confirmed PRECHECK_FAILED becomes finished/permanent within its acceptance
  window. It is not retryable and cannot reopen approval after prepare start.
- META_REJECTED and META_UNKNOWN remain unknown. Last known request/container
  IDs and null send evidence are preserved without claiming a ready container.
- Unbound 500 and legacy/invalid/transport failures remain unknown. Legacy or
  invalid traces do not acquire fabricated evidence.
- Duplicate observations are idempotent. Late evidence can append history but
  cannot replace an accepted terminal hash or materialize a plan.
- Cancellation or failed recording falls back to the existing unknown handling.
  It never sends another HTTP request or creates a publication request.

The #120 same-(account,job,revision,sns_attempt) reapproval cutoff applies to all
these outcomes. A known container ID is not a publishable plan or proof of
permission. ID-less META_UNKNOWN cannot form a reconcile request; this change
does not call reconcile, create new containers or invent a recovery API.

## Validation

Focused tests: unittest discovery for test_sns_prepare_trace.py. These exercise
strict null/type handling, correlation, secret exclusion, malformed/legacy
fallback, success traces, failed recording and cancellation with one HTTP call.

`test_sns_prepare_trace_postgres.py --bin-dir <existing PostgreSQL binaries>`
creates/stops a fresh localhost TLS cluster and runs all prior SNS/lifecycle
regressions. Real restricted publisher SQL verifies durable call correlation,
sanitized trace hashes, unbound errors, duplicate and late evidence, legacy
unknown, success rehydration, no request creation, no retry and no reapproval.
Approval/JPEG sources are synthetic administrator fixtures, not an issuance API.

`check_sns_prepare_contract.py --llm-python <isolated Python> --llm-root <#121 llm>
--backend-root <Backend>` consumes actual #121 ASGI responses in a separate
Python environment with synthetic Meta clients. It checks preview/prepare
caption equality and PREPARED/PRECHECK_FAILED/META_REJECTED/META_UNKNOWN vectors,
including known/unknown container IDs and unbound 500. Run with network disabled;
do not load real credentials or treat this as owner/R2/Meta E2E.

The same command replays the eight captured producer envelopes and five synthetic
decoder cases supplied in #121. Only the sample request_id `prep-0001` is mapped
to a synthetic Backend UUID in the request and response. The reserved call ID and
all trace/type/error mutations remain unchanged. This mapping is explicit test
setup, not support for arbitrary owner-supplied request IDs. Unknown fields follow
the existing ignore policy; mismatched call IDs, wrong types, missing required
fields and bodies over the configured 65,536-byte fixture limit are rejected.

Final local results on main `2487765` combined with #114/#120 and this follow-up:

- Backend 891/891, ComfyUI Mock 7/7 and pip check passed in an isolated Linux CPU
  container. No dependency file was changed.
- The fresh localhost TLS PostgreSQL script passed all prior SNS/approval
  lifecycle checks plus trace persistence/rehydration, duplicate/late responses,
  call correlation and no-retry/no-reapproval checks under restricted roles.
- Actual #121 ASGI mock-producer responses: 6/6 passed the Backend consumer.
  Captured envelopes: 8/8; synthetic decoder cases: 5/5, including the agreed
  forward-compatible unknown-field policy.
- #121 `2591dcd`: 1,024 tests and 8 subtests passed in a separate LLM environment
  with Pillow 12.3.0. The compressed-text failure and EXIF orientation 6 returned
  422; the actual loopback body-loss probe retained the received Meta request ID.
  Backend re-review found no remaining blocker in the reviewed change. Image
  policy review and deployment are separate from this local consumer result.

Logs remain outside Git under the original workspace's backend/.venv:
`sns-followup-combined-linux.log`, `sns-followup-combined-pg.log`,
`sns-followup-2591-wire-vectors.log`, `pr121-rereview-2591-tests.log` and
`pr121-rereview-2591-probe.log`. All Meta clients are synthetic; no real publish
request was sent. The LLM source worktree was left clean.

## Remaining integration boundary

Actual owner consent issuance and exact caption SHA-256/confirmed PNG hash/
registered JPEG asset binding still require Vincent's registry and DTO contract.
The existing owner /prepare currently performs Meta preparation, so changing
that meaning or adding revocation cannot be done silently. No such HTTP or
asset contract is established here. Infra must separately review/apply the
already proposed SNS migrations and supply role-separated credentials. No
shared DB, R2, model, service deployment or SNS posting has been performed.
