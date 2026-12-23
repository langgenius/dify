from collections.abc import Callable
from pathlib import Path
from typing import override
from unittest.mock import patch

import pytest
from qcloud_cos import CosConfig

from extensions.storage.tencent_cos_storage import TencentCosStorage
from tests.helpers.unit.oss.__mock.base import (
    BaseStorageTest,
    get_example_bucket,
    get_example_data,
    get_example_filename,
)

pytest_plugins = ("tests.helpers.unit.oss.__mock.tencent_cos",)


class TestTencentCos(BaseStorageTest):
    @pytest.fixture(autouse=True)
    @override
    def setup_method(self, setup_tencent_cos_mock: None) -> None:
        """Executed before each test method."""
        with patch.object(CosConfig, "__init__", return_value=None, autospec=True):
            self.storage = TencentCosStorage()
        self.storage.bucket_name = get_example_bucket()

    # Replaces the base test so the download lands in tmp_path; the extra fixture argument narrows the signature.
    @override
    def test_download(self, tmp_path: Path) -> None:  # pyrefly: ignore[bad-override]
        destination = tmp_path / "download.txt"
        self.storage.download(get_example_filename(), str(destination))
        assert destination.read_bytes() == get_example_data()


@pytest.mark.parametrize(
    ("custom_domain", "scheme", "endpoint"),
    [
        ("cos.example.com", "https", {"Domain": "cos.example.com"}),
        (None, "https", {"Region": "ap-guangzhou"}),
        (None, "http", {"Region": "ap-guangzhou"}),
    ],
    ids=["custom-domain", "region", "region-over-http"],
)
def test_init_uses_custom_domain_or_region(
    custom_domain: str | None, scheme: str, endpoint: dict[str, str], config_overrides: Callable[..., None]
) -> None:
    config_overrides(
        TENCENT_COS_CUSTOM_DOMAIN=custom_domain,
        TENCENT_COS_REGION="ap-guangzhou",
        TENCENT_COS_SECRET_ID="test-secret-id",
        TENCENT_COS_SECRET_KEY="test-secret-key",
        TENCENT_COS_SCHEME=scheme,
    )
    with (
        patch("extensions.storage.tencent_cos_storage.CosConfig", autospec=True) as mock_cos_config,
        patch("extensions.storage.tencent_cos_storage.CosS3Client", autospec=True) as mock_client,
    ):
        TencentCosStorage()

    mock_cos_config.assert_called_once_with(
        **endpoint, SecretId="test-secret-id", SecretKey="test-secret-key", Scheme=scheme
    )
    mock_client.assert_called_once_with(mock_cos_config.return_value)
