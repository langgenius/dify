import re
from collections.abc import Mapping
from typing import cast

import pytest

from core.app.app_config.easy_ui_based_app.prompt_template.manager import (
    PromptTemplateConfigManager,
)
from core.app.app_config.entities import (
    AdvancedChatMessageEntity,
    AdvancedChatPromptTemplateEntity,
    AdvancedCompletionPromptTemplateEntity,
    PromptTemplateEntity,
)
from graphon.model_runtime.entities.message_entities import PromptMessageRole
from models.model import AppMode, AppModelConfigDict


def _app_model_config(config: Mapping[str, object]) -> AppModelConfigDict:
    """App model configs are JSON loaded from the database; these tests build partial ones."""
    return cast(AppModelConfigDict, config)


class TestPromptTemplateConfigManagerConvert:
    def test_convert_missing_prompt_type_raises(self) -> None:
        with pytest.raises(ValueError, match="^prompt_type is required$"):
            PromptTemplateConfigManager.convert(_app_model_config({}))

    @pytest.mark.parametrize(
        ("config", "template"),
        [({"prompt_type": "simple", "pre_prompt": "hello"}, "hello"), ({"prompt_type": "simple"}, "")],
    )
    def test_convert_simple_prompt(self, config: dict[str, object], template: str) -> None:
        result = PromptTemplateConfigManager.convert(_app_model_config(config))

        assert result == PromptTemplateEntity(
            prompt_type=PromptTemplateEntity.PromptType.SIMPLE, simple_prompt_template=template
        )

    @pytest.mark.parametrize(
        "messages",
        [
            [("hi", PromptMessageRole.USER)],
            [
                ("rules", PromptMessageRole.SYSTEM),
                ("hi", PromptMessageRole.USER),
                ("hello", PromptMessageRole.ASSISTANT),
                ("hi", PromptMessageRole.USER),
            ],
        ],
        ids=["one-message", "several-messages"],
    )
    def test_convert_advanced_chat_valid(self, messages: list[tuple[str, PromptMessageRole]]) -> None:
        config = {
            "prompt_type": "advanced",
            "chat_prompt_config": {"prompt": [{"text": text, "role": role.value} for text, role in messages]},
        }

        result = PromptTemplateConfigManager.convert(_app_model_config(config))

        assert result == PromptTemplateEntity(
            prompt_type=PromptTemplateEntity.PromptType.ADVANCED,
            advanced_chat_prompt_template=AdvancedChatPromptTemplateEntity(
                messages=[AdvancedChatMessageEntity(text=text, role=role) for text, role in messages]
            ),
        )

    @pytest.mark.parametrize(
        ("message", "error"),
        [
            ({"text": 123, "role": "user"}, "message text must be a string"),
            ({"text": "hi", "role": 123}, "message role must be a string"),
        ],
    )
    def test_convert_advanced_invalid_message_fields(self, message: dict[str, object], error: str) -> None:
        config = {
            "prompt_type": "advanced",
            "chat_prompt_config": {"prompt": [message]},
        }

        with pytest.raises(ValueError, match=f"^{error}$"):
            PromptTemplateConfigManager.convert(_app_model_config(config))

    def test_convert_advanced_completion_with_roles(self) -> None:
        config = {
            "prompt_type": "advanced",
            "completion_prompt_config": {
                "prompt": {"text": "complete"},
                "conversation_histories_role": {
                    "user_prefix": "U",
                    "assistant_prefix": "A",
                },
            },
        }

        result = PromptTemplateConfigManager.convert(_app_model_config(config))

        assert result == PromptTemplateEntity(
            prompt_type=PromptTemplateEntity.PromptType.ADVANCED,
            advanced_completion_prompt_template=AdvancedCompletionPromptTemplateEntity(
                prompt="complete",
                role_prefix=AdvancedCompletionPromptTemplateEntity.RolePrefixEntity(user="U", assistant="A"),
            ),
        )

    def test_convert_advanced_completion_without_roles(self) -> None:
        config = {"prompt_type": "advanced", "completion_prompt_config": {"prompt": {"text": "complete"}}}

        result = PromptTemplateConfigManager.convert(_app_model_config(config))

        assert result == PromptTemplateEntity(
            prompt_type=PromptTemplateEntity.PromptType.ADVANCED,
            advanced_completion_prompt_template=AdvancedCompletionPromptTemplateEntity(prompt="complete"),
        )


# -----------------------------
# validate_and_set_defaults
# -----------------------------


