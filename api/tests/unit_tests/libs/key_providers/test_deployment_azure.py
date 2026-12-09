"""Azure deployment version pinning and retry behavior with real local RSA wrapping."""

import pytest
from azure.core.exceptions import ResourceNotFoundError, ServiceRequestError
from azure.identity import EnvironmentCredential
from azure.keyvault.keys import KeyClient, KeyRotationPolicy, KeyVaultKey
from azure.keyvault.keys.crypto import CryptographyClient
from Crypto.PublicKey import RSA
from Crypto.Util.number import long_to_bytes

from libs.credential_cipher import CredentialKeyUnavailableError, InvalidCredentialCiphertextError
from libs.key_providers.deployment_azure import AzureDeploymentKeyBackend

_VAULT_URL = "https://test.vault.azure.net"


class _Vault:
    def __init__(self) -> None:
        self.keys: dict[str, dict[str, KeyVaultKey]] = {}
        self.policies: dict[str, KeyRotationPolicy] = {}
        self.read_error: ServiceRequestError | None = None

    def get_key(self, name: str) -> KeyVaultKey:
        if self.read_error is not None:
            raise self.read_error
        if name not in self.keys:
            raise ResourceNotFoundError
        return next(reversed(self.keys[name].values()))

    def create_rsa_key(self, name: str, *, size: int) -> KeyVaultKey:
        versions = self.keys.setdefault(name, {})
        version = str(len(versions) + 1)
        material = RSA.generate(size)
        key = KeyVaultKey(
            f"{_VAULT_URL}/keys/{name}/{version}",
            kty="RSA",
            key_ops=["wrapKey", "unwrapKey"],
            n=long_to_bytes(material.n),
            e=long_to_bytes(material.e),
            d=long_to_bytes(material.d),
            p=long_to_bytes(material.p),
            q=long_to_bytes(material.q),
        )
        versions[version] = key
        return key

    def get_cryptography_client(self, name: str, *, key_version: str) -> CryptographyClient:
        return CryptographyClient.from_jwk(self.keys[name][key_version].key)

    def update_key_rotation_policy(self, name: str, *, policy: KeyRotationPolicy) -> None:
        self.policies[name] = policy


@pytest.fixture
def azure_backend(monkeypatch: pytest.MonkeyPatch) -> tuple[AzureDeploymentKeyBackend, _Vault]:
    vault = _Vault()
    client = KeyClient(_VAULT_URL, EnvironmentCredential())
    monkeypatch.setattr(client, "get_key", vault.get_key)
    monkeypatch.setattr(client, "create_rsa_key", vault.create_rsa_key)
    monkeypatch.setattr(client, "get_cryptography_client", vault.get_cryptography_client)
    monkeypatch.setattr(client, "update_key_rotation_policy", vault.update_key_rotation_policy)
    return AzureDeploymentKeyBackend(client, key_size=2048, rotation_days=90), vault


def test_recovery_does_not_create_another_version(azure_backend: tuple[AzureDeploymentKeyBackend, _Vault]) -> None:
    backend, vault = azure_backend
    reference = backend.provision("a", None)
    assert reference == "dify-deployment-a"
    assert backend.provision("a", None) == reference
    assert backend.provision("a", reference) == reference
    assert len(vault.keys[reference]) == 1
    policy = vault.policies[reference]
    assert policy.expires_in is None


def test_rotation_preserves_old_ciphertexts_and_randomizes_new_ones(
    azure_backend: tuple[AzureDeploymentKeyBackend, _Vault],
) -> None:
    backend, vault = azure_backend
    reference = backend.provision("a", None)
    cipher = backend.bind("a", reference)
    first = cipher.encrypt("凭据")
    vault.create_rsa_key(reference, size=2048)
    second = cipher.encrypt("凭据")
    assert first != second
    assert cipher.decrypt(first) == cipher.decrypt(second) == "凭据"
    middle = len(first) // 2
    for broken in (
        b"",
        first[:20],
        first[:-1],
        first + b"x",
        first[:middle] + bytes([first[middle] ^ 1]) + first[middle + 1 :],
    ):
        with pytest.raises(InvalidCredentialCiphertextError):
            cipher.decrypt(broken)
    other = backend.bind("b", backend.provision("b", None))
    with pytest.raises(InvalidCredentialCiphertextError):
        other.decrypt(first)


def test_missing_reference_or_key_never_provisions_on_read(
    azure_backend: tuple[AzureDeploymentKeyBackend, _Vault],
) -> None:
    backend, vault = azure_backend
    with pytest.raises(CredentialKeyUnavailableError):
        backend.bind("a", "dify-tenant-a")
    with pytest.raises(CredentialKeyUnavailableError):
        backend.provision("a", "dify-deployment-a")
    assert vault.keys == {}


def test_azure_errors_are_sanitized(azure_backend: tuple[AzureDeploymentKeyBackend, _Vault]) -> None:
    backend, vault = azure_backend
    vault.read_error = ServiceRequestError("raw-credential-from-provider")
    with pytest.raises(CredentialKeyUnavailableError) as failure:
        backend.provision("a", None)
    assert "raw-credential" not in str(failure.value)
