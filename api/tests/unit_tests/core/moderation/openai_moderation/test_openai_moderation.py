"""Unit tests for OpenAIModeration and ModerationFactory delegation."""

from unittest.mock import MagicMock, Mock, patch

import pytest

from core.model_manager import ModelManager
from core.moderation.base import ModerationAction, ModerationInputsResult
from core.moderation.factory import ModerationFactory
from core.moderation.openai_moderation.openai_moderation import OpenAIModeration


def _openai_config(
    *,
    inputs_enabled: bool = True,
    outputs_enabled: bool = True,
    inputs_preset: str = "Content flagged by OpenAI moderation.",
    outputs_preset: str = "Response blocked by moderation.",
) -> dict[str, object]:
    inputs_cfg: dict[str, object] = {"enabled": inputs_enabled}
    if inputs_enabled:
        inputs_cfg["preset_response"] = inputs_preset
    outputs_cfg: dict[str, object] = {"enabled": outputs_enabled}
    if outputs_enabled:
        outputs_cfg["preset_response"] = outputs_preset
    return {"inputs_config": inputs_cfg, "outputs_config": outputs_cfg}


def test_independent_openai_check_propagates_tenant_provider_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable_tenant(*, tenant_id: str) -> ModelManager:
        assert tenant_id == "tenant-1"
        raise RuntimeError("Independent tenant provider unavailable")

    monkeypatch.setattr(ModelManager, "for_tenant", unavailable_tenant)
    backend = OpenAIModeration(
        app_id="app-1",
        tenant_id="tenant-1",
        config=_openai_config(inputs_preset="Rejected", outputs_preset="Rejected"),
    )
    with pytest.raises(RuntimeError, match="Independent tenant provider unavailable"):
        backend.moderation_for_inputs({}, "content")


class TestOpenAIModeration:
    @pytest.fixture
    def openai_moderation(self) -> OpenAIModeration:
        return OpenAIModeration(
            app_id="test-app-123",
            tenant_id="test-tenant-456",
            config=_openai_config(),
        )

    def test_validate_config(self) -> None:
        OpenAIModeration.validate_config("test-tenant", _openai_config())

        with pytest.raises(ValueError, match="At least one of inputs_config or outputs_config must be enabled"):
            OpenAIModeration.validate_config(
                "test-tenant",
                _openai_config(inputs_enabled=False, outputs_enabled=False),
            )

    @pytest.mark.parametrize("flagged", [False, True])
    @patch("core.moderation.openai_moderation.openai_moderation.ModelManager.for_tenant", autospec=True)
    def test_moderation_for_inputs(
        self, mock_model_manager: Mock, openai_moderation: OpenAIModeration, flagged: bool
    ) -> None:
        mock_instance = MagicMock()
        mock_instance.invoke_moderation.return_value = flagged
        mock_model_manager.return_value.get_model_instance.return_value = mock_instance

        result = openai_moderation.moderation_for_inputs({"field1": "value1", "field2": "value2"}, "query")

        assert result.flagged is flagged
        assert result.action == ModerationAction.DIRECT_OUTPUT
        assert result.preset_response == "Content flagged by OpenAI moderation."
        mock_instance.invoke_moderation.assert_called_once_with(text="value1\nvalue2\nquery")

    @pytest.mark.parametrize("flagged", [False, True])
    @patch("core.moderation.openai_moderation.openai_moderation.ModelManager.for_tenant", autospec=True)
    def test_moderation_for_outputs(
        self, mock_model_manager: Mock, openai_moderation: OpenAIModeration, flagged: bool
    ) -> None:
        mock_instance = MagicMock()
        mock_instance.invoke_moderation.return_value = flagged
        mock_model_manager.return_value.get_model_instance.return_value = mock_instance

        result = openai_moderation.moderation_for_outputs("test response")

        assert result.flagged is flagged
        assert result.action == ModerationAction.DIRECT_OUTPUT
        assert result.preset_response == "Response blocked by moderation."
        call_kwargs = mock_model_manager.return_value.get_model_instance.call_args.kwargs
        assert call_kwargs["tenant_id"] == "test-tenant-456"
        assert call_kwargs["provider"] == "openai"
        assert call_kwargs["model"] == "omni-moderation-latest"
        assert call_kwargs["require_custom_credentials"] is True

    @patch("core.moderation.openai_moderation.openai_moderation.ModelManager.for_tenant", autospec=True)
    def test_disabled_directions_skip_api_calls(self, mock_model_manager: Mock) -> None:
        inputs_disabled = OpenAIModeration("app-id", "tenant-id", _openai_config(inputs_enabled=False))
        assert inputs_disabled.moderation_for_inputs({"input": "test"}, "query").flagged is False

        outputs_disabled = OpenAIModeration("app-id", "tenant-id", _openai_config(outputs_enabled=False))
        assert outputs_disabled.moderation_for_outputs("test text").flagged is False

        mock_model_manager.assert_not_called()

    def test_config_not_set_raises_error(self) -> None:
        moderation = OpenAIModeration("app-id", "tenant-id", None)

        with pytest.raises(ValueError, match="The config is not set"):
            moderation.moderation_for_inputs({}, "")

        with pytest.raises(ValueError, match="The config is not set"):
            moderation.moderation_for_outputs("text")


class TestModerationFactoryIntegration:
    @patch("core.moderation.factory.code_based_extension", autospec=True)
    def test_factory_delegates_to_extension(self, mock_extension: Mock) -> None:
        mock_instance = MagicMock()
        mock_instance.moderation_for_inputs.return_value = ModerationInputsResult(
            flagged=False,
            action=ModerationAction.DIRECT_OUTPUT,
        )
        mock_class = MagicMock(return_value=mock_instance)
        mock_extension.extension_class.return_value = mock_class

        factory = ModerationFactory(name="keywords", app_id="app", tenant_id="tenant", config={})

        result = factory.moderation_for_inputs({"field": "value"}, "query")
        assert result.flagged is False
        mock_instance.moderation_for_inputs.assert_called_once()

    @patch("core.moderation.factory.code_based_extension", autospec=True)
    def test_factory_validate_config_delegates(self, mock_extension: Mock) -> None:
        mock_class = MagicMock()
        mock_extension.extension_class.return_value = mock_class

        ModerationFactory.validate_config("keywords", "tenant", {"test": "config"})

        mock_class.validate_config.assert_called_once()
