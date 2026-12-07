"""Fresh localhost-only migration/RLS/HTTP verification. Reuses isolated PG launcher."""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import ssl
import sys
from uuid import UUID
import asyncpg
import httpx
import test_public_read_postgres as launcher
from app.main import create_app
from app.core.cursor import CursorCodec
from app.security.public_read_db import audit_public_reader, audit_thumbnail_reader
from app.services.public_read_source import PublicReadRuntime
from app.services.public_read_sql import SQLPublicReadSource
from app.services.thumbnail_sql import SQLThumbnailRepository
from app.services.thumbnails import ThumbnailRuntime
from app.services.r2_issuer import R2ReadCredentials

BASE_CHECKS = launcher.run_database_checks
BODY = b"\xff\xd8isolated-synthetic-jpeg\xff\xd9"
SID = UUID("00000000-0000-4000-8000-000000000001")
OTHER = UUID("00000000-0000-4000-8000-000000000002")
AID = UUID("00000000-0000-4000-8000-000000000801")
AID2 = UUID("00000000-0000-4000-8000-000000000802")
AID3 = UUID("00000000-0000-4000-8000-000000000803")

async def run(port, password, certificate):
    await BASE_CHECKS(port,password,certificate)
    context=ssl.create_default_context(cafile=str(certificate))
    options=dict(host="localhost",port=port,database="postgres",password=password,ssl=context)
    admin=await asyncpg.connect(user="postgres",**options)
    image_pool=public_pool=None
    try:
        migration=(launcher.ROOT/"supabase/migrations/202612070001_thumbnail_relay.sql").read_text(encoding="utf-8")
        await admin.execute(migration)
        await admin.execute("ALTER ROLE quokka_public_image_reader PASSWORD '"+password+"'")
        public_pool=await asyncpg.create_pool(user="quokka_public_reader",min_size=0,max_size=1,**options)
        image_pool=await asyncpg.create_pool(user="quokka_public_image_reader",min_size=0,max_size=1,**options)
        async with public_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                assert not (await audit_public_reader(conn)).passed
                assert (await audit_public_reader(conn,thumbnails=True)).passed
                try:
                    async with conn.transaction():
                        await conn.fetch("SELECT object_key FROM public.image_assets")
                except asyncpg.InsufficientPrivilegeError:
                    pass
                else:
                    raise AssertionError("Public JSON reader exposed private storage key")
        async with image_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                assert (await audit_thumbnail_reader(conn)).passed
                for query in ("SELECT name FROM public.stores","UPDATE public.stores SET thumbnail_asset_id=NULL"):
                    try:
                        async with conn.transaction():
                            await conn.execute(query)
                    except (asyncpg.InsufficientPrivilegeError,asyncpg.ReadOnlySQLTransactionError):
                        pass
                    else:
                        raise AssertionError("Image reader permission widened")
        for identity,store_id in ((AID,SID),(AID2,OTHER),(AID3,SID)):
            await admin.execute("INSERT INTO public.image_assets(id,store_id,content_type,byte_length,sha256,width,height,stored_at,is_public_eligible) "
                "VALUES($1,$2,'image/jpeg',$3,$4,512,512,now(),true)",identity,store_id,len(BODY),hashlib.sha256(BODY).hexdigest())
        await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID,SID)
        try:
            async with admin.transaction():
                await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID2,SID)
        except asyncpg.ForeignKeyViolationError:
            pass
        else:
            raise AssertionError("Cross-store reference accepted")
        for query in ("DELETE FROM public.image_assets WHERE id=$1",
                      "UPDATE public.image_assets SET sha256=repeat('0',64) WHERE id=$1"):
            try:
                async with admin.transaction():
                    await admin.execute(query,AID)
            except asyncpg.RaiseError:
                pass
            else:
                raise AssertionError("Immutable asset/tombstone changed")
        repo=SQLThumbnailRepository(image_pool)
        assert await repo.load(SID,AID,5) is not None
        assert await repo.load(OTHER,AID2,5) is None  # private parent
        assert await repo.load(OTHER,AID,5) is None
        class Issuer:
            async def issue_read(self,store_id,asset_id,**kwargs):
                return R2ReadCredentials(f"stores/{store_id}/thumbnails/{asset_id}.jpg",
                    "synthetic-access","synthetic-secret","synthetic-session",
                    datetime.now(timezone.utc)+timedelta(seconds=120))
        class Reader:
            async def read(self,*args):
                assert image_pool.get_idle_size()==1, "DB connection held across HTTP"
                return BODY
        runtime=ThumbnailRuntime(repo,Issuer(),Reader(),1048576)
        source=PublicReadRuntime(SQLPublicReadSource(public_pool,thumbnails=True),
            CursorCodec(b"synthetic-thumbnail-cursor-key"*2,"local","v1",lambda:datetime.now(timezone.utc)),
            thumbnail_origin="https://public.example.invalid")
        app=create_app(public_read_runtime=source,thumbnail_runtime=runtime)
        path=f"/stores/{SID}/thumbnails/{AID}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="https://public.example.invalid") as client:
            result=await client.get(path)
            assert result.status_code==200 and result.content==BODY and result.headers["cache-control"]=="no-store"
            detail=await client.get(f"/stores/{SID}")
            assert detail.status_code==200 and detail.json()["item"]["thumbnail_url"].endswith(path)
            await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID3,SID)
            assert (await client.get(path)).status_code==404
            assert (await client.get(f"/stores/{SID}/thumbnails/{AID3}")).status_code==200
            assert (await client.get(f"/stores/{SID}")).json()["item"]["thumbnail_url"].endswith(str(AID3))
            await admin.execute("UPDATE public.stores SET thumbnail_asset_id=$1 WHERE id=$2",AID,SID)
            await admin.execute("UPDATE public.image_assets SET revoked_at=now() WHERE id=$1",AID)
            assert (await client.get(path,headers={"if-none-match":"*"})).status_code==404
            assert (await client.get(f"/stores/{SID}")).json()["item"]["thumbnail_url"] is None
            try:
                async with admin.transaction():
                    await admin.execute("UPDATE public.image_assets SET revoked_at=NULL WHERE id=$1",AID)
            except asyncpg.RaiseError:
                pass
            else:
                raise AssertionError("Revoked version revived")
            await admin.execute("UPDATE public.stores SET is_public=false WHERE id=$1",SID)
            assert (await client.get(path)).status_code==404
            assert (await client.get(f"/stores/{SID}")).status_code==404
        print("PASS: thumbnail migration, actual role RLS/column isolation, same-store FK, revocation, no DB held across HTTP, public 200 -> 404/null -> private 404",flush=True)
    finally:
        if image_pool is not None:
            await image_pool.close()
        if public_pool is not None:
            await public_pool.close()
        await admin.close()

if __name__=="__main__":
    launcher.run_database_checks=run
    raise SystemExit(launcher.main())
