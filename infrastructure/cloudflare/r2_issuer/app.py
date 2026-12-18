"""Internal issuer for development R2 thumbnails, ad results, originals and publication JPEGs."""

import base64
import hashlib
import hmac
import json
import os
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid5

import httpx
import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

if __package__:
    from . import publish_jpeg
else:
    import publish_jpeg

ISSUE_PATH = "/internal/r2/temporary-credentials"
JOB_ISSUE_PATH = "/internal/r2/ad-job-credentials"
SOURCE_UPLOAD_PATH = "/internal/r2/owner-source-upload-credentials"
SOURCE_READ_PATH = "/internal/r2/owner-source-read-credentials"
THUMBNAIL_UPLOAD_PATH = "/internal/r2/store-thumbnail-upload-credentials"
DEVELOPMENT_BUCKET = "quokka-dev-store-thumbnails"
RESULTS_BUCKET = "quokka-dev-ad-results"
SOURCE_BUCKET = "quokka-dev-owner-sources"
RELAY_TTL_SECONDS = 120
JOB_TTL_SECONDS = 120
SOURCE_TTL_SECONDS = 120
MAX_REQUEST_BYTES = 4096
REQUEST_FIELDS = ("store_id", "asset_id", "content_type", "purpose")
JOB_REQUEST_FIELDS = {"store_id", "job_id", "revision", "dispatch_ids", "object_keys"}
# Native v6z6 initial attempts use these logical names in the UUIDv5 key derivation.
JOB_ASSETS = {
    "sns": {"sns_final": "png", "sns_base_art": "png", "sns_artwork": "svg",
            "sns_information": "svg", "sns_information_fields": "json", "app_thumbnail": "jpg"},
    "landing": {"landing_image": "png", "landing_result": "json"},
}
JOB_SETTINGS = ("R2_JOB_ISSUER_PARENT_ACCESS_KEY_ID", "R2_JOB_ISSUER_PARENT_SECRET_ACCESS_KEY",
                "R2_JOB_ISSUER_SERVICE_BEARER")
SOURCE_SETTINGS = (
    "R2_OWNER_SOURCE_ISSUER_PARENT_ACCESS_KEY_ID",
    "R2_OWNER_SOURCE_ISSUER_PARENT_SECRET_ACCESS_KEY",
    "R2_OWNER_SOURCE_ISSUER_UPLOAD_BEARER",
    "R2_OWNER_SOURCE_ISSUER_READ_BEARER",
)
PUBLISH_WRITE_SETTINGS = ("R2_PUBLISH_JPEG_WRITE_ACCESS_KEY_ID", "R2_PUBLISH_JPEG_WRITE_SECRET_ACCESS_KEY",
                          "R2_PUBLISH_JPEG_UPLOAD_BEARER")
THUMBNAIL_WRITE_SETTINGS = (
    "R2_THUMBNAIL_UPLOAD_PARENT_ACCESS_KEY_ID",
    "R2_THUMBNAIL_UPLOAD_PARENT_SECRET_ACCESS_KEY",
    "R2_THUMBNAIL_UPLOAD_SERVICE_BEARER",
)
ERRORS = {
    400: ("INVALID_CREDENTIAL_REQUEST", "The credential request is invalid."),
    401: ("SERVICE_AUTHENTICATION_FAILED", "Service authentication failed."),
    403: ("CREDENTIAL_SCOPE_FORBIDDEN", "The requested credential scope is unavailable."),
    409: ("PUBLISH_JPEG_MISMATCH", "The approved publication JPEG could not be verified."),
    413: ("PUBLISH_JPEG_TOO_LARGE", "The publication JPEG exceeds the size limit."),
    415: ("PUBLISH_JPEG_CONTENT_TYPE", "An identity-encoded image/jpeg body is required."),
    503: ("CREDENTIAL_ISSUANCE_UNAVAILABLE", "Credential issuance is temporarily unavailable."),
}


