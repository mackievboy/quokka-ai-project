"""Safe, dry-run-by-default backfill for existing stores missing public thumbnails.

Usage (only after migration 202612180001_store_public_thumbnail_candidate.sql is applied
and explicit operational approval is granted):

  Dry-run (read-only, default):
    python backend/scripts/backfill_store_public_thumbnails.py --dry-run [--store-id <UUID>]

  Apply (generates EXIF-free public thumbnails, uploads to R2, links thumbnail_asset_id):
    python backend/scripts/backfill_store_public_thumbnails.py --apply [--store-id <UUID>]

Required environment variables for --apply:
  - BACKFILL_DATABASE_URL (or DATABASE_URL with SELECT on stores/owner_source_assets and INSERT/UPDATE on image_assets/stores)
  - OWNER_SOURCE_STORAGE_FACTORY (module:factory returning R2PrivateStore for owner sources)
  - OWNER_THUMBNAIL_STORAGE_FACTORY (module:factory returning R2PrivateStore for public thumbnails)
  - THUMBNAIL_MAX_BYTES (optional, default 1048576)
"""
import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone
from importlib import import_module
import os
import re
import sys
from pathlib import Path
from uuid import UUID, uuid4

# Keep the documented `python backend/scripts/...` invocation usable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.logging import configure_logging
from app.core.config import load_database_settings
from app.core.database import close_database, open_database
from app.services.source_assets import SourceArtifact
from app.services.storage import R2PrivateStore
from app.services.store_thumbnails import (
    DEFAULT_THUMBNAIL_MAX_BYTES,
    PublicThumbnailArtifact,
    render_public_thumbnail_jpeg,
    record_thumbnail_event,
)

CANDIDATES_SQL = """
SELECT s.id AS store_id,
       s.name AS store_name,
       s.photo_asset_id AS source_asset_id,
       a.content_type,
       a.byte_length,
       a.sha256
FROM public.stores s
JOIN public.owner_source_assets a
  ON a.id = s.photo_asset_id AND a.store_id = s.id
WHERE s.deleted_at IS NULL
  AND s.photo_asset_id IS NOT NULL
  AND s.thumbnail_asset_id IS NULL
  AND a.state = 'completed'
  AND a.revoked_at IS NULL
  AND ($1::uuid IS NULL OR s.id = $1)
ORDER BY s.created_at, s.id
"""


def _load_factory(env_name: str):
    value = os.environ.get(env_name, "")
    if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*", value) is None:
        raise RuntimeError(f"Reviewed storage factory is required in {env_name}.")
    module, name = value.split(":")
    return getattr(import_module(module), name)


