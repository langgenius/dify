from collections.abc import Mapping
from typing import Any, Protocol, override

from pydantic import ConfigDict, Field, JsonValue, RootModel
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings

from configs.remote_settings_sources.base import RemoteSettingsSource

from .client import ApolloClient


class ApolloSettingsSourceInfo(BaseSettings):
    """
    Packaging build information
    """

    APOLLO_APP_ID: str | None = Field(
        description="apollo app_id",
        default=None,
    )

    APOLLO_CLUSTER: str | None = Field(
        description="apollo cluster",
        default=None,
    )

    APOLLO_CONFIG_URL: str | None = Field(
        description="apollo config url",
        default=None,
    )

    APOLLO_NAMESPACE: str | None = Field(
        description="apollo namespace",
        default=None,
    )


type ApolloValues = dict[str, JsonValue]


class ApolloNamespace(RootModel[ApolloValues]):
    """A loaded namespace has dynamic keys and may be empty, but must be a JSON object."""

    model_config = ConfigDict(strict=True, hide_input_in_errors=True)


class ApolloConfigClient(Protocol):
    """Return the namespace's JSON values, or None if Apollo could not load it."""

    def get_all_dicts(self, namespace: str) -> ApolloValues | None: ...


class _ApolloClientFactory(Protocol):
    """Build a client with the connection and namespace settings used by Apollo."""

    def __call__(
        self, *, app_id: str, cluster: str, config_url: str, start_hot_update: bool, _notification_map: dict[str, int]
    ) -> ApolloConfigClient: ...


class ApolloSettingsSource(RemoteSettingsSource):
    def __init__(self, configs: Mapping[str, Any], *, client_factory: _ApolloClientFactory = ApolloClient) -> None:
        """Load one namespace without hot updates, raising ValueError for missing or invalid data."""
        self.namespace: str = configs["APOLLO_NAMESPACE"]
        self.client: ApolloConfigClient = client_factory(
            app_id=configs["APOLLO_APP_ID"],
            cluster=configs["APOLLO_CLUSTER"],
            config_url=configs["APOLLO_CONFIG_URL"],
            start_hot_update=False,
            _notification_map={self.namespace: -1},
        )
        self.remote_configs: ApolloNamespace = ApolloNamespace.model_validate(self.client.get_all_dicts(self.namespace))

    @override
    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        """Resolve a field or its aliases against the namespace parsed at initialization."""
        return self.resolve_field_value(self.remote_configs.root, field, field_name)
