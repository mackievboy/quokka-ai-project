# SNS caption consent implementation plan

> Execute inline with superpowers:executing-plans. No commit, push or shared DB application.

**Goal:** Persist the exact owner-approved final caption and JPEG identity before Meta preparation;
reject a different prepare caption and recheck the consent before publication.

**Architecture/design:** Extend #124 with an opt-in Backend-only candidate. A private GET
`.../instagram/consent-preview` reads current confirmed sources and calls LLM preview (no Meta).
POST `.../instagram/consent` accepts an empty body and a quoted If-Match preview hash only.
It rebuilds the server-selected preview and atomically inserts the existing approval plus an
immutable caption snapshot using the separate audited approver login. Existing prepare/approve
routes retain their meanings; the composed publisher requires the saved caption and checks it
before accepting prepare and again before claiming publication. Existing legacy approvals without
a caption are not silently authorized. The new consent routes are off by default.

**Tech stack:** Existing Python 3.12, FastAPI, asyncpg, PostgreSQL SQL/RLS and unittest. No dependencies.
**Spec:** The five-step preview/consent/prepare/comparison/publish flow approved in this chat.

## Constraints and review focus

- User identity, account, revision, JPEG and final caption are selected server-side.
- No DB transaction stays open during LLM/R2/Meta HTTP. Consent rechecks current source under locks.
- Keep separate approver/publisher roles, exact privilege audits, FORCE RLS and immutable history.
- Preview hash covers actor/account/job/revision/attempt/PNG/JPEG/input/caption/expiry.
- Expiry uses the already recorded session end; no new arbitrary retention/approval lifetime.
- Candidate API/DB rollout requires Backend/Frontend/LLM/Infra review; no shared contract is finalized.
- Test cross-store/user access, changed source during await, double submission, old approval,
  expired/revoked consent, caption whitespace/newline/content changes and direct SQL privilege drift.

## Tasks

- [x] Add failing unit/API regressions for a fixed approved caption and changed prepare responses.
- [x] Implement server preview/consent service, private candidate routes and LLM preview adapter.
- [x] Add candidate migration after 202612180001: immutable captions, scoped source/issuance functions.
- [x] Wire exact audits and opt-in composition; enforce caption at prepare and publisher save/claim.
- [x] Validate unit/API regressions and fresh localhost TLS PostgreSQL roles/RLS/concurrency.
- [x] Recheck the existing LLM caption vectors against the updated Backend; document actual limits.

Ruling: OwnerInstagram requires a consent by default and rejects an explicit opt-out. Legacy
unit fixtures now supply a synthetic approved caption; old database grants are not silently adopted.
Ruling: consent snapshots expire at the frozen session end. Earlier closure or source edits reject
the consent rather than silently modifying the owner's approved content.
Results and rollout limits: `backend/docs/sns-caption-consent.md`.

Reviewers: Backend/security 유찬혁; Frontend 채윤휘빈센트; LLM 김현경; Migration/runtime 김민협.
Existing work in the LLM wheel integration workspace is preserved separately.
