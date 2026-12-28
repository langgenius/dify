from collections.abc import Generator
from datetime import timedelta
from typing import override

from azure.core.exceptions import AzureError, HttpResponseError, ResourceExistsError, ResourceNotFoundError
from azure.core.pipeline.transport import HttpResponse
from azure.core.rest import HttpResponse as RestHttpResponse
from azure.identity import ChainedTokenCredential, DefaultAzureCredential
from azure.storage.blob import AccountSasPermissions, BlobServiceClient, ResourceTypes, generate_account_sas

from configs import dify_config
from extensions.ext_redis import redis_client
from extensions.storage.base_storage import BaseStorage
from libs.datetime_utils import naive_utc_now


def _has_error_code(error: HttpResponseError, code: str) -> bool:
    """Read the service code from either public synchronous Azure response API."""
    response = error.response
    return isinstance(response, (HttpResponse, RestHttpResponse)) and response.headers.get("x-ms-error-code") == code


class AzureBlobStorage(BaseStorage):
    """Implementation for Azure Blob storage."""

    def __init__(self):
        super().__init__()
        self.bucket_name = dify_config.AZURE_BLOB_CONTAINER_NAME
        self.account_url = dify_config.AZURE_BLOB_ACCOUNT_URL
        self.account_name = dify_config.AZURE_BLOB_ACCOUNT_NAME
        self.account_key = dify_config.AZURE_BLOB_ACCOUNT_KEY

        self.credential: ChainedTokenCredential | None = None
        if self.account_key == "managedidentity":
            self.credential = DefaultAzureCredential()
        else:
            self.credential = None

    @override
    def save(self, filename, data):
        if not self.bucket_name:
            return

        client = self._sync_client()
        blob_container = client.get_container_client(container=self.bucket_name)
        blob_container.upload_blob(filename, data)

    @override
    def save_if_absent(self, filename: str, data: bytes) -> bool:
        """Require a configured container; publish one block blob with the SDK's atomic no-overwrite condition."""
        if not self.bucket_name:
            raise OSError("Azure container is not configured")
        try:
            container = self._sync_client().get_container_client(container=self.bucket_name)
            container.upload_blob(filename, data, overwrite=False)
        except ResourceExistsError as error:
            if _has_error_code(error, "BlobAlreadyExists"):
                return False
            raise OSError("Azure atomic creation failed") from None
        except AzureError:
            raise OSError("Azure atomic creation failed") from None
        return True

    @override
    def load_once(self, filename: str) -> bytes:
        if not self.bucket_name:
            raise OSError("Azure container is not configured")

        try:
            client = self._sync_client()
            blob = client.get_container_client(container=self.bucket_name)
            blob = blob.get_blob_client(blob=filename)
            data = blob.download_blob().readall()
        except ResourceNotFoundError as error:
            if _has_error_code(error, "BlobNotFound"):
                raise FileNotFoundError("File not found") from None
            raise OSError("Azure read failed") from None
        except AzureError:
            raise OSError("Azure read failed") from None
        if not isinstance(data, bytes):
            raise TypeError(f"Expected bytes from blob.readall(), got {type(data).__name__}")
        return data

    @override
    def load_stream(self, filename: str) -> Generator:
        if not self.bucket_name:
            raise FileNotFoundError("Azure bucket name is not configured.")

        client = self._sync_client()
        blob = client.get_blob_client(container=self.bucket_name, blob=filename)
        blob_data = blob.download_blob()
        yield from blob_data.chunks()

    @override
    def download(self, filename, target_filepath):
        if not self.bucket_name:
            return

        client = self._sync_client()

        blob = client.get_blob_client(container=self.bucket_name, blob=filename)
        with open(target_filepath, "wb") as my_blob:
            blob_data = blob.download_blob()
            blob_data.readinto(my_blob)

    @override
    def exists(self, filename):
        if not self.bucket_name:
            return False

        client = self._sync_client()

        blob = client.get_blob_client(container=self.bucket_name, blob=filename)
        return blob.exists()

    @override
    def delete(self, filename: str) -> None:
        if not self.bucket_name:
            return

        client = self._sync_client()

        try:
            blob_container = client.get_container_client(container=self.bucket_name)
            blob_container.delete_blob(filename)
        except ResourceNotFoundError:
            # Storage deletion is idempotent. Callers use it for retryable
            # compensation after an ambiguous provisioning response.
            return

    @override
    def scan(self, path: str, files: bool = True, directories: bool = False) -> list[str]:
        if not self.bucket_name:
            raise ValueError("Azure bucket name is not configured.")
        container = self._sync_client().get_container_client(container=self.bucket_name)
        # ItemPaged follows continuation tokens automatically.
        keys = (blob.name for blob in container.list_blobs(name_starts_with=path))
        return self._filter_scan_keys(keys, files, directories)

    def _sync_client(self):
        if self.account_key == "managedidentity":
            return BlobServiceClient(account_url=self.account_url, credential=self.credential)  # type: ignore

        cache_key = f"azure_blob_sas_token_{self.account_name}_{self.account_key}"
        cache_result = redis_client.get(cache_key)
        if cache_result is not None:
            sas_token = cache_result.decode("utf-8")
        else:
            sas_token = generate_account_sas(
                account_name=self.account_name or "",
                account_key=self.account_key or "",
                resource_types=ResourceTypes(service=True, container=True, object=True),
                permission=AccountSasPermissions(read=True, write=True, delete=True, list=True, add=True, create=True),
                expiry=naive_utc_now() + timedelta(hours=1),
            )
            redis_client.set(cache_key, sas_token, ex=3000)
        return BlobServiceClient(account_url=self.account_url or "", credential=sas_token)
