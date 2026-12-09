"""Explicit process configuration for opt-in thumbnail development runtime."""
from dataclasses import dataclass
from urllib.parse import urlsplit
from app.core.config import ConfigurationError, ROOT_ENV_FILE, _read_environment, load_database_settings

def public_origin(value):
    try:
        url = urlsplit(value)
        if (not isinstance(value, str) or not value or any(ord(c) <= 32 for c in value)
            or url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.path not in ("", "/") or "?" in value or "#" in value):
            raise ValueError()
        if url.port is not None and not 0 < url.port <= 65535:
            raise ValueError()
        return value.rstrip("/")
    except (ValueError, TypeError):
        raise ConfigurationError("A verified public HTTPS origin is required.") from None

@dataclass(frozen=True, repr=False)
class ThumbnailSettings:
    endpoint: str
    bucket: str
    max_bytes: int
    origin: str | None

def load_thumbnail_settings(env_file=ROOT_ENV_FILE, environ=None):
    values = _read_environment(env_file, environ)
    enabled = values.get("THUMBNAIL_URLS_ENABLED", "false")
    if enabled not in ("true", "false"):
        raise ConfigurationError("THUMBNAIL_URLS_ENABLED must be true or false.")
    try:
        maximum = int(values.get("THUMBNAIL_MAX_BYTES", "1048576"))
        if not 0 < maximum <= 16777216:
            raise ValueError()
    except (ValueError, TypeError):
        raise ConfigurationError("A bounded positive thumbnail byte budget is required.") from None
    return ThumbnailSettings(values.get("R2_ENDPOINT"), values.get("R2_BUCKET_NAME"), maximum,
        public_origin(values.get("THUMBNAIL_PUBLIC_ORIGIN")) if enabled == "true" else None)

def load_thumbnail_database(env_file=ROOT_ENV_FILE, environ=None):
    values = _read_environment(env_file, environ)
    if not values.get("THUMBNAIL_DATABASE_URL"):
        raise ConfigurationError("THUMBNAIL_DATABASE_URL is required.")
    return load_database_settings(None, {**values, "DATABASE_URL": values["THUMBNAIL_DATABASE_URL"]})
