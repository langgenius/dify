from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable

import pytest
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from core.tools.utils import system_encryption as encryption
from core.tools.utils.system_encryption import (
    EncryptionError,
    SystemEncrypter,
    create_system_encrypter,
    decrypt_system_params,
    encrypt_system_params,
    get_system_encrypter,
)

PAYLOADS: dict[str, dict[str, object]] = {
    "empty": dict[str, object](),
    "single-field": {"simple": "value"},
    "credentials": {"client_id": "cid", "client_secret": "csecret", "grant_type": "authorization_code"},
    "oauth-metadata": {
        "client_id": "test_id",
        "client_secret": "test_secret",
        "scopes": ["read", "write", "admin"],
        "metadata": {"issuer": "test_issuer", "expires_in": 3600, "is_active": True},
        "numeric_value": 42,
        "boolean_value": False,
        "null_value": None,
    },
    "deeply-nested": {"level1": {"level2": {"level3": {"level4": {"level5": {"deep_value": "found"}}}}}},
    "unicode": {"client_id": "test_id", "description": "This is a test case 🚀"},
    "mixed-array": {"array": [1, 2, 3, "four", {"five": 5}]},
    "empty-values": {
        "client_id": "",
        "client_secret": "",
        "empty_dict": dict[str, object](),
        "empty_list": list[object](),
        "zero": 0,
        "false": False,
        "none": None,
    },
    "all-json-types": {
        "string": "test_string",
        "integer": 42,
        "float": 3.7531,
        "boolean_true": True,
        "boolean_false": False,
        "null_value": None,
        "empty_string": "",
        "array": [1, "two", 3.0, True, False, None],
        "object": {"nested_string": "nested_value", "nested_number": 123, "nested_bool": True},
    },
    "10k-value": {"client_id": "test_id", "large_data": "x" * 10000},
    "100k-value": {"client_id": "test_id", "large_data": "x" * 100000},
    "1000-fields": {f"field_{i}": f"value_{i}" for i in range(1000)},
}


def _encrypt_bytes(secret: str, plaintext: bytes) -> str:
    """Build the stored format by hand: base64(IV + AES-256-CBC(PKCS#7 plaintext)) keyed by SHA-256 of the secret."""
    iv = bytes(range(16))
    cipher = AES.new(hashlib.sha256(secret.encode()).digest(), AES.MODE_CBC, iv)
    return base64.b64encode(iv + cipher.encrypt(pad(plaintext, AES.block_size))).decode()


@pytest.fixture
def unset_global_encrypter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encryption, "_encrypter", None)


