"""Shared object operations for storage backends that speak the S3 API through boto3."""

from collections.abc import Generator
from typing import Any, NoReturn, override

from botocore.exceptions import ClientError

from extensions.storage.base_storage import BaseStorage


class S3CompatibleStorage(BaseStorage):
    """Base class for storages backed by a boto3 S3 client.

    Subclasses build ``self.client`` and set ``self.bucket_name`` in ``__init__``.
    """

    bucket_name: str | None
    client: Any

    @staticmethod
    def _is_missing_key(ex: ClientError) -> bool:
        return ex.response.get("Error", {}).get("Code") == "NoSuchKey"

    def _raise_load_stream_error(self, ex: ClientError) -> NoReturn:
        """Translate a ClientError raised while streaming an object; subclasses may refine it."""
        if self._is_missing_key(ex):
            raise FileNotFoundError("File not found") from ex
        raise ex

    @override
    def save(self, filename, data):
        self.client.put_object(Bucket=self.bucket_name, Key=filename, Body=data)

    @override
    def load_once(self, filename: str) -> bytes:
        try:
            data: bytes = self.client.get_object(Bucket=self.bucket_name, Key=filename)["Body"].read()
        except ClientError as ex:
            if self._is_missing_key(ex):
                raise FileNotFoundError("File not found") from ex
            raise
        return data

    @override
    def load_stream(self, filename: str) -> Generator:
        try:
            response = self.client.get_object(Bucket=self.bucket_name, Key=filename)
            yield from response["Body"].iter_chunks()
        except ClientError as ex:
            self._raise_load_stream_error(ex)

    @override
    def download(self, filename, target_filepath):
        self.client.download_file(self.bucket_name, filename, target_filepath)

    @override
    def exists(self, filename):
        try:
            self.client.head_object(Bucket=self.bucket_name, Key=filename)
            return True
        except ClientError:
            return False

    @override
    def delete(self, filename: str):
        self.client.delete_object(Bucket=self.bucket_name, Key=filename)
