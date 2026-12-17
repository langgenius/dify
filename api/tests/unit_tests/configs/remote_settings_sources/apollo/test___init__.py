import pytest
from pydantic import AliasChoices, ValidationError
from pydantic.fields import FieldInfo

from configs.remote_settings_sources.apollo import ApolloNamespace, ApolloSettingsSource, ApolloValues
from configs.remote_settings_sources.nacos import NacosSettingsSource
from tests.helpers.unit.configs.remote_settings import FakeApolloClient, FakeNacosClient


def _make_apollo_source(client: FakeApolloClient) -> ApolloSettingsSource:
    """Load the settings namespace through the normal factory call, using an offline client."""

    def create_client(
        *, app_id: str, cluster: str, config_url: str, start_hot_update: bool, _notification_map: dict[str, int]
    ) -> FakeApolloClient:
        """Check the connection options before returning the in-memory client."""
        assert (app_id, cluster, config_url) == ("dify", "default", "https://apollo.test")
        assert start_hot_update is False
        assert _notification_map == {"settings": -1}
        return client

    return ApolloSettingsSource(
        {
            "APOLLO_APP_ID": "dify",
            "APOLLO_CLUSTER": "default",
            "APOLLO_CONFIG_URL": "https://apollo.test",
            "APOLLO_NAMESPACE": "settings",
        },
        client_factory=create_client,
    )


def _make_source(
    source_cls: type[NacosSettingsSource] | type[ApolloSettingsSource],
    remote_configs: dict[str, str],
) -> NacosSettingsSource | ApolloSettingsSource:
    """Provide the same string settings through each source's native client format."""
    if source_cls is ApolloSettingsSource:
        return _make_apollo_source(FakeApolloClient({"settings": {**remote_configs}}))

    properties = "\n".join(f"{key}={value}" for key, value in remote_configs.items())
    return NacosSettingsSource({}, client=FakeNacosClient(properties))


def test_apollo_rejects_missing_namespace_at_initialization() -> None:
    with pytest.raises(ValidationError) as exc:
        _make_apollo_source(FakeApolloClient({}))

    assert exc.value.errors()[0]["type"] == "dict_type"


def test_apollo_accepts_empty_namespace() -> None:
    source = _make_apollo_source(FakeApolloClient({"settings": {}}))

    assert source.get_field_value(FieldInfo(), "SETTING") == (None, "SETTING", False)


def test_apollo_resolves_fields_from_a_parsed_namespace() -> None:
    values: ApolloValues = {"ENABLED": False, "OPTIONS": {"limits": [0, 2]}}
    source = _make_apollo_source(FakeApolloClient({"settings": values}))
    values.clear()

    assert source.get_field_value(FieldInfo(), "ENABLED") == (False, "ENABLED", False)
    assert source.get_field_value(FieldInfo(validation_alias="OPTIONS"), "SETTING") == (
        {"limits": [0, 2]},
        "OPTIONS",
        False,
    )


def test_apollo_rejects_non_object_payload() -> None:
    with pytest.raises(ValidationError):
        ApolloNamespace.model_validate(["invalid"])


@pytest.mark.parametrize("source_cls", [NacosSettingsSource, ApolloSettingsSource])
def test_get_field_value_prefers_field_name(
    source_cls: type[NacosSettingsSource] | type[ApolloSettingsSource],
) -> None:
    source = _make_source(source_cls, {"SETTING": "direct", "ALIAS": "aliased"})
    field = FieldInfo(validation_alias="ALIAS")

    assert source.get_field_value(field, "SETTING") == ("direct", "SETTING", False)


@pytest.mark.parametrize("source_cls", [NacosSettingsSource, ApolloSettingsSource])
def test_get_field_value_falls_back_to_single_validation_alias(
    source_cls: type[NacosSettingsSource] | type[ApolloSettingsSource],
) -> None:
    source = _make_source(source_cls, {"ALIAS": "aliased"})
    field = FieldInfo(validation_alias="ALIAS")

    assert source.get_field_value(field, "SETTING") == ("aliased", "ALIAS", False)


@pytest.mark.parametrize("source_cls", [NacosSettingsSource, ApolloSettingsSource])
@pytest.mark.parametrize(
    ("remote_configs", "expected"),
    [
        ({"SECOND_ALIAS": "second"}, ("second", "SECOND_ALIAS", False)),
        ({"SECOND_ALIAS": "second", "FIRST_ALIAS": "first"}, ("first", "FIRST_ALIAS", False)),
    ],
)
def test_get_field_value_falls_back_to_alias_choices_in_order(
    source_cls: type[NacosSettingsSource] | type[ApolloSettingsSource],
    remote_configs: dict[str, str],
    expected: tuple[str, str, bool],
) -> None:
    source = _make_source(source_cls, remote_configs)
    field = FieldInfo(validation_alias=AliasChoices("FIRST_ALIAS", "SECOND_ALIAS"))

    assert source.get_field_value(field, "SETTING") == expected
