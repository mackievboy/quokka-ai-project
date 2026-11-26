"""Quokka AI LLM service entry point."""

from fastapi import FastAPI

app = FastAPI(title="Quokka AI LLM")


@app.get("/health")
def health() -> dict[str, str]:
    """Return the service health status."""
    return {"status": "ok"}