class TestKeyDerivation:
    @pytest.mark.parametrize(
        "secret",
        [
            pytest.param("test_secret_key", id="plain"),
            pytest.param("!@#$%^&*()_+-=[]{}|;':\",./<>?`~test🚀", id="special-characters"),
            pytest.param("x" * 10000, id="very-long"),
        ],
    )
    def test_given_secret_takes_precedence_over_config(
        self, secret: str, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(SECRET_KEY="config_secret")
        params = {"client_id": "test_id"}

        for encrypter in (
            SystemEncrypter(secret_key=secret),
            SystemEncrypter(secret),
            create_system_encrypter(secret_key=secret),
            create_system_encrypter(secret),
        ):
            assert isinstance(encrypter, SystemEncrypter)
            assert encrypter.key == hashlib.sha256(secret.encode()).digest()
            assert encrypter.decrypt_params(encrypter.encrypt_params(params)) == params

    @pytest.mark.parametrize("config_secret", ["config_secret", "default_secret"])
    def test_missing_secret_falls_back_to_config(
        self, config_secret: str, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(SECRET_KEY=config_secret)

        for encrypter in (
            SystemEncrypter(),
            SystemEncrypter(secret_key=None),
            create_system_encrypter(),
            create_system_encrypter(None),
        ):
            assert isinstance(encrypter, SystemEncrypter)
            assert encrypter.key == hashlib.sha256(config_secret.encode()).digest()

    def test_empty_secret_with_empty_config(self) -> None:
        assert SystemEncrypter(secret_key="").key == hashlib.sha256(b"").digest()


class TestSystemEncrypter:
    @pytest.mark.parametrize("params", [pytest.param(params, id=name) for name, params in PAYLOADS.items()])
    def test_roundtrip(self, params: dict[str, object]) -> None:
        encrypter = SystemEncrypter("test_secret")

        encrypted = encrypter.encrypt_params(params)

        assert isinstance(encrypted, str)
        assert base64.b64decode(encrypted, validate=True)
        assert encrypter.decrypt_params(encrypted) == params

    def test_decrypts_the_stored_format(self) -> None:
        stored = _encrypt_bytes("test_secret", b'{"client_id": "test_id", "expires_in": 3600}')

        assert SystemEncrypter("test_secret").decrypt_params(stored) == {"client_id": "test_id", "expires_in": 3600}

    def test_repeated_encryption_uses_a_new_iv_each_time(self) -> None:
        encrypter = SystemEncrypter("test_secret")
        params = {"client_id": "test_id", "client_secret": "test_secret"}

        encrypted = [encrypter.encrypt_params(params) for _ in range(100)]

        assert len(set(encrypted)) == 100
        assert len({base64.b64decode(value)[:16] for value in encrypted}) == 100
        assert [encrypter.decrypt_params(value) for value in encrypted] == [params] * 100

    def test_only_the_matching_secret_decrypts(self) -> None:
        encrypter1 = SystemEncrypter("secret1")
        encrypter2 = SystemEncrypter("secret2")
        params = {"client_id": "test_id", "client_secret": "test_secret"}

        encrypted1 = encrypter1.encrypt_params(params)
        encrypted2 = encrypter2.encrypt_params(params)

        assert encrypted1 != encrypted2
        assert encrypter1.decrypt_params(encrypted1) == params
        assert encrypter2.decrypt_params(encrypted2) == params
        with pytest.raises(EncryptionError, match="^Decryption failed: "):
            encrypter2.decrypt_params(encrypted1)

    @pytest.mark.parametrize(
        ("encrypted_data", "message"),
        [
            pytest.param("not-base64", "^Decryption failed: ", id="hyphenated-text"),
            pytest.param("invalid_base64!", "^Decryption failed: ", id="invalid-base64"),
            pytest.param(
                base64.b64encode(b"short").decode(),
                "^Decryption failed: Invalid encrypted data format$",
                id="too-short",
            ),
            pytest.param(
                base64.b64encode(b"x" * 31).decode(),
                "^Decryption failed: Invalid encrypted data format$",
                id="one-byte-too-short",
            ),
            pytest.param(base64.b64encode(b"x" * 48).decode(), "^Decryption failed: ", id="corrupted"),
            pytest.param(
                _encrypt_bytes("test_secret", b"invalid json content"), "^Decryption failed: ", id="invalid-json"
            ),
            pytest.param(_encrypt_bytes("test_secret", b"[1, 2]"), "^Decryption failed: ", id="json-array"),
        ],
    )
    def test_decrypt_rejects_invalid_ciphertext(self, encrypted_data: str, message: str) -> None:
        with pytest.raises(EncryptionError, match=message):
            SystemEncrypter("test_secret").decrypt_params(encrypted_data)

    def test_encrypt_wraps_crypto_error(self) -> None:
        encrypter = SystemEncrypter("test_secret")
        encrypter.key = b"too short"

        with pytest.raises(EncryptionError, match="^Encryption failed: Incorrect AES key length"):
            encrypter.encrypt_params({"client_id": "test_id"})

    def test_encrypt_wraps_random_source_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail(_size: int) -> bytes:
            raise OSError("no random source")

        monkeypatch.setattr(encryption, "get_random_bytes", fail)

        with pytest.raises(EncryptionError, match="^Encryption failed: no random source$"):
            SystemEncrypter("test_secret").encrypt_params({"client_id": "test_id"})

    def test_encrypt_wraps_serialization_error(self) -> None:
        with pytest.raises(EncryptionError, match="^Encryption failed: Unable to serialize unknown type"):
            SystemEncrypter("test_secret").encrypt_params({"client_id": object()})


@pytest.mark.usefixtures("unset_global_encrypter")
class TestGlobalEncrypter:
    @pytest.mark.parametrize("config_secret", ["global-secret", "other-secret", ""])
    def test_is_built_once_from_config_and_used_by_helpers(
        self, config_secret: str, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(SECRET_KEY=config_secret)

        encrypter = get_system_encrypter()

        assert isinstance(encrypter, SystemEncrypter)
        assert encrypter.key == hashlib.sha256(config_secret.encode()).digest()
        assert get_system_encrypter() is encrypter
        encrypted = encrypt_system_params({"k": "v"})
        assert encrypter.decrypt_params(encrypted) == {"k": "v"}
        assert decrypt_system_params(encrypted) == {"k": "v"}

    def test_helpers_roundtrip_successive_payloads(self) -> None:
        for name, params in PAYLOADS.items():
            encrypted = encrypt_system_params(params)
            assert isinstance(encrypted, str)
            assert decrypt_system_params(encrypted) == params, f"Failed for case: {name}"


@pytest.mark.parametrize(
    ("raw_params", "message"),
    [
        pytest.param("null", "^Encryption failed: 'NoneType' object is not iterable$", id="none"),
        pytest.param(
            '"not_a_dict"',
            "^Encryption failed: dictionary update sequence element #0 has length 1; 2 is required$",
            id="string",
        ),
    ],
)
def test_encrypt_wraps_invalid_params(raw_params: str, message: str) -> None:
    params = json.loads(raw_params)

    with pytest.raises(EncryptionError, match=message):
        SystemEncrypter("test_secret").encrypt_params(params)
    with pytest.raises(EncryptionError, match=message):
        encrypt_system_params(params)


@pytest.mark.parametrize(
    ("raw_value", "message"),
    [
        pytest.param("123", "^encrypted_data must be a string$", id="integer"),
        pytest.param("null", "^encrypted_data must be a string$", id="none"),
        pytest.param('""', "^encrypted_data cannot be empty$", id="empty"),
    ],
)
def test_decrypt_rejects_unusable_stored_value(raw_value: str, message: str) -> None:
    encrypted_data = json.loads(raw_value)

    with pytest.raises(ValueError, match=message):
        SystemEncrypter("test_secret").decrypt_params(encrypted_data)
    with pytest.raises(ValueError, match=message):
        decrypt_system_params(encrypted_data)
