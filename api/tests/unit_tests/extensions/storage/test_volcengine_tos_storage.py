from collections.abc import Callable
from typing import override
from unittest.mock import patch

import pytest
from requests import Response
from tos import TosClientV2
from tos.exceptions import TosServerError
from tos.http import Response as TosResponse
from tos.models2 import HeadObjectOutput

from extensions.storage.volcengine_tos_storage import VolcengineTosStorage
from tests.helpers.unit.oss.__mock.base import (
    BaseStorageTest,
    get_example_bucket,
)

pytest_plugins = ("tests.helpers.unit.oss.__mock.volcengine_tos",)


class TestVolcengineTos(BaseStorageTest):
    @pytest.fixture(autouse=True)
    @override
    def setup_method(self, setup_volcengine_tos_mock: None, config_overrides: Callable[..., None]) -> None:
        """Executed before each test method."""
        config_overrides(
            VOLCENGINE_TOS_ACCESS_KEY="test_access_key",
            VOLCENGINE_TOS_SECRET_KEY="test_secret_key",
            VOLCENGINE_TOS_ENDPOINT="test_endpoint",
            VOLCENGINE_TOS_REGION="test_region",
        )
        self.storage = VolcengineTosStorage()

        self.storage.bucket_name = get_example_bucket()
        self.storage.client = TosClientV2(
            ak="dify",
            sk="dify",
            endpoint="https://xxx.volces.com",
            region="cn-beijing",
        )

    def test_exists_for_read_distinguishes_missing_keys_from_provider_failures(self) -> None:
        """Only missing object metadata may mark an authorized file as deleted."""
        assert isinstance(self.storage, VolcengineTosStorage)
        key = "logs/export.csv"
        response = Response()
        response.status_code = 200
        with patch.object(self.storage.client, "head_object") as head:
            head.return_value = HeadObjectOutput(TosResponse(response))
            assert self.storage.exists_for_read(key)
            head.assert_called_once_with(bucket=self.storage.bucket_name, key=key)
            for status, code in (
                (404, ""),
                (404, "NoSuchKey"),
                (404, "NoSuchBucket"),
                (403, "AccessDenied"),
                (503, ""),
            ):
                response.status_code = status
                head.side_effect = TosServerError(TosResponse(response), "error", code, "host", key)
                if status == 404 and code != "NoSuchBucket":
                    assert not self.storage.exists_for_read(key)
                else:
                    with pytest.raises(TosServerError):
                        self.storage.exists_for_read(key)
                with pytest.raises(TosServerError):
                    self.storage.exists(key)
