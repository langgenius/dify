import pytest
from pydantic import ValidationError

from configs.feature.hosted_service import HostedCreditConfig, HostedModerationConfig
from tests.helpers.unit.configs._isolated_settings import InitSettingsOnly


class _IsolatedHostedModerationConfig(InitSettingsOnly, HostedModerationConfig):
    pass


def test_hosted_batch_limits_preserve_defaults() -> None:
    config = _IsolatedHostedModerationConfig()
    assert config.HOSTED_MODERATION_BATCH_MAX_ITEMS == 32
    assert config.HOSTED_MODERATION_BATCH_MAX_TEXT_BYTES == 131072
    assert config.HOSTED_MODERATION_BATCH_CONCURRENCY == 1
    assert config.HOSTED_MODERATION_RPM_LIMIT == 5000
    assert config.HOSTED_MODERATION_REQUEST_TIMEOUT_MS == 5_000
    assert config.HOSTED_MODERATION_CHECK_TIMEOUT_MS == 15_000


def test_hosted_batch_limits_load_environment_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOSTED_MODERATION_BATCH_MAX_ITEMS", "12")
    monkeypatch.setenv("HOSTED_MODERATION_BATCH_MAX_TEXT_BYTES", "4096")
    monkeypatch.setenv("HOSTED_MODERATION_BATCH_CONCURRENCY", "4")
    monkeypatch.setenv("HOSTED_MODERATION_RPM_LIMIT", "4000")
    monkeypatch.setenv("HOSTED_MODERATION_REQUEST_TIMEOUT_MS", "2500")
    monkeypatch.setenv("HOSTED_MODERATION_CHECK_TIMEOUT_MS", "8000")

    config = HostedModerationConfig(_env_file=None)
    assert config.HOSTED_MODERATION_BATCH_MAX_ITEMS == 12
    assert config.HOSTED_MODERATION_BATCH_MAX_TEXT_BYTES == 4096
    assert config.HOSTED_MODERATION_BATCH_CONCURRENCY == 4
    assert config.HOSTED_MODERATION_RPM_LIMIT == 4000
    assert config.HOSTED_MODERATION_REQUEST_TIMEOUT_MS == 2_500
    assert config.HOSTED_MODERATION_CHECK_TIMEOUT_MS == 8_000


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("HOSTED_MODERATION_BATCH_MAX_ITEMS", "0"),
        ("HOSTED_MODERATION_BATCH_MAX_TEXT_BYTES", "0"),
        ("HOSTED_MODERATION_BATCH_CONCURRENCY", "0"),
        ("HOSTED_MODERATION_BATCH_CONCURRENCY", "17"),
        ("HOSTED_MODERATION_RPM_LIMIT", "0"),
        ("HOSTED_MODERATION_REQUEST_TIMEOUT_MS", "0"),
        ("HOSTED_MODERATION_REQUEST_TIMEOUT_MS", "120001"),
        ("HOSTED_MODERATION_CHECK_TIMEOUT_MS", "0"),
        ("HOSTED_MODERATION_CHECK_TIMEOUT_MS", "120001"),
    ],
)
def test_hosted_moderation_rejects_out_of_range_limits(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError, match=name):
        HostedModerationConfig(_env_file=None)


def test_credit_rates_follow_the_current_price_table_without_changing_legacy_matches() -> None:
    prices = HostedCreditConfig(HOSTED_MODEL_CREDIT_CONFIG="free:0,paid:2,paid:5,paid :9,bad:n/a")

    assert [prices.get_model_credits(name) for name in ("free", "paid", "bad", "unknown")] == [0, 5, 1, 1]

    prices.HOSTED_MODEL_CREDIT_CONFIG = "free:3,paid:0"
    assert [prices.get_model_credits(name) for name in ("free", "paid")] == [3, 0]
