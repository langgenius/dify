from typing import override

import boto3

from configs import dify_config
from extensions.storage.s3_compatible_storage import S3CompatibleStorage


class OracleOCIStorage(S3CompatibleStorage):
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
    def scan(self, path: str, files: bool = True, directories: bool = False) -> list[str]:
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket_name, Prefix=path)
        keys = (obj["Key"] for page in pages for obj in page.get("Contents", []))
        return self._filter_scan_keys(keys, files, directories)