@dataclass(frozen=True)
class IssuerSettings:
    account_id: str
    parent_access_key_id: str = field(repr=False)
    parent_secret_access_key: str = field(repr=False)
    service_bearer: str = field(repr=False)

    @classmethod
    def from_environment(cls) -> "IssuerSettings":
        names = (
            "R2_ISSUER_ACCOUNT_ID",
            "R2_ISSUER_PARENT_ACCESS_KEY_ID",
            "R2_ISSUER_PARENT_SECRET_ACCESS_KEY",
            "R2_ISSUER_SERVICE_BEARER",
        )
        values = []
        for name in names:
            value = os.environ.get(name, "")
            if not re.fullmatch(r"[!-~]+", value):
                raise RuntimeError(f"Missing or invalid issuer setting: {name}.")
            values.append(value)
        account_id, access_key_id, signing_secret, service_bearer = values
        if not re.fullmatch(r"[0-9a-f]{32}", account_id):
            raise RuntimeError("Invalid issuer setting: R2_ISSUER_ACCOUNT_ID.")
        if hmac.compare_digest(signing_secret, service_bearer):
            raise RuntimeError("Issuer signing secret and service Bearer must be separate.")
        return cls(account_id, access_key_id, signing_secret, service_bearer)

    @property
    def r2_host(self) -> str:
        return f"{self.account_id}.r2.cloudflarestorage.com"


class InvalidCredentialRequest(ValueError):
    def __init__(self, fields: tuple[str, ...] = ()) -> None:
        super().__init__("Invalid credential request.")
        self.fields = fields


@dataclass(frozen=True, repr=False)
class SourceIssuerSettings:
    signer: IssuerSettings
    read_bearer: str

    @classmethod
    def from_environment(cls, account_id: str) -> "SourceIssuerSettings | None":
        if not any(name in os.environ for name in SOURCE_SETTINGS):
            return None
        access, secret, upload_bearer, read_bearer = (
            os.environ.get(name, "") for name in SOURCE_SETTINGS
        )
        return cls(IssuerSettings(account_id, access, secret, upload_bearer), read_bearer)


def _error(status: int, fields: tuple[str, ...] = ()) -> JSONResponse:
    code, message = ERRORS[status]
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(
        {"error": {"code": code, "message": message, "fields": list(fields)}},
        status_code=status,
        headers=headers,
    )


def _bearer(request: Request) -> str:
    headers = request.headers.getlist("authorization")
    if len(headers) != 1:
        return ""
    scheme, _, token = headers[0].partition(" ")
    return token if scheme.lower() == "bearer" else ""


def _authenticated(request: Request, expected: str) -> bool:
    token = _bearer(request)
    return bool(token) and hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InvalidCredentialRequest()
    return fields


async def _read_payload(request: Request) -> dict[str, object]:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "application/json" or request.scope["query_string"]:
        raise InvalidCredentialRequest()
    raw = bytearray()
    try:
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
                raise InvalidCredentialRequest()
            raw.extend(chunk)
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError, ClientDisconnect):
        raise InvalidCredentialRequest() from None
    if not isinstance(payload, dict):
        raise InvalidCredentialRequest()
    return payload


