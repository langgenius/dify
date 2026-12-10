from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from configs.app_config import DifyConfig
from configs.feature import FileAccessConfig
from configs.remote_settings_sources.base import RemoteSettingsSource
from tests.unit_tests.configs._isolated_settings import InitSettingsOnly

ENV_KEY = "SERVICE_API_SHARED_UPLOAD_OWNERS"
TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
OWNER_ID = "33333333-3333-3333-3333-333333333333"
OTHER_OWNER_ID = "44444444-4444-4444-4444-444444444444"


class _IsolatedFileAccessConfig(InitSettingsOnly, FileAccessConfig):
    pass


def _config(raw: object = None) -> FileAccessConfig:
    if raw is None:
        return _IsolatedFileAccessConfig()
    return _IsolatedFileAccessConfig(**{ENV_KEY: raw})


def test_allowlist_defaults_to_empty() -> None:
    config = _config()

    assert config.SERVICE_API_SHARED_UPLOAD_OWNERS == {}
    assert config.service_api_shared_upload_owner_ids(TENANT_ID) == frozenset()


@pytest.mark.parametrize("raw", ["", " ", "\n\t  "])
def test_blank_allowlist_disables_sharing(raw: str) -> None:
    config = _config(raw)

    assert config.SERVICE_API_SHARED_UPLOAD_OWNERS == {}
    assert config.service_api_shared_upload_owner_ids(TENANT_ID) == frozenset()


@pytest.mark.parametrize("raw", ["", "   "])
def test_blank_environment_value_disables_sharing(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv(ENV_KEY, raw)

    config = FileAccessConfig()

    assert config.SERVICE_API_SHARED_UPLOAD_OWNERS == {}


def test_environment_value_is_parsed_as_a_tenant_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_KEY, json.dumps({TENANT_ID: [OWNER_ID]}))

    config = FileAccessConfig()

    assert {TENANT_ID: frozenset({OWNER_ID})} == config.SERVICE_API_SHARED_UPLOAD_OWNERS
    assert config.service_api_shared_upload_owner_ids(TENANT_ID) == frozenset({OWNER_ID})
    assert config.service_api_shared_upload_owner_ids(OTHER_TENANT_ID) == frozenset()


def test_multiple_tenants_are_kept_separate() -> None:
    config = _config(
        json.dumps(
            {
                TENANT_ID: [OWNER_ID, OTHER_OWNER_ID],
                OTHER_TENANT_ID: [OTHER_OWNER_ID],
            }
        )
    )

    assert config.service_api_shared_upload_owner_ids(TENANT_ID) == frozenset({OWNER_ID, OTHER_OWNER_ID})
    assert config.service_api_shared_upload_owner_ids(OTHER_TENANT_ID) == frozenset({OTHER_OWNER_ID})


def test_entries_are_stripped_normalized_deduplicated_and_empty_lists_omitted() -> None:
    upper_tenant = "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"
    upper_owner = "BBBBBBBB-BBBB-BBBB-BBBB-BBBBBBBBBBBB"
    raw = json.dumps(
        {
            f"  {upper_tenant}  ": [f"  {upper_owner}  ", upper_owner.lower()],
            OTHER_TENANT_ID: [],
        }
    )

    config = _config(raw)

    assert {
        upper_tenant.lower(): frozenset({upper_owner.lower()}),
    } == config.SERVICE_API_SHARED_UPLOAD_OWNERS
    assert config.service_api_shared_upload_owner_ids(upper_tenant) == frozenset({upper_owner.lower()})
    assert config.service_api_shared_upload_owner_ids(upper_tenant.lower()) == frozenset({upper_owner.lower()})
    assert config.service_api_shared_upload_owner_ids(OTHER_TENANT_ID) == frozenset()


