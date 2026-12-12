from collections.abc import Callable
from typing import override
from unittest.mock import patch

import pytest
from requests import Response
from tos import TosClientV2
from tos.exceptions import TosServerError
from tos.http import Response as TosResponse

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

    @pytest.mark.parametrize(("code", "expected"), [("NoSuchKey", FileNotFoundError), ("NoSuchBucket", TosServerError)])
    def test_load_missing_resource(self, code: str, expected: type[Exception]) -> None:
        response = Response()
        response.status_code = 404
        error = TosServerError(TosResponse(response), code, code, "", "")
        with patch.object(TosClientV2, "get_object", side_effect=error), pytest.raises(expected):
            self.storage.load_once("offload.json")

    def test_load_requires_bucket(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(self.storage, "bucket_name", "")
        with pytest.raises(ValueError, match="BUCKET_NAME"):
            self.storage.load_once("offload.json")
