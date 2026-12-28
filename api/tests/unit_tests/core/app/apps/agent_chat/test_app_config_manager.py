import json
import re
import uuid
from copy import deepcopy

import pytest
from pydantic import JsonValue
from sqlalchemy.orm import Session

from core.app.app_config.entities import EasyUIBasedAppModelConfigFrom
from core.app.apps.agent_chat.app_config_manager import (
    AgentChatAppConfig,
    AgentChatAppConfigManager,
)
from core.entities.agent_entities import PlanningStrategy
from models.dataset import Dataset
from models.enums import ConversationFromSource
from models.model import App, AppMode, AppModelConfig, Conversation


def _app() -> App:
    return App(
        id="app1",
        tenant_id="tenant",
        name="Agent chat app",
        description="",
        mode=AppMode.AGENT_CHAT,
        enable_site=False,
        enable_api=False,
    )


def _config() -> AppModelConfig:
    model = AppModelConfig(app_id="app1")
    config = model.to_dict(annotation_reply={"enabled": False})
    config["model"] = {"provider": "langgenius/openai/openai", "name": "m", "mode": "chat"}
    config["pre_prompt"] = "Help {{name}}."
    config["user_input_form"] = [{"text-input": {"variable": "name", "label": "Name", "required": True}}]
    config["external_data_tools"] = [{"enabled": True, "variable": "weather", "type": "api", "config": {}}]
    config["agent_mode"] = {"enabled": True, "strategy": "function_call", "tools": [], "prompt": None}
    return model.from_model_config_dict(config)


def _conversation() -> Conversation:
    return Conversation(
        id="conv",
        app_id="app1",
        mode=AppMode.AGENT_CHAT,
        name="Conversation",
        _inputs={},
        from_source=ConversationFromSource.CONSOLE,
    )


class TestAgentChatAppConfigManagerGetAppConfig:
    def test_get_app_config_override_config(self) -> None:
        app_model_config = _config()
        override_config = app_model_config.to_dict(annotation_reply={"enabled": False})
        override_config["pre_prompt"] = "Override {{name}}."

        result = AgentChatAppConfigManager.get_app_config(
            app_model=_app(),
            app_model_config=app_model_config,
            conversation=None,
            override_config_dict=override_config,
            annotation_reply=None,
        )

        assert isinstance(result, AgentChatAppConfig)
        assert result.app_model_config_dict == override_config
        assert result.app_model_config_from == EasyUIBasedAppModelConfigFrom.ARGS
        assert result.model.provider == "langgenius/openai/openai"
        assert result.model.model == "m"
        assert result.prompt_template.simple_prompt_template == "Override {{name}}."
        assert app_model_config.pre_prompt == "Help {{name}}."
        assert len(result.variables) == 1
        assert result.variables[0].variable == "name"
        assert result.variables[0].required is True
        assert len(result.external_data_variables) == 1
        assert result.external_data_variables[0].variable == "weather"
        assert result.external_data_variables[0].type == "api"
        assert result.agent is not None
        assert result.agent.strategy.value == "function-calling"

    @pytest.mark.parametrize("tools", [[], [{}]], ids=["no-tools", "legacy-empty-tool"])
    @pytest.mark.parametrize(
        ("conversation", "expected_from"),
        [
            (_conversation(), EasyUIBasedAppModelConfigFrom.CONVERSATION_SPECIFIC_CONFIG),
            (None, EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG),
        ],
    )
    def test_get_app_config_stored_config(
        self,
        tools: list[dict[str, object]],
        conversation: Conversation | None,
        expected_from: EasyUIBasedAppModelConfigFrom,
    ) -> None:
        """None selects the latest app config; a conversation selects its supplied config."""
        app_model_config = _config()
        app_model_config.agent_mode = json.dumps({**app_model_config.agent_mode_dict, "tools": tools})
        result = AgentChatAppConfigManager.get_app_config(
            app_model=_app(),
            app_model_config=app_model_config,
            conversation=conversation,
            override_config_dict=None,
            annotation_reply={"enabled": False},
        )

        assert isinstance(result, AgentChatAppConfig)
        assert result.app_model_config_from == expected_from
        assert result.app_model_config_id == app_model_config.id
        assert result.app_model_config_dict == app_model_config.to_dict(annotation_reply={"enabled": False})
        assert result.prompt_template.simple_prompt_template == "Help {{name}}."
        assert result.model.model == "m"
        assert result.agent is not None
        assert result.agent.strategy.value == "function-calling"
        assert result.agent.tools == []

    def test_get_app_config_requires_annotation_reply_without_override(self) -> None:
        with pytest.raises(ValueError, match="Annotation reply config is required"):
            AgentChatAppConfigManager.get_app_config(
                app_model=_app(),
                app_model_config=_config(),
                conversation=None,
                annotation_reply=None,
            )