@pytest.mark.parametrize(
    ("raw", "expected_message"),
    [
        ("not-json", "must be a JSON object"),
        ("{", "must be a JSON object"),
        ("[]", "must be a JSON object of tenant IDs to end-user ID lists"),
        ('"tenant"', "must be a JSON object of tenant IDs to end-user ID lists"),
        ("true", "must be a JSON object of tenant IDs to end-user ID lists"),
        ("null", "must be a JSON object of tenant IDs to end-user ID lists"),
        ("123", "must be a JSON object of tenant IDs to end-user ID lists"),
        (json.dumps({TENANT_ID: OWNER_ID}), "must be lists of end-user IDs"),
        (json.dumps({TENANT_ID: {OWNER_ID: 1}}), "must be lists of end-user IDs"),
        (json.dumps({TENANT_ID: [OWNER_ID, 7]}), "end-user IDs must be strings"),
        (json.dumps({TENANT_ID: [None]}), "end-user IDs must be strings"),
        (json.dumps({TENANT_ID: [True]}), "end-user IDs must be strings"),
        (json.dumps({"shared-uploader": [OWNER_ID]}), "tenant IDs must be valid UUIDs"),
        (json.dumps({"11111111-1111-1111-1111-11111111111": [OWNER_ID]}), "tenant IDs must be valid UUIDs"),
        (json.dumps({"": [OWNER_ID]}), "tenant IDs must be valid UUIDs"),
        (json.dumps({"   ": [OWNER_ID]}), "tenant IDs must be valid UUIDs"),
        (json.dumps({TENANT_ID: ["shared-uploader"]}), r"end-user IDs \(end_users\.id\) must be valid UUIDs"),
        (
            json.dumps({TENANT_ID: ["33333333-3333-3333-3333-33333333333"]}),
            r"end-user IDs \(end_users\.id\) must be valid UUIDs",
        ),
        (json.dumps({TENANT_ID: [""]}), r"end-user IDs \(end_users\.id\) must be valid UUIDs"),
        (json.dumps({TENANT_ID: ["   "]}), r"end-user IDs \(end_users\.id\) must be valid UUIDs"),
        (f'{{"{TENANT_ID}": ["{OWNER_ID}"], "{TENANT_ID}": ["{OTHER_OWNER_ID}"]}}', "contains duplicate key"),
        (
            json.dumps({TENANT_ID: [OWNER_ID], f" {TENANT_ID} ": [OTHER_OWNER_ID]}),
            "contains duplicate tenant ID",
        ),
        (
            json.dumps(
                {
                    "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa": [OWNER_ID],
                    "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA": [OTHER_OWNER_ID],
                }
            ),
            "contains duplicate tenant ID",
        ),
        (
            json.dumps(
                {
                    "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa": [],
                    "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA": [OWNER_ID],
                }
            ),
            "contains duplicate tenant ID",
        ),
    ],
)
def test_invalid_allowlist_is_rejected_at_settings_construction(raw: str, expected_message: str) -> None:
    with pytest.raises(ValidationError, match=expected_message):
        _config(raw)


@pytest.mark.parametrize("raw", [True, {TENANT_ID: [OWNER_ID]}, 123])
def test_non_string_allowlist_input_is_rejected(raw: object) -> None:
    with pytest.raises(ValidationError):
        _config(raw)


def test_parsed_allowlist_cannot_be_mutated_in_place() -> None:
    config = _config(json.dumps({TENANT_ID: [OWNER_ID]}))

    parsed = config.SERVICE_API_SHARED_UPLOAD_OWNERS
    parsed[OTHER_TENANT_ID] = frozenset({OTHER_OWNER_ID})
    owner_ids = parsed[TENANT_ID]

    assert {TENANT_ID: frozenset({OWNER_ID})} == config.SERVICE_API_SHARED_UPLOAD_OWNERS
    assert config.service_api_shared_upload_owner_ids(OTHER_TENANT_ID) == frozenset()
    assert isinstance(owner_ids, frozenset)
    with pytest.raises(AttributeError):
        owner_ids.add(OTHER_OWNER_ID)  # pyrefly: ignore[missing-attribute]


def test_parsed_allowlist_is_json_serializable() -> None:
    dumped = _config(json.dumps({TENANT_ID: [OWNER_ID]})).model_dump(mode="json")

    assert dumped[ENV_KEY] == {TENANT_ID: [OWNER_ID]}


def test_dify_config_loads_allowlist_from_dotenv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(ENV_KEY, raising=False)
    empty_env = tmp_path / "empty.env"
    empty_env.write_text(f"{ENV_KEY}=\n", encoding="utf-8")

    empty_config = DifyConfig(_env_file=empty_env)
    assert empty_config.SERVICE_API_SHARED_UPLOAD_OWNERS == {}

    populated_env = tmp_path / "populated.env"
    populated_env.write_text(f"{ENV_KEY}={json.dumps({TENANT_ID: [OWNER_ID]})}\n", encoding="utf-8")

    populated_config = DifyConfig(_env_file=populated_env)
    assert {TENANT_ID: frozenset({OWNER_ID})} == populated_config.SERVICE_API_SHARED_UPLOAD_OWNERS
    assert populated_config.service_api_shared_upload_owner_ids(TENANT_ID) == frozenset({OWNER_ID})


def test_remote_settings_source_resolves_allowlist_by_alias() -> None:
    field = DifyConfig.model_fields["inner_SERVICE_API_SHARED_UPLOAD_OWNERS"]
    raw_value = json.dumps({TENANT_ID: [OWNER_ID]})

    value, key, is_complex = RemoteSettingsSource.resolve_field_value(
        {ENV_KEY: raw_value},
        field,
        "inner_SERVICE_API_SHARED_UPLOAD_OWNERS",
    )

    assert value == raw_value
    assert key == ENV_KEY
    assert is_complex is False
