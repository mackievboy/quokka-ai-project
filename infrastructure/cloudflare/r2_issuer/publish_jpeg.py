"""Approval-bound signing for immutable Instagram publication JPEGs."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
import hashlib
import hmac
import json
import os
import re
from urllib.parse import quote
from uuid import UUID

import httpx
import jwt

PATH = "/internal/r2/publish-jpeg-get-url"
STORE_PATH = "/internal/r2/publish-jpeg-store"
BUCKET = "quokka-dev-sns-publish-jpegs"
URL_TTL = 1800
CREDENTIAL_TTL = 120
PROOF_TTL = 60
ISSUER = "quokka-backend-sns"
AUDIENCE = "quokka-r2-publish-jpeg"
IDENTITY_FIELDS = {"approval_id", "store_id", "asset_id", "sha256"}
MAX_JPEG_BYTES = 8_000_000
VERIFY_SECONDS = 10
LOCK_API_ROOT = "https://api.cloudflare.com/client/v4"
LOCK_RULES_SECONDS = 5
MAX_LOCK_RULES_BYTES = 2 * 1024 * 1024
MAX_LOCK_RULES = 1000


class StorageUnavailable(Exception):
    """The object store did not confirm the requested operation."""


class InsufficientProtection(ValueError):
    """The current bucket lock does not prove protection through URL expiry."""


class InvalidAsset(ValueError):
    """The stored object does not match the approved JPEG."""


@dataclass(frozen=True)
class PublishSettings:
    access_key_id: str = field(repr=False)
    secret_access_key: str = field(repr=False)
    approval_secret: str = field(repr=False)
    lock_api_token: str | None = field(default=None, repr=False)

    def __post_init__(self):
        if (re.fullmatch(r"[A-Za-z0-9_+=-]{1,128}", self.access_key_id) is None
                or any(re.fullmatch(r"[A-Za-z0-9_+/=-]{32,128}", key) is None
                       for key in (self.secret_access_key, self.approval_secret))
                or (self.lock_api_token is not None
                    and re.fullmatch(r"[A-Za-z0-9_-]{20,128}", self.lock_api_token) is None)
                or len(self.secrets) != 3 + (self.lock_api_token is not None)):
            raise RuntimeError("Missing, reused or invalid R2 publish JPEG settings.")

    @property
    def secrets(self):
        secrets = {self.access_key_id, self.secret_access_key, self.approval_secret}
        if self.lock_api_token is not None:
            secrets.add(self.lock_api_token)
        return secrets

    @classmethod
    def from_environment(cls):
        names = ("R2_PUBLISH_JPEG_ACCESS_KEY_ID", "R2_PUBLISH_JPEG_SECRET_ACCESS_KEY",
                 "R2_PUBLISH_JPEG_APPROVAL_SECRET")
        lock_api_token = os.environ.get("R2_PUBLISH_JPEG_LOCK_API_TOKEN")
        if lock_api_token is None and not any(name in os.environ for name in names):
            return None
        return cls(*(os.environ.get(name, "") for name in names), lock_api_token=lock_api_token)


def asset_key(payload):
    if set(payload) != IDENTITY_FIELDS or any(type(value) is not str for value in payload.values()):
        raise ValueError()
    for name in ("approval_id", "store_id", "asset_id"):
        if str(UUID(payload[name])) != payload[name]:
            raise ValueError()
    if re.fullmatch(r"[0-9a-f]{64}", payload["sha256"]) is None:
        raise ValueError()
    return f"stores/{payload['store_id']}/publish-jpegs/{payload['asset_id']}/{payload['sha256']}.jpg"


def approval_claims(token, secret):
    if not token or len(token) > 2048:
        raise ValueError()
    claims = jwt.decode(
        token, secret, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
        options={"require": ["iss", "aud", "iat", "exp", *sorted(IDENTITY_FIELDS)], "strict_aud": True},
    )
    iat, exp = claims["iat"], claims["exp"]
    if type(iat) is not int or type(exp) is not int or not 0 < exp - iat <= PROOF_TTL:
        raise ValueError()
    return claims


def _sign(secret, day, scope, canonical, stamp):
    key = ("AWS4" + secret).encode("ascii")
    for part in (day, "auto", "s3", "aws4_request"):
        key = hmac.digest(key, part.encode("ascii"), "sha256")
    message = "\n".join(("AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()))
    return hmac.digest(key, message.encode(), "sha256").hex()


def _timestamp(now):
    stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    return stamp, day, f"{day}/auto/s3/aws4_request"


def presigned_get(settings, host, key, now):
    stamp, day, scope = _timestamp(now)
    path = f"/{BUCKET}/{key}"
    params = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{settings.access_key_id}/{scope}",
        "X-Amz-Date": stamp,
        "X-Amz-Expires": str(URL_TTL),
        "X-Amz-SignedHeaders": "host",
    }
    query = "&".join(f"{name}={quote(value, safe='-_.~')}" for name, value in sorted(params.items()))
    canonical = "\n".join(("GET", path, query, f"host:{host}\n", "host", "UNSIGNED-PAYLOAD"))
    signature = _sign(settings.secret_access_key, day, scope, canonical, stamp)
    return f"https://{host}{path}?{query}&X-Amz-Signature={signature}"


def storage_headers(access_key_id, secret_access_key, host, path, now, *,
                    method="GET", body=b"", session_token=None):
    stamp, day, scope = _timestamp(now)
    digest = hashlib.sha256(body).hexdigest()
    headers = {"host": host, "x-amz-content-sha256": digest, "x-amz-date": stamp}
    if session_token is not None:
        headers["x-amz-security-token"] = session_token
    if method == "PUT":
        headers.update({"content-type": "image/jpeg", "if-none-match": "*"})
    names = ";".join(sorted(headers))
    canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in sorted(headers))
    canonical = "\n".join((method, path, "", canonical_headers, names, digest))
    signature = _sign(secret_access_key, day, scope, canonical, stamp)
    headers["authorization"] = (f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, "
                                f"SignedHeaders={names}, Signature={signature}")
    return {**headers, "accept-encoding": "identity"}


def check_upload(body, approved_digest):
    if (not 4 <= len(body) <= MAX_JPEG_BYTES or not body.startswith(b"\xff\xd8")
            or not body.endswith(b"\xff\xd9")
            or not hmac.compare_digest(hashlib.sha256(body).hexdigest(), approved_digest)):
        raise InvalidAsset()


async def store_jpeg(client, host, key, body, approved_digest, write_credentials, read_credentials):
    check_upload(body, approved_digest)
    path = f"/{BUCKET}/{key}"
    async with asyncio.timeout(VERIFY_SECONDS):
        async with client.stream(
            "PUT", f"https://{host}{path}", content=body,
            headers=storage_headers(write_credentials["access_key_id"], write_credentials["secret_access_key"],
                                    host, path, now_utc(), method="PUT", body=body,
                                    session_token=write_credentials["session_token"]),
        ) as response:
            # An existing locked key can return 409 before R2 evaluates If-None-Match.
            # An existing key is accepted only after the same full-byte check as a new upload.
            if response.status_code not in (200, 201, 204, 409, 412):
                raise StorageUnavailable()
    await verify_jpeg(client, host, key, approved_digest, now_utc(), read_credentials)


async def verify_jpeg(client, host, key, approved_digest, now, credentials):
    path = f"/{BUCKET}/{key}"
    headers = storage_headers(credentials["access_key_id"], credentials["secret_access_key"],
                              host, path, now, session_token=credentials["session_token"])
    digest = hashlib.sha256()
    size = 0
    start = end = b""
    async with asyncio.timeout(VERIFY_SECONDS):
        async with client.stream(
            "GET", f"https://{host}{path}", headers=headers
        ) as response:
            if response.status_code == 404:
                raise InvalidAsset()
            response.raise_for_status()
            length = response.headers.get("content-length", "")
            if (response.status_code != 200 or response.headers.get("content-type") != "image/jpeg"
                    or response.headers.get("content-encoding", "identity") != "identity"
                    or "content-range" in response.headers
                    or re.fullmatch(r"[0-9]{1,7}", length) is None
                    or not 4 <= int(length) <= MAX_JPEG_BYTES):
                raise InvalidAsset()
            declared = int(length)
            last_modified = response.headers.get_list("last-modified")
            async for chunk in response.aiter_raw():
                size += len(chunk)
                if size > declared:
                    raise InvalidAsset()
                digest.update(chunk)
                start = (start + chunk[:2])[:2]
                end = (end + chunk[-2:])[-2:]
    if (size != declared or start != b"\xff\xd8" or end != b"\xff\xd9"
            or not hmac.compare_digest(digest.hexdigest(), approved_digest)):
        raise InvalidAsset()
    return last_modified


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate bucket lock response field.")
    return fields


async def read_bucket_lock_rules(client, account_id, api_token):
    path = f"/accounts/{account_id}/r2/buckets/{BUCKET}/lock"
    try:
        async with asyncio.timeout(LOCK_RULES_SECONDS):
            async with client.stream(
                "GET", LOCK_API_ROOT + path,
                headers={"Authorization": f"Bearer {api_token}", "Accept": "application/json",
                         "Accept-Encoding": "identity", "Cache-Control": "no-cache"},
            ) as response:
                if (response.status_code != 200
                        or response.headers.get("content-type", "").split(";", 1)[0] != "application/json"
                        or response.headers.get("content-encoding", "identity") != "identity"):
                    raise ValueError()
                body = bytearray()
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > MAX_LOCK_RULES_BYTES:
                        raise ValueError()
                    body.extend(chunk)
        envelope = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_fields)
        if envelope["success"] is not True or envelope.get("errors", []) != []:
            raise ValueError()
        rules = envelope["result"]["rules"]
        if type(rules) is not list or len(rules) > MAX_LOCK_RULES:
            raise ValueError()
        return rules
    except (ValueError, KeyError, TypeError, RecursionError, httpx.HTTPError, TimeoutError):
        raise StorageUnavailable() from None


def _object_timestamp(last_modified, now):
    if len(last_modified) != 1 or len(last_modified[0]) != 29:
        return None
    try:
        modified = parsedate_to_datetime(last_modified[0])
        if format_datetime(modified, usegmt=True) == last_modified[0] and modified <= now:
            return modified
    except (ValueError, OverflowError):
        pass
    return None


def _rule_deadline(condition, modified):
    try:
        if condition.get("type") == "Age" and modified is not None:
            seconds = condition["maxAgeSeconds"]
            if type(seconds) is int and seconds > 0:
                return modified + timedelta(seconds=seconds)
        if condition.get("type") == "Date":
            date = condition["date"]
            if not isinstance(date, str) or not re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", date):
                return None
            return datetime.fromisoformat(date).astimezone(timezone.utc)
    except (KeyError, ValueError, OverflowError):
        pass
    return None


def require_url_protection(rules, key, last_modified, now):
    expires_at = now + timedelta(seconds=URL_TTL)
    modified = _object_timestamp(last_modified, now)
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("enabled") is not True:
            continue
        prefix = rule.get("prefix", "")
        condition = rule.get("condition")
        if not isinstance(prefix, str) or not key.startswith(prefix) or not isinstance(condition, dict):
            continue
        if condition.get("type") == "Indefinite":
            return
        deadline = _rule_deadline(condition, modified)
        if deadline is not None and deadline >= expires_at:
            return
    raise InsufficientProtection()


def now_utc():
    return datetime.now(timezone.utc)


def response_json(payload, settings, host, key, now):
    return {**payload, "get_url": presigned_get(settings, host, key, now),
            "expires_at": (now + timedelta(seconds=URL_TTL)).strftime("%Y-%m-%dT%H:%M:%SZ")}
