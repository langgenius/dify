from core.datasource.__base.datasource_runtime import DatasourceRuntime
from core.datasource.entities.datasource_entities import (
    DatasourceProviderType,
)
from core.datasource.local_file.local_file_plugin import LocalFileDatasourcePlugin
from tests.helpers.unit.core.datasource.factories import datasource_entity


class TestLocalFileDatasourcePlugin:
    def test_init_provider_type_and_icon_url(self) -> None:
        entity = datasource_entity("test_name")
        runtime = DatasourceRuntime(tenant_id="test_tenant")

        plugin = LocalFileDatasourcePlugin(
            entity=entity,
            runtime=runtime,
            tenant_id="test-tenant-id",
            icon="test-icon",
            plugin_unique_identifier="test-plugin-id",
        )

        assert plugin.tenant_id == "test-tenant-id"
        assert plugin.plugin_unique_identifier == "test-plugin-id"
        assert plugin.entity == entity
        assert plugin.runtime == runtime
        assert plugin.icon == "test-icon"
        assert plugin.datasource_provider_type() == DatasourceProviderType.LOCAL_FILE
        assert plugin.get_icon_url("any-tenant-id") == "test-icon"
