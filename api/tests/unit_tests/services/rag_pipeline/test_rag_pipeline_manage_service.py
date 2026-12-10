import pytest

from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity
from machinery.context import RequestContext
from services.rag_pipeline.rag_pipeline_manage_service import RagPipelineManageService


@pytest.mark.parametrize(
    ("schema", "expects_lookup"),
    [
        ({}, False),
        ({"oauth_schema": {}}, True),
        ({"credentials_schema": [{"type": "secret-input", "name": "token"}]}, True),
    ],
)
def test_catalog_advertises_only_credentials_visible_to_the_actor(
    schema: dict[str, object], expects_lookup: bool
) -> None:
    item = PluginDatasourceProviderEntity.model_validate(
        {
            "provider": "provider",
            "plugin_id": "plugin",
            "plugin_unique_identifier": "plugin:1",
            "declaration": {
                "identity": {
                    "author": "author",
                    "name": "provider",
                    "description": {"en_US": "provider"},
                    "label": {"en_US": "provider"},
                    "icon": "icon",
                },
                "provider_type": "online_document",
                **schema,
            },
        }
    )
    calls: list[dict[str, str | None]] = []

    class Credentials:
        def get_visible_preferred(self, **kwargs: str | None) -> None:
            calls.append(kwargs)

    service = RagPipelineManageService(lambda _: [item], Credentials(), lambda _: [], lambda **_: [], lambda _: [])
    result = service.datasources(RequestContext("request", None, "viewer", "tenant"))
    assert result[0].is_authorized is (not expects_lookup)
    assert calls == (
        [
            {
                "workspace_id": "tenant",
                "actor_id": "viewer",
                "provider": "provider",
                "plugin_id": "plugin",
                "credential_id": None,
            }
        ]
        if expects_lookup
        else []
    )