async def run_backfill(*, apply: bool, store_id: UUID | None, timeout_seconds: int) -> int:
    configure_logging(20)
    env = dict(os.environ)
    if env.get("BACKFILL_DATABASE_URL"):
        env["DATABASE_URL"] = env["BACKFILL_DATABASE_URL"]
    settings = load_database_settings(env_file=None, environ=env)
    max_bytes = int(os.environ.get("THUMBNAIL_MAX_BYTES", str(DEFAULT_THUMBNAIL_MAX_BYTES)))

    async with AsyncExitStack() as resources:
        pool = await open_database(settings)
        resources.push_async_callback(close_database, pool, settings.connect_timeout)

        async with pool.acquire(timeout=settings.connect_timeout) as conn:
            candidates = await conn.fetch(CANDIDATES_SQL, store_id)

        print(f"Found {len(candidates)} store(s) with photo_asset_id and missing thumbnail_asset_id.")
        for row in candidates:
            print(f"  - store_id={row['store_id']} source_asset_id={row['source_asset_id']} name={row['store_name']!r}")

        if not apply or not candidates:
            if not apply:
                print("Dry-run complete. No R2 objects or DB rows were modified.")
            return 0

        source_store = await resources.enter_async_context(_load_factory("OWNER_SOURCE_STORAGE_FACTORY")())
        thumb_store = await resources.enter_async_context(_load_factory("OWNER_THUMBNAIL_STORAGE_FACTORY")())
        if not isinstance(source_store, R2PrivateStore) or not isinstance(thumb_store, R2PrivateStore):
            raise RuntimeError("Both storage factories must return R2PrivateStore instances.")

        repaired = 0
        skipped = 0
        failed = 0
        for row in candidates:
            sid = row["store_id"]
            src_id = row["source_asset_id"]
            thumb_artifact = None
            linked = False
            try:
                source_artifact = SourceArtifact(
                    sid, src_id, row["content_type"], row["byte_length"], row["sha256"]
                )
                original_bytes = await source_store.fetch((sid, src_id), source_artifact, timeout_seconds)
                source_artifact.verify(original_bytes, "image/jpeg")

                rendered = await asyncio.to_thread(
                    render_public_thumbnail_jpeg, original_bytes, max_bytes=max_bytes
                )
                thumb_id = uuid4()
                while thumb_id == src_id:
                    thumb_id = uuid4()
                thumb_artifact = PublicThumbnailArtifact(
                    store_id=sid,
                    asset_id=thumb_id,
                    content_type=rendered.content_type,
                    byte_length=rendered.byte_length,
                    sha256=rendered.sha256,
                    width=rendered.width,
                    height=rendered.height,
                )
                record_thumbnail_event(thumb_artifact, 'upload_started')
                await thumb_store.ensure(
                    (sid, thumb_id),
                    thumb_artifact,
                    rendered.body,
                    timeout_seconds,
                    write_deadline=datetime.now(timezone.utc) + timedelta(seconds=120),
                )

                async with pool.acquire(timeout=settings.connect_timeout) as conn:
                    async with conn.transaction():
                        await conn.execute(
                            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                            "management:" + str(sid),
                        )
                        current = await conn.fetchrow(
                            "SELECT photo_asset_id, thumbnail_asset_id FROM public.stores "
                            "WHERE id = $1 AND deleted_at IS NULL FOR UPDATE",
                            sid,
                        )
                        if (
                            current is None
                            or current["photo_asset_id"] != src_id
                            or current["thumbnail_asset_id"] is not None
                        ):
                            skipped += 1
                            record_thumbnail_event(thumb_artifact, 'link_skipped')
                            print(f"  [SKIP] store_id={sid} changed concurrently.")
                            continue
                        await conn.execute(
                            "INSERT INTO public.image_assets "
                            "(id, store_id, kind, content_type, byte_length, sha256, width, height, stored_at, is_public_eligible) "
                            "VALUES ($1, $2, 'store_thumbnail', $3, $4, $5, $6, $7, CURRENT_TIMESTAMP, true)",
                            thumb_id,
                            sid,
                            thumb_artifact.content_type,
                            thumb_artifact.byte_length,
                            thumb_artifact.sha256,
                            thumb_artifact.width,
                            thumb_artifact.height,
                        )
                        await conn.execute(
                            "UPDATE public.stores SET thumbnail_asset_id = $2 WHERE id = $1",
                            sid,
                            thumb_id,
                        )
                linked = True
                record_thumbnail_event(thumb_artifact, 'linked')
                repaired += 1
                print(f"  [OK] store_id={sid} -> thumbnail_asset_id={thumb_id}")
            except asyncio.CancelledError:
                if thumb_artifact is not None and not linked:
                    record_thumbnail_event(thumb_artifact, 'link_uncertain')
                raise
            except Exception as exc:
                if thumb_artifact is not None and not linked:
                    record_thumbnail_event(thumb_artifact, 'link_uncertain')
                failed += 1
                print(f"  [FAIL] store_id={sid}: {type(exc).__name__}", file=sys.stderr)

        print(f"Backfill summary: repaired={repaired}, skipped={skipped}, failed={failed}")
        return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill missing store public thumbnails.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="List candidate stores without modifying data (default).")
    mode.add_argument("--apply", action="store_true", help="Generate thumbnails, upload to R2, and update DB.")
    parser.add_argument("--store-id", type=UUID, default=None, help="Optional single store UUID to process.")
    parser.add_argument("--timeout-seconds", type=int, default=15, help="Per-object R2 timeout in seconds.")
    args = parser.parse_args()
    return asyncio.run(run_backfill(apply=args.apply, store_id=args.store_id, timeout_seconds=args.timeout_seconds))


if __name__ == "__main__":
    raise SystemExit(main())
