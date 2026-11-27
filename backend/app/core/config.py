"""Backend-only database and JWT configuration; keep errors free of credentials."""

import logging
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from dotenv import dotenv_values

ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


def _https_url(value: str):
    try:
        if not isinstance(value, str) or any(char.isspace() or ord(char) < 32 for char in value):
            raise ValueError
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError
        return parsed
    except (ValueError, TypeError, AttributeError):
        raise ConfigurationError("JWT URLs must be valid HTTPS URLs without credentials or query.") from None


class ConfigurationError(ValueError):
    """A configuration error whose message is safe to display."""


@dataclass(frozen=True, repr=False)
class JwtSettings:
    project_url: str
    audience: str
    algorithms: tuple[str, ...]
    issuer: str | None = None
    jwks_url: str | None = None
    cache_ttl: float = 300.0
    refresh_cooldown: float = 30.0
    request_timeout: float = 5.0

    def __post_init__(self):
        base = _https_url(self.project_url)
        if base.path not in {"", "/"}:
            raise ConfigurationError("SUPABASE_URL must be the project origin.")
        root = self.project_url.rstrip("/")
        issuer = self.issuer or root + "/auth/v1"
        _https_url(issuer)
        jwks_url = self.jwks_url or root + "/auth/v1/.well-known/jwks.json"
        jwks = _https_url(jwks_url)
        if ((base.hostname, base.port or 443) != (jwks.hostname, jwks.port or 443)
                or jwks.path != "/auth/v1/.well-known/jwks.json"):
            raise ConfigurationError("JWKS must use the configured project's HTTPS JWKS endpoint.")
        if (not isinstance(self.audience, str) or not self.audience.strip()
                or self.audience != self.audience.strip() or len(self.audience) > 256):
            raise ConfigurationError("SUPABASE_JWT_AUDIENCE must be explicitly configured.")
        if (not isinstance(self.algorithms, tuple) or not self.algorithms
                or any(not isinstance(value, str) or value not in {"ES256", "RS256"}
                       for value in self.algorithms)
                or len(set(self.algorithms)) != len(self.algorithms)):
            raise ConfigurationError("JWT algorithms must be an explicit subset of ES256 and RS256.")
        for value, upper in ((self.cache_ttl, 600), (self.refresh_cooldown, 600),
                             (self.request_timeout, 30)):
            if type(value) not in {int, float} or not math.isfinite(value) or not 0 < value <= upper:
                raise ConfigurationError("JWT cache and request limits must be bounded positive numbers.")
        if self.refresh_cooldown > self.cache_ttl:
            raise ConfigurationError("JWT refresh cooldown must not exceed cache TTL.")
        object.__setattr__(self, "issuer", issuer)
        object.__setattr__(self, "jwks_url", jwks_url)


@dataclass(frozen=True)
class DatabaseSettings:
    host: str = field(repr=False)
    port: int
    user: str = field(repr=False)
    password: str = field(repr=False)
    database: str = field(repr=False)
    ssl_root_cert: Path | None = field(default=None, repr=False)
    pool_max_size: int = 5
    connect_timeout: float = 10.0
    command_timeout: float = 5.0


def _positive_number(values: Mapping[str, str | None], name: str, default: float) -> float:
    try:
        value = float(values.get(name) or default)
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, TypeError):
        raise ConfigurationError(f"{name} must be a finite positive number.") from None
    return value


def _read_environment(
    env_file: Path | None = ROOT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str | None]:
    try:
        values = dict(
            dotenv_values(env_file, encoding="utf-8-sig", interpolate=False)
            if env_file is not None
            else {}
        )
    except (OSError, UnicodeError):
        raise ConfigurationError("The backend environment file could not be read.") from None
    values.update(os.environ if environ is None else environ)
    return values


