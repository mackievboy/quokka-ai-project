# #123 JPEG registry / approver integration candidate

Local integration: #120/#122 `a460024` + #123 `82c57e1`, additionally checked
against main `2487765` and LLM #121 `2591dcd`. No remote merge, deployment,
shared database/R2 write or real Meta/model/publish call has been performed.

## Implemented boundary

- `ApproverPublishAssetDatabase` implements #123 `PublishAssetDBSession` using a
  separate `quokka_sns_approver_login` pool. Every short transaction audits exact
  role/column/function privileges and binds JWT actor + store locally. Context
  clears with commit/rollback/cancellation. No transaction spans R2 or LLM HTTP.
- Candidate `202612180001_sns_publish_assets_candidate.sql` follows SNS migration
  `202612170006`. The number and actual catalog must be checked with Infra before
  shared application. It creates the #123 table/index/generated key and immutable
  metadata guard, with FORCE RLS and bounded JPEG dimensions/pixels.
- No business-table, approval INSERT, publisher inheritance, DELETE, DDL or table
  level grant is added to approver. It receives only the declared asset columns
  and one fixed-path SECURITY DEFINER scope helper; publisher grants are unchanged.
- Asset SELECT requires current active membership, undeleted store, matching
  job/store and the transaction-local store context. INSERT additionally requires
  `created_by` = actor. UPDATE additionally requires the original creator. A
  completed asset cannot be revoked/replaced through these grants. Historical
  approvals and the once-per-source publication index are unchanged.
- Current managers can read a completed store/job asset; an unrelated manager
  cannot replace another creator's pending reservation. Such recovery/cleanup is
  not implemented as privilege escalation or automatic deletion.
- Existing approval lifecycle uses `publish_assets=True` explicitly after this
  migration to audit the extended approver capability. Default legacy mode still
  rejects unexpected new grants, rather than silently accepting them.

## Owner JPEG registration / preview routes

Both paths come from #123. All source identifiers are read server-side after
JWT/store/job authorization. No client caption, account, URL, hash, asset ID,
revision or SNS attempt body/query is accepted.

```text
POST /owner/stores/{store_id}/ad-jobs/{job_id}/instagram/publish-asset
GET  /owner/stores/{store_id}/ad-jobs/{job_id}/instagram/publish-asset/content
```

POST takes an empty body. New completion returns HTTP 201, completed replay 200,
with `{ "item": <PublishAssetRecord.to_api_dict()> }`. The item follows #123 and
does not expose object keys or credentials. The optional caption_sha256 is not
invented from the partial generated post: exact full LLM preview/consent binding
is a separate approval step.

GET returns verified JPEG bytes, `Cache-Control: no-store`,
`X-Content-Type-Options: nosniff` and inline `publish.jpg`. It never registers or
converts an asset. POST and GET recheck current revision, confirmed content,
PNG metadata and active authorization after awaits. Wrong or changed sources
return 409; unauthorized/missing result 404; unsupported image 422; busy
conversion 429; unavailable dependencies 503. Authentication errors retain the
existing 401 contract. Arbitrary query parameters use the existing 400 handler.

The normal current revision must be confirmed and publish_eligible=true, with a
stored SNS attempt and exact SNS PNG hash. Archive/held/older revisions cannot
enter registration. Existing #123 prepare/approve additionally verifies the same
registered JPEG identity via `verify_completed`; the #120 revoked-history filter
is retained in the combined owner loader.

## Runtime and role-separated connections

The existing development result factory calls the new opt-in asset mount.
`SNS_PUBLISH_ASSETS_ENABLED` defaults false, independently of Meta publishing.
True requires a verified-TLS approver pool, available result PNG reader and the
#123 JPEG/R2 component settings. A publisher pool is never substituted.

Additional internal deployment settings (no secret values):

```text
SNS_PUBLISH_ASSETS_ENABLED=false
SNS_APPROVER_DATABASE_URL=<separate approver DSN>
SNS_APPROVER_DATABASE_CA_FILE=<absolute CA file>
```

Without an injected pool, the factory restricts this development path to the
designated database and exact approver login. Startup audits the migrated role
before mounting. Partial startup failure closes resources and clears app state.
The existing publisher_pool/clock-policy injection for Meta remains explicit;
these routes do not supply a permissive clock policy or enable SNS publishing.

## Existing #121 JPEG contract consumed

The #123 HTTP adapter originally sent source_png_base64/source_sha256, which is
not accepted by #121. It now sends only png_base64/expected_png_sha256. It also
checks returned source_png_sha256, jpeg_sha256, byte_length and header dimensions
against actual bytes before the existing complete JPEG verification runs. No
LLM producer or shared contract was changed; its two request fields and seven
response fields are the already supplied #121 contract.

