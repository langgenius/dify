from unittest.mock import patch

from core.datasource.__base.datasource_runtime import DatasourceRuntime
from core.datasource.entities.datasource_entities import (
    DatasourceMessage,
    DatasourceProviderType,
    OnlineDriveBrowseFilesRequest,
    OnlineDriveBrowseFilesResponse,
    OnlineDriveDownloadFileRequest,
)
from core.datasource.online_drive.online_drive_plugin import OnlineDriveDatasourcePlugin
from tests.helpers.unit.core.datasource.factories import datasource_entity


def _plugin() -> OnlineDriveDatasourcePlugin:
    entity = datasource_entity("test_name")
    entity.identity.provider = "test_provider"
    return OnlineDriveDatasourcePlugin(
        entity=entity,
        runtime=DatasourceRuntime(tenant_id="test_tenant", credentials={"token": "test_token"}),
        tenant_id="test_tenant",
        icon="test_icon",
        plugin_unique_identifier="test_plugin_id",
    )


class TestOnlineDriveDatasourcePlugin:
    def test_init_and_provider_type(self) -> None:
        entity = datasource_entity("test_name")
        runtime = DatasourceRuntime(tenant_id="test_tenant")

        plugin = OnlineDriveDatasourcePlugin(
            entity=entity,
            runtime=runtime,
            tenant_id="test_tenant",
            icon="test_icon",
            plugin_unique_identifier="test_plugin_id",
        )

        assert plugin.entity == entity
        assert plugin.runtime == runtime
        assert plugin.tenant_id == "test_tenant"
        assert plugin.icon == "test_icon"
        assert plugin.plugin_unique_identifier == "test_plugin_id"
        assert plugin.datasource_provider_type() == DatasourceProviderType.ONLINE_DRIVE

    def test_online_drive_browse_files(self) -> None:
        plugin = _plugin()
        user_id = "test_user"
        request = OnlineDriveBrowseFilesRequest(prefix="folder-1")
        provider_type = "test_type"

        messages = [OnlineDriveBrowseFilesResponse(result=[])]
        response_stream = (message for message in messages)

        with patch("core.datasource.online_drive.online_drive_plugin.PluginDatasourceManager") as mock_manager:
            mock_manager_instance = mock_manager.return_value
            mock_manager_instance.online_drive_browse_files.return_value = response_stream

            # Act
            result = plugin.online_drive_browse_files(user_id=user_id, request=request, provider_type=provider_type)

            # Assert
            assert result is response_stream
            assert list(result) == messages
            mock_manager_instance.online_drive_browse_files.assert_called_once_with(
                tenant_id="test_tenant",
                user_id=user_id,
                datasource_provider="test_provider",
                datasource_name="test_name",
                credentials={"token": "test_token"},
                request=request,
                provider_type=provider_type,
            )

    def test_online_drive_download_file(self) -> None:
        plugin = _plugin()
        user_id = "test_user"
        request = OnlineDriveDownloadFileRequest(id="file-1")
        provider_type = "test_type"

        messages = [DatasourceMessage(type="text", message=DatasourceMessage.TextMessage(text="document content"))]
        response_stream = (message for message in messages)

        with patch("core.datasource.online_drive.online_drive_plugin.PluginDatasourceManager") as mock_manager:
            mock_manager_instance = mock_manager.return_value
            mock_manager_instance.online_drive_download_file.return_value = response_stream

            # Act
            result = plugin.online_drive_download_file(user_id=user_id, request=request, provider_type=provider_type)

            # Assert
            assert result is response_stream
            assert list(result) == messages
            mock_manager_instance.online_drive_download_file.assert_called_once_with(
                tenant_id="test_tenant",
                user_id=user_id,
                datasource_provider="test_provider",
                datasource_name="test_name",
                credentials={"token": "test_token"},
                request=request,
                provider_type=provider_type,
            )
