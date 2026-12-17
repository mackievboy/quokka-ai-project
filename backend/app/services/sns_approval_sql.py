"""Explicit owner publish-JPEG registration and sns_publish.approvals issuer.

Strictly separated from:
- #115 public.owner_source_assets / quokka-dev-owner-sources
- quokka_sns_publisher_login (which has zero write access to sns_publish.approvals)
"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import re
from uuid import UUID, uuid4

import asyncpg

from app.schemas.ad_jobs import InputSnapshot, canonical_id
from app.security.store_access import CONTEXT_SQL, METADATA_SQL, OwnerError
from app.services.ad_execution import ExecutionError
from app.services.publish_jpeg_converter import (
    ConvertedPublishJPEG,
    JPEG_EOI,
    JPEG_SOI,
    MAX_PUBLISH_JPEG_BYTES,
    PublishJPEGConverter,
)
from app.services.sns_publication import (
    PublicationError,
    aware,
    digest,
    fingerprint,
    identifier,
    require,
)

IDEMPOTENCY_KEY_RE = re.compile(r'^[A-Za-z0-9._:-]{16,128}$')
APPROVAL_REQUEST_KEYS = frozenset({
    'revision',
    'sns_attempt',
    'publish_asset_id',
    'publish_asset_sha256',
    'source_png_sha256',
    'caption_sha256',
})
BLOCKING_REQUEST_STATES = frozenset({'sending', 'unknown', 'published_id_unknown', 'published'})

PUBLISH_ASSET_COLUMNS = {
    'id', 'store_id', 'job_id', 'revision', 'sns_attempt',
    'source_png_sha256', 'asset_sha256', 'object_key', 'content_type',
    'byte_length', 'width', 'height', 'reservation_expires_at',
    'stored_at', 'state', 'revoked_at', 'created_by', 'created_at', 'updated_at',
}
APPROVAL_COLUMNS = {
    'id', 'account_id', 'store_id', 'job_id', 'revision', 'sns_attempt',
    'asset_id', 'asset_sha256', 'source_png_sha256', 'input_snapshot_sha256',
    'approved_by', 'approved_at', 'valid_until', 'revoked_at',
}
APPROVER_SELECTS = {
    ('sns_publish', 'publish_assets'): PUBLISH_ASSET_COLUMNS,
    ('sns_publish', 'approvals'): APPROVAL_COLUMNS,
    ('sns_publish', 'requests'): {'id', 'account_id', 'state'},
    ('sns_publish', 'items'): {
        'request_id', 'approval_id', 'account_id', 'store_id',
        'job_id', 'revision', 'sns_attempt', 'included_order',
    },
    ('public', 'ad_jobs'): {'id', 'store_id', 'input_snapshot'},
    ('public', 'stores'): {'id', 'deleted_at'},
    ('public', 'store_memberships'): {'store_id', 'user_id', 'revoked_at'},
}
APPROVER_TABLE_SELECTS = {
    ('sns_publish', 'publish_assets'),
    ('sns_publish', 'approvals'),
}
APPROVER_INSERTS = {
    'publish_assets': {
        'id', 'store_id', 'job_id', 'revision', 'sns_attempt',
        'source_png_sha256', 'asset_sha256', 'content_type',
        'byte_length', 'width', 'height', 'reservation_expires_at', 'created_by',
    },
    'approvals': {
        'id', 'account_id', 'store_id', 'job_id', 'revision', 'sns_attempt',
        'asset_id', 'asset_sha256', 'source_png_sha256', 'input_snapshot_sha256',
        'approved_by', 'valid_until',
    },
}
APPROVER_UPDATES = {
    'publish_assets': {'stored_at', 'revoked_at', 'updated_at'},
    'approvals': {'revoked_at'},
}


def _utc_z(value: datetime) -> str:
    return aware(value).strftime('%Y-%m-%dT%H:%M:%SZ')


async def audit_sns_approver(connection, *, readonly: bool = False) -> None:
    """Verify exact minimal privileges and FORCE RLS for quokka_sns_approver_login."""
    identity = await connection.fetchrow(CONTEXT_SQL)
    group, login = 'quokka_sns_approver', 'quokka_sns_approver_login'
    roles = json.loads(identity['roles'])
    require(
        identity['current_role'] == login
        and identity['session_role'] == login
        and identity['row_security']
        and identity['read_only'] == readonly
        and len(roles) == 2
        and {r['rolname'] for r in roles} == {group, login}
        and all(
            not any(r[k] for k in ('rolsuper', 'rolbypassrls', 'rolcreaterole',
                                   'rolcreatedb', 'rolreplication'))
            and r['rolcanlogin'] == (r['rolname'] == login)
            for r in roles
        ),
        'PUBLICATION_DATABASE_UNAVAILABLE',
    )
    metadata = await connection.fetchrow(METADATA_SQL)
    columns, tables = json.loads(metadata['columns']), json.loads(metadata['tables'])
    require(
        not metadata['schema_create']
        and not metadata['owns_objects']
        and len(columns) <= 10000
        and len(tables) <= 10000,
        'PUBLICATION_DATABASE_UNAVAILABLE',
    )
    found = set()
    for column in columns:
        key, name = (column['schema_name'], column['table_name']), column['column_name']
        selected = name in APPROVER_SELECTS.get(key, ())
        inserted = key[0] == 'sns_publish' and name in APPROVER_INSERTS.get(key[1], ())
        updated = key[0] == 'sns_publish' and name in APPROVER_UPDATES.get(key[1], ())
        require(
            (column['can_select'], column['can_insert'], column['can_update'], column['can_reference'])
            == (selected, inserted, updated, False),
            'PUBLICATION_DATABASE_UNAVAILABLE',
        )
        if selected:
            found.add((*key, name))
    require(
        found == {(*key, name) for key, names in APPROVER_SELECTS.items() for name in names},
        'PUBLICATION_DATABASE_UNAVAILABLE',
    )
    for table in tables:
        key = table['schema_name'], table['table_name']
        require(
            not table['can_write']
            and table['table_select'] == (key in APPROVER_TABLE_SELECTS),
            'PUBLICATION_DATABASE_UNAVAILABLE',
        )
        if key in APPROVER_SELECTS:
            require(
                table['relkind'] == 'r'
                and table['relrowsecurity']
                and table['relforcerowsecurity'],
                'PUBLICATION_DATABASE_UNAVAILABLE',
            )
    functions = await connection.fetch(
        "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
        "WHERE n.nspname='sns_publish' AND has_function_privilege(session_user,p.oid,'EXECUTE')"
    )
    require(len(functions) == 0, 'PUBLICATION_DATABASE_UNAVAILABLE')


@dataclass(frozen=True, repr=False)
class PublishAssetBinding:
    store_id: UUID
    asset_id: UUID
    asset_sha256: str


@dataclass(frozen=True, repr=False)
class PublishAssetArtifact:
    """R2PrivateStore-compatible immutable publish JPEG artifact."""
    byte_length: int
    sha256: str
    content_type: str = 'image/jpeg'

    def __post_init__(self):
        if (type(self.byte_length) is not int or not (4 <= self.byte_length <= MAX_PUBLISH_JPEG_BYTES)
                or self.content_type != 'image/jpeg'):
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
        try:
            digest(self.sha256)
        except PublicationError:
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH') from None

    def object_key(self, binding: PublishAssetBinding) -> str:
        if (type(binding) is not PublishAssetBinding
                or not isinstance(binding.store_id, UUID)
                or not isinstance(binding.asset_id, UUID)
                or binding.asset_sha256 != self.sha256):
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
        return f'stores/{binding.store_id}/publish-jpegs/{binding.asset_id}/{binding.asset_sha256}.jpg'

    def verify(self, body: bytes, content_type: str) -> None:
        if (content_type != self.content_type
                or type(body) is not bytes
                or len(body) != self.byte_length
                or not body.startswith(JPEG_SOI)
                or not body.endswith(JPEG_EOI)
                or not hmac.compare_digest(hashlib.sha256(body).hexdigest(), self.sha256)):
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')


async def _fetch_private_bytes(storage, binding: PublishAssetBinding,
                               artifact: PublishAssetArtifact, remaining: float) -> bytes:
    """Support both R2PrivateStore.fetch (#115+) and PR #114 R2PrivateStore._request."""
    if hasattr(storage, 'fetch') and callable(storage.fetch):
        body = await storage.fetch(binding, artifact, remaining)
    else:
        key = artifact.object_key(binding)
        async with asyncio.timeout(remaining):
            body = await storage._request('GET', key, artifact, b'', remaining)
        if body is None:
            raise ExecutionError('STORAGE_NOT_OBSERVED')
    artifact.verify(body, artifact.content_type)
    return body


class ApproverDatabase:
    """Bounded transaction scope for quokka_sns_approver_login with actor/store RLS context."""
    def __init__(self, pool, *, db_timeout: float = 5):
        require(
            type(db_timeout) in (int, float) and math.isfinite(db_timeout) and 0 < db_timeout <= 10,
            'INVALID_PUBLICATION_CONFIGURATION',
        )
        self.pool = pool
        self.db_timeout = db_timeout

    @asynccontextmanager
    async def transaction(self, actor: UUID, store_id: UUID, *, readonly: bool = False):
        require(isinstance(actor, UUID) and isinstance(store_id, UUID), 'NOT_AUTHORIZED')
        try:
            async with asyncio.timeout(self.db_timeout):
                async with self.pool.acquire(timeout=self.db_timeout) as connection:
                    async with connection.transaction(readonly=readonly):
                        if not readonly:
                            await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_sns_approver(connection, readonly=readonly)
                        await connection.execute(
                            "SELECT set_config('app.current_actor_id', $1, true), "
                            "set_config('app.current_store_id', $2, true)",
                            str(actor),
                            str(store_id),
                        )
                        yield connection
        except PublicationError:
            raise
        except asyncpg.UniqueViolationError:
            raise PublicationError('DUPLICATE_PUBLICATION') from None
        except Exception:
            raise PublicationError('PUBLICATION_DATABASE_UNAVAILABLE') from None


class PublishAssetRepository:
    """SQL repository for sns_publish.publish_assets and approver snapshot reads."""
    def __init__(self, database: ApproverDatabase):
        self.database = database

    async def load_job_snapshot(self, actor: UUID, store_id: UUID, job_id: UUID) -> dict:
        async with self.database.transaction(actor, store_id, readonly=True) as db:
            raw = await db.fetchval(
                'SELECT input_snapshot FROM public.ad_jobs WHERE store_id=$1 AND id=$2',
                store_id,
                job_id,
            )
            require(raw is not None, 'NOT_AUTHORIZED')
            return json.loads(raw) if isinstance(raw, str) else raw

    async def get_current(
        self,
        actor: UUID,
        store_id: UUID,
        job_id: UUID,
        *,
        revision: int,
        sns_attempt: int,
        source_png_sha256: str,
    ) -> dict | None:
        async with self.database.transaction(actor, store_id, readonly=True) as db:
            row = await db.fetchrow(
                """
                SELECT * FROM sns_publish.publish_assets
                WHERE store_id=$1 AND job_id=$2 AND revision=$3
                  AND sns_attempt=$4 AND source_png_sha256=$5
                  AND stored_at IS NOT NULL AND revoked_at IS NULL
                """,
                store_id,
                job_id,
                revision,
                sns_attempt,
                source_png_sha256,
            )
            return dict(row) if row is not None else None

    async def reserve(
        self,
        actor: UUID,
        store_id: UUID,
        job_id: UUID,
        *,
        revision: int,
        sns_attempt: int,
        source_png_sha256: str,
        converted: ConvertedPublishJPEG,
        reservation_seconds: int,
    ) -> tuple[dict, bool]:
        """Reserve or reuse a pending row; returns (row, already_completed)."""
        async with self.database.transaction(actor, store_id, readonly=False) as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('sns_publish_asset:' || $1 || ':' || $2, 0))",
                str(store_id),
                str(job_id),
            )
            now = await db.fetchval('SELECT clock_timestamp()')
            existing = await db.fetchrow(
                """
                SELECT * FROM sns_publish.publish_assets
                WHERE store_id=$1 AND job_id=$2 AND revision=$3
                  AND sns_attempt=$4 AND source_png_sha256=$5
                  AND revoked_at IS NULL
                FOR UPDATE
                """,
                store_id,
                job_id,
                revision,
                sns_attempt,
                source_png_sha256,
            )
            if existing is not None:
                if existing['stored_at'] is not None:
                    return dict(existing), True
                if (existing['reservation_expires_at'] > now
                        and existing['asset_sha256'] == converted.asset_sha256
                        and existing['byte_length'] == converted.byte_length
                        and existing['width'] == converted.width
                        and existing['height'] == converted.height):
                    return dict(existing), False
                await db.execute(
                    'UPDATE sns_publish.publish_assets SET revoked_at=clock_timestamp() '
                    'WHERE id=$1 AND revoked_at IS NULL',
                    existing['id'],
                )
            expires_at = now + timedelta(seconds=reservation_seconds)
            inserted = await db.fetchrow(
                """
                INSERT INTO sns_publish.publish_assets(
                    id, store_id, job_id, revision, sns_attempt,
                    source_png_sha256, asset_sha256, content_type,
                    byte_length, width, height, reservation_expires_at, created_by
                )
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
                RETURNING *
                """,
                uuid4(),
                store_id,
                job_id,
                revision,
                sns_attempt,
                source_png_sha256,
                converted.asset_sha256,
                converted.content_type,
                converted.byte_length,
                converted.width,
                converted.height,
                expires_at,
                actor,
            )
            require(inserted is not None, 'PUBLICATION_DATABASE_UNAVAILABLE')
            return dict(inserted), False

    async def complete(
        self,
        actor: UUID,
        store_id: UUID,
        asset_id: UUID,
        *,
        expected_sha256: str,
    ) -> tuple[dict, bool]:
        """Mark pending asset completed; returns (row, already_completed_by_peer)."""
        async with self.database.transaction(actor, store_id, readonly=False) as db:
            row = await db.fetchrow(
                """
                UPDATE sns_publish.publish_assets
                SET stored_at=clock_timestamp()
                WHERE id=$1 AND store_id=$2 AND asset_sha256=$3
                  AND stored_at IS NULL AND revoked_at IS NULL
                RETURNING *
                """,
                asset_id,
                store_id,
                expected_sha256,
            )
            if row is not None:
                return dict(row), False
            current = await db.fetchrow(
                """
                SELECT * FROM sns_publish.publish_assets
                WHERE id=$1 AND store_id=$2 AND asset_sha256=$3
                  AND stored_at IS NOT NULL AND revoked_at IS NULL
                """,
                asset_id,
                store_id,
                expected_sha256,
            )
            require(current is not None, 'INPUT_CHANGED')
            return dict(current), True