class TestAgentChatAppConfigManagerConfigValidate:
    def test_config_validate_filters_related_keys(
        self, monkeypatch: pytest.MonkeyPatch, unbound_session: Session
    ) -> None:
        def validate_model(tenant_id: str, config: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], list[str]]:
            """Stand in for the model validator, the only one that needs the plugin daemon here."""
            assert tenant_id == "tenant"
            return config, ["model"]

        monkeypatch.setattr(
            "core.app.apps.agent_chat.app_config_manager.ModelConfigManager.validate_and_set_defaults", validate_model
        )
        # One configured key per validator, so a validator whose result is dropped loses its value.
        configured: dict[str, JsonValue] = {
            "model": {"provider": "langgenius/openai/openai", "name": "m", "mode": "chat"},
            "user_input_form": [{"text-input": {"label": "Name", "variable": "name", "required": True}}],
            "external_data_tools": [{"enabled": False, "variable": "weather", "type": "api", "config": {}}],
            "file_upload": {"allowed_file_types": ["image"], "number_limits": 3},
            "pre_prompt": "Help {{name}}.",
            "opening_statement": "Hello",
            "suggested_questions": ["b", "a", "b"],
            "suggested_questions_after_answer": {"enabled": True},
            "speech_to_text": {"enabled": True},
            "text_to_speech": {"enabled": True, "voice": "alloy", "language": "en"},
            "retriever_resource": {"enabled": True},
        }
        tool: dict[str, JsonValue] = {
            "provider_type": "builtin",
            "provider_id": "p1",
            "tool_name": "tool",
            "tool_parameters": {},
        }
        raw_config: dict[str, JsonValue] = {
            **deepcopy(configured),
            # Only the agent validator turns this blank switch into False; the dataset validator keeps it.
            "agent_mode": {"enabled": True, "strategy": "function_call", "tools": [{**deepcopy(tool), "enabled": ""}]},
            "sensitive_word_avoidance": {"enabled": False, "type": "", "config": {}},
            "more_like_this": {"enabled": True},
            "extra": "value",
        }

        filtered = AgentChatAppConfigManager.config_validate("tenant", raw_config, unbound_session)

        expected: dict[str, JsonValue] = {
            **configured,
            "prompt_type": "simple",
            "chat_prompt_config": {},
            "completion_prompt_config": {},
            "agent_mode": {"enabled": True, "strategy": "function_call", "tools": [{**tool, "enabled": False}]},
            "dataset_configs": {
                "retrieval_model": "single",
                "datasets": {"strategy": "router", "datasets": []},
            },
            "dataset_query_variable": None,
            "sensitive_word_avoidance": {"enabled": False},
        }
        assert filtered == expected


