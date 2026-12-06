"""RSA encryption reads committed tenant keys without retaining a database lease."""

import pytest
from Crypto.Cipher import AES
from Crypto.PublicKey import RSA
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from libs import gmpy2_pkcs10aep_cipher
from libs.key_providers.rsa_key_provider import RSAKeyProvider
from models.account import Tenant
from models.engine import db


@pytest.fixture(autouse=True)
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
    payload = ciphertext[len(b"HYBRID:") :]
    size = key.size_in_bytes()
    aes_key = gmpy2_pkcs10aep_cipher.new(key).decrypt(payload[:size])
    cipher = AES.new(aes_key, AES.MODE_EAX, nonce=payload[size : size + 16])
    return cipher.decrypt_and_verify(payload[size + 32 :], payload[size + 16 : size + 32]).decode()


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


def test_encrypt_does_not_flush_unrelated_caller_changes(
    sqlite_session_factory: sessionmaker[Session], sqlite_session: Session, keys: tuple[RSA.RsaKey, RSA.RsaKey]
) -> None:
    tenant_id = _save_tenant(sqlite_session_factory, keys[0])
    pending = Tenant(name="Pending caller change")
    sqlite_session.add(pending)
    assert _decrypt(RSAKeyProvider().encrypt(tenant_id, "credential"), keys[0]) == "credential"
    assert pending in sqlite_session.new


@pytest.mark.parametrize("failure", ["missing-tenant", "missing-key", "invalid-key", "none"])
def test_encrypt_returns_its_database_connection(
    failure: str,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    keys: tuple[RSA.RsaKey, RSA.RsaKey],
) -> None:
    tenant_id = _save_tenant(sqlite_session_factory, None if failure == "missing-key" else keys[0])
    if failure == "invalid-key":
        with sqlite_session_factory.begin() as session:
            session.get_one(Tenant, tenant_id).encrypt_public_key = "invalid PEM"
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
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.checkedout() == 0
