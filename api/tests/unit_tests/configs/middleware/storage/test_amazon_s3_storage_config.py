"""S3 socket configuration uses validated defaults and environment overrides."""

import pytest
from pydantic import ValidationError

from configs.middleware.storage.amazon_s3_storage_config import S3StorageConfig


def test_s3_socket_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("S3_CONNECT_TIMEOUT", "S3_READ_TIMEOUT", "S3_TCP_KEEPALIVE"):
        monkeypatch.delenv(name, raising=False)

    settings = S3StorageConfig()
    assert settings.S3_CONNECT_TIMEOUT == 10.0
    assert settings.S3_READ_TIMEOUT == 15.0
    assert settings.S3_TCP_KEEPALIVE is True


def test_s3_socket_settings_accept_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3_CONNECT_TIMEOUT", "4.5")
    monkeypatch.setenv("S3_READ_TIMEOUT", "8.25")
    monkeypatch.setenv("S3_TCP_KEEPALIVE", "false")

    settings = S3StorageConfig()
    assert settings.S3_CONNECT_TIMEOUT == 4.5
    assert settings.S3_READ_TIMEOUT == 8.25
    assert settings.S3_TCP_KEEPALIVE is False


@pytest.mark.parametrize("name", ["S3_CONNECT_TIMEOUT", "S3_READ_TIMEOUT"])
@pytest.mark.parametrize("value", ["0", "-1", "inf", "nan"])
def test_s3_socket_timeouts_require_finite_positive_values(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as failure:
        S3StorageConfig()
    assert failure.value.errors()[0]["loc"] == (name,)
