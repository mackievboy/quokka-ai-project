"""Quokka AI backend application entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .core.config import load_database_settings
from .core.database import close_database, open_database


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_database_settings()
    app.state.db_pool = None
    pool = await open_database(settings)
    app.state.db_pool = pool
    try:
        yield
    finally:
        app.state.db_pool = None
        await close_database(pool, settings.connect_timeout)


app = FastAPI(title="Quokka AI Backend", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    """Return the service health status."""
    return {"status": "ok"}
