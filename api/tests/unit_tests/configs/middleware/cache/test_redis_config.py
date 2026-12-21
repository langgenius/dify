import ssl

import pytest
from pydantic import ValidationError

from configs.middleware.cache.redis_config import RedisConfig


def test_redis_ssl_cert_reqs_defaults_to_cert_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_SSL_CERT_REQS", raising=False)

    settings = RedisConfig()

    assert settings.REDIS_SSL_CERT_REQS == "CERT_NONE"


@pytest.mark.parametrize("value", ["CERT_NONE", "CERT_OPTIONAL", "CERT_REQUIRED"])
def test_redis_ssl_cert_reqs_accepts_supported_environment_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("REDIS_SSL_CERT_REQS", value)

    settings = RedisConfig()

    assert value == settings.REDIS_SSL_CERT_REQS


def test_redis_ssl_cert_reqs_rejects_invalid_environment_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_SSL_CERT_REQS", "cert_required")

    with pytest.raises(ValidationError, match="REDIS_SSL_CERT_REQS"):
        RedisConfig()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("CERT_NONE", ssl.CERT_NONE),
        ("CERT_OPTIONAL", ssl.CERT_OPTIONAL),
        ("CERT_REQUIRED", ssl.CERT_REQUIRED),
    ],
)
def test_redis_ssl_cert_verify_mode_maps_supported_values(value: str, expected: ssl.VerifyMode) -> None:
    from configs.middleware.cache.redis_config import redis_ssl_cert_verify_mode

    assert redis_ssl_cert_verify_mode(value) == expected


def test_redis_ssl_cert_verify_mode_rejects_unknown_value() -> None:
    from configs.middleware.cache.redis_config import redis_ssl_cert_verify_mode

    with pytest.raises(ValueError, match="REDIS_SSL_CERT_REQS"):
        redis_ssl_cert_verify_mode("cert_required")
