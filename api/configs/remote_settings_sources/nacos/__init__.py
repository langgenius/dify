import logging
import os
from collections.abc import Mapping
from typing import Any, Protocol, override

from pydantic.fields import FieldInfo

from configs.remote_settings_sources.base import RemoteSettingsSource

from .http_request import NacosHttpClient
from .utils import parse_config

logger = logging.getLogger(__name__)


class NacosConfigClient(Protocol):
    """Fetch the properties document from Nacos."""

    def http_request(self, url: str, *, method: str, headers: dict[str, str], params: dict[str, str]) -> str: ...


class NacosSettingsSource(RemoteSettingsSource):
    def __init__(self, configs: Mapping[str, Any], *, client: NacosConfigClient | None = None) -> None:
        self.configs: Mapping[str, Any] = configs
        self._client: NacosConfigClient | None = client
        self.remote_configs: dict[str, str] = {}
        self.async_init()

    def async_init(self) -> None:
        data_id = os.getenv("DIFY_ENV_NACOS_DATA_ID", "dify-api-env.properties")
        group = os.getenv("DIFY_ENV_NACOS_GROUP", "nacos-dify")
        tenant = os.getenv("DIFY_ENV_NACOS_NAMESPACE", "")

        params = {"dataId": data_id, "group": group, "tenant": tenant}
        try:
            client = self._client if self._client is not None else NacosHttpClient()
            content = client.http_request("/nacos/v1/cs/configs", method="GET", headers={}, params=params)
            self.remote_configs = self._parse_config(content)
        except Exception:
            logger.exception("[get-access-token] exception occurred")
            raise

    def _parse_config(self, content: str) -> dict[str, str]:
        if not content:
            return {}
        try:
            return parse_config(content)
        except Exception as e:
            raise RuntimeError(f"Failed to parse config: {e}") from e

    @override
    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self.resolve_field_value(self.remote_configs, field, field_name)