def _canonical_uuid(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _validate_payload(payload: dict[str, object]) -> None:
    checks = {
        "store_id": _canonical_uuid(payload.get("store_id")),
        "asset_id": _canonical_uuid(payload.get("asset_id")),
        "content_type": payload.get("content_type") == "image/jpeg",
        "purpose": payload.get("purpose") in ("relay_read", "upload"),
    }
    invalid_fields = tuple(name for name in REQUEST_FIELDS if not checks[name])
    if invalid_fields or set(payload) - set(REQUEST_FIELDS):
        raise InvalidCredentialRequest(invalid_fields)


def _job_settings(thumbnail: IssuerSettings) -> IssuerSettings | None:
    if not any(name in os.environ for name in JOB_SETTINGS):
        return None
    values = [os.environ.get(name, "") for name in JOB_SETTINGS]
    if any(re.fullmatch(r"[A-Za-z0-9_+/=-]{1,128}", value) is None for value in values):
        raise RuntimeError("Missing or invalid R2 job issuer settings.")
    return IssuerSettings(thumbnail.account_id, *values)


def _job_object_keys(payload: dict[str, object]) -> list[str]:
    dispatches = payload.get("dispatch_ids")
    revision = payload.get("revision")
    keys = payload.get("object_keys")
    if (set(payload) != JOB_REQUEST_FIELDS or not _canonical_uuid(payload.get("store_id"))
            or not _canonical_uuid(payload.get("job_id")) or type(revision) is not int
            or not 1 <= revision <= 2147483647 or type(dispatches) is not dict
            or set(dispatches) != set(JOB_ASSETS)
            or any(not _canonical_uuid(value) for value in dispatches.values())
            or len(set(dispatches.values())) != len(JOB_ASSETS)
            or type(keys) is not list or len(keys) != 8 or any(type(key) is not str for key in keys)):
        raise InvalidCredentialRequest()
    prefix = f"stores/{payload['store_id']}/ad-jobs/{payload['job_id']}/revisions/{revision}"
    expected = [
        f"{prefix}/{channel}/1/{uuid5(UUID(dispatches[channel]), name)}.{extension}"
        for channel, assets in JOB_ASSETS.items() for name, extension in assets.items()
    ]
    if sorted(keys) != sorted(expected):
        raise InvalidCredentialRequest()
    return expected


def _sign_credentials(settings: IssuerSettings, bucket: str, actions: list[str],
                      object_keys: list[str], ttl: int) -> dict[str, str]:
    issued_at = int(time.time())
    expires_at = issued_at + ttl
    # Cloudflare R2 local signing uses the parent key to sign an action- and path-scoped JWT.
    claims = {
        "bucket": bucket,
        "actions": actions,
        "paths": {"prefixPaths": [], "objectPaths": object_keys},
        "sub": settings.account_id,
        "iss": settings.parent_access_key_id,
        "aud": settings.r2_host,
        "iat": issued_at,
        "exp": expires_at,
    }
    signed_token = jwt.encode(claims, settings.parent_secret_access_key, algorithm="HS256")
    token_bytes = signed_token.encode("ascii")
    return {
        "access_key_id": settings.parent_access_key_id,
        "secret_access_key": hashlib.sha256(token_bytes).hexdigest(),
        "session_token": base64.b64encode(b"jwt/" + token_bytes).decode("ascii"),
        "expires_at": datetime.fromtimestamp(expires_at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _issue_read_credentials(settings: IssuerSettings, object_key: str) -> dict[str, str]:
    return {"object_key": object_key, **_sign_credentials(
        settings, DEVELOPMENT_BUCKET, ["GetObject"], [object_key], RELAY_TTL_SECONDS)}


def create_app(settings: IssuerSettings | None = None, *, job_settings: IssuerSettings | None = None,
               source_settings: SourceIssuerSettings | None = None,
               publish_settings: publish_jpeg.PublishSettings | None = None,
               publish_transport: httpx.AsyncBaseTransport | None = None,
               publish_write_settings: IssuerSettings | None = None,
               thumbnail_write_settings: IssuerSettings | None = None) -> FastAPI:
    """Mount the issuer without exposing schema or interactive documentation routes."""
    config = settings if settings is not None else IssuerSettings.from_environment()
    job = _job_settings(config) if settings is None and job_settings is None else job_settings
    if job is not None and (job.account_id != config.account_id
            or len({config.parent_access_key_id, config.parent_secret_access_key, config.service_bearer,
                    job.parent_access_key_id, job.parent_secret_access_key, job.service_bearer}) != 6):
        raise RuntimeError("Thumbnail and R2 job issuer credentials must be separate.")
    source = (SourceIssuerSettings.from_environment(config.account_id)
              if settings is None and source_settings is None else source_settings)
    source_credentials = set()
    if source is not None:
        signer = source.signer
        source_credentials = {signer.parent_access_key_id, signer.parent_secret_access_key,
                              signer.service_bearer, source.read_bearer}
        if (signer.account_id != config.account_id or len(source_credentials) != 4
                or re.fullmatch(r"[A-Za-z0-9_+/=-]{1,128}", signer.parent_access_key_id) is None
                or re.fullmatch(r"[!-~]{32,128}", signer.parent_secret_access_key) is None
                or any(re.fullmatch(r"[A-Za-z0-9._~+/=-]{32,128}", bearer) is None
                       for bearer in (signer.service_bearer, source.read_bearer))):
            raise RuntimeError("Missing or invalid R2 owner source issuer settings.")
        if any(source_credentials.intersection((old.parent_access_key_id, old.parent_secret_access_key,
                                               old.service_bearer)) for old in (config, job) if old):
            raise RuntimeError("R2 owner source issuer credentials must be separate.")
    publication = (publish_jpeg.PublishSettings.from_environment()
                   if settings is None and publish_settings is None else publish_settings)
    if publication is not None:
        other_credentials = source_credentials | {
            value for old in (config, job) if old
            for value in (old.parent_access_key_id, old.parent_secret_access_key, old.service_bearer)
        }
        if publication.secrets & other_credentials:
            raise RuntimeError("R2 publish JPEG credentials must be separate.")

    writer = publish_write_settings
    if settings is None and writer is None and any(name in os.environ for name in PUBLISH_WRITE_SETTINGS):
        writer = IssuerSettings(config.account_id, *(os.environ.get(name, "") for name in PUBLISH_WRITE_SETTINGS))
    if writer is not None:
        writer_secrets = {writer.parent_access_key_id, writer.parent_secret_access_key, writer.service_bearer}
        if (publication is None or writer.account_id != config.account_id or len(writer_secrets) != 3
                or writer_secrets & (publication.secrets | other_credentials)
                or re.fullmatch(r"[A-Za-z0-9_+/=-]{1,128}", writer.parent_access_key_id) is None
                or re.fullmatch(r"[!-~]{32,128}", writer.parent_secret_access_key) is None
                or re.fullmatch(r"[A-Za-z0-9._~+/=-]{32,128}", writer.service_bearer) is None):
            raise RuntimeError("Missing, reused or invalid R2 publish JPEG write settings.")

    thumbnail_writer = thumbnail_write_settings
    if settings is None and thumbnail_writer is None and any(name in os.environ for name in THUMBNAIL_WRITE_SETTINGS):
        thumbnail_writer = IssuerSettings(config.account_id, *(os.environ.get(name, "") for name in THUMBNAIL_WRITE_SETTINGS))
    if thumbnail_writer is not None:
        all_existing = source_credentials | {
            value for old in (config, job, writer) if old
            for value in (old.parent_access_key_id, old.parent_secret_access_key, old.service_bearer)
        }
        if publication is not None:
            all_existing |= publication.secrets
        thumb_secrets = {
            thumbnail_writer.parent_access_key_id,
            thumbnail_writer.parent_secret_access_key,
            thumbnail_writer.service_bearer,
        }
        if (thumbnail_writer.account_id != config.account_id or len(thumb_secrets) != 3
                or thumb_secrets & all_existing
                or re.fullmatch(r"[A-Za-z0-9_+/=-]{1,128}", thumbnail_writer.parent_access_key_id) is None
                or re.fullmatch(r"[!-~]{32,128}", thumbnail_writer.parent_secret_access_key) is None
                or re.fullmatch(r"[A-Za-z0-9._~+/=-]{32,128}", thumbnail_writer.service_bearer) is None):
            raise RuntimeError("Missing, reused or invalid R2 store thumbnail write settings.")

    @asynccontextmanager
    async def lifespan(app):
        if publication is None:
            yield
            return
        async with httpx.AsyncClient(
            verify=True, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(publish_jpeg.VERIFY_SECONDS, connect=2),
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=4),
            transport=publish_transport,
        ) as client:
            app.state.publish_client = client
            try:
                yield
            finally:
                app.state.publish_client = None

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=lifespan)

    @app.middleware("http")
    async def prevent_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post(ISSUE_PATH)
    async def issue(request: Request) -> JSONResponse:
        if not _authenticated(request, config.service_bearer):
            return _error(401)
        try:
            payload = await _read_payload(request)
            _validate_payload(payload)
        except InvalidCredentialRequest as error:
            return _error(400, error.fields)
        if payload["purpose"] == "upload":
            return _error(403, ("purpose",))

        object_key = f"stores/{payload['store_id']}/thumbnails/{payload['asset_id']}.jpg"
        try:
            credentials = _issue_read_credentials(config, object_key)
        except Exception:
            # Signing exceptions stay internal because they can contain credential material.
            return _error(503)
        return JSONResponse(credentials)

    if job is not None:
        @app.post(JOB_ISSUE_PATH)
        async def issue_job(request: Request) -> JSONResponse:
            if not _authenticated(request, job.service_bearer):
                return _error(401)
            try:
                object_keys = _job_object_keys(await _read_payload(request))
            except InvalidCredentialRequest:
                return _error(400)
            try:
                credentials = _sign_credentials(
                    job, RESULTS_BUCKET, ["PutObject", "GetObject"], object_keys, JOB_TTL_SECONDS)
            except Exception:
                return _error(503)
            return JSONResponse({"bucket": RESULTS_BUCKET, "r2_endpoint": f"https://{job.r2_host}",
                                 "object_keys": object_keys, **credentials})

    if source is not None:
        async def issue_source(request: Request, *, upload: bool) -> JSONResponse:
            authenticated = (_authenticated(request, source.signer.service_bearer)
                             or (not upload and _authenticated(request, source.read_bearer)))
            if not authenticated:
                return _error(401)
            try:
                payload = await _read_payload(request)
                if (set(payload) != {"store_id", "asset_id"}
                        or not all(_canonical_uuid(value) for value in payload.values())):
                    raise InvalidCredentialRequest()
            except InvalidCredentialRequest:
                return _error(400)
            key = f"stores/{payload['store_id']}/sources/{payload['asset_id']}.jpg"
            actions = ["PutObject", "GetObject"] if upload else ["GetObject"]
            try:
                credentials = _sign_credentials(source.signer, SOURCE_BUCKET, actions, [key], SOURCE_TTL_SECONDS)
            except Exception:
                return _error(503)
            return JSONResponse({
                "bucket": SOURCE_BUCKET, "r2_endpoint": f"https://{source.signer.r2_host}",
                "object_key": key, **credentials,
            })

        @app.post(SOURCE_UPLOAD_PATH)
        async def issue_source_upload(request: Request) -> JSONResponse:
            return await issue_source(request, upload=True)

        @app.post(SOURCE_READ_PATH)
        async def issue_source_read(request: Request) -> JSONResponse:
            return await issue_source(request, upload=False)

    if thumbnail_writer is not None:
        @app.post(THUMBNAIL_UPLOAD_PATH)
        async def issue_thumbnail_upload(request: Request) -> JSONResponse:
            if not _authenticated(request, thumbnail_writer.service_bearer):
                return _error(401)
            try:
                payload = await _read_payload(request)
                if (set(payload) != {"store_id", "asset_id"}
                        or not all(_canonical_uuid(value) for value in payload.values())):
                    raise InvalidCredentialRequest()
            except InvalidCredentialRequest:
                return _error(400)
            key = f"stores/{payload['store_id']}/thumbnails/{payload['asset_id']}.jpg"
            try:
                credentials = _sign_credentials(
                    thumbnail_writer, DEVELOPMENT_BUCKET, ["PutObject", "GetObject"], [key], RELAY_TTL_SECONDS)
            except Exception:
                return _error(503)
            return JSONResponse({
                "bucket": DEVELOPMENT_BUCKET,
                "r2_endpoint": f"https://{thumbnail_writer.r2_host}",
                "object_key": key,
                **credentials,
            })

    if publication is not None:
        reader = IssuerSettings(config.account_id, publication.access_key_id,
                                publication.secret_access_key, publication.approval_secret)

        @app.post(publish_jpeg.PATH)
        async def issue_publish_jpeg(request: Request) -> JSONResponse:
            try:
                claims = publish_jpeg.approval_claims(_bearer(request), publication.approval_secret)
            except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
                return _error(401)
            try:
                payload = await _read_payload(request)
                key = publish_jpeg.asset_key(payload)
            except (ValueError, TypeError):
                return _error(400)
            if any(type(claims[name]) is not str or claims[name] != value for name, value in payload.items()):
                return _error(403)
            client = getattr(app.state, "publish_client", None)
            if client is None or publication.lock_api_token is None:
                return _error(503)
            try:
                get = _sign_credentials(reader, publish_jpeg.BUCKET, ["GetObject"], [key], publish_jpeg.CREDENTIAL_TTL)
                last_modified = await publish_jpeg.verify_jpeg(
                    client, config.r2_host, key, payload["sha256"], publish_jpeg.now_utc(), get,
                )
                rules = await publish_jpeg.read_bucket_lock_rules(client, config.account_id, publication.lock_api_token)
                issued_at = publish_jpeg.now_utc()
                if issued_at.timestamp() >= claims["exp"]:
                    return _error(401)
                publish_jpeg.require_url_protection(rules, key, last_modified, issued_at)
                result = publish_jpeg.response_json(payload, publication, config.r2_host, key, issued_at)
            except publish_jpeg.InvalidAsset:
                return _error(409)
            except publish_jpeg.InsufficientProtection:
                return JSONResponse({"error": {"code": "PUBLISH_JPEG_PROTECTION_INSUFFICIENT",
                    "message": "Bucket lock does not cover the signed URL lifetime.", "fields": []}},
                    status_code=409)
            except Exception:
                return _error(503)
            return JSONResponse(result)

    if writer is not None:
        @app.post(publish_jpeg.STORE_PATH)
        async def save_publish_jpeg(request: Request) -> JSONResponse:
            if not _authenticated(request, writer.service_bearer):
                return _error(401)
            proof = request.headers.getlist("x-publish-approval")
            if len(proof) != 1:
                return _error(401)
            try:
                claims = publish_jpeg.approval_claims(proof[0], publication.approval_secret)
                payload = {name: claims[name] for name in publish_jpeg.IDENTITY_FIELDS}
                key = publish_jpeg.asset_key(payload)
            except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
                return _error(401)
            if request.scope["query_string"]:
                return _error(400)
            if (request.headers.get("content-type") != "image/jpeg"
                    or request.headers.get("content-encoding", "identity") != "identity"):
                return _error(415)
            body = bytearray()
            try:
                async for chunk in request.stream():
                    if len(body) + len(chunk) > publish_jpeg.MAX_JPEG_BYTES:
                        return _error(413)
                    body.extend(chunk)
            except ClientDisconnect:
                return _error(400)
            try:
                content = bytes(body)
                publish_jpeg.check_upload(content, payload["sha256"])
                if time.time() >= claims["exp"]:
                    return _error(401)
                client = getattr(app.state, "publish_client", None)
                if client is None:
                    return _error(503)
                put = _sign_credentials(writer, publish_jpeg.BUCKET, ["PutObject"], [key], publish_jpeg.CREDENTIAL_TTL)
                get = _sign_credentials(reader, publish_jpeg.BUCKET, ["GetObject"], [key], publish_jpeg.CREDENTIAL_TTL)
                await publish_jpeg.store_jpeg(client, config.r2_host, key, content, payload["sha256"], put, get)
                if time.time() >= claims["exp"]:
                    return _error(401)
            except publish_jpeg.InvalidAsset:
                return _error(409)
            except (httpx.HTTPError, TimeoutError, publish_jpeg.StorageUnavailable):
                return _error(503)
            return JSONResponse({**payload, "object_key": key})

    return app
