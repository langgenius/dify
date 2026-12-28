"""Shared object operations for storage backends that speak the S3 API through boto3."""

from collections.abc import Generator
from typing import Any, NoReturn, override

from botocore.exceptions import BotoCoreError, ClientError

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
    def save_if_absent(self, filename: str, data: bytes) -> bool:
        """Atomically create an object with the S3 conditional-write precondition."""
        try:
            self.client.put_object(Bucket=self.bucket_name, Key=filename, Body=data, IfNoneMatch="*")
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") == "PreconditionFailed":
                return False
            raise OSError("S3 atomic creation failed") from None
        except BotoCoreError:
            raise OSError("S3 atomic creation failed") from None
        return True

    @override
    def load_once(self, filename: str) -> bytes:
        try:
            data: bytes = self.client.get_object(Bucket=self.bucket_name, Key=filename)["Body"].read()
        except ClientError as ex:
            if self._is_missing_key(ex):
                raise FileNotFoundError("File not found") from ex
            raise OSError("S3 read failed") from None
        except BotoCoreError:
            raise OSError("S3 read failed") from None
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
            return self.exists_for_read(filename)
        except ClientError:
            return False

    @override
    def exists_for_read(self, filename: str) -> bool:
        """Distinguish missing objects from access, throttling and bucket failures."""
        try:
            self.client.head_object(Bucket=self.bucket_name, Key=filename)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise
        return True

    @override
    def delete(self, filename: str):
        self.client.delete_object(Bucket=self.bucket_name, Key=filename)
