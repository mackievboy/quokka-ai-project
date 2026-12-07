"""Explicit configuration for the internal read-only R2 credential issuer."""

from dataclasses import dataclass
import math
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.core.config import ConfigurationError, ROOT_ENV_FILE, _read_environment

ISSUER_PATH = "/internal/r2/temporary-credentials"


@dataclass(frozen=True, repr=False)
class R2IssuerSettings:
    endpoint: str
    ca_cert: Path
    service_bearer: str
    request_timeout: float = 2.0
    max_response_bytes: int = 65536
    max_connections: int = 5

    def __post_init__(self):
        try:
            if (not isinstance(self.endpoint, str) or not self.endpoint
                    or any(ord(c) <= 32 or ord(c) >= 127 for c in self.endpoint)):
                raise ValueError()
            url = urlsplit(self.endpoint)
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or url.password is not None or url.path != ISSUER_PATH
                    or "?" in self.endpoint or "#" in self.endpoint):
                raise ValueError()
            if url.port is not None and not 1 <= url.port <= 65535:
                raise ValueError()
            httpx.URL(self.endpoint)
            if not isinstance(self.ca_cert, Path) or not self.ca_cert.is_absolute():
                raise ValueError()
            if (not isinstance(self.service_bearer, str) or not 1 <= len(self.service_bearer) <= 4096
                    or any(not 33 <= ord(c) <= 126 for c in self.service_bearer)):
                raise ValueError()
            if (type(self.request_timeout) not in (int, float)
                    or not math.isfinite(self.request_timeout) or not 0 < self.request_timeout <= 2):
                raise ValueError()
            for value, upper in ((self.max_response_bytes, 65536), (self.max_connections, 20)):
                if type(value) is not int or not 0 < value <= upper:
                    raise ValueError()
        except (ValueError, TypeError, OverflowError, httpx.InvalidURL):
            raise ConfigurationError("R2 issuer requires an HTTPS endpoint, absolute CA path and valid secret/budgets.") from None


def load_r2_issuer_settings(env_file=ROOT_ENV_FILE, environ=None) -> R2IssuerSettings:
    """No import-time reads; process environment overrides the optional env file."""
    values = _read_environment(env_file, environ)
    ca_cert = values.get("R2_ISSUER_CA_CERT")
    if not isinstance(ca_cert, str) or not ca_cert.strip():
        raise ConfigurationError("R2_ISSUER_CA_CERT is required.")
    return R2IssuerSettings(endpoint=values.get("R2_ISSUER_URL"), ca_cert=Path(ca_cert),
                            service_bearer=values.get("R2_ISSUER_SERVICE_BEARER"))
