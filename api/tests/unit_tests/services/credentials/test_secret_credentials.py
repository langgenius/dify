import pytest

from constants import HIDDEN_VALUE, UNKNOWN_VALUE
from core.entities.provider_entities import BasicProviderConfig, ProviderConfig, ProviderConfigType, SecretState
from enums.credentials import CredentialType
from services.credentials.secret_credentials import (
    MissingRequiredCredentialError,
    RequiredSecretClearedError,
    SecretInCredentialsError,
    SecretUpdatesNotSupportedError,
    UnknownCredentialFieldError,
    describe_secrets,
    ensure_secret_updates_supported,
    merge_credentials,
)

SCHEMA = [
    ProviderConfig(name="api_key", type=ProviderConfigType.SECRET_INPUT, required=True),
    ProviderConfig(name="token", type=ProviderConfigType.SECRET_INPUT),
    ProviderConfig(name="region", type=ProviderConfigType.TEXT_INPUT, required=True),
]
STORED = {"api_key": "stored-api-key", "token": "stored-token", "region": "us"}


@pytest.mark.parametrize(
    ("secret_updates", "expected"),
    [
        pytest.param({}, {"api_key": "stored-api-key", "token": "stored-token", "region": "eu"}, id="keep"),
        pytest.param(
            {"token": "new-token"}, {"api_key": "stored-api-key", "token": "new-token", "region": "eu"}, id="set"
        ),
        pytest.param({"token": None}, {"api_key": "stored-api-key", "region": "eu"}, id="clear optional"),
    ],
)
def test_secret_updates_patch_secrets_and_replace_values(
    secret_updates: dict[str, str | None], expected: dict[str, str]
) -> None:
    merged = merge_credentials(schema=SCHEMA, stored=STORED, values={"region": "eu"}, secret_updates=secret_updates)

    assert merged == expected


def test_secret_updates_replace_non_secret_values_as_a_whole() -> None:
    schema = [*SCHEMA, ProviderConfig(name="note", type=ProviderConfigType.TEXT_INPUT)]

    merged = merge_credentials(
        schema=schema, stored={**STORED, "note": "old"}, values={"region": "eu"}, secret_updates={}
    )

    assert "note" not in merged


def test_clearing_a_required_secret_is_rejected() -> None:
    with pytest.raises(RequiredSecretClearedError, match="api_key"):
        merge_credentials(schema=SCHEMA, stored=STORED, values={"region": "eu"}, secret_updates={"api_key": None})


def test_required_secret_without_stored_value_is_reported_missing() -> None:
    with pytest.raises(MissingRequiredCredentialError, match="api_key"):
        merge_credentials(schema=SCHEMA, stored={}, values={"region": "eu"}, secret_updates={})


def test_secret_inside_credentials_is_rejected_with_secret_updates() -> None:
    with pytest.raises(SecretInCredentialsError, match="api_key"):
        merge_credentials(schema=SCHEMA, stored=STORED, values={"region": "eu", "api_key": "x"}, secret_updates={})


@pytest.mark.parametrize(
    ("values", "secret_updates"),
    [
        ({"region": "eu", "unknown": "x"}, {}),
        ({"region": "eu"}, {"region": "x"}),
        ({"region": "eu"}, {"unknown": "x"}),
    ],
)
def test_fields_outside_their_position_in_the_schema_are_rejected(
    values: dict[str, str], secret_updates: dict[str, str | None]
) -> None:
    with pytest.raises(UnknownCredentialFieldError):
        merge_credentials(schema=SCHEMA, stored=STORED, values=values, secret_updates=secret_updates)


def test_basic_schema_entries_are_optional() -> None:
    schema = [BasicProviderConfig(name="api_key", type=ProviderConfigType.SECRET_INPUT)]

    assert merge_credentials(schema=schema, stored={"api_key": "x"}, values={}, secret_updates={"api_key": None}) == {}


def test_legacy_hidden_value_resolves_to_the_stored_value() -> None:
    merged = merge_credentials(
        schema=SCHEMA,
        stored=STORED,
        values={"api_key": HIDDEN_VALUE, "token": "typed", "missing": HIDDEN_VALUE, "region": "eu"},
        secret_updates=None,
    )

    assert merged == {"api_key": "stored-api-key", "token": "typed", "missing": UNKNOWN_VALUE, "region": "eu"}


def test_describe_secrets_reports_state_without_revealing_short_values() -> None:
    states = describe_secrets(SCHEMA, {"api_key": "sk-0123456789", "token": "short", "region": "us"})

    assert states == {
        "api_key": SecretState(configured=True, hint="6789"),
        "token": SecretState(configured=True, hint=None),
    }
    assert describe_secrets(SCHEMA, {}) == {
        "api_key": SecretState(configured=False, hint=None),
        "token": SecretState(configured=False, hint=None),
    }


@pytest.mark.parametrize(
    ("value", "hint"),
    [
        pytest.param("a" * 11 + "Z", "aaaZ", id="twelve characters get a hint"),
        pytest.param("a" * 10 + "Z", None, id="eleven characters get none"),
    ],
)
def test_hint_with_legacy_mask_reveals_at_most_half(value: str, hint: str | None) -> None:
    assert describe_secrets(SCHEMA, {"api_key": value})["api_key"] == SecretState(configured=True, hint=hint)


@pytest.mark.parametrize("credential_type", [CredentialType.OAUTH2, CredentialType.UNAUTHORIZED, None, ""])
def test_secret_updates_are_rejected_for_non_api_key_credentials(credential_type: str | None) -> None:
    with pytest.raises(SecretUpdatesNotSupportedError):
        ensure_secret_updates_supported(credential_type, {})

    ensure_secret_updates_supported(credential_type, None)


def test_secret_updates_are_accepted_for_api_key_credentials() -> None:
    ensure_secret_updates_supported(CredentialType.API_KEY, {"api_key": "new"})
