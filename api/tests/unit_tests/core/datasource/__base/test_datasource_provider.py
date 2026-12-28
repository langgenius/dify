from unittest.mock import MagicMock, patch

import pytest

from core.datasource.__base.datasource_plugin import DatasourcePlugin
from core.datasource.__base.datasource_provider import DatasourcePluginProviderController
from core.datasource.entities.datasource_entities import (
    DatasourceProviderType,
)
from core.entities.provider_entities import ProviderConfig, ProviderConfigType
from core.tools.entities.common_entities import I18nObject
from core.tools.errors import ToolProviderCredentialValidationError
from tests.helpers.unit.core.datasource.factories import provider_entity


class ConcreteDatasourcePluginProviderController(DatasourcePluginProviderController):
    """
    Concrete implementation of DatasourcePluginProviderController for testing purposes.
    """

    plugin_unique_identifier = "langgenius/example:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    def get_datasource(self, datasource_name: str) -> DatasourcePlugin:
        raise AssertionError(f"Credential validation must not fetch datasource {datasource_name!r}")


def _controller(credentials_schema: list[ProviderConfig]) -> ConcreteDatasourcePluginProviderController:
    entity = provider_entity(DatasourceProviderType.LOCAL_FILE)
    entity.credentials_schema = credentials_schema
    return ConcreteDatasourcePluginProviderController(entity=entity, tenant_id="test")


class TestDatasourcePluginProviderController:
    @pytest.mark.parametrize(
        ("credentials_schema", "expected"),
        [
            (None, False),
            ([], False),
            ([ProviderConfig(name="api_key", type=ProviderConfigType.SECRET_INPUT)], True),
        ],
        ids=["schema_none", "schema_empty", "schema_with_items"],
    )
    def test_need_credentials(self, credentials_schema: list[ProviderConfig] | None, expected: bool) -> None:
        # Arrange
        entity = provider_entity(DatasourceProviderType.LOCAL_FILE)
        entity.credentials_schema = credentials_schema  # pyrefly: ignore[bad-assignment]
        controller = ConcreteDatasourcePluginProviderController(entity=entity, tenant_id="test-tenant-id")

        # Act & Assert
        assert controller.need_credentials is expected

    @patch("core.datasource.__base.datasource_provider.PluginToolManager")
    def test_validate_credentials(self, mock_manager_class: MagicMock) -> None:
        # Arrange
        mock_manager = mock_manager_class.return_value
        entity = provider_entity(DatasourceProviderType.LOCAL_FILE)
        tenant_id = "test-tenant-id"
        user_id = "test-user-id"
        credentials = {"api_key": "secret"}

        controller = ConcreteDatasourcePluginProviderController(entity=entity, tenant_id=tenant_id)

        # Act: Successful validation
        mock_manager.validate_datasource_credentials.return_value = True
        controller._validate_credentials(user_id, credentials)

        mock_manager.validate_datasource_credentials.assert_called_once_with(
            tenant_id=tenant_id,
            user_id=user_id,
            provider="test-provider",
            credentials=credentials,
        )

        # Act: Failed validation
        mock_manager.validate_datasource_credentials.return_value = False
        with pytest.raises(ToolProviderCredentialValidationError, match="Invalid credentials"):
            controller._validate_credentials(user_id, credentials)

    def test_provider_type(self) -> None:
        # Arrange
        entity = provider_entity(DatasourceProviderType.LOCAL_FILE)
        controller = ConcreteDatasourcePluginProviderController(entity=entity, tenant_id="test")

        # Act & Assert
        assert controller.provider_type == DatasourceProviderType.LOCAL_FILE

    def test_validate_credentials_format_empty_schema(self) -> None:
        controller = _controller([])
        credentials = {}

        # Should not raise anything
        controller.validate_credentials_format(credentials)

    def test_validate_credentials_format_unknown_credential(self) -> None:
        controller = _controller([])
        credentials = {"unknown": "value"}

        with pytest.raises(
            ToolProviderCredentialValidationError, match="credential unknown not found in provider test-provider"
        ):
            controller.validate_credentials_format(credentials)

    def test_validate_credentials_format_required_missing(self) -> None:
        controller = _controller([ProviderConfig(name="api_key", required=True, type=ProviderConfigType.TEXT_INPUT)])

        with pytest.raises(ToolProviderCredentialValidationError, match="credential api_key is required"):
            controller.validate_credentials_format({})

    def test_validate_credentials_format_not_required_null(self) -> None:
        controller = _controller(
            [ProviderConfig(name="optional", required=False, default=None, type=ProviderConfigType.TEXT_INPUT)]
        )

        credentials: dict[str, object] = {"optional": None}
        controller.validate_credentials_format(credentials)
        assert credentials["optional"] is None

    def test_validate_credentials_format_type_mismatch_text(self) -> None:
        controller = _controller([ProviderConfig(name="text_field", required=True, type=ProviderConfigType.TEXT_INPUT)])

        with pytest.raises(ToolProviderCredentialValidationError, match="credential text_field should be string"):
            controller.validate_credentials_format({"text_field": 123})

    def test_validate_credentials_format_select_validation(self) -> None:
        # Arrange
        option = ProviderConfig.Option(value="opt1", label=I18nObject(en_US="Option 1"))

        config = ProviderConfig(
            name="select_field",
            required=True,
            type=ProviderConfigType.SELECT,
            options=[option],
        )
        controller = _controller([config])

        # Case 1: Value not string
        with pytest.raises(ToolProviderCredentialValidationError, match="credential select_field should be string"):
            controller.validate_credentials_format({"select_field": 123})

        # Case 2: Options not list
        config.options = "invalid"  # pyrefly: ignore[bad-assignment]
        with pytest.raises(
            ToolProviderCredentialValidationError, match="credential select_field options should be list"
        ):
            controller.validate_credentials_format({"select_field": "opt1"})

        # Case 3: Value not in options
        config.options = [option]
        with pytest.raises(ToolProviderCredentialValidationError, match="credential select_field should be one of"):
            controller.validate_credentials_format({"select_field": "invalid_opt"})

    def test_validate_credentials_format_accepts_valid_text(self) -> None:
        controller = _controller(
            [ProviderConfig(name="valid_field", required=True, type=ProviderConfigType.TEXT_INPUT)]
        )

        credentials = {"valid_field": "valid_value"}
        controller.validate_credentials_format(credentials)

        assert credentials == {"valid_field": "valid_value"}

    def test_validate_credentials_format_default_values(self) -> None:
        """Given a text field with an integer default, produce its string credential."""
        controller = _controller(
            [ProviderConfig(name="text_def", required=False, type=ProviderConfigType.TEXT_INPUT, default=123)]
        )

        credentials = {}
        controller.validate_credentials_format(credentials)

        assert credentials["text_def"] == "123"
