"""The default key provider's prepared encryption: key lookup first, encryption later without a database."""

from typing import override

import pytest
from Crypto.PublicKey import RSA
from sqlalchemy.orm import Session, sessionmaker

from libs import gmpy2_pkcs10aep_cipher
from libs.key_providers.base import BaseKeyProvider
from libs.key_providers.rsa_key_provider import RSAKeyProvider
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
