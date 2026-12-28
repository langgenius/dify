from copy import deepcopy

import pytest

# Module under test
from core.app.app_config.common import parameters_mapping
from tests.helpers.unit.config_override import apply_config_overrides


class TestGetParametersFromFeatureDict:
    """Test suite for get_parameters_from_feature_dict"""

    @pytest.mark.parametrize(
        ("features", "enabled"),
        [({}, False), ({"show_thoughts": None}, False), ({"show_thoughts": {"enabled": True}}, True)],
    )
    def test_show_thoughts_parameters(self, features: dict[str, object], enabled: bool) -> None:
        result = parameters_mapping.get_parameters_from_feature_dict(features_dict=features, user_input_form=[])

        assert result["show_thoughts"] == {"enabled": enabled}

    @pytest.fixture
    def mock_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Override file limits on the shared typed config."""
        apply_config_overrides(
            monkeypatch,
            UPLOAD_IMAGE_FILE_SIZE_LIMIT=1,
            UPLOAD_VIDEO_FILE_SIZE_LIMIT=2,
            UPLOAD_AUDIO_FILE_SIZE_LIMIT=3,
            UPLOAD_FILE_SIZE_LIMIT=4,
            WORKFLOW_FILE_UPLOAD_LIMIT=5,
        )

    @pytest.fixture
    def mock_default_file_limits(self, monkeypatch: pytest.MonkeyPatch) -> int:
        """Mock DEFAULT_FILE_NUMBER_LIMITS constant"""
        monkeypatch.setattr(parameters_mapping, "DEFAULT_FILE_NUMBER_LIMITS", 99)
        return 99

    @pytest.mark.usefixtures("mock_config", "mock_default_file_limits")
    def test_defaults_when_features_missing(self) -> None:
        features: dict[str, object] = {}

        result = parameters_mapping.get_parameters_from_feature_dict(features_dict=features, user_input_form=[])

        assert result == {
            "opening_statement": None,
            "suggested_questions": [],
            "suggested_questions_after_answer": {"enabled": False},
            "speech_to_text": {"enabled": False},
            "text_to_speech": {"enabled": False},
            "retriever_resource": {"enabled": False},
            "show_thoughts": {"enabled": False},
            "annotation_reply": {"enabled": False},
            "more_like_this": {"enabled": False},
            "user_input_form": [],
            "sensitive_word_avoidance": {"enabled": False, "type": "", "configs": []},
            "file_upload": {
                "image": {
                    "enabled": False,
                    "number_limits": 99,
                    "detail": "high",
                    "transfer_methods": ["remote_url", "local_file"],
                }
            },
            "system_parameters": {
                "image_file_size_limit": 1,
                "video_file_size_limit": 2,
                "audio_file_size_limit": 3,
                "file_size_limit": 4,
                "workflow_file_upload_limit": 5,
            },
        }
        assert features == {}

    def test_all_features_provided(self, monkeypatch: pytest.MonkeyPatch) -> None:
        apply_config_overrides(
            monkeypatch,
            UPLOAD_IMAGE_FILE_SIZE_LIMIT=15,
            UPLOAD_VIDEO_FILE_SIZE_LIMIT=14,
            UPLOAD_AUDIO_FILE_SIZE_LIMIT=13,
            UPLOAD_FILE_SIZE_LIMIT=12,
            WORKFLOW_FILE_UPLOAD_LIMIT=11,
        )
        features: dict[str, object] = {
            "opening_statement": "Hi",
            "suggested_questions": ["Q2", "Q1", "Q2"],
            "suggested_questions_after_answer": {"enabled": True, "prompt": "follow up"},
            "speech_to_text": {"enabled": True},
            "text_to_speech": {"enabled": True, "voice": "alloy"},
            "retriever_resource": {"enabled": True, "source": "retriever"},
            "show_thoughts": {"enabled": True, "source": "thoughts"},
            "annotation_reply": {"enabled": True, "id": "annotation"},
            "more_like_this": {"enabled": True, "source": "more"},
            "sensitive_word_avoidance": {"enabled": True, "type": "strict", "configs": ["a"]},
            "file_upload": {
                "image": {
                    "enabled": True,
                    "number_limits": 10,
                    "detail": "low",
                    "transfer_methods": ["local_file"],
                }
            },
        }
        user_input: list[dict[str, object]] = [{"name": "field2"}, {"name": "field1"}]
        expected: dict[str, object] = {
            **deepcopy(features),
            "user_input_form": deepcopy(user_input),
            "system_parameters": {
                "image_file_size_limit": 15,
                "video_file_size_limit": 14,
                "audio_file_size_limit": 13,
                "file_size_limit": 12,
                "workflow_file_upload_limit": 11,
            },
        }

        result = parameters_mapping.get_parameters_from_feature_dict(features_dict=features, user_input_form=user_input)

        assert result == expected

    @pytest.mark.usefixtures("mock_config", "mock_default_file_limits")
    def test_feature_values_none(self) -> None:
        features: dict[str, object] = {
            "suggested_questions": None,
            "speech_to_text": None,
        }

        result = parameters_mapping.get_parameters_from_feature_dict(
            features_dict=features,
            user_input_form=[],
        )

        assert result["suggested_questions"] is None
        assert result["speech_to_text"] is None
