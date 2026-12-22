"""Unit tests for business number normalization, AES-256-GCM AEAD, HMAC lookup, and key rotation."""

import unittest

from app.security.business_crypto import (
    BusinessCryptoBundle,
    BusinessCryptoError,
    BusinessNumberCipher,
    BusinessNumberHmac,
    generate_verification_ref,
    hash_verification_ref,
    mask_business_number,
    normalize_and_validate_business_number,
)
from app.services.nts import NtsInputError

ENC_KEY_V1 = bytes(range(1, 33))
ENC_KEY_V2 = bytes(range(33, 65))
HMAC_KEY_V1 = bytes(range(65, 97))
HMAC_KEY_V2 = bytes(range(97, 129))
SYNTHETIC_BN = "012-34-56789"
SYNTHETIC_BN_NORM = "0123456789"


class BusinessCryptoTests(unittest.TestCase):
    def test_normalization_preserves_leading_zero_and_rejects_bad_inputs(self):
        self.assertEqual(normalize_and_validate_business_number(SYNTHETIC_BN), SYNTHETIC_BN_NORM)
        self.assertEqual(normalize_and_validate_business_number(" 0123456789 "), SYNTHETIC_BN_NORM)
        self.assertEqual(mask_business_number(SYNTHETIC_BN), "012-**-56789")
        for bad in ("", "123456789", "12345678901", "12-345-67890", "123-45-6789a", "０１２３４５６７８９", None, 1234567890):
            with self.assertRaises(NtsInputError):
                normalize_and_validate_business_number(bad)  # type: ignore[arg-type]

    def test_aes_gcm_roundtrip_unique_nonce_tamper_detection_and_key_rotation(self):
        cipher_v1 = BusinessNumberCipher("enc-v1", {"enc-v1": ENC_KEY_V1})
        sealed_a = cipher_v1.encrypt(SYNTHETIC_BN)
        sealed_b = cipher_v1.encrypt(SYNTHETIC_BN_NORM)
        # Random nonces ensure identical plaintexts produce distinct ciphertexts.
        self.assertNotEqual(sealed_a.ciphertext, sealed_b.ciphertext)
        self.assertEqual(cipher_v1.decrypt(sealed_a.ciphertext, sealed_a.key_version), SYNTHETIC_BN_NORM)
        self.assertEqual(cipher_v1.decrypt(sealed_b.ciphertext, sealed_b.key_version), SYNTHETIC_BN_NORM)

        # Tampering with nonce, ciphertext, tag, or AAD/key_version MUST fail authentication.
        for index in (0, 12, len(sealed_a.ciphertext) - 1):
            tampered = bytearray(sealed_a.ciphertext)
            tampered[index] ^= 0xFF
            with self.assertRaises(BusinessCryptoError):
                cipher_v1.decrypt(bytes(tampered), sealed_a.key_version)
        with self.assertRaises(BusinessCryptoError):
            cipher_v1.decrypt(sealed_a.ciphertext[:20], sealed_a.key_version)

        # Rotation: v2 cipher still decrypts v1 records, encrypts new ones with v2, and rejects version swap.
        cipher_v2 = BusinessNumberCipher("enc-v2", {"enc-v1": ENC_KEY_V1, "enc-v2": ENC_KEY_V2})
        self.assertEqual(cipher_v2.decrypt(sealed_a.ciphertext, "enc-v1"), SYNTHETIC_BN_NORM)
        with self.assertRaises(BusinessCryptoError):
            cipher_v2.decrypt(sealed_a.ciphertext, "enc-v2")
        sealed_v2 = cipher_v2.encrypt(SYNTHETIC_BN)
        self.assertEqual(sealed_v2.key_version, "enc-v2")
        self.assertEqual(cipher_v2.decrypt(sealed_v2.ciphertext, "enc-v2"), SYNTHETIC_BN_NORM)

    def test_hmac_determinism_key_separation_and_dual_key_rotation(self):
        hmac_v1 = BusinessNumberHmac("hmac-v1", {"hmac-v1": HMAC_KEY_V1})
        d1 = hmac_v1.lookup_set(SYNTHETIC_BN).primary
        d2 = hmac_v1.lookup_set(SYNTHETIC_BN_NORM).primary
        self.assertEqual(d1.digest, d2.digest)
        self.assertEqual(len(d1.digest), 32)
        self.assertTrue(hmac_v1.matches(SYNTHETIC_BN, d1.digest, "hmac-v1"))
        self.assertFalse(hmac_v1.matches("9999999999", d1.digest, "hmac-v1"))

        # Rotation dual-HMAC produces both active v2 and previous v1 digests in deterministic lock order.
        hmac_v2 = BusinessNumberHmac(
            "hmac-v2",
            {"hmac-v1": HMAC_KEY_V1, "hmac-v2": HMAC_KEY_V2},
            previous_version="hmac-v1",
        )
        lookup = hmac_v2.lookup_set(SYNTHETIC_BN)
        self.assertEqual(lookup.primary.key_version, "hmac-v2")
        self.assertIsNotNone(lookup.secondary)
        self.assertEqual(lookup.secondary.key_version, "hmac-v1")
        self.assertEqual(lookup.secondary.digest, d1.digest)
        self.assertNotEqual(lookup.primary.digest, lookup.secondary.digest)
        self.assertEqual([item.key_version for item in lookup.versions_in_lock_order()], ["hmac-v1", "hmac-v2"])

        # Key separation MUST reject reusing encryption key material as HMAC key.
        cipher = BusinessNumberCipher("enc-v1", {"enc-v1": ENC_KEY_V1})
        same_key_hmac = BusinessNumberHmac("hmac-v1", {"hmac-v1": ENC_KEY_V1})
        with self.assertRaises(ValueError):
            BusinessCryptoBundle(cipher, same_key_hmac)

    def test_verification_ref_hashing_and_zero_secret_repr(self):
        ref = generate_verification_ref()
        self.assertGreaterEqual(len(ref), 40)
        digest = hash_verification_ref(ref)
        self.assertEqual(len(digest), 32)
        self.assertEqual(digest, hash_verification_ref(ref))
        for bad_ref in ("short", "a" * 31, "invalid space " + "a" * 30, "한글" * 20):
            with self.assertRaises(ValueError):
                hash_verification_ref(bad_ref)

        cipher = BusinessNumberCipher("enc-v1", {"enc-v1": ENC_KEY_V1})
        hmac_lookup = BusinessNumberHmac("hmac-v1", {"hmac-v1": HMAC_KEY_V1})
        bundle = BusinessCryptoBundle(cipher, hmac_lookup)
        sealed, lookup, _ = bundle.seal(SYNTHETIC_BN)
        for text in (repr(cipher), repr(hmac_lookup), repr(bundle), repr(sealed), repr(lookup.primary)):
            self.assertNotIn(SYNTHETIC_BN_NORM, text)
            self.assertNotIn(ENC_KEY_V1.hex(), text)
            self.assertNotIn(HMAC_KEY_V1.hex(), text)
            self.assertNotIn(sealed.ciphertext.hex(), text)
            self.assertNotIn(lookup.primary.digest.hex(), text)