def load_log_level(
    env_file: Path | None = ROOT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Validate logging configuration without echoing an invalid environment value."""
    values = _read_environment(env_file, environ)
    name = (values.get("LOG_LEVEL") or "INFO").strip().upper()
    levels = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }
    if name not in levels:
        raise ConfigurationError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL.")
    return levels[name]


def load_jwt_settings(
    env_file: Path | None = ROOT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> JwtSettings:
    """Load explicit verifier policy; do not guess audience or algorithms from a token."""
    values = _read_environment(env_file, environ)
    required = ("SUPABASE_URL", "SUPABASE_JWT_AUDIENCE", "SUPABASE_JWT_ALGORITHMS")
    if any(not values.get(name) for name in required):
        raise ConfigurationError("JWT verification requires SUPABASE_URL, audience and algorithms.")
    return JwtSettings(
        project_url=values["SUPABASE_URL"],
        audience=values["SUPABASE_JWT_AUDIENCE"],
        algorithms=tuple(part.strip() for part in values["SUPABASE_JWT_ALGORITHMS"].split(",")),
        issuer=values.get("SUPABASE_JWT_ISSUER"),
        jwks_url=values.get("SUPABASE_JWKS_URL"),
    )


def load_database_settings(
    env_file: Path | None = ROOT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> DatabaseSettings:
    """Read the local env file without interpolation; process env takes precedence."""
    values = _read_environment(env_file, environ)
    uri = values.get("DATABASE_URL")
    if not uri or not uri.strip():
        raise ConfigurationError("DATABASE_URL is required.")

    try:
        if any(char.isspace() for char in uri) or re.search(r"%(?![0-9a-fA-F]{2})", uri):
            raise ValueError
        parsed = urlsplit(uri)
        port = 5432 if parsed.port is None else parsed.port
        if (
            parsed.scheme not in {"postgres", "postgresql"}
            or not parsed.hostname
            or not parsed.username
            or not parsed.password
            or parsed.path in {"", "/"}
            or parsed.fragment
            or not 1 <= port <= 65535
        ):
            raise ValueError
        pairs = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
        if len({key for key, _ in pairs}) != len(pairs):
            raise ValueError
    except ValueError:
        raise ConfigurationError("DATABASE_URL must be a valid PostgreSQL connection URI.") from None

    query = dict(pairs)
    if set(query) - {"sslmode", "sslrootcert", "pgbouncer"}:
        raise ConfigurationError("DATABASE_URL contains unsupported connection parameters.")
    if query.get("sslmode", "verify-full") != "verify-full":
        raise ConfigurationError("DATABASE_URL sslmode must be verify-full.")
    if "pgbouncer" in query and query["pgbouncer"] not in {"true", "false"}:
        raise ConfigurationError("DATABASE_URL pgbouncer must be true or false.")
    # pgbouncer is a client hint, not a PostgreSQL startup parameter. It is not forwarded.
    root_cert = values.get("DATABASE_SSL_ROOT_CERT") or query.get("sslrootcert")
    if root_cert and root_cert != "system":
        root_path = Path(root_cert).expanduser()
        if not root_path.is_absolute():
            root_path = ((env_file.parent if env_file else Path.cwd()) / root_path).resolve()
    else:
        root_path = None

    try:
        pool_max_size = int(values.get("DATABASE_POOL_MAX_SIZE") or "5")
        if not 1 <= pool_max_size <= 20:
            raise ValueError
    except (TypeError, ValueError):
        raise ConfigurationError("DATABASE_POOL_MAX_SIZE must be an integer between 1 and 20.") from None

    return DatabaseSettings(
        host=parsed.hostname,
        port=port,
        user=unquote(parsed.username),
        password=unquote(parsed.password),
        database=unquote(parsed.path[1:]),
        ssl_root_cert=root_path,
        pool_max_size=pool_max_size,
        connect_timeout=_positive_number(values, "DATABASE_CONNECT_TIMEOUT_SECONDS", 10.0),
        command_timeout=_positive_number(values, "DATABASE_COMMAND_TIMEOUT_SECONDS", 5.0),
    )
