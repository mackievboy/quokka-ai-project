"""Quokka AI backend application entry point."""

from fastapi import FastAPI

app = FastAPI(title="Quokka AI Backend")


@app.get("/health")
def health() -> dict[str, str]:
    """Return the service health status."""
    return {"status": "ok"}
