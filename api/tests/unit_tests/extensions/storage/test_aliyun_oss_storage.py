from typing import override
from unittest.mock import patch

import pytest
from oss2 import Auth, Bucket
from oss2.exceptions import NoSuchKey

from extensions.storage.aliyun_oss_storage import AliyunOssStorage
from tests.helpers.unit.oss.__mock.base import (
    BaseStorageTest,
    get_example_bucket,
    get_example_folder,
)

pytest_plugins = ("tests.helpers.unit.oss.__mock.aliyun_oss",)


class TestAliyunOss(BaseStorageTest):
    @pytest.fixture(autouse=True)
    @override
    def setup_method(self, setup_aliyun_oss_mock: None) -> None:
        """Executed before each test method."""
        with patch.object(Auth, "__init__", return_value=None):
            self.storage = AliyunOssStorage()
        self.storage.bucket_name = get_example_bucket()
        self.storage.folder = get_example_folder()

    def test_load_missing_key(self) -> None:
        error = NoSuchKey(404, {}, "", {"Code": "NoSuchKey"})
        with (
            patch.object(Bucket, "get_object", side_effect=error),
            pytest.raises(FileNotFoundError) as exc,
        ):
            self.storage.load_once("offload.json")
        assert exc.value.__cause__ is error
