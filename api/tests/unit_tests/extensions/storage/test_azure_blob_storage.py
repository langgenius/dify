"""Azure object absence permits provisioning; backend failures never imply absence."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Never
from unittest.mock import create_autospec

import pytest
from azure.core.exceptions import HttpResponseError, ResourceExistsError, ResourceNotFoundError, ServiceRequestError
from azure.core.pipeline.transport import HttpRequest, HttpResponse
from azure.storage.blob import BlobServiceClient

from extensions.storage.azure_blob_storage import AzureBlobStorage
from libs.credential_cipher import CredentialKeyUnavailableError
from libs.key_providers.deployment_local import LocalDeploymentKeyBackend
from tests.helpers.unit.config_override import apply_config_overrides

_DEPLOYMENT_KEY_PATH = "privkeys/deployments/deployment/private.pem"


def _error_response(code: str, status: int) -> HttpResponse:
    response = HttpResponse(HttpRequest("GET", "https://storage.example.com/key"), None)
    response.headers = {"x-ms-error-code": code}
    response.status_code = status
    response.reason = code
    return response


def _missing(code: str) -> ResourceNotFoundError:
    return ResourceNotFoundError("Missing Azure resource", response=_error_response(code, 404))


@dataclass
class _Download:
    data: bytes

    def readall(self) -> bytes:
        return self.data


@dataclass
class _KeyBlob:
    read: Callable[[], bytes]

    def download_blob(self) -> _Download:
        return _Download(self.read())


class _KeyContainer:
    def __init__(self, read: Callable[[], bytes], write: Callable[[bytes], None]) -> None:
        self._blob = _KeyBlob(read)
        self._write = write
        self.overwrite_options: list[bool] = []

    def get_blob_client(self, *, blob: str) -> _KeyBlob:
        assert blob == _DEPLOYMENT_KEY_PATH
        return self._blob

    def upload_blob(self, filename: str, data: bytes, *, overwrite: bool) -> None:
        assert filename == _DEPLOYMENT_KEY_PATH
        self.overwrite_options.append(overwrite)
        self._write(data)


def _key_backend(monkeypatch: pytest.MonkeyPatch, container: _KeyContainer) -> LocalDeploymentKeyBackend:
    storage = AzureBlobStorage()
    storage.bucket_name = "deployment-keys"
    client = _AzureClient(container)
    monkeypatch.setattr(storage, "_sync_client", lambda: client)
    return LocalDeploymentKeyBackend(storage)


def test_first_deployment_key_is_created_and_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    stored: dict[str, bytes] = {}

    def read() -> bytes:
        if "key" not in stored:
            raise _missing("BlobNotFound")
        return stored["key"]

    def upload(data: bytes) -> None:
        assert "key" not in stored
        stored["key"] = data

    container = _KeyContainer(read, upload)
    backend = _key_backend(monkeypatch, container)

    reference = backend.provision("deployment", None)
    cipher = backend.bind("deployment", reference)
    assert cipher.decrypt(cipher.encrypt("credential")) == "credential"
    assert backend.provision("deployment", None) == reference
    assert backend.provision("deployment", reference) == reference
    assert container.overwrite_options == [False]


@pytest.mark.parametrize(
    "error",
    [
        _missing("ContainerNotFound"),
        _missing("UnknownResource"),
        HttpResponseError("Access denied", status_code=403),
        ServiceRequestError("Network unavailable"),
    ],
)
def test_storage_failure_never_creates_a_deployment_key(error: Exception, monkeypatch: pytest.MonkeyPatch) -> None:
    def read() -> Never:
        raise error

    def upload(_data: bytes) -> Never:
        pytest.fail("Storage errors must prevent key creation")

    container = _KeyContainer(read, upload)

    with pytest.raises(CredentialKeyUnavailableError):
        _key_backend(monkeypatch, container).provision("deployment", None)
    assert container.overwrite_options == []


def test_losing_atomic_creation_recovers_the_stored_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from Crypto.PublicKey import RSA

    encoded = RSA.generate(2048).export_key()
    reads = iter((_missing("BlobNotFound"), encoded, encoded))

    def read() -> bytes:
        result = next(reads)
        if isinstance(result, ResourceNotFoundError):
            raise result
        return result

    def upload(_data: bytes) -> Never:
        raise ResourceExistsError("Existing blob", response=_error_response("BlobAlreadyExists", 409))

    container = _KeyContainer(read, upload)
    backend = _key_backend(monkeypatch, container)

    reference = backend.provision("deployment", None)
    assert reference == RSA.import_key(encoded).publickey().export_key().decode("ascii")
    assert backend.bind("deployment", reference).encrypt("credential")
    assert container.overwrite_options == [False]


class _AzureContainer:
    def __init__(self, *objects: str, error: Exception | None = None) -> None:
        self.objects = set(objects)
        self.error = error
        self.deleted: list[str] = []

    def delete_blob(self, filename: str) -> None:
        self.deleted.append(filename)
        if self.error is not None:
            raise self.error
        if filename not in self.objects:
            raise ResourceNotFoundError("missing")
        self.objects.remove(filename)


class _AzureClient[Container]:
    def __init__(self, container: Container) -> None:
        self.container = container
        self.requested_containers: list[str] = []

    def get_container_client(self, *, container: str) -> Container:
        self.requested_containers.append(container)
        return self.container


def _delete_storage(
    monkeypatch: pytest.MonkeyPatch, client: _AzureClient[_AzureContainer], container_name: str
) -> AzureBlobStorage:
    apply_config_overrides(
        monkeypatch,
        AZURE_BLOB_CONTAINER_NAME=container_name,
        AZURE_BLOB_ACCOUNT_URL="",
        AZURE_BLOB_ACCOUNT_NAME="",
        AZURE_BLOB_ACCOUNT_KEY="",
    )
    client_port = create_autospec(BlobServiceClient, instance=True, spec_set=True)
    client_port.get_container_client.side_effect = client.get_container_client
    storage = AzureBlobStorage()
    monkeypatch.setattr(storage, "_sync_client", lambda: client_port)
    return storage


def test_delete_succeeds_when_object_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    container = _AzureContainer("private.pem", "kept.pem")
    client = _AzureClient(container)
    storage = _delete_storage(monkeypatch, client, "bucket")

    storage.delete("missing.txt")
    storage.delete("private.pem")
    storage.delete("private.pem")

    assert client.requested_containers == ["bucket"] * 3
    assert container.deleted == ["missing.txt", "private.pem", "private.pem"]
    assert container.objects == {"kept.pem"}


def test_delete_propagates_non_missing_sdk_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    container = _AzureContainer("retry.txt", error=HttpResponseError("forbidden"))
    client = _AzureClient(container)
    storage = _delete_storage(monkeypatch, client, "test-container")

    with pytest.raises(HttpResponseError, match="forbidden"):
        storage.delete("retry.txt")

    assert client.requested_containers == ["test-container"]
    assert container.deleted == ["retry.txt"]
