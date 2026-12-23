from typing import override
from unittest.mock import patch

import pytest
from oss2 import Auth

from extensions.storage.aliyun_oss_storage import AliyunOssStorage
from tests.helpers.unit.oss.__mock.base import (
    BaseStorageTest,
    get_example_bucket,
    get_example_filename,
    get_example_filepath,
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

    # The SDK double accepts only object keys below the configured folder.
    def test_download(self) -> None:
        self.storage.download(get_example_filename(), get_example_filepath())

    def test_exists(self) -> None:
        assert self.storage.exists(get_example_filename())

    def test_delete(self) -> None:
        self.storage.delete(get_example_filename())
