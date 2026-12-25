from collections.abc import Generator
from typing import override

import tos
from tos.exceptions import TosError, TosServerError

from configs import dify_config
from extensions.storage.base_storage import BaseStorage


class VolcengineTosStorage(BaseStorage):
    """Implementation for Volcengine TOS storage."""

    def __init__(self):
        super().__init__()
        if not dify_config.VOLCENGINE_TOS_ACCESS_KEY:
            raise ValueError("VOLCENGINE_TOS_ACCESS_KEY is not set")
        if not dify_config.VOLCENGINE_TOS_SECRET_KEY:
            raise ValueError("VOLCENGINE_TOS_SECRET_KEY is not set")
        if not dify_config.VOLCENGINE_TOS_ENDPOINT:
            raise ValueError("VOLCENGINE_TOS_ENDPOINT is not set")
        if not dify_config.VOLCENGINE_TOS_REGION:
            raise ValueError("VOLCENGINE_TOS_REGION is not set")
        self.bucket_name = dify_config.VOLCENGINE_TOS_BUCKET_NAME
        self.client = tos.TosClientV2(
            ak=dify_config.VOLCENGINE_TOS_ACCESS_KEY,
            sk=dify_config.VOLCENGINE_TOS_SECRET_KEY,
            endpoint=dify_config.VOLCENGINE_TOS_ENDPOINT,
            region=dify_config.VOLCENGINE_TOS_REGION,
        )

    @override
    def save(self, filename, data):
        if not self.bucket_name:
            raise ValueError("VOLCENGINE_TOS_BUCKET_NAME is not set")
        self.client.put_object(bucket=self.bucket_name, key=filename, content=data)

    @override
    def save_if_absent(self, filename: str, data: bytes) -> bool:
        """Require a bucket; use the TOS atomic no-overwrite condition."""
        if not self.bucket_name:
            raise OSError("TOS bucket is not configured")
        try:
            self.client.put_object(bucket=self.bucket_name, key=filename, content=data, forbid_overwrite=True)
        except TosServerError as error:
            if error.code == "FileAlreadyExists":
                return False
            raise OSError("TOS atomic creation failed") from None
        except TosError:
            raise OSError("TOS atomic creation failed") from None
        return True

    @override
    def load_once(self, filename: str) -> bytes:
        if not self.bucket_name:
            raise OSError("TOS bucket is not configured")
        try:
            data = self.client.get_object(bucket=self.bucket_name, key=filename).read()
        except TosServerError as error:
            if error.code == "NoSuchKey":
                raise FileNotFoundError("File not found") from None
            raise OSError("TOS read failed") from None
        except TosError:
            raise OSError("TOS read failed") from None
        if not isinstance(data, bytes):
            raise TypeError(f"Expected bytes, got {type(data).__name__}")
        return data

    @override
    def load_stream(self, filename: str) -> Generator:
        if not self.bucket_name:
            raise FileNotFoundError("VOLCENGINE_TOS_BUCKET_NAME is not set")
        response = self.client.get_object(bucket=self.bucket_name, key=filename)
        while chunk := response.read(4096):
            yield chunk

    @override
    def download(self, filename, target_filepath):
        if not self.bucket_name:
            raise ValueError("VOLCENGINE_TOS_BUCKET_NAME is not set")
        self.client.get_object_to_file(bucket=self.bucket_name, key=filename, file_path=target_filepath)

    @override
    def exists(self, filename):
        if not self.bucket_name:
            return False
        res = self.client.head_object(bucket=self.bucket_name, key=filename)
        return res.status_code == 200

    @override
    def exists_for_read(self, filename: str) -> bool:
        """Check object metadata, propagating bucket and service failures to the reader."""
        if not self.bucket_name:
            raise ValueError("VOLCENGINE_TOS_BUCKET_NAME is not set")
        try:
            response = self.client.head_object(bucket=self.bucket_name, key=filename)
        except TosServerError as exc:
            # TOS reports an empty code for a HEAD response with no error body.
            if exc.status_code == 404 and exc.code in ("", "NoSuchKey"):
                return False
            raise
        if response.status_code != 200:
            raise RuntimeError("TOS object metadata unavailable")
        return True

    @override
    def delete(self, filename: str):
        if not self.bucket_name:
            return
        self.client.delete_object(bucket=self.bucket_name, key=filename)

    @override
    def scan(self, path: str, files: bool = True, directories: bool = False) -> list[str]:
        if not self.bucket_name:
            raise ValueError("VOLCENGINE_TOS_BUCKET_NAME is not set")
        keys: list[str] = []
        marker = ""
        while True:
            page = self.client.list_objects(bucket=self.bucket_name, prefix=path, marker=marker, max_keys=1000)
            keys.extend(obj.key for obj in page.contents)
            if not page.is_truncated:
                break
            if not page.next_marker or page.next_marker == marker:
                raise RuntimeError("TOS object listing did not advance its pagination marker")
            marker = page.next_marker
        return self._filter_scan_keys(keys, files, directories)