def _extract_eligible_sns_state(store_id: UUID, view: dict | None) -> tuple[int, int, object, dict]:
    """Validate confirmed, publish-eligible, non-archive sns_final PNG state."""
    require(
        view is not None
        and view.get('state') == 'stored'
        and not view.get('mode')
        and view.get('publish_eligible', True) is True,
        'NOT_AUTHORIZED',
    )
    result = view.get('confirmed_result')
    revision = view.get('confirmed_revision')
    sns_channels = [
        c['attempt'] for c in view.get('channels', ())
        if c.get('channel') == 'sns' and c.get('state') == 'stored'
    ]
    png = (view.get('assets') or {}).get('sns_final')
    require(
        result is not None
        and type(revision) is int
        and revision > 0
        and result.get('revision') == revision == view.get('current_revision')
        and len(sns_channels) == 1
        and type(sns_channels[0]) is int
        and sns_channels[0] > 0
        and png is not None
        and getattr(png, 'content_type', None) == 'image/png',
        'NOT_AUTHORIZED',
    )
    digest(png.sha256)
    return revision, sns_channels[0], png, result


def compute_publish_content(store_id: UUID, result: dict, snapshot: dict) -> tuple[dict, str, str, datetime]:
    """Build exact normalized content matching sns_owner.approved_input()."""
    try:
        source = InputSnapshot.model_validate_json(json.dumps(snapshot, allow_nan=False))
    except Exception:
        raise PublicationError('INPUT_CHANGED') from None
    require(
        source.store.id == str(store_id)
        and bool(source.session.place_name)
        and bool(result.get('instagram_caption'))
        and type(result.get('hashtags')) is list,
        'INPUT_CHANGED',
    )
    content = dict(
        name=source.store.name,
        place=source.session.place_name,
        start_at=source.session.start_at.isoformat(),
        end_at=source.session.end_at.isoformat(),
        post=result['instagram_caption'],
        hashtags=result['hashtags'],
    )
    return content, fingerprint(content), fingerprint(snapshot), aware(source.session.end_at)


