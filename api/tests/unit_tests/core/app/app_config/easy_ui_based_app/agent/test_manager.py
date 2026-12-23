from collections.abc import Mapping
from typing import cast

import pytest

from core.agent.entities import AgentEntity, AgentPromptEntity, AgentToolEntity
from core.agent.prompt.template import (
    ENGLISH_REACT_CHAT_AGENT_SCRATCHPAD_TEMPLATES,
    ENGLISH_REACT_CHAT_PROMPT_TEMPLATES,
    ENGLISH_REACT_COMPLETION_AGENT_SCRATCHPAD_TEMPLATES,
    ENGLISH_REACT_COMPLETION_PROMPT_TEMPLATES,
)
from core.app.app_config.easy_ui_based_app.agent.manager import AgentConfigManager
from core.tools.entities.tool_entities import ToolProviderType
from models.model import AppModelConfigDict


def _app_model_config(config: Mapping[str, object]) -> AppModelConfigDict:
    """App model configs are JSON loaded from the database; these tests build partial ones."""
    return cast(AppModelConfigDict, config)


def _agent_config(
    *,
    strategy: str = "cot",
    tools: list[dict[str, object]] | None = None,
    provider: str = "openai",
    **agent_mode: object,
) -> AppModelConfigDict:
    """Build an enabled agent configuration for a completion-mode model."""
    return _app_model_config(
        {
            "agent_mode": {"enabled": True, "strategy": strategy, "tools": tools or [], **agent_mode},
            "model": {"provider": provider, "name": "gpt-4", "mode": "completion"},
        }
    )


