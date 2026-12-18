"""SQL providers connecting the auto-worker framework to PR #115's source schema.

Separation of privileges (zero grant expansion):
- `SQLAdmissionSourceProvider` reads unregistered `accepted` `public.ad_jobs`
  through the existing `V6ExecutionRepository` (`quokka_ad_executor_login`), and
  resolves bound completed original JPEGs strictly through PR #115's separate
  read-only `JobSourceReader` (`SourceReaderDatabase` / `quokka_owner_source_reader`).
- `SQLRegistrationInspector` reads `ad_execution.runs` joined with
  `ad_execution.workflows` through `V6ExecutionRepository` so `REVISION_CONFLICT`
  is only treated as replay when every persisted registration field matches.
- Uses `idempotent_contention` mode: no post-commit row lock is misrepresented
  as an exclusive lease; safety relies on atomic `(job_id, revision)` cost
  reservation, deterministic `request_key`, and full registration verification.
- Does NOT activate any live `BindingPermitProvider`, Image/R2 credential issuer,
  or live runtime factory.
"""
import json
from uuid import UUID

from app.schemas.ad_jobs import InputSnapshot, JobView
from app.security.store_access import OwnerError
from app.services.ad_auto_coordinator import (
    AcceptedAdJobCandidate,
    AdmissionClaim,
    AdmissionSourceAsset,
    ExistingRegistrationRecord,
    registration_fingerprint,
)
from app.services.ad_execution import Budgets, EnginePin, ExecutionError, WorkflowPlan, positive
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.source_assets import JobSourceReader, original_key

UNREGISTERED_ACCEPTED_JOBS_SQL = """
SELECT j.id, j.store_id, j.state, j.version, j.input_snapshot
FROM public.ad_jobs j
JOIN public.store_memberships m
  ON m.store_id = j.store_id AND m.user_id = j.created_by
JOIN public.stores s
  ON s.id = j.store_id
LEFT JOIN ad_execution.heads h
  ON h.job_id = j.id
WHERE j.state = 'accepted'
  AND m.revoked_at IS NULL
  AND s.deleted_at IS NULL
  AND h.job_id IS NULL
  AND ($2::uuid IS NULL OR j.id > $2)
ORDER BY j.id
LIMIT $1
"""

SCOPED_ACCEPTED_JOBS_SQL = UNREGISTERED_ACCEPTED_JOBS_SQL.replace(
    'ORDER BY j.id',
    'AND j.store_id = $3 AND ($4::uuid IS NULL OR j.id = $4)\nORDER BY j.id',
)

SOURCE_READINESS_SQL = """
SELECT a.id, a.store_id, a.object_key, a.content_type, a.byte_length,
       a.sha256, a.stored_at, a.revoked_at, a.state
FROM public.owner_ad_job_sources b
JOIN public.owner_source_assets a
  ON a.id = b.source_asset_id AND a.store_id = b.store_id
WHERE b.store_id = $1
  AND b.job_id = $2
  AND a.id = $3
"""

EXISTING_REGISTRATION_SQL = """
SELECT r.job_id, r.store_id, r.revision, r.request_key, r.request_hash,
       r.source_asset_id, r.source_sha256,
       r.total_seconds, r.generation_seconds, r.storage_seconds, r.max_attempts,
       w.image_job_id, w.engine_version, w.engine_package_sha256,
       w.brief_seconds, w.image_submit_seconds, w.post_seconds, w.prepared_input
FROM ad_execution.runs r
JOIN ad_execution.workflows w
  USING (job_id, revision, store_id)
WHERE r.job_id = $1 AND r.revision = $2
"""


def _stdlib_uuid(value) -> UUID:
    return UUID(str(value))


