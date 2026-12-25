import json
from copy import deepcopy

import pytest
from pydantic import JsonValue
from sqlalchemy.orm import Session

import core.app.apps.completion.app_config_manager as module
from core.app.app_config.entities import EasyUIBasedAppModelConfigFrom, ExternalDataVariableEntity
from core.app.apps.completion.app_config_manager import CompletionAppConfigManager
from models.enums import PromptType
from models.model import (
    AnnotationReplyConfig,
    AnnotationReplyDisabledConfig,
    AnnotationReplyEnabledConfig,
    App,
    AppMode,
    AppModelConfig,
    AppModelConfigDict,
    ExternalDataToolConfig,
    UserInputFormItem,
)

_DISABLED_ANNOTATION_REPLY: AnnotationReplyDisabledConfig = {"enabled": False}
_ENABLED_ANNOTATION_REPLY: AnnotationReplyEnabledConfig = {
    "id": "annotation-1",
    "enabled": True,
    "score_threshold": 0.8,
    "embedding_model": {"embedding_provider_name": "openai", "embedding_model_name": "text-embedding-3-small"},
}


def _app() -> App:
    return App(
        id="app1",
        tenant_id="tenant",
        name="Completion app",
        description="",
        mode=AppMode.COMPLETION,
        enable_site=False,
        enable_api=False,
    )


def _config() -> AppModelConfig:
    return AppModelConfig(app_id="app1")


def _override_config() -> AppModelConfigDict:
    """Materialize a complete config dict, the only shape ``override_config_dict`` accepts."""
    user_input_form: list[UserInputFormItem] = [{"text-input": {"label": "Topic", "variable": "topic"}}]
    external_data_tools: list[ExternalDataToolConfig] = [
        {"enabled": True, "variable": "weather", "type": "api", "config": {"endpoint": "forecast"}}
    ]
    return AppModelConfig(
        app_id="app1",
        model=json.dumps({"provider": "override", "name": "override-model", "mode": "completion"}),
        user_input_form=json.dumps(user_input_form),
        external_data_tools=json.dumps(external_data_tools),
    ).to_dict(annotation_reply=_DISABLED_ANNOTATION_REPLY)


class TestCompletionAppConfigManager:
    def test_get_app_config_with_override(self) -> None:
        app_model_config = _config()
        override_config = _override_config()

        result = CompletionAppConfigManager.get_app_config(
            app_model=_app(),
            app_model_config=app_model_config,
            override_config_dict=override_config,
            annotation_reply=None,
        )

        assert result.tenant_id == "tenant"
        assert result.app_id == "app1"
        assert result.app_model_config_id == app_model_config.id
        assert result.app_model_config_from == EasyUIBasedAppModelConfigFrom.ARGS
        assert result.app_model_config_dict == override_config
        assert (result.model.provider, result.model.model) == ("override", "override-model")
        assert [variable.variable for variable in result.variables] == ["topic"]
        assert result.external_data_variables == [
            ExternalDataVariableEntity(variable="weather", type="api", config={"endpoint": "forecast"})
        ]
        assert result.app_mode == AppMode.COMPLETION

    def test_get_app_config_requires_annotation_reply_without_override(self) -> None:
        with pytest.raises(ValueError, match="Annotation reply config is required"):
            CompletionAppConfigManager.get_app_config(
                app_model=_app(),
                app_model_config=_config(),
                annotation_reply=None,
            )

    def test_config_validate_filters_related_keys(
        self, monkeypatch: pytest.MonkeyPatch, unbound_session: Session
    ) -> None:
        def validate_model(tenant_id: str, config: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], list[str]]:
            """Stand in for the model validator, the only one that needs the plugin daemon here."""
            assert tenant_id == "tenant"
            return config, ["model"]

        monkeypatch.setattr(module.ModelConfigManager, "validate_and_set_defaults", validate_model)
        # One configured key per validator, so a validator whose result is dropped loses its value.
        configured: dict[str, JsonValue] = {
            "model": {"provider": "langgenius/openai/openai", "name": "gpt-4", "mode": "completion"},
            "user_input_form": [{"text-input": {"label": "Topic", "variable": "topic", "required": True}}],
            "file_upload": {"allowed_file_types": ["image"], "number_limits": 3},
            "pre_prompt": "Answer {{topic}}",
            "dataset_query_variable": "topic",
            "text_to_speech": {"enabled": True, "voice": "alloy", "language": "en"},
            "more_like_this": {"enabled": True},
        }

        raw_config: dict[str, JsonValue] = {
            **deepcopy(configured),
            "sensitive_word_avoidance": {"enabled": False, "type": "", "config": {}},
            "extra": "drop",
        }

        filtered = CompletionAppConfigManager.config_validate("tenant", raw_config, unbound_session)

        expected: dict[str, JsonValue] = {
            **configured,
            "external_data_tools": [],
            "prompt_type": "simple",
            "chat_prompt_config": {},
            "completion_prompt_config": {},
            "agent_mode": {"enabled": False, "tools": [], "strategy": "router"},
            "dataset_configs": {
                "retrieval_model": "single",
                "datasets": {"strategy": "router", "datasets": []},
            },
            "sensitive_word_avoidance": {"enabled": False},
        }
        assert filtered == expected


@pytest.mark.parametrize("annotation_reply", [_DISABLED_ANNOTATION_REPLY, _ENABLED_ANNOTATION_REPLY])
@pytest.mark.parametrize("use_override", [False, True])
def test_materialized_config_matches_orm_conversion(
    use_override: bool, annotation_reply: AnnotationReplyConfig
) -> None:
    app = _app()
    config = AppModelConfig(
        app_id=app.id,
        model='{"provider": "langgenius/openai/openai", "name": "gpt-4", "mode": "chat", '
        '"completion_params": {"temperature": 0.9, "stop": ["END"]}}',
        prompt_type=PromptType.SIMPLE,
        pre_prompt="Answer {{topic}}",
        user_input_form='[{"text-input": {"label": "Topic", "variable": "topic", "required": true}}]',
        more_like_this='{"enabled": true}',
    )
    config.id = "historical-config"
    materialized = config.to_dict(annotation_reply=annotation_reply)
    expected = CompletionAppConfigManager.get_app_config(
        app_model=app,
        app_model_config=config,
        override_config_dict=deepcopy(materialized) if use_override else None,
        annotation_reply=annotation_reply,
    )

    actual = CompletionAppConfigManager.get_app_config_from_dict(
        tenant_id=app.tenant_id,
        app_id=app.id,
        app_model_config_id=config.id,
        app_mode=AppMode.COMPLETION,
        config_dict=materialized,
        config_from=(
            EasyUIBasedAppModelConfigFrom.ARGS if use_override else EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG
        ),
    )

    assert actual == expected
    assert expected.app_model_config_dict["annotation_reply"] == annotation_reply
    assert actual.model.parameters == {"temperature": 0.9}
    assert actual.model.stop == ["END"]
    assert actual.additional_features is not None
    assert actual.additional_features.more_like_this is True
    assert actual.variables[0].variable == "topic"
    assert actual.prompt_template.simple_prompt_template == "Answer {{topic}}"