class TestAgentConfigManagerConvert:
    def test_convert_returns_none_when_agent_mode_missing(self) -> None:
        config = {"model": {"provider": "openai", "name": "gpt-4"}}

        result = AgentConfigManager.convert(_app_model_config(config))

        assert result is None

    @pytest.mark.parametrize("agent_mode", [None, {}, {"enabled": False}, {"enabled": True}])
    def test_convert_returns_none_without_a_strategy(self, agent_mode: dict[str, object] | None) -> None:
        config = {"agent_mode": agent_mode, "model": {"provider": "openai", "name": "gpt-4", "mode": "completion"}}

        assert AgentConfigManager.convert(_app_model_config(config)) is None

    @pytest.mark.parametrize("strategy", ["router", "react_router"])
    def test_convert_router_strategies_return_none(self, strategy: str) -> None:
        assert AgentConfigManager.convert(_agent_config(strategy=strategy)) is None

    @pytest.mark.parametrize(
        ("strategy", "provider", "expected_strategy"),
        [
            ("function_call", "openai", AgentEntity.Strategy.FUNCTION_CALLING),
            ("function_call", "anthropic", AgentEntity.Strategy.FUNCTION_CALLING),
            ("cot", "openai", AgentEntity.Strategy.CHAIN_OF_THOUGHT),
            ("react", "openai", AgentEntity.Strategy.CHAIN_OF_THOUGHT),
            # Old configs carry other strategies; the provider then decides.
            ("unknown_strategy", "openai", AgentEntity.Strategy.FUNCTION_CALLING),
            ("unknown_strategy", "anthropic", AgentEntity.Strategy.CHAIN_OF_THOUGHT),
        ],
    )
    def test_convert_strategy_mapping(
        self, strategy: str, provider: str, expected_strategy: AgentEntity.Strategy
    ) -> None:
        result = AgentConfigManager.convert(_agent_config(strategy=strategy, provider=provider))

        assert result == AgentEntity(
            provider=provider,
            model="gpt-4",
            strategy=expected_strategy,
            prompt=AgentPromptEntity(
                first_prompt=ENGLISH_REACT_COMPLETION_PROMPT_TEMPLATES,
                next_iteration=ENGLISH_REACT_COMPLETION_AGENT_SCRATCHPAD_TEMPLATES,
            ),
            tools=[],
            max_iteration=10,
        )

    def test_convert_keeps_only_enabled_tools(self) -> None:
        minimal_tool: dict[str, object] = {
            "provider_type": "builtin",
            "provider_id": "time",
            "tool_name": "current_time",
            "enabled": True,
        }
        tools: list[dict[str, object]] = [
            {"provider_type": "builtin", "provider_id": "id1", "tool_name": "tool1", "enabled": False},
            minimal_tool,
            {
                "provider_type": "api",
                "provider_id": "id2",
                "tool_name": "tool2",
                "enabled": True,
                "extra_key": "x",
            },
            # A complete tool that was never enabled.
            {
                "provider_type": "builtin",
                "provider_id": "id3",
                "tool_name": "tool3",
                "tool_parameters": {"city": "Rome"},
            },
            {
                "provider_type": "workflow",
                "provider_id": "id4",
                "tool_name": "tool4",
                "tool_parameters": {"city": "Paris", "offset": 0},
                "credential_id": "credential-1",
                "enabled": True,
            },
            minimal_tool,
        ]

        result = AgentConfigManager.convert(_agent_config(tools=tools))

        assert result is not None
        expected_minimal_tool = AgentToolEntity(
            provider_type=ToolProviderType.BUILT_IN, provider_id="time", tool_name="current_time"
        )
        assert result.tools == [
            expected_minimal_tool,
            AgentToolEntity(provider_type=ToolProviderType.API, provider_id="id2", tool_name="tool2"),
            AgentToolEntity(
                provider_type=ToolProviderType.WORKFLOW,
                provider_id="id4",
                tool_name="tool4",
                tool_parameters={"city": "Paris", "offset": 0},
                credential_id="credential-1",
            ),
            expected_minimal_tool,
        ]

    @pytest.mark.parametrize(
        "tool",
        [
            {"a": 1, "b": 2},
            {"dataset": {"enabled": True, "id": "dataset-1"}},
            {"provider_type": "builtin", "tool_name": "tool1", "enabled": True},
        ],
        ids=["unknown-keys", "old-dataset-tool", "three-keys"],
    )
    def test_convert_tool_requires_minimum_keys(self, tool: dict[str, object]) -> None:
        result = AgentConfigManager.convert(_agent_config(tools=[tool]))

        assert result is not None
        assert result.tools == []

    @pytest.mark.parametrize(
        ("model_mode", "first_prompt", "next_iteration"),
        [
            (
                {"mode": "completion"},
                ENGLISH_REACT_COMPLETION_PROMPT_TEMPLATES,
                ENGLISH_REACT_COMPLETION_AGENT_SCRATCHPAD_TEMPLATES,
            ),
            ({}, ENGLISH_REACT_COMPLETION_PROMPT_TEMPLATES, ENGLISH_REACT_COMPLETION_AGENT_SCRATCHPAD_TEMPLATES),
            ({"mode": "chat"}, ENGLISH_REACT_CHAT_PROMPT_TEMPLATES, ENGLISH_REACT_CHAT_AGENT_SCRATCHPAD_TEMPLATES),
        ],
        ids=["completion", "mode-missing", "chat"],
    )
    def test_convert_prompt_defaults(self, model_mode: dict[str, str], first_prompt: str, next_iteration: str) -> None:
        def convert_prompt(prompt: dict[str, str] | str) -> AgentPromptEntity | None:
            result = AgentConfigManager.convert(
                _app_model_config(
                    {
                        "agent_mode": {"enabled": True, "strategy": "cot", "prompt": prompt},
                        "model": {"provider": "openai", "name": "gpt-4", **model_mode},
                    }
                )
            )
            assert result is not None
            return result.prompt

        defaults = AgentPromptEntity(first_prompt=first_prompt, next_iteration=next_iteration)
        assert convert_prompt({}) == defaults
        assert convert_prompt("prompt saved as text") == defaults
        assert convert_prompt({"first_prompt": "Custom first"}) == AgentPromptEntity(
            first_prompt="Custom first", next_iteration=next_iteration
        )
        assert convert_prompt({"next_iteration": "Custom next"}) == AgentPromptEntity(
            first_prompt=first_prompt, next_iteration="Custom next"
        )

    def test_convert_custom_max_iteration(self) -> None:
        result = AgentConfigManager.convert(_agent_config(max_iteration=25))

        assert result is not None
        assert result.max_iteration == 25

    def test_convert_missing_model_raises_key_error(self) -> None:
        config = {"agent_mode": {"enabled": True, "strategy": "cot", "tools": list[object]()}}

        with pytest.raises(KeyError, match="^'model'$"):
            AgentConfigManager.convert(_app_model_config(config))