def validate_approval_payload(payload: object) -> dict:
    """Strictly parse and validate POST /instagram/approval 6-field binding body."""
    if type(payload) is not dict or set(payload) != APPROVAL_REQUEST_KEYS:
        raise PublicationError('VALIDATION_ERROR')
    revision = payload['revision']
    sns_attempt = payload['sns_attempt']
    if (type(revision) is not int or not (0 < revision <= 2147483647)
            or type(sns_attempt) is not int or not (0 < sns_attempt <= 2147483647)):
        raise PublicationError('VALIDATION_ERROR')
    raw_asset_id = payload['publish_asset_id']
    if type(raw_asset_id) is not str:
        raise PublicationError('VALIDATION_ERROR')
    try:
        publish_asset_id = UUID(canonical_id(raw_asset_id))
    except ValueError:
        raise PublicationError('VALIDATION_ERROR') from None
    hashes = {}
    for field_name in ('publish_asset_sha256', 'source_png_sha256', 'caption_sha256'):
        value = payload[field_name]
        if type(value) is not str or re.fullmatch(r'[0-9a-f]{64}', value) is None:
            raise PublicationError('VALIDATION_ERROR')
        hashes[field_name] = value
    return {
        'revision': revision,
        'sns_attempt': sns_attempt,
        'publish_asset_id': publish_asset_id,
        'publish_asset_sha256': hashes['publish_asset_sha256'],
        'source_png_sha256': hashes['source_png_sha256'],
        'caption_sha256': hashes['caption_sha256'],
    }