class SQLAdmissionSourceProvider:
    """PR #115-aligned read-only candidate discovery using `idempotent_contention`."""

    def __init__(
        self,
        executor_repository: V6ExecutionRepository,
        source_reader: JobSourceReader,
        *,
        scan_multiplier: int = 5,
        store_id: UUID | None = None,
        job_id: UUID | None = None,
    ):
        if type(executor_repository) is not V6ExecutionRepository:
            raise ValueError('V6ExecutionRepository is required.')
        if type(source_reader) is not JobSourceReader:
            raise ValueError('JobSourceReader with SourceReaderDatabase is required.')
        if executor_repository.pool is source_reader.database.pool:
            raise ValueError('Executor and source-reader pools must remain strictly separate.')
        positive(scan_multiplier, 20)
        if ((store_id is not None and not isinstance(store_id, UUID))
                or (job_id is not None and not isinstance(job_id, UUID))
                or (job_id is not None and store_id is None)):
            raise ValueError('Admission scope requires a store and optional job UUID.')
        self.executor_repository = executor_repository
        self.source_reader = source_reader
        self.scan_multiplier = scan_multiplier
        self._scan_after = None
        self.store_id, self.job_id = store_id, job_id

    async def _fetch_candidates(self, connection, limit, after):
        if self.store_id is not None:
            return await connection.fetch(
                SCOPED_ACCEPTED_JOBS_SQL, limit, after, self.store_id, self.job_id)
        return await connection.fetch(UNREGISTERED_ACCEPTED_JOBS_SQL, limit, after)

    async def claim_accepted_batch(self, worker_id: str, limit: int) -> tuple[AdmissionClaim, ...]:
        positive(limit, 100)
        scan_limit = min(limit * self.scan_multiplier, 100)
        async with self.executor_repository.transaction() as connection:
            rows = await self._fetch_candidates(connection, scan_limit, self._scan_after)
            if not rows and self._scan_after is not None:
                self._scan_after = None
                rows = await self._fetch_candidates(connection, scan_limit, None)
        if not rows:
            self._scan_after = None
            return ()

        claims: list[AdmissionClaim] = []
        for row in rows:
            if len(claims) >= limit:
                break
            job_id = _stdlib_uuid(row['id'])
            # Advance over every inspected row, including denied/unready jobs.
            # This cursor is fairness state, never an exclusive lease.
            self._scan_after = job_id
            store_id = _stdlib_uuid(row['store_id'])
            if ((self.store_id is not None and store_id != self.store_id)
                    or (self.job_id is not None and job_id != self.job_id)):
                raise ExecutionError('ADMISSION_SCOPE_MISMATCH')
            try:
                completed = await self.source_reader.resolve_job_source(store_id, job_id)
            except OwnerError as error:
                if error.code == 'JOB_SOURCE_NOT_READY':
                    continue
                raise

            source_asset_id = _stdlib_uuid(completed.source_asset_id)
            async with self.source_reader.database.transaction(store_id=store_id, job_id=job_id) as source_conn:
                meta = await source_conn.fetchrow(
                    SOURCE_READINESS_SQL,
                    store_id,
                    job_id,
                    source_asset_id,
                )
            if (
                meta is None
                or _stdlib_uuid(meta['store_id']) != store_id
                or meta['state'] != 'completed'
                or meta['stored_at'] is None
                or meta['revoked_at'] is not None
                or meta['sha256'] != completed.source_sha256
                or meta['content_type'] != 'image/jpeg'
                or meta['object_key'] != original_key(store_id, source_asset_id)
            ):
                continue

            normalized_completed = type(completed)(
                store_id=store_id,
                job_id=job_id,
                source_asset_id=source_asset_id,
                source_sha256=completed.source_sha256,
                content_type=completed.content_type,
                byte_length=completed.byte_length,
                width=completed.width,
                height=completed.height,
                object_key=completed.object_key,
                store_intro=completed.store_intro,
                featured_description=completed.featured_description,
            )
            snapshot = InputSnapshot.model_validate_json(row['input_snapshot'])
            job_view = JobView(
                id=str(job_id),
                store_id=str(store_id),
                state=row['state'],
                version=row['version'],
                input_snapshot=snapshot,
                created_at=meta['stored_at'],
                updated_at=meta['stored_at'],
            )
            asset = AdmissionSourceAsset(
                asset_id=source_asset_id,
                store_id=store_id,
                purpose='ad_source',
                upload_status=meta['state'],
                content_type=meta['content_type'],
                source_sha256=meta['sha256'],
                byte_length=meta['byte_length'],
                stored_at=meta['stored_at'],
                revoked_at=meta['revoked_at'],
                deleted_at=None,
            )
            candidate = AcceptedAdJobCandidate(
                job_id=job_id,
                store_id=store_id,
                state=row['state'],
                expected_revision=0,
                source_asset=asset,
                featured_description=normalized_completed.featured_description,
                store_intro=normalized_completed.store_intro,
                job_view=job_view,
                completed_source=normalized_completed,
            )
            claims.append(
                AdmissionClaim(
                    candidate=candidate,
                    claimed_by=worker_id,
                    claim_mode='idempotent_contention',
                )
            )
        return tuple(claims)

    async def release_claim(self, claim: AdmissionClaim, *, outcome: str) -> None:
        # idempotent_contention holds no cross-transaction DB lock.
        return None


class SQLRegistrationInspector:
    """Reads persisted ad_execution.runs + workflows to verify REVISION_CONFLICT replay."""

    def __init__(self, executor_repository: V6ExecutionRepository):
        if type(executor_repository) is not V6ExecutionRepository:
            raise ValueError('V6ExecutionRepository is required.')
        self.executor_repository = executor_repository

    async def get_registration(
        self, job_id: UUID, revision: int
    ) -> ExistingRegistrationRecord | None:
        if not isinstance(job_id, UUID):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        positive(revision, 2147483647)
        async with self.executor_repository.transaction() as connection:
            row = await connection.fetchrow(EXISTING_REGISTRATION_SQL, job_id, revision)
        if row is None:
            return None

        engine = EnginePin(row['engine_version'], row['engine_package_sha256'])
        budgets = Budgets(
            total_seconds=row['total_seconds'],
            generation_seconds=row['generation_seconds'],
            storage_seconds=row['storage_seconds'],
            max_attempts=row['max_attempts'],
        )
        plan = WorkflowPlan(
            engine=engine,
            brief_seconds=row['brief_seconds'],
            image_submit_seconds=row['image_submit_seconds'],
            post_seconds=row['post_seconds'],
        )
        prepared_raw = json.loads(row['prepared_input']) if isinstance(row['prepared_input'], str) else row['prepared_input']
        prepared_req = prepared_raw.get('request', prepared_raw) if isinstance(prepared_raw, dict) else {}
        store_intro = prepared_req.get('store', {}).get('intro') if isinstance(prepared_req.get('store'), dict) else None
        featured_desc = (
            prepared_req.get('today', {}).get('featured', {}).get('description')
            if isinstance(prepared_req.get('today'), dict)
            and isinstance(prepared_req.get('today', {}).get('featured'), dict)
            else None
        )
        return ExistingRegistrationRecord(
            job_id=_stdlib_uuid(row['job_id']),
            store_id=_stdlib_uuid(row['store_id']),
            revision=row['revision'],
            source_asset_id=_stdlib_uuid(row['source_asset_id']),
            source_sha256=row['source_sha256'],
            engine=engine,
            budgets=budgets,
            plan=plan,
            request_key=_stdlib_uuid(row['request_key']),
            request_hash=row['request_hash'],
            featured_description=featured_desc,
            store_intro=store_intro,
            image_job_id=_stdlib_uuid(row['image_job_id']),
        )
