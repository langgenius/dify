import pytest
from pydantic import ValidationError

from configs.feature.hosted_service import HostedCreditConfig, HostedModerationConfig, _metered_models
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


def test_metered_hosted_credits_rollout_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOSTED_CREDITS_METERED_TENANT_IDS", raising=False)
    monkeypatch.delenv("HOSTED_CREDITS_METERED_MODELS", raising=False)
    monkeypatch.delenv("HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY", raising=False)
    config = HostedCreditConfig(_env_file=None)
    assert config.HOSTED_CREDITS_METERED_TENANT_IDS == ""
    assert config.HOSTED_CREDITS_METERED_MODELS == "langgenius/openai/openai:gpt-4o-mini"
    assert config.HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY is False
    monkeypatch.setenv("HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY", "true")
    assert HostedCreditConfig(_env_file=None).HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY is True


def test_metered_hosted_credits_require_both_allowlists() -> None:
    config = HostedCreditConfig(HOSTED_CREDITS_METERED_TENANT_IDS="")
    provider = "langgenius/openai/openai"
    model = "gpt-4o-mini"
    assert not config.is_hosted_credits_metered_enabled("tenant", provider, model)
    config.HOSTED_CREDITS_METERED_TENANT_IDS = " Tenant-1, TENANT-2 , "
    config.HOSTED_CREDITS_METERED_MODELS = f" {provider.upper()} : {model.upper()}, bad-entry"
    assert config.is_hosted_credits_metered_enabled("tenant-1", provider, model)
    assert config.is_hosted_credits_metered_enabled(" TENANT-2 ", provider, model)
    assert not config.is_hosted_credits_metered_enabled("tenant", provider, model)
    assert not config.is_hosted_credits_metered_enabled("tenant-1", provider, model + "-2024")
    assert not config.is_hosted_credits_metered_enabled("tenant-1", "other", model)


def test_hosted_metered_models_match_exact_provider_model_pairs() -> None:
    models = {
        "langgenius/openai/openai": "gpt-5-mini",
        "langgenius/anthropic/anthropic": "claude-opus-4-8",
        "langgenius/gemini/google": "gemini-2.5-flash",
        "langgenius/tongyi/tongyi": "qwen-max",
        "langgenius/x/x": "grok-4.5",
        "langgenius/deepseek/deepseek": "deepseek-chat",
    }
    entries = [f"{provider}:{model}" for provider, model in models.items()]
    config = HostedCreditConfig(
        HOSTED_CREDITS_METERED_TENANT_IDS="tenant",
        HOSTED_CREDITS_METERED_MODELS=",".join(entries),
    )
    for provider, model in models.items():
        assert config.is_hosted_credits_metered_enabled("tenant", provider, model)
        assert not config.is_hosted_credits_metered_enabled("other", provider, model)
        assert not config.is_hosted_credits_metered_enabled("tenant", provider, model + "-preview")
        assert not config.is_hosted_credits_metered_enabled("tenant", "other/provider/name", model)
    # Provider aliases are resolved before reaching the canonical allowlist.
    assert not config.is_hosted_credits_metered_enabled("tenant", "google", "gemini-2.5-flash")
    assert not config.is_hosted_credits_metered_enabled("tenant", "langgenius/openai/openai", "deepseek-chat")


def test_metered_models_discard_invalid_wildcards_even_as_literal_pairs() -> None:
    entries = " *:* , *:model, open*:*, *ai:model, provider:gpt-*,provider:*suffix,provider:**"
    assert _metered_models(entries) == frozenset()
    assert _metered_models(f"{entries}, OpenAI : * , X:Grok-4.5") == {"openai:*", "x:grok-4.5"}
    assert _metered_models(f"{entries}, * , OpenAI:model") == {"*"}


def test_rollout_wildcards_require_complete_identities_and_respect_provider_boundaries() -> None:
    provider = "langgenius/openai/openai"
    other = "langgenius/x/x"
    config = HostedCreditConfig(
        HOSTED_CREDITS_METERED_TENANT_IDS="one, * ,two",
        HOSTED_CREDITS_METERED_MODELS=f" {provider.upper()} : * ,{other}:grok-4.5",
    )
    assert config.is_hosted_credits_metered_enabled("three", provider, "gpt-6-luna")
    assert config.is_hosted_credits_metered_enabled("four", other, "grok-4.5")
    assert not config.is_hosted_credits_metered_enabled("four", other, "grok-4.6")
    config.HOSTED_CREDITS_METERED_MODELS = "invalid, * , "
    assert config.is_hosted_credits_metered_enabled("four", other, "grok-4.6")
    assert not config.is_hosted_credits_metered_tenant_enabled("  ")
    assert not config.is_hosted_credits_metered_enabled("", provider, "gpt-4o-mini")
    assert not config.is_hosted_credits_metered_enabled("four", " ", "grok-4.6")
    assert not config.is_hosted_credits_metered_enabled("four", other, "")
    config.HOSTED_CREDITS_METERED_TENANT_IDS = "one*, two"
    assert not config.is_hosted_credits_metered_enabled("one", provider, "gpt-4o-mini")
    config.HOSTED_CREDITS_METERED_MODELS = f"*:*,{provider}:gpt-*, :*, {provider}: "
    assert not config.is_hosted_credits_metered_enabled("two", provider, "gpt-4o-mini")