class TestValidateAndSetDefaults:
    def test_defaults_set(self) -> None:
        config: dict[str, object] = {"model": {"mode": "chat"}}

        result, keys = PromptTemplateConfigManager.validate_and_set_defaults(AppMode.CHAT, config)

        assert result == {
            "model": {"mode": "chat"},
            "prompt_type": "simple",
            "pre_prompt": "",
            "chat_prompt_config": {},
            "completion_prompt_config": {},
        }
        assert keys == ["prompt_type", "pre_prompt", "chat_prompt_config", "completion_prompt_config"]

    @pytest.mark.parametrize(
        ("prompt_config", "error"),
        [
            (
                {"prompt_type": "invalid"},
                "prompt_type must be in [<PromptType.SIMPLE: 'simple'>, <PromptType.ADVANCED: 'advanced'>]",
            ),
            (
                {"prompt_type": "simple", "chat_prompt_config": "invalid"},
                "chat_prompt_config must be of object type",
            ),
            (
                {"prompt_type": "simple", "completion_prompt_config": "invalid"},
                "completion_prompt_config must be of object type",
            ),
            ({"prompt_type": "simple", "pre_prompt": 123}, "pre_prompt must be of string type"),
            (
                {
                    "prompt_type": "advanced",
                    "chat_prompt_config": dict[str, object](),
                    "completion_prompt_config": dict[str, object](),
                },
                "chat_prompt_config or completion_prompt_config is required when prompt_type is advanced",
            ),
            (
                {
                    "prompt_type": "advanced",
                    "chat_prompt_config": {"prompt": list[object]()},
                    "model": {"mode": "invalid"},
                },
                "model.mode must be in ['completion', 'chat'] when prompt_type is advanced",
            ),
            (
                {"prompt_type": "advanced", "chat_prompt_config": {"prompt": [dict[str, object]()] * 11}},
                "prompt messages must be less than 10",
            ),
        ],
        ids=[
            "prompt-type",
            "chat-config-type",
            "completion-config-type",
            "pre-prompt-type",
            "advanced-without-config",
            "model-mode",
            "too-many-messages",
        ],
    )
    def test_invalid_config_raises(self, prompt_config: dict[str, object], error: str) -> None:
        config: dict[str, object] = {"model": {"mode": "chat"}, **prompt_config}

        with pytest.raises(ValueError, match=f"^{re.escape(error)}$"):
            PromptTemplateConfigManager.validate_and_set_defaults(AppMode.CHAT, config)

    def test_advanced_chat_accepts_ten_messages(self) -> None:
        config: dict[str, object] = {
            "prompt_type": "advanced",
            "chat_prompt_config": {"prompt": [{"text": "hi", "role": "user"}] * 10},
            "model": {"mode": "chat"},
        }

        updated, _ = PromptTemplateConfigManager.validate_and_set_defaults(AppMode.CHAT, config)

        assert updated["chat_prompt_config"] == {"prompt": [{"text": "hi", "role": "user"}] * 10}

    @pytest.mark.parametrize(
        ("prefixes", "expected"),
        [(("", ""), ("Human", "Assistant")), (("Q", ""), ("Q", "Assistant")), (("", "A"), ("Human", "A"))],
    )
    def test_completion_prefix_defaults_set_when_empty(
        self, prefixes: tuple[str, str], expected: tuple[str, str]
    ) -> None:
        config: dict[str, object] = {
            "prompt_type": "advanced",
            "completion_prompt_config": {
                "prompt": {"text": "hi"},
                "conversation_histories_role": {
                    "user_prefix": prefixes[0],
                    "assistant_prefix": prefixes[1],
                },
            },
            "model": {"mode": "completion"},
        }

        updated, _ = PromptTemplateConfigManager.validate_and_set_defaults(AppMode.CHAT, config)

        assert updated["completion_prompt_config"] == {
            "prompt": {"text": "hi"},
            "conversation_histories_role": {"user_prefix": expected[0], "assistant_prefix": expected[1]},
        }


# -----------------------------
# validate_post_prompt
# -----------------------------


class TestValidatePostPrompt:
    @pytest.mark.parametrize(("value", "expected"), [(None, ""), ("", ""), ("Answer:", "Answer:")])
    def test_post_prompt_defaults(self, value: str | None, expected: str) -> None:
        config = {"post_prompt": value}
        result = PromptTemplateConfigManager.validate_post_prompt_and_set_defaults(config)
        assert result == {"post_prompt": expected}

    def test_post_prompt_invalid_type(self) -> None:
        config = {"post_prompt": 123}
        with pytest.raises(ValueError, match="^post_prompt must be of string type$"):
            PromptTemplateConfigManager.validate_post_prompt_and_set_defaults(config)