The HTTP adapter rejects PNG over the producer's 5 MiB limit before encoding or
HTTP. Existing Backend 4096px/12MP/ratio restrictions and 8,000,000-byte JPEG
limit remain. The configured path stays external configuration; #121's current
path is /instagram/convert-jpeg. Response bodies remain bounded at 11,000,000
bytes, sufficient for the producer's maximum JPEG Base64 envelope.

## #124 Image review follow-up

The converted JPEG must have exactly the source PNG's width and height. Matching
aspect ratio alone is insufficient: proportional downscaling and one-pixel
rounding/cropping are rejected even when every reported JPEG hash/size/dimension
matches the returned JPEG itself. This consumes #121's no-resize contract.

On the new registration path, the existing current-input/authority callback is
also checked immediately after conversion, after the SQL reservation wait before
R2 ensure, and after storage before DB completion. A revision/SNS attempt/PNG
change during conversion creates no reservation or R2 request. A change during
reservation blocks R2 writes; a change during storage leaves the row pending.
There is no DB lock across remote I/O and no claim of a distributed transaction:
already started remote storage cannot be undone, and no object/history deletion
or retry is introduced. Existing owner response/post-I/O checks remain.

Regression coverage includes self-consistent 80x100 -> 40x50 responses, one-pixel
dimension changes, paused conversion with changed revision/attempt/PNG, changes
during reservation/storage and a real restricted SQL + HTTP/R2 mock case proving
zero inserted reservation rows and zero R2 requests for stale conversion.

## Validation

- Exact main/#120/#122/#123 combined source with #124 review fixes: Backend
  929/929, ComfyUI Mock 7/7,
  pip check passed in network-disabled, read-only Linux CPU container.
- New owner-source/route tests cover auth, immutable source, changed revision/
  facts, wrong JPEG record, private preview, replay and authority loss.
- JPEG wire tests cover the exact two request fields, source/output hash, size,
  dimensions, malformed metadata and pre-HTTP input limits. Existing JPEG/TLS
  regression 14/14 passed; Windows uses the existing Git OpenSSL configuration
  only in the child test environment, without system changes.
- `test_sns_publish_asset_db_postgres.py --bin-dir <PostgreSQL binaries>` passed
  on fresh localhost TLS with real approver/publisher/owner LOGINs. It runs the
  #120/#122 regressions first, then the new migration/exact audit/RLS, missing
  context, wrong actor/store/job, concurrent reservation, immutable completion,
  expiration, cancellation/rollback, membership revocation and privilege drift.
- The same SQL script invokes the opt-in factory/routes with real restricted
  SQL and synthetic JWT authority/current PNG/LLM conversion/R2 transport: one
  conditional PUT, DB completion, same-asset replay and hash-verified HTTP 200
  preview. This is not live owner/R2/LLM E2E or real approval issuance.
- The #121 actual ASGI prepare vectors and 8+5 fixtures passed again. Its actual
  JPEG fixture also passed the Backend adapter/processor, with the exact request
  JSON, JPEG SHA-256 and dimensions checked. No publish request occurred.

Private logs outside Git: backend/.venv/sns-pr123-combined-linux.log,
sns-pr123-combined-pg.log, sns-pr123-combined-wire.log and
sns-pr123-jpeg-adapter-unit.log in the original workspace.
The #124 review fixes additionally passed 133 SNS tests, full Linux checks and
fresh TLS PostgreSQL including zero SQL reservations/R2 requests on stale
conversion. Follow-up logs: pr124-review-fixes-targeted.log,
pr124-review-fixes-linux.log, pr124-review-fixes-pg.log and
pr124-review-fixes-wire.log. The actual #121 JPEG fixture remains compatible.

## Actual activation / approval contract still pending

#123 requests a `{bucket, object_key}` -> temporary WriteCredentials issuer.
#117 instead exposes `/internal/r2/publish-jpeg-store` accepting JPEG bytes and
an approval JWT. Substituting that URL as a credential issuer does not work.
In addition, pre-consent storage/preview must not fabricate an approval JWT.
Infra and the JPEG owner must agree the upload/read capability or an adapter
before actual storage activation. This candidate keeps that setting fail-closed.

This asset contract establishes neither owner approval issuance nor the four
owner approval DTOs. Existing #114 POST /prepare creates Meta containers and
POST /approve publishes; converting them to consent issuance/Meta-after-consent
still needs Frontend/LLM agreement. Existing approval lookup/revoke/expiry and
#122 evidence logic are preserved, not exposed with invented route semantics.
The exact full caption + registered JPEG consent snapshot remains required.
No approver approval INSERT privilege or dummy grant has been added here.
