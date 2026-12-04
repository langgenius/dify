from unittest.mock import patch

import pytest
from pydantic import AliasChoices
from pydantic.fields import FieldInfo

from configs.remote_settings_sources import apollo
from configs.remote_settings_sources.apollo import ApolloSettingsSource
from configs.remote_settings_sources.nacos import NacosSettingsSource
from configs.remote_settings_sources.nacos.http_request import NacosHttpClient


def _make_source(
    source_cls: type[NacosSettingsSource] | type[ApolloSettingsSource],
    remote_configs: dict[str, str],
) -> NacosSettingsSource | ApolloSettingsSource:
    if source_cls is ApolloSettingsSource:
        with patch.object(apollo, "ApolloClient", autospec=True) as client:
            client.return_value.get_all_dicts.return_value = remote_configs
            return ApolloSettingsSource(
                {
                    "APOLLO_APP_ID": "dify",
                    "APOLLO_CLUSTER": "default",
                    "APOLLO_CONFIG_URL": "http://apollo.test",
                    "APOLLO_NAMESPACE": "application",
                }
            )

    properties = "\n".join(f"{key}={value}" for key, value in remote_configs.items())
    with patch.object(NacosHttpClient, "http_request", autospec=True, return_value=properties):
        return NacosSettingsSource({})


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
