import logging
from collections.abc import Generator
from pathlib import Path
from typing import override
from urllib.parse import quote

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from configs import dify_config
from extensions.storage.base_storage import BaseStorage

logger = logging.getLogger(__name__)


class AwsS3Storage(BaseStorage):
    """Implementation for Amazon Web Services S3 storage."""

    def __init__(self):
        super().__init__()
        self.bucket_name = dify_config.S3_BUCKET_NAME
        # Share transport settings without overriding the IAM profile's S3 options.
        config = Config(
            connect_timeout=dify_config.S3_CONNECT_TIMEOUT,
            read_timeout=dify_config.S3_READ_TIMEOUT,
            tcp_keepalive=dify_config.S3_TCP_KEEPALIVE,
        )
        if dify_config.S3_USE_AWS_MANAGED_IAM:
            logger.info("Using AWS managed IAM role for S3")

            session = boto3.Session()
            region_name = dify_config.S3_REGION
            self.client = session.client(service_name="s3", region_name=region_name, config=config)
        else:
            logger.info("Using ak and sk for S3")

            config = config.merge(
                Config(
                    s3={"addressing_style": dify_config.S3_ADDRESS_STYLE},
                    request_checksum_calculation="when_required",
                    response_checksum_validation="when_required",
                )
            )

            self.client = boto3.client(
                "s3",
                aws_secret_access_key=dify_config.S3_SECRET_KEY,
                aws_access_key_id=dify_config.S3_ACCESS_KEY,
                endpoint_url=dify_config.S3_ENDPOINT,
                region_name=dify_config.S3_REGION,
                config=config,
            )
        # create bucket
        try:
            self.client.head_bucket(Bucket=self.bucket_name)
        except ClientError as e:
            # if bucket not exists, create it
            if e.response.get("Error", {}).get("Code") == "404":
                self.client.create_bucket(Bucket=self.bucket_name)
            # if bucket is not accessible, pass, maybe the bucket is existing but not accessible
            elif e.response.get("Error", {}).get("Code") == "403":
                pass
            else:
                # other error, raise exception
                raise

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
    def save_from_path(self, key: str, source: Path) -> None:
        """Upload a completed local file with one multipart transfer at a time."""
        self.client.upload_file(
            str(source),
            self.bucket_name,
            key,
            Config=TransferConfig(multipart_chunksize=8 * 1024 * 1024, max_concurrency=1, use_threads=False),
        )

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
                raise FileNotFoundError("file not found") from ex
            elif "reached max retries" in str(ex):
                raise ValueError("please do not request the same file too frequently") from ex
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
    def generate_presigned_url(
        self,
        filename: str,
        *,
        expires_in: int,
        content_type: str | None = None,
        download_filename: str | None = None,
    ) -> str:
        params = {"Bucket": self.bucket_name, "Key": filename}
        if content_type:
            params["ResponseContentType"] = content_type
        if download_filename:
            params["ResponseContentDisposition"] = f"attachment; filename*=UTF-8''{quote(download_filename)}"

        return self.client.generate_presigned_url(
            "get_object",
            Params=params,
            ExpiresIn=expires_in,
        )

    @override
    def scan(self, path: str, files: bool = True, directories: bool = False) -> list[str]:
        """Recursively list keys below a portable storage directory."""
        if not files and not directories:
            raise ValueError("At least one of files or directories must be True")

        normalized_path = path.strip("/")
        prefix = f"{normalized_path}/" if normalized_path else ""
        results: set[str] = set()
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket_name, Prefix=prefix):
            for item in page.get("Contents", []):
                key = item.get("Key")
                if not isinstance(key, str) or not key.startswith(prefix):
                    continue
                if key.endswith("/"):
                    if directories:
                        results.add(key)
                    continue

                if files:
                    results.add(key)
                if directories:
                    current = prefix
                    for segment in key[len(prefix) :].split("/")[:-1]:
                        current = f"{current}{segment}/"
                        results.add(current)

        return sorted(results)
