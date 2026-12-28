"""RSA key-provider reads for direct and prepared encryption."""

from typing import override

import pytest
from Crypto.PublicKey import RSA
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from libs import gmpy2_pkcs10aep_cipher, rsa
from libs.key_providers.base import BaseKeyProvider
from libs.key_providers.rsa_key_provider import RSAKeyProvider
from models.account import Tenant
from models.engine import db
from tests.helpers.unit.model_factories import make_tenant


def _add_tenant(session_factory: sessionmaker[Session], *, public_key: str | None) -> None:
    with session_factory.begin() as session:
        session.add(make_tenant(tenant_id="tenant-1", encrypt_public_key=public_key))


def test_a_prepared_encoding_encrypts_what_the_private_key_reads(sqlite_session_factory: sessionmaker[Session]) -> None:
    private_key = RSA.generate(2048)
    _add_tenant(sqlite_session_factory, public_key=private_key.publickey().export_key().decode())
    provider = RSAKeyProvider()

    encoding = provider.get_encrypt_encoding("tenant-1")
    encrypted = provider.encrypt_with_encoding("secret", encoding)

    decoding = (private_key, gmpy2_pkcs10aep_cipher.new(private_key))
    assert provider.decrypt_with_decoding(encrypted, decoding) == "secret"


@pytest.mark.parametrize(("tenant_exists", "message"), [(True, "has no encrypt_public_key"), (False, "not found")])
def test_a_missing_key_fails_when_a_secret_is_encrypted_not_when_the_encoding_is_prepared(
    sqlite_session_factory: sessionmaker[Session], tenant_exists: bool, message: str
) -> None:
    if tenant_exists:
        _add_tenant(sqlite_session_factory, public_key=None)
    provider = RSAKeyProvider()

    encoding = provider.get_encrypt_encoding("tenant-1")

    with pytest.raises(ValueError, match=message):
        provider.encrypt_with_encoding("secret", encoding)


class _TaggingKeyProvider(BaseKeyProvider):
    """A provider whose encryption reads no database: it tags the text with the tenant."""

    @override
    def generate_key_pair(self, tenant_id: str) -> str:
        return tenant_id

    @override
    def encrypt(self, tenant_id: str, text: str) -> bytes:
        return f"{tenant_id}:{text}".encode()

    @override
    def get_decrypt_decoding(self, tenant_id: str) -> str:
        return tenant_id

    @override
    def decrypt_with_decoding(self, encrypted_text: bytes, decoding: str) -> str:
        return encrypted_text.decode().removeprefix(f"{decoding}:")


def test_a_provider_without_a_key_lookup_encrypts_through_its_plain_encryption() -> None:
    provider = _TaggingKeyProvider()

    encoding = provider.get_encrypt_encoding("tenant-1")

    assert provider.encrypt_with_encoding("secret", encoding) == provider.encrypt("tenant-1", "secret")


@pytest.fixture
def legacy_scoped_session(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the legacy path a real caller session so its lifecycle is observable."""
    monkeypatch.setattr(db, "session", sqlite_session)


@pytest.fixture(scope="module")
def keys() -> tuple[RSA.RsaKey, RSA.RsaKey]:
    return RSA.generate(2048), RSA.generate(2048)


def _save_tenant(factory: sessionmaker[Session], key: RSA.RsaKey | None) -> str:
    """Commit a tenant whose key can be read by an independent session."""
    tenant = Tenant(name="RSA tenant", encrypt_public_key=key.publickey().export_key().decode() if key else None)
    with factory.begin() as session:
        session.add(tenant)
    return tenant.id


def _decrypt(ciphertext: bytes, key: RSA.RsaKey) -> str:
    """Read the existing hybrid envelope with a real private key, without storage I/O."""
    assert ciphertext.startswith(b"HYBRID:")
    decoding = (key, gmpy2_pkcs10aep_cipher.new(key))
    return RSAKeyProvider().decrypt_with_decoding(ciphertext, decoding)


@pytest.mark.usefixtures("legacy_scoped_session")
def test_encrypt_uses_only_the_requested_tenants_key(
    sqlite_session_factory: sessionmaker[Session], keys: tuple[RSA.RsaKey, RSA.RsaKey]
) -> None:
    tenant_ids = [_save_tenant(sqlite_session_factory, key) for key in keys]
    provider = RSAKeyProvider()
    for tenant_id, key in zip(tenant_ids, keys, strict=True):
        ciphertext = provider.encrypt(tenant_id, "credential-秘密")
        assert _decrypt(ciphertext, key) == "credential-秘密"
        other_key = keys[1] if key is keys[0] else keys[0]
        with pytest.raises(ValueError, match="Incorrect decryption"):
            _decrypt(ciphertext, other_key)


@pytest.mark.usefixtures("legacy_scoped_session")
def test_encrypt_observes_committed_key_updates(
    sqlite_session_factory: sessionmaker[Session], keys: tuple[RSA.RsaKey, RSA.RsaKey]
) -> None:
    tenant_id = _save_tenant(sqlite_session_factory, keys[0])
    provider = RSAKeyProvider()
    assert _decrypt(provider.encrypt(tenant_id, "before"), keys[0]) == "before"
    with sqlite_session_factory.begin() as session:
        tenant = session.get_one(Tenant, tenant_id)
        tenant.encrypt_public_key = keys[1].publickey().export_key().decode()
    assert _decrypt(provider.encrypt(tenant_id, "after"), keys[1]) == "after"


@pytest.mark.usefixtures("legacy_scoped_session")
def test_encrypt_does_not_flush_unrelated_caller_changes(
    sqlite_session_factory: sessionmaker[Session], sqlite_session: Session, keys: tuple[RSA.RsaKey, RSA.RsaKey]
) -> None:
    tenant_id = _save_tenant(sqlite_session_factory, keys[0])
    pending = Tenant(name="Pending caller change")
    sqlite_session.add(pending)
    assert _decrypt(RSAKeyProvider().encrypt(tenant_id, "credential"), keys[0]) == "credential"
    assert pending in sqlite_session.new


@pytest.mark.usefixtures("legacy_scoped_session")
@pytest.mark.parametrize("failure", ["missing-tenant", "missing-key", "invalid-key", "none"])
def test_encrypt_returns_its_database_connection(
    failure: str,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    keys: tuple[RSA.RsaKey, RSA.RsaKey],
) -> None:
    tenant_id = _save_tenant(sqlite_session_factory, None if failure == "missing-key" else keys[0])
    if failure == "invalid-key":
        with sqlite_session_factory.begin() as session:
            session.get_one(Tenant, tenant_id).encrypt_public_key = "invalid PEM"
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    encrypt = rsa.encrypt

    def encrypt_without_connection(text: str, public_key: str | bytes) -> bytes:
        assert pool.checkedout() == 0
        return encrypt(text, public_key)

    monkeypatch.setattr(rsa, "encrypt", encrypt_without_connection)
    provider = RSAKeyProvider()
    if failure == "none":
        assert _decrypt(provider.encrypt(tenant_id, "credential"), keys[0]) == "credential"
    else:
        requested_id = "00000000-0000-0000-0000-000000000000" if failure == "missing-tenant" else tenant_id
        expected = (
            f"Tenant with id {requested_id} not found"
            if failure == "missing-tenant"
            else f"Tenant with id {tenant_id} has no encrypt_public_key"
            if failure == "missing-key"
            else "RSA key format is not supported"
        )
        with pytest.raises(ValueError, match=expected):
            provider.encrypt(requested_id, "credential")
    assert pool.checkedout() == 0
