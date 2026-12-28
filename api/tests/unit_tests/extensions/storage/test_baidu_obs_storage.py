from typing import override
from unittest.mock import MagicMock, patch

import pytest
from baidubce.auth.bce_credentials import BceCredentials
from baidubce.bce_client_configuration import BceClientConfiguration
from baidubce.exception import BceHttpClientError, BceServerError

from extensions.storage.baidu_obs_storage import BaiduObsStorage
from tests.helpers.unit.oss.__mock.base import (
    BaseStorageTest,
    get_example_bucket,
)

pytest_plugins = ("tests.helpers.unit.oss.__mock.baidu_obs",)


class TestBaiduObs(BaseStorageTest):
    @pytest.fixture(autouse=True)
    @override
    def setup_method(self, setup_baidu_obs_mock: None) -> None:
        """Executed before each test method."""
        with (
            patch.object(BceCredentials, "__init__", return_value=None),
            patch.object(BceClientConfiguration, "__init__", return_value=None),
        ):
            self.storage = BaiduObsStorage()
        self.storage.bucket_name = get_example_bucket()

    @pytest.mark.parametrize("wrapped", [False, True])
    def test_exists_for_read_distinguishes_missing_keys_from_provider_failures(self, wrapped: bool) -> None:
        """Handle server errors both directly and after the BOS client's retry wrapper."""
        assert isinstance(self.storage, BaiduObsStorage)
        key = "logs/export.csv"
        with patch.object(self.storage.client, "get_object_meta_data") as head:
            assert self.storage.exists_for_read(key)
            head.assert_called_once_with(bucket_name=self.storage.bucket_name, key=key)
            for status, code in (
                (404, None),
                (404, "NoSuchKey"),
                (404, "NoSuchBucket"),
                (403, "AccessDenied"),
                (503, None),
            ):
                error = BceServerError("error", status_code=status, code=code)
                head.side_effect = (
                    BceHttpClientError("failed", error, status_code=status, code=code) if wrapped else error
                )
                if status == 404 and code != "NoSuchBucket":
                    assert not self.storage.exists_for_read(key)
                else:
                    with pytest.raises(BceHttpClientError if wrapped else BceServerError):
                        self.storage.exists_for_read(key)
                with pytest.raises(BceHttpClientError if wrapped else BceServerError):
                    self.storage.exists(key)


class TestBaiduObsConfiguration:
    def test_init_with_config(self) -> None:
        mock_dify_config = MagicMock()
        mock_dify_config.BAIDU_OBS_BUCKET_NAME = "test-bucket"
        mock_dify_config.BAIDU_OBS_ACCESS_KEY = "test-access-key"
        mock_dify_config.BAIDU_OBS_SECRET_KEY = "test-secret-key"
        mock_dify_config.BAIDU_OBS_ENDPOINT = "https://bj.bcebos.com"

        mock_credentials = MagicMock(name="credentials")
        mock_config = MagicMock(name="config")
        mock_client = MagicMock(name="client")

        with (
            patch("extensions.storage.baidu_obs_storage.dify_config", mock_dify_config),
            patch("extensions.storage.baidu_obs_storage.BceCredentials", return_value=mock_credentials) as credentials,
            patch(
                "extensions.storage.baidu_obs_storage.BceClientConfiguration", return_value=mock_config
            ) as configuration,
            patch("extensions.storage.baidu_obs_storage.BosClient", return_value=mock_client) as client_cls,
        ):
            storage = BaiduObsStorage()

        assert storage.bucket_name == "test-bucket"
        assert storage.client == mock_client
        credentials.assert_called_once_with(
            access_key_id="test-access-key",
            secret_access_key="test-secret-key",
        )
        configuration.assert_called_once_with(
            credentials=mock_credentials,
            endpoint="https://bj.bcebos.com",
        )
        client_cls.assert_called_once_with(config=mock_config)
