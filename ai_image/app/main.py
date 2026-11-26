"""Quokka AI image generation service entry point."""

from fastapi import FastAPI

app = FastAPI(title="Quokka AI Image")


@app.get("/health")
def health() -> dict[str, str]:
    """Return the service health status."""
    return {"status": "ok"}
