from collections import UserDict

import pytest
from pytest_mock import MockerFixture

from core.app.app_config.base_app_config_manager import BaseAppConfigManager
from core.app.app_config.entities import AppAdditionalFeatures, TextToSpeechEntity
from graphon.file import FileTransferMethod, FileUploadConfig, ImageConfig
from graphon.model_runtime.entities.message_entities import ImagePromptMessageContent
from models.model import AppMode


class TestBaseAppConfigManager:
    @pytest.mark.parametrize(
        ("app_mode", "expected_detail"),
        [
            (AppMode.CHAT, ImagePromptMessageContent.DETAIL.LOW),
            (AppMode.COMPLETION, ImagePromptMessageContent.DETAIL.LOW),
            (AppMode.AGENT_CHAT, ImagePromptMessageContent.DETAIL.LOW),
            (AppMode.ADVANCED_CHAT, None),
            (AppMode.WORKFLOW, None),
        ],
    )
    def test_convert_features_all_modes(
        self, app_mode: AppMode, expected_detail: ImagePromptMessageContent.DETAIL | None
    ) -> None:
        config: dict[str, object] = {
            "retriever_resource": {"enabled": True},
            "file_upload": {
                "enabled": True,
                "number_limits": 5,
                "allowed_file_upload_methods": ["remote_url"],
                "image": {"detail": "low"},
            },
            "opening_statement": "Hello",
            "suggested_questions": ["Why?", "How?", "Why?"],
            "suggested_questions_after_answer": {"enabled": True},
            "more_like_this": {"enabled": True},
            "speech_to_text": {"enabled": True},
            "text_to_speech": {"enabled": True, "voice": "alloy", "language": "en-US"},
            "unrelated": 123,
        }

        result = BaseAppConfigManager.convert_features(config, app_mode)

        assert result == AppAdditionalFeatures(
            show_retrieve_source=True,
            file_upload=FileUploadConfig(
                image_config=ImageConfig(
                    number_limits=5, transfer_methods=[FileTransferMethod.REMOTE_URL], detail=expected_detail
                ),
                allowed_file_upload_methods=[FileTransferMethod.REMOTE_URL],
                number_limits=5,
            ),
            opening_statement="Hello",
            suggested_questions=["Why?", "How?", "Why?"],
            suggested_questions_after_answer=True,
            more_like_this=True,
            speech_to_text=True,
            text_to_speech=TextToSpeechEntity(enabled=True, voice="alloy", language="en-US"),
        )

    @pytest.mark.parametrize(
        ("config_key", "feature_field"),
        [
            ("retriever_resource", "show_retrieve_source"),
            ("suggested_questions_after_answer", "suggested_questions_after_answer"),
            ("more_like_this", "more_like_this"),
            ("speech_to_text", "speech_to_text"),
        ],
    )
    def test_convert_features_sets_only_the_enabled_feature(self, config_key: str, feature_field: str) -> None:
        result = BaseAppConfigManager.convert_features({config_key: {"enabled": True}}, AppMode.CHAT)

        assert result == AppAdditionalFeatures.model_validate({"opening_statement": "", feature_field: True})

    def test_convert_features_empty_config(self) -> None:
        config: dict[str, object] = {}

        result = BaseAppConfigManager.convert_features(config, AppMode.CHAT)

        assert result == AppAdditionalFeatures(opening_statement="")
        assert config == {}

    def test_convert_features_manager_exception_propagates(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "core.app.app_config.base_app_config_manager.RetrievalResourceConfigManager.convert",
            side_effect=RuntimeError("manager failure"),
        )

        with pytest.raises(RuntimeError, match="^manager failure$"):
            BaseAppConfigManager.convert_features({"key": "value"}, AppMode.CHAT)

    def test_convert_features_mapping_subclass(self) -> None:
        class CustomMapping(UserDict[str, object]):
            pass

        config = CustomMapping({"opening_statement": "Hi", "more_like_this": {"enabled": True}})

        result = BaseAppConfigManager.convert_features(config, AppMode.CHAT)

        assert result == AppAdditionalFeatures(opening_statement="Hi", more_like_this=True)
