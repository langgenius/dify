from collections.abc import Generator
from typing import override

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from configs import dify_config
from extensions.storage.base_storage import BaseStorage


class OracleOCIStorage(BaseStorage):
    """Implementation for Oracle OCI storage."""

    def __init__(self):
        super().__init__()

        self.bucket_name = dify_config.OCI_BUCKET_NAME
        self.client = boto3.client(
            "s3",
            aws_secret_access_key=dify_config.OCI_SECRET_KEY,
            aws_access_key_id=dify_config.OCI_ACCESS_KEY,
            endpoint_url=dify_config.OCI_ENDPOINT,
            region_name=dify_config.OCI_REGION,
        )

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
            if ex.response.get("Error", {}).get("Code") == "NoSuchKey":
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
            if ex.response.get("Error", {}).get("Code") == "NoSuchKey":
                raise FileNotFoundError("File not found") from ex
            else:
                raise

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

    @override
    def scan(self, path: str, files: bool = True, directories: bool = False) -> list[str]:
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket_name, Prefix=path)
        keys = (obj["Key"] for page in pages for obj in page.get("Contents", []))
        return self._filter_scan_keys(keys, files, directories)
