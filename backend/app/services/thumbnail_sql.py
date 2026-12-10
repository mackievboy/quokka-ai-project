"""Image-role-only lookup. Each load owns a short verified read-only snapshot."""
from app.security.public_read_db import audit_thumbnail_reader
from app.services.thumbnails import ThumbnailAsset, ImageUnavailable

class SQLThumbnailRepository:
    def __init__(self, pool):
        self.pool = pool

    async def load(self, store_id, asset_id, remaining_seconds):
        try:
            async with self.pool.acquire(timeout=remaining_seconds) as connection:
                async with connection.transaction(isolation="repeatable_read", readonly=True):
                    if not (await audit_thumbnail_reader(connection)).passed:
                        raise ImageUnavailable()
                    row = await connection.fetchrow(
                        "SELECT id,store_id,object_key,content_type,byte_length,sha256 FROM public.image_assets "
                        "WHERE store_id=$1 AND id=$2", store_id, asset_id)
                    return ThumbnailAsset(**dict(row)) if row is not None else None
        except ImageUnavailable:
            raise
        except Exception:
            raise ImageUnavailable() from None