def _publish_asset_dto(row: dict, *, store_id: UUID, job_id: UUID, caption_sha256: str) -> dict:
    return {
        'id': str(row['id']),
        'store_id': str(row['store_id']),
        'job_id': str(row['job_id']),
        'revision': row['revision'],
        'sns_attempt': row['sns_attempt'],
        'source_png_sha256': row['source_png_sha256'],
        'asset_sha256': row['asset_sha256'],
        'content_type': row['content_type'],
        'byte_length': row['byte_length'],
        'width': row['width'],
        'height': row['height'],
        'caption_sha256': caption_sha256,
        'preview_uri': f'/owner/stores/{store_id}/ad-jobs/{job_id}/instagram/publish-asset/content',
        'stored_at': _utc_z(row['stored_at']),
    }


def _approval_dto(row: dict, *, caption_sha256: str) -> dict:
    return {
        'approval_id': str(row['id']),
        'store_id': str(row['store_id']),
        'job_id': str(row['job_id']),
        'revision': row['revision'],
        'sns_attempt': row['sns_attempt'],
        'publish_asset_id': str(row['asset_id']),
        'publish_asset_sha256': row['asset_sha256'],
        'source_png_sha256': row['source_png_sha256'],
        'caption_sha256': caption_sha256,
        'approved_at': _utc_z(row['approved_at']),
        'valid_until': _utc_z(row['valid_until']),
        'revoked_at': None if row['revoked_at'] is None else _utc_z(row['revoked_at']),
    }