class TestValidateAgentModeAndSetDefaults:
    @pytest.mark.parametrize("config", [{}, {"agent_mode": []}], ids=["missing", "empty-list"])
    def test_defaults(self, config: dict[str, JsonValue], unbound_session: Session) -> None:
        updated, keys = AgentChatAppConfigManager.validate_agent_mode_and_set_defaults(
            "tenant", config, unbound_session
        )
        assert updated == {"agent_mode": {"enabled": False, "strategy": "router", "tools": []}}
        assert keys == ["agent_mode"]

    @pytest.mark.parametrize(
        ("agent_mode", "message"),
        [
            pytest.param("invalid", "agent_mode must be of object type", id="agent-mode-string"),
            pytest.param(123, "agent_mode must be of object type", id="agent-mode-number"),
            pytest.param({"enabled": "yes"}, "enabled in agent_mode must be of boolean type", id="enabled"),
            pytest.param(
                {"enabled": True, "strategy": "invalid"},
                "strategy in agent_mode must be in the specified strategy list",
                id="strategy",
            ),
            pytest.param(
                {"enabled": True, "tools": "not-list"}, "tools in agent_mode must be a list of objects", id="tools"
            ),
            pytest.param(
                {"enabled": True, "tools": [{"dataset": {"enabled": True}}]},
                "id is required in dataset",
                id="dataset-without-id",
            ),
            pytest.param(
                {"enabled": True, "tools": [{"dataset": {"enabled": True, "id": "bad"}}]},
                "id in dataset must be of UUID type",
                id="dataset-id",
            ),
            pytest.param(
                {
                    "enabled": True,
                    "tools": [{"dataset": {"enabled": "yes", "id": "7f3c1c52-5d0e-4a8e-9f0b-2b1f6f0f7a11"}}],
                },
                "enabled in agent_mode.tools must be of boolean type",
                id="old-tool-enabled",
            ),
        ],
    )
    def test_invalid_agent_mode(self, agent_mode: JsonValue, message: str, unbound_session: Session) -> None:
        with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
            AgentChatAppConfigManager.validate_agent_mode_and_set_defaults(
                "tenant", {"agent_mode": agent_mode}, unbound_session
            )

    def test_old_tool_dataset_id_not_exists(self, sqlite_session: Session) -> None:
        foreign_dataset = Dataset(
            id=str(uuid.uuid4()), tenant_id="other-tenant", name="Foreign dataset", created_by="user"
        )
        sqlite_session.add(foreign_dataset)
        sqlite_session.commit()

        for dataset_id in (foreign_dataset.id, str(uuid.uuid4())):
            with pytest.raises(ValueError, match=r"^Dataset ID does not exist, please check your permission\.$"):
                AgentChatAppConfigManager.validate_agent_mode_and_set_defaults(
                    "tenant",
                    {"agent_mode": {"enabled": True, "tools": [{"dataset": {"enabled": True, "id": dataset_id}}]}},
                    sqlite_session,
                )

    @pytest.mark.parametrize("missing_key", ["provider_type", "provider_id", "tool_name", "tool_parameters"])
    def test_new_style_tool_requires_fields(self, missing_key: str, unbound_session: Session) -> None:
        # The fields are checked in this order, so the first missing one is reported.
        tool: dict[str, JsonValue] = {
            "enabled": True,
            "provider_type": "type",
            "provider_id": "id",
            "tool_name": "tool",
        }
        tool.pop(missing_key, None)
        with pytest.raises(ValueError, match=rf"^{missing_key} is required in agent_mode\.tools$"):
            AgentChatAppConfigManager.validate_agent_mode_and_set_defaults(
                "tenant", {"agent_mode": {"enabled": True, "tools": [tool]}}, unbound_session
            )

    def test_valid_old_and_new_style_tools(self, sqlite_session: Session) -> None:
        dataset = Dataset(id=str(uuid.uuid4()), tenant_id="tenant", name="Dataset", created_by="user")
        sqlite_session.add(dataset)
        sqlite_session.commit()
        config: dict[str, object] = {
            "agent_mode": {
                "enabled": True,
                "strategy": PlanningStrategy.ROUTER.value,
                "tools": [
                    {"dataset": {"id": dataset.id}},
                    {
                        "provider_type": "builtin",
                        "provider_id": "p1",
                        "tool_name": "tool",
                        "tool_parameters": {},
                    },
                ],
            }
        }

        updated, _ = AgentChatAppConfigManager.validate_agent_mode_and_set_defaults("tenant", config, sqlite_session)
        assert updated["agent_mode"]["tools"][0]["dataset"]["enabled"] is False
        assert updated["agent_mode"]["tools"][1]["enabled"] is False

    @pytest.mark.parametrize(
        "tool",
        [
            pytest.param({}, id="empty-object"),
            pytest.param(None, id="null"),
            pytest.param(False, id="boolean"),
            pytest.param(0, id="number"),
            pytest.param("", id="empty-string"),
            pytest.param("tool", id="string"),
            pytest.param([], id="empty-list"),
            pytest.param(["tool"], id="list"),
        ],
    )
    def test_tool_entries_must_be_non_empty_objects(self, tool: JsonValue, unbound_session: Session) -> None:
        config = {
            "agent_mode": {
                "enabled": True,
                "strategy": PlanningStrategy.ROUTER.value,
                "tools": [tool],
            }
        }
        with pytest.raises(ValueError, match=r"Each item in agent_mode\.tools must be a non-empty object"):
            AgentChatAppConfigManager.validate_agent_mode_and_set_defaults("tenant", config, unbound_session)
