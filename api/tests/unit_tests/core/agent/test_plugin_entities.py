"""Unit tests for core.agent.plugin_entities.

Covers entities such as AgentFeature, AgentProviderEntityWithPlugin,
AgentStrategyEntity, AgentStrategyIdentity, AgentStrategyParameter,
AgentStrategyProviderEntity, and AgentStrategyProviderIdentity. Tests rely on
Pydantic ValidationError behavior and real parameter conversion; ensure entity
invariants and validation rules remain stable.
"""

import pytest

from core.agent.plugin_entities import (
    AgentStrategyEntity,
    AgentStrategyIdentity,
    AgentStrategyParameter,
)
from core.plugin.entities.parameters import PluginParameterOption
from core.tools.entities.common_entities import I18nObject

# =========================================================
# Fixtures
# =========================================================


@pytest.fixture
def strategy_identity() -> AgentStrategyIdentity:
    return AgentStrategyIdentity(
        author="test",
        name="test-strategy",
        label=I18nObject(en_US="Test strategy"),
        provider="test-provider",
    )


def _select_parameter() -> AgentStrategyParameter:
    return AgentStrategyParameter(
        type=AgentStrategyParameter.AgentStrategyParameterType.SELECT,
        name="test",
        label=I18nObject(en_US="label"),
        default="a",
        options=[PluginParameterOption(value=value, label=I18nObject(en_US=value)) for value in ("a", "b")],
    )


# =========================================================
# AgentStrategyParameterType Tests
# =========================================================


class TestAgentStrategyParameterType:
    @pytest.mark.parametrize(
        ("parameter_type", "expected"),
        [
            (AgentStrategyParameter.AgentStrategyParameterType.STRING, "string"),
            (AgentStrategyParameter.AgentStrategyParameterType.NUMBER, "number"),
            (AgentStrategyParameter.AgentStrategyParameterType.BOOLEAN, "boolean"),
            (AgentStrategyParameter.AgentStrategyParameterType.SELECT, "string"),
            (AgentStrategyParameter.AgentStrategyParameterType.SECRET_INPUT, "string"),
            (AgentStrategyParameter.AgentStrategyParameterType.FILE, "file"),
            (AgentStrategyParameter.AgentStrategyParameterType.FILES, "files"),
            (AgentStrategyParameter.AgentStrategyParameterType.APP_SELECTOR, "app-selector"),
            (AgentStrategyParameter.AgentStrategyParameterType.MODEL_SELECTOR, "model-selector"),
            (AgentStrategyParameter.AgentStrategyParameterType.TOOLS_SELECTOR, "array[tools]"),
            (AgentStrategyParameter.AgentStrategyParameterType.ANY, "any"),
            (AgentStrategyParameter.AgentStrategyParameterType.SYSTEM_FILES, "system-files"),
        ],
    )
    def test_as_normal_type(
        self, parameter_type: AgentStrategyParameter.AgentStrategyParameterType, expected: str
    ) -> None:
        assert parameter_type.as_normal_type() == expected

    @pytest.mark.parametrize(
        ("parameter_type", "value", "expected"),
        [
            (AgentStrategyParameter.AgentStrategyParameterType.STRING, "abc", "abc"),
            (AgentStrategyParameter.AgentStrategyParameterType.STRING, None, ""),
            (AgentStrategyParameter.AgentStrategyParameterType.NUMBER, 10, 10),
            (AgentStrategyParameter.AgentStrategyParameterType.NUMBER, "10", 10),
            (AgentStrategyParameter.AgentStrategyParameterType.BOOLEAN, True, True),
            (AgentStrategyParameter.AgentStrategyParameterType.BOOLEAN, "no", False),
            (AgentStrategyParameter.AgentStrategyParameterType.ANY, {"a": 1}, {"a": 1}),
            (AgentStrategyParameter.AgentStrategyParameterType.FILES, [], []),
            (AgentStrategyParameter.AgentStrategyParameterType.FILES, "file", ["file"]),
        ],
    )
    def test_cast_value(
        self, parameter_type: AgentStrategyParameter.AgentStrategyParameterType, value: object, expected: object
    ) -> None:
        assert parameter_type.cast_value(value) == expected

    def test_cast_value_rejects_an_invalid_value(self) -> None:
        with pytest.raises(ValueError, match="The selector must be a dictionary"):
            AgentStrategyParameter.AgentStrategyParameterType.MODEL_SELECTOR.cast_value("bad")


# =========================================================
# AgentStrategyParameter Tests
# =========================================================


class TestAgentStrategyParameter:
    @pytest.mark.parametrize(("value", "expected"), [("b", "b"), (None, "a")])
    def test_init_frontend_parameter(self, value: str | None, expected: str) -> None:
        """Return a valid option as is, and the declared default when no value is given."""
        assert _select_parameter().init_frontend_parameter(value) == expected

    def test_init_frontend_parameter_rejects_an_unknown_option(self) -> None:
        with pytest.raises(ValueError, match="tool parameter test value c not in options"):
            _select_parameter().init_frontend_parameter("c")


class TestAgentStrategyEntity:
    def test_parameters_none_converted_to_empty(self, strategy_identity: AgentStrategyIdentity) -> None:
        entity = AgentStrategyEntity(
            identity=strategy_identity,
            description=I18nObject(en_US="test"),
            parameters=None,
        )
        assert entity.parameters == []