class ApprovalIssuerService:
    """Owner-facing publish-asset conversion/preview and explicit approval issuer."""
    def __init__(
        self,
        *,
        results,
        owner_result_images,
        approver_db: ApproverDatabase,
        publish_storage,
        publish_read_storage=None,
        account: str,
        converter: PublishJPEGConverter | None = None,
        approval_ttl_seconds: int = 3600,
        reservation_seconds: int = 300,
        storage_timeout_seconds: float = 15.0,
        clock=None,
    ):
        require(
            results is not None
            and owner_result_images is not None
            and isinstance(approver_db, ApproverDatabase)
            and publish_storage is not None
            and type(approval_ttl_seconds) is int and 60 <= approval_ttl_seconds <= 86400
            and type(reservation_seconds) is int and 30 <= reservation_seconds <= 3600
            and type(storage_timeout_seconds) in (int, float)
            and math.isfinite(storage_timeout_seconds) and 1 <= storage_timeout_seconds <= 60,
            'INVALID_PUBLICATION_CONFIGURATION',
        )
        self.results = results
        self.owner_result_images = owner_result_images
        self.approver_db = approver_db
        self.assets = PublishAssetRepository(approver_db)
        self.publish_storage = publish_storage
        self.publish_read_storage = publish_read_storage or publish_storage
        self.account = identifier(account)
        self.converter = converter or PublishJPEGConverter(concurrency=1)
        self.approval_ttl_seconds = approval_ttl_seconds
        self.reservation_seconds = reservation_seconds
        self.storage_timeout_seconds = float(storage_timeout_seconds)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    async def _read_owner_status(self, actor: UUID, store_id: UUID, job_id: UUID, *, include_assets: bool):
        try:
            return await self.results.owner_status(actor, store_id, job_id, include_assets=include_assets)
        except OwnerError as exc:
            if exc.code in ('JOB_NOT_FOUND', 'STORE_NOT_FOUND'):
                raise PublicationError('NOT_AUTHORIZED') from None
            raise PublicationError('PUBLICATION_UNAVAILABLE') from None

    async def create_publish_asset(self, actor: UUID, store_id: UUID, job_id: UUID) -> tuple[dict, bool]:
        """Convert sns_final PNG -> JPEG, store immutably in R2, register completed publish_asset."""
        view = await self._read_owner_status(actor, store_id, job_id, include_assets=True)
        revision, sns_attempt, png, result = _extract_eligible_sns_state(store_id, view)
        snapshot = await self.assets.load_job_snapshot(actor, store_id, job_id)
        _, caption_sha256, _, _ = compute_publish_content(store_id, result, snapshot)

        existing = await self.assets.get_current(
            actor, store_id, job_id,
            revision=revision, sns_attempt=sns_attempt, source_png_sha256=png.sha256,
        )
        if existing is not None:
            return _publish_asset_dto(existing, store_id=store_id, job_id=job_id, caption_sha256=caption_sha256), True

        try:
            png_bytes = await self.owner_result_images.get(png)
        except OwnerError:
            raise PublicationError('PUBLICATION_UNAVAILABLE') from None
        except PublicationError:
            raise
        except Exception:
            raise PublicationError('PUBLICATION_UNAVAILABLE') from None

        if not isinstance(png_bytes, bytes) or not hmac.compare_digest(hashlib.sha256(png_bytes).hexdigest(), png.sha256):
            raise PublicationError('INPUT_CHANGED')

        converted = await self.converter.convert(png_bytes, expected_png_sha256=png.sha256)

        row, already_completed = await self.assets.reserve(
            actor, store_id, job_id,
            revision=revision,
            sns_attempt=sns_attempt,
            source_png_sha256=png.sha256,
            converted=converted,
            reservation_seconds=self.reservation_seconds,
        )
        if already_completed:
            return _publish_asset_dto(row, store_id=store_id, job_id=job_id, caption_sha256=caption_sha256), True

        binding = PublishAssetBinding(store_id=store_id, asset_id=row['id'], asset_sha256=row['asset_sha256'])
        artifact = PublishAssetArtifact(byte_length=row['byte_length'], sha256=row['asset_sha256'])
        try:
            await self.publish_storage.ensure(
                binding,
                artifact,
                converted.body,
                self.storage_timeout_seconds,
                write_deadline=aware(row['reservation_expires_at']),
            )
        except ExecutionError:
            raise PublicationError('PUBLICATION_UNAVAILABLE') from None

        # Recheck confirmed revision/PNG in a fresh read before finalizing DB completion.
        recheck_view = await self._read_owner_status(actor, store_id, job_id, include_assets=True)
        re_rev, re_attempt, re_png, _ = _extract_eligible_sns_state(store_id, recheck_view)
        if (re_rev, re_attempt, re_png.sha256) != (revision, sns_attempt, png.sha256):
            raise PublicationError('INPUT_CHANGED')

        completed, replayed = await self.assets.complete(
            actor, store_id, row['id'], expected_sha256=row['asset_sha256'],
        )
        return _publish_asset_dto(completed, store_id=store_id, job_id=job_id, caption_sha256=caption_sha256), replayed

    async def get_publish_asset_content(self, actor: UUID, store_id: UUID, job_id: UUID) -> bytes:
        """Fetch verified publish JPEG bytes and recheck authority after R2 I/O."""
        view = await self._read_owner_status(actor, store_id, job_id, include_assets=True)
        revision, sns_attempt, png, _ = _extract_eligible_sns_state(store_id, view)
        row = await self.assets.get_current(
            actor, store_id, job_id,
            revision=revision, sns_attempt=sns_attempt, source_png_sha256=png.sha256,
        )
        require(row is not None, 'PUBLICATION_NOT_FOUND')

        binding = PublishAssetBinding(store_id=store_id, asset_id=row['id'], asset_sha256=row['asset_sha256'])
        artifact = PublishAssetArtifact(byte_length=row['byte_length'], sha256=row['asset_sha256'])
        try:
            body = await _fetch_private_bytes(
                self.publish_read_storage, binding, artifact, self.storage_timeout_seconds,
            )
        except ExecutionError:
            raise PublicationError('PUBLICATION_UNAVAILABLE') from None

        # Mandatory post-R2 fresh transaction authority & immutability recheck.
        recheck_view = await self._read_owner_status(actor, store_id, job_id, include_assets=True)
        re_rev, re_attempt, re_png, _ = _extract_eligible_sns_state(store_id, recheck_view)
        if (re_rev, re_attempt, re_png.sha256) != (revision, sns_attempt, png.sha256):
            raise PublicationError('INPUT_CHANGED')
        recheck_row = await self.assets.get_current(
            actor, store_id, job_id,
            revision=revision, sns_attempt=sns_attempt, source_png_sha256=png.sha256,
        )
        if recheck_row is None or recheck_row['id'] != row['id'] or recheck_row['asset_sha256'] != row['asset_sha256']:
            raise PublicationError('INPUT_CHANGED')
        return body

    async def issue_approval(
        self,
        actor: UUID,
        store_id: UUID,
        job_id: UUID,
        payload: object,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[dict, bool]:
        """Explicitly issue sns_publish.approvals after verifying all 6 server-computed bindings."""
        if idempotency_key is not None:
            if type(idempotency_key) is not str or IDEMPOTENCY_KEY_RE.fullmatch(idempotency_key) is None:
                raise PublicationError('VALIDATION_ERROR')
        claimed = validate_approval_payload(payload)

        view = await self._read_owner_status(actor, store_id, job_id, include_assets=True)
        revision, sns_attempt, png, result = _extract_eligible_sns_state(store_id, view)
        snapshot = await self.assets.load_job_snapshot(actor, store_id, job_id)
        _, caption_sha256, input_snapshot_sha256, session_end_at = compute_publish_content(
            store_id, result, snapshot,
        )
        publish_asset = await self.assets.get_current(
            actor, store_id, job_id,
            revision=revision, sns_attempt=sns_attempt, source_png_sha256=png.sha256,
        )
        if publish_asset is None:
            raise PublicationError('INPUT_CHANGED')

        # Strictly verify all 6 owner-confirmed fields against server-computed values.
        require(
            claimed['revision'] == revision
            and claimed['sns_attempt'] == sns_attempt
            and claimed['publish_asset_id'] == publish_asset['id']
            and hmac.compare_digest(claimed['publish_asset_sha256'], publish_asset['asset_sha256'])
            and hmac.compare_digest(claimed['source_png_sha256'], png.sha256)
            and hmac.compare_digest(claimed['caption_sha256'], caption_sha256),
            'INPUT_CHANGED',
        )

        async with self.approver_db.transaction(actor, store_id, readonly=False) as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('sns_source:' || $1 || ':' || $2, 0))",
                self.account,
                str(job_id),
            )
            now = await db.fetchval('SELECT clock_timestamp()')
            valid_until = min(now + timedelta(seconds=self.approval_ttl_seconds), session_end_at)
            require(valid_until > now, 'EXPIRED')

            blocking_rows = await db.fetch(
                """
                SELECT r.state FROM sns_publish.items i
                JOIN sns_publish.requests r ON r.id = i.request_id AND r.account_id = i.account_id
                WHERE i.account_id=$1 AND i.job_id=$2 AND i.revision=$3 AND i.sns_attempt=$4
                  AND r.state = ANY($5::text[])
                """,
                self.account,
                job_id,
                revision,
                sns_attempt,
                list(BLOCKING_REQUEST_STATES),
            )
            if blocking_rows:
                states = {r['state'] for r in blocking_rows}
                if 'sending' in states:
                    raise PublicationError('PUBLICATION_ALREADY_IN_PROGRESS')
                raise PublicationError('PUBLICATION_CONFIRMATION_PENDING')

            existing = await db.fetchrow(
                """
                SELECT * FROM sns_publish.approvals
                WHERE account_id=$1 AND job_id=$2 AND revision=$3 AND sns_attempt=$4
                  AND revoked_at IS NULL
                FOR UPDATE
                """,
                self.account,
                job_id,
                revision,
                sns_attempt,
            )
            if existing is not None:
                same_binding = (
                    existing['approved_by'] == actor
                    and existing['store_id'] == store_id
                    and existing['asset_id'] == publish_asset['id']
                    and existing['asset_sha256'] == publish_asset['asset_sha256']
                    and existing['source_png_sha256'] == png.sha256
                    and existing['input_snapshot_sha256'] == input_snapshot_sha256
                )
                if same_binding and aware(existing['valid_until']) > now:
                    return _approval_dto(existing, caption_sha256=caption_sha256), True
                require(existing['approved_by'] == actor, 'PUBLICATION_ALREADY_IN_PROGRESS')
                await db.execute(
                    'UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() '
                    'WHERE id=$1 AND revoked_at IS NULL',
                    existing['id'],
                )

            inserted = await db.fetchrow(
                """
                INSERT INTO sns_publish.approvals(
                    id, account_id, store_id, job_id, revision, sns_attempt,
                    asset_id, asset_sha256, source_png_sha256, input_snapshot_sha256,
                    approved_by, valid_until
                )
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                RETURNING *
                """,
                uuid4(),
                self.account,
                store_id,
                job_id,
                revision,
                sns_attempt,
                publish_asset['id'],
                publish_asset['asset_sha256'],
                png.sha256,
                input_snapshot_sha256,
                actor,
                valid_until,
            )
            require(inserted is not None, 'PUBLICATION_DATABASE_UNAVAILABLE')
            return _approval_dto(inserted, caption_sha256=caption_sha256), False

    async def revoke_approval(self, actor: UUID, store_id: UUID, job_id: UUID) -> None:
        """Explicitly revoke the caller's active approval prior to sending."""
        await self._read_owner_status(actor, store_id, job_id, include_assets=False)

        async with self.approver_db.transaction(actor, store_id, readonly=False) as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('sns_source:' || $1 || ':' || $2, 0))",
                self.account,
                str(job_id),
            )
            active = await db.fetchrow(
                """
                SELECT * FROM sns_publish.approvals
                WHERE account_id=$1 AND store_id=$2 AND job_id=$3
                  AND approved_by=$4 AND revoked_at IS NULL
                ORDER BY revision DESC, sns_attempt DESC, approved_at DESC
                LIMIT 1
                FOR UPDATE
                """,
                self.account,
                store_id,
                job_id,
                actor,
            )
            require(active is not None, 'PUBLICATION_NOT_FOUND')

            blocking = await db.fetchval(
                """
                SELECT EXISTS(
                    SELECT 1 FROM sns_publish.items i
                    JOIN sns_publish.requests r ON r.id = i.request_id AND r.account_id = i.account_id
                    WHERE i.account_id=$1 AND i.job_id=$2
                      AND (i.approval_id=$3 OR (i.revision=$4 AND i.sns_attempt=$5))
                      AND r.state = ANY($6::text[])
                )
                """,
                self.account,
                job_id,
                active['id'],
                active['revision'],
                active['sns_attempt'],
                list(BLOCKING_REQUEST_STATES),
            )
            require(not blocking, 'PUBLICATION_CONFIRMATION_PENDING')

            updated = await db.fetchval(
                'UPDATE sns_publish.approvals SET revoked_at=clock_timestamp() '
                'WHERE id=$1 AND revoked_at IS NULL RETURNING id',
                active['id'],
            )
            require(updated is not None, 'PUBLICATION_NOT_FOUND')
