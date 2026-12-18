"""Read-only post-login check: Supabase JWT, then the existing owner stores API.

No OAuth exchange, token issuance, database connection or membership writes.
Only the standalone CLI is an entry point; importing this file performs no I/O.
"""
import argparse
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import getpass
from http.cookiejar import CookieJar, DefaultCookiePolicy
import json
import logging
import math
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.core.config import ConfigurationError, load_jwt_settings
from app.schemas.ad_jobs import StorePage, canonical_id
from app.security.errors import AuthenticationUnavailable, InvalidAccessToken
from app.security.jwt import AuthenticatedUser, MAX_TOKEN_BYTES, jwt_verifier

MAX_RESPONSE_BYTES = 32768


class CheckError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__('Owner authentication check failed.')


class QuietParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse otherwise echoes unknown arguments, possibly a misplaced token.
        raise CheckError('CHECK_ARGUMENTS_INVALID')


class NoCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


@dataclass(frozen=True, repr=False)
class CheckSettings:
    api_origin: str
    timeout_seconds: float = 20
    ca_cert: Path | None = None

    def __post_init__(self):
        try:
            value = self.api_origin
            if not isinstance(value, str) or any(ord(c) <= 32 or ord(c) >= 127 for c in value):
                raise ValueError()
            url = urlsplit(value)
            if (url.scheme != 'https' or not url.hostname or url.username is not None
                    or url.password is not None or url.path not in ('', '/')
                    or '?' in value or '#' in value or '\\' in value
                    or (url.port is not None and not 1 <= url.port <= 65535)):
                raise ValueError()
            if (type(self.timeout_seconds) not in (int, float)
                    or not math.isfinite(self.timeout_seconds) or not 0 < self.timeout_seconds <= 30):
                raise ValueError()
            if self.ca_cert is not None and not isinstance(self.ca_cert, Path):
                raise ValueError()
            httpx.URL(value)
            object.__setattr__(self, 'api_origin', value.rstrip('/'))
        except (TypeError, ValueError, httpx.InvalidURL):
            raise CheckError('CHECK_CONFIGURATION_INVALID') from None


def read_token(stream=None):
    stream = sys.stdin if stream is None else stream
    try:
        if stream.isatty():
            # Fail closed if getpass cannot disable terminal echo.
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                value = getpass.getpass('Supabase access token (hidden): ')
        else:
            value = stream.readline(MAX_TOKEN_BYTES + 3).removesuffix('\n').removesuffix('\r')
        if not value or len(value) > MAX_TOKEN_BYTES:
            raise CheckError('TOKEN_INPUT_INVALID')
        return value
    except CheckError:
        raise
    except Exception:
        raise CheckError('TOKEN_INPUT_UNAVAILABLE') from None


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError()


def validate_page(body):
    try:
        data = json.loads(body.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=invalid_constant)
        page = StorePage.model_validate(data)
        if len(page.items) > 1 or (not page.items and page.next_after is not None):
            raise ValueError()
        for item in page.items:
            canonical_id(item.id)
        if page.next_after is not None:
            canonical_id(page.next_after)
            if page.next_after != page.items[-1].id:
                raise ValueError()
        # Do not expose user/store identifiers, names, response bodies or tokens.
        return dict(status='passed', jwt_verified=True, owner_api_authenticated=True,
                    has_store_membership=bool(page.items))
    except Exception:
        raise CheckError('OWNER_RESPONSE_INVALID') from None


