"""Business number normalization, AES-256-GCM encryption, separated HMAC lookup, and ref hashing.

- Encryption keys and HMAC lookup keys MUST be separated (distinct 32-byte keys).
- Supports multi-version decryption and dual-HMAC computation during key rotation.
- Never includes key material, raw business numbers, or plaintext refs in repr()/str()/errors.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import re
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.services.nts import NtsInputError, normalize_business_number

KEY_VERSION_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
MIN_KEY_BYTES = 32
GCM_NONCE_BYTES = 12
GCM_TAG_BYTES = 16
MIN_CIPHERTEXT_BYTES = GCM_NONCE_BYTES + 10 + GCM_TAG_BYTES
HMAC_DIGEST_BYTES = 32
REF_TOKEN_BYTES = 32


class BusinessCryptoError(RuntimeError):
    """Safe cryptographic failure that never carries secret keys or plaintext PII."""


def validate_key_version(version: str) -> str:
    if not isinstance(version, str) or KEY_VERSION_PATTERN.fullmatch(version) is None:
        raise ValueError("Invalid cryptographic key version.")
    return version


_validate_key_version = validate_key_version


def _validate_key_bytes(key: bytes, name: str) -> bytes:
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
        raise ValueError(f"{name} must be at least {MIN_KEY_BYTES} bytes.")
    return bytes(key)


def normalize_and_validate_business_number(raw: str) -> str:
    """Normalize a 10-digit Korean business number (preserving leading zeros)."""
    return normalize_business_number(raw)


def mask_business_number(normalized: str) -> str:
    """Return a non-reversible masked display string such as 123-**-67890."""
    digits = normalize_business_number(normalized)
    return f"{digits[:3]}-**-{digits[5:]}"


def generate_verification_ref() -> str:
    """Generate a high-entropy opaque one-time verification reference."""
    return secrets.token_urlsafe(REF_TOKEN_BYTES)


def hash_verification_ref(raw_ref: str) -> bytes:
    """Hash a raw verification reference before database persistence or lookup."""
    if not isinstance(raw_ref, str) or not 32 <= len(raw_ref) <= 128 or not raw_ref.isascii():
        raise ValueError("Invalid verification reference format.")
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in raw_ref):
        raise ValueError("Invalid verification reference characters.")
    return hashlib.sha256(b"quokka:verification_ref:" + raw_ref.encode("ascii")).digest()


@dataclass(frozen=True, repr=False)
class EncryptedBusinessNumber:
    ciphertext: bytes
    key_version: str

    def __repr__(self) -> str:
        return f"EncryptedBusinessNumber(key_version={self.key_version!r}, bytes={len(self.ciphertext)})"


@dataclass(frozen=True, repr=False)
class BusinessNumberHmacDigest:
    digest: bytes
    key_version: str

    def __repr__(self) -> str:
        return f"BusinessNumberHmacDigest(key_version={self.key_version!r}, bytes={len(self.digest)})"


@dataclass(frozen=True, repr=False)
class BusinessNumberLookupSet:
    primary: BusinessNumberHmacDigest
    secondary: BusinessNumberHmacDigest | None = None

    def versions_in_lock_order(self) -> tuple[BusinessNumberHmacDigest, ...]:
        """Deterministic lock order (sorted by key_version) to avoid deadlocks during rotation."""
        if self.secondary is None:
            return (self.primary,)
        pair = (self.primary, self.secondary)
        return tuple(sorted(pair, key=lambda item: item.key_version))


class BusinessNumberCipher:
    """AES-256-GCM AEAD cipher with key-version AAD binding and rotation keyring."""

    def __init__(self, active_version: str, keys: dict[str, bytes]):
        self._active_version = _validate_key_version(active_version)
        if not isinstance(keys, dict) or self._active_version not in keys:
            raise ValueError("Active encryption key version must exist in keyring.")
        validated: dict[str, bytes] = {}
        for version, raw_key in keys.items():
            ver = _validate_key_version(version)
            key = _validate_key_bytes(raw_key, "Encryption key")
            if len(key) != 32:
                raise ValueError("AES-256-GCM encryption key must be exactly 32 bytes.")
            validated[ver] = key
        self._keys = validated
        self._aead = {ver: AESGCM(key) for ver, key in validated.items()}

    @property
    def active_version(self) -> str:
        return self._active_version

    @staticmethod
    def _aad(version: str) -> bytes:
        return f"quokka:business_number:{version}".encode("ascii")

    def encrypt(self, business_number: str) -> EncryptedBusinessNumber:
        normalized = normalize_business_number(business_number)
        nonce = secrets.token_bytes(GCM_NONCE_BYTES)
        aead = self._aead[self._active_version]
        sealed = aead.encrypt(nonce, normalized.encode("ascii"), self._aad(self._active_version))
        return EncryptedBusinessNumber(ciphertext=nonce + sealed, key_version=self._active_version)

    def decrypt(self, ciphertext: bytes, key_version: str) -> str:
        version = _validate_key_version(key_version)
        aead = self._aead.get(version)
        if aead is None:
            raise BusinessCryptoError("Unknown encryption key version.")
        if not isinstance(ciphertext, (bytes, bytearray)) or len(ciphertext) < MIN_CIPHERTEXT_BYTES:
            raise BusinessCryptoError("Encrypted business number payload is invalid.")
        raw = bytes(ciphertext)
        nonce, body = raw[:GCM_NONCE_BYTES], raw[GCM_NONCE_BYTES:]
        try:
            plaintext = aead.decrypt(nonce, body, self._aad(version)).decode("ascii")
        except (InvalidTag, UnicodeDecodeError):
            raise BusinessCryptoError("Encrypted business number authentication failed.") from None
        try:
            return normalize_business_number(plaintext)
        except NtsInputError:
            raise BusinessCryptoError("Decrypted business number format is invalid.") from None

    def key_material_fingerprint_set(self) -> frozenset[bytes]:
        return frozenset(hashlib.sha256(key).digest() for key in self._keys.values())

    def __repr__(self) -> str:
        return f"BusinessNumberCipher(active_version={self._active_version!r}, versions={sorted(self._keys)!r})"


class BusinessNumberHmac:
    """Separated HMAC-SHA256 lookup generator supporting dual-key rotation windows."""

    def __init__(self, active_version: str, keys: dict[str, bytes], *, previous_version: str | None = None):
        self._active_version = _validate_key_version(active_version)
        if not isinstance(keys, dict) or self._active_version not in keys:
            raise ValueError("Active HMAC key version must exist in keyring.")
        validated: dict[str, bytes] = {}
        for version, raw_key in keys.items():
            ver = _validate_key_version(version)
            validated[ver] = _validate_key_bytes(raw_key, "HMAC lookup key")
        if previous_version is not None:
            prev = _validate_key_version(previous_version)
            if prev == self._active_version or prev not in validated:
                raise ValueError("Previous HMAC key version must be distinct and present in keyring.")
            self._previous_version: str | None = prev
        else:
            self._previous_version = None
        self._keys = validated

    @property
    def active_version(self) -> str:
        return self._active_version

    @property
    def previous_version(self) -> str | None:
        return self._previous_version

    def digest_for_version(self, business_number: str, version: str) -> BusinessNumberHmacDigest:
        normalized = normalize_business_number(business_number)
        ver = _validate_key_version(version)
        key = self._keys.get(ver)
        if key is None:
            raise BusinessCryptoError("Unknown HMAC key version.")
        message = f"quokka:business_number_lookup:{normalized}".encode("ascii")
        digest = hmac.new(key, message, hashlib.sha256).digest()
        return BusinessNumberHmacDigest(digest=digest, key_version=ver)

    def lookup_set(self, business_number: str) -> BusinessNumberLookupSet:
        primary = self.digest_for_version(business_number, self._active_version)
        secondary = (
            self.digest_for_version(business_number, self._previous_version)
            if self._previous_version is not None
            else None
        )
        return BusinessNumberLookupSet(primary=primary, secondary=secondary)

    def matches(self, business_number: str, expected_digest: bytes, key_version: str) -> bool:
        computed = self.digest_for_version(business_number, key_version)
        return hmac.compare_digest(computed.digest, expected_digest)

    def key_material_fingerprint_set(self) -> frozenset[bytes]:
        return frozenset(hashlib.sha256(key).digest() for key in self._keys.values())

    def __repr__(self) -> str:
        return (
            f"BusinessNumberHmac(active_version={self._active_version!r}, "
            f"previous_version={self._previous_version!r}, versions={sorted(self._keys)!r})"
        )


class BusinessCryptoBundle:
    """Enforces strict separation between encryption keys and HMAC lookup keys."""

    def __init__(self, cipher: BusinessNumberCipher, hmac_lookup: BusinessNumberHmac):
        if cipher.key_material_fingerprint_set() & hmac_lookup.key_material_fingerprint_set():
            raise ValueError("Encryption keys and HMAC lookup keys must be strictly separated.")
        self.cipher = cipher
        self.hmac_lookup = hmac_lookup

    def seal(self, business_number: str) -> tuple[EncryptedBusinessNumber, BusinessNumberLookupSet, str]:
        normalized = normalize_business_number(business_number)
        return (
            self.cipher.encrypt(normalized),
            self.hmac_lookup.lookup_set(normalized),
            mask_business_number(normalized),
        )

    def __repr__(self) -> str:
        return f"BusinessCryptoBundle(cipher={self.cipher!r}, hmac_lookup={self.hmac_lookup!r})"