async def verify_access(settings, verifier, access_token, *, transport=None):
    """CLI helper: unauthenticated/authenticated GETs; no cookies or retries."""
    stage = 'JWT'
    try:
        context = ssl.create_default_context(cafile=settings.ca_cert)
        async with asyncio.timeout(settings.timeout_seconds):
            principal = await verifier.verify(access_token)
            if not isinstance(principal, AuthenticatedUser):
                raise InvalidAccessToken()
            stage = 'OWNER'
            client = httpx.AsyncClient(verify=context, trust_env=False, follow_redirects=False,
                transport=transport, timeout=httpx.Timeout(settings.timeout_seconds, connect=2),
                limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
                cookies=CookieJar(policy=NoCookies()))
            try:
                async with client.stream('GET', settings.api_origin + '/owner/stores',
                        params={'limit': '1'}, headers={'Accept': 'application/json',
                        'Accept-Encoding': 'identity'}) as probe:
                    if probe.status_code != 401:
                        raise CheckError('OWNER_AUTH_GUARD_FAILED')
                    if 'no-store' not in {part.strip().lower() for part in probe.headers.get('cache-control', '').split(',')}:
                        raise CheckError('OWNER_CACHE_POLICY_FAILED')
                async with client.stream('GET', settings.api_origin + '/owner/stores',
                        params={'limit': '1'}, headers={'Authorization': 'Bearer ' + access_token,
                        'Accept': 'application/json', 'Accept-Encoding': 'identity'}) as response:
                    code = {401: 'OWNER_AUTHENTICATION_REJECTED', 403: 'OWNER_ACCESS_OR_ROUTE_REJECTED',
                            404: 'OWNER_ACCESS_OR_ROUTE_REJECTED', 429: 'OWNER_RATE_LIMITED',
                            503: 'OWNER_SERVICE_UNAVAILABLE'}.get(response.status_code)
                    if response.status_code != 200:
                        raise CheckError(code or 'OWNER_UNEXPECTED_STATUS')
                    if 'no-store' not in {part.strip().lower() for part in response.headers.get('cache-control', '').split(',')}:
                        raise CheckError('OWNER_CACHE_POLICY_FAILED')
                    if (response.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json'
                            or response.headers.get('content-encoding', 'identity').lower() != 'identity'):
                        raise CheckError('OWNER_RESPONSE_INVALID')
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise CheckError('OWNER_RESPONSE_TOO_LARGE')
                        body.extend(chunk)
                return validate_page(body)
            finally:
                failed = sys.exc_info()[0] is not None
                try:
                    await client.aclose()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if not failed:
                        raise CheckError('OWNER_CLIENT_FAILED') from None
    except CheckError:
        raise
    except InvalidAccessToken:
        raise CheckError('JWT_REJECTED') from None
    except AuthenticationUnavailable:
        raise CheckError('JWKS_UNAVAILABLE') from None
    except TimeoutError:
        raise CheckError(stage + '_TIMEOUT') from None
    except httpx.TimeoutException:
        raise CheckError('OWNER_TIMEOUT') from None
    except httpx.RequestError:
        raise CheckError('OWNER_CONNECTION_FAILED') from None
    except asyncio.CancelledError:
        raise
    except Exception:
        raise CheckError('CHECK_UNAVAILABLE') from None


@contextmanager
def quiet_logs():
    # A standalone diagnostic must not inherit HTTP DEBUG/APM console handlers.
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(previous)


async def run(settings, token):
    async with jwt_verifier(load_jwt_settings(env_file=None)) as verifier:
        return await verify_access(settings, verifier, token)


def main(argv=None):
    try:
        parser = QuietParser(description=__doc__)
        parser.add_argument('--api-origin', required=True, help='Approved Backend HTTPS origin, without a path or credentials')
        parser.add_argument('--api-ca-cert', type=Path, help='Optional approved Backend CA certificate file')
        parser.add_argument('--timeout-seconds', type=float, default=20, help='Combined JWT + HTTP check budget, at most 30 seconds')
        args = parser.parse_args(argv)
        with quiet_logs():
            settings = CheckSettings(args.api_origin, args.timeout_seconds, args.api_ca_cert)
            token = read_token()
            result = asyncio.run(run(settings, token))
        print(json.dumps(result, sort_keys=True))
        return 0
    except KeyboardInterrupt:
        return 130
    except ConfigurationError:
        code = 'JWT_CONFIGURATION_INVALID'
    except CheckError as error:
        code = error.code
    except Exception:
        code = 'CHECK_UNAVAILABLE'
    print(json.dumps(dict(status='failed', category=code), sort_keys=True))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
