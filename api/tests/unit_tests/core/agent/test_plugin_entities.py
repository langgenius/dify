"""Unit tests for core.agent.plugin_entities.

Covers entities such as AgentFeature, AgentProviderEntityWithPlugin,
AgentStrategyEntity, AgentStrategyIdentity, AgentStrategyParameter,
AgentStrategyProviderEntity, and AgentStrategyProviderIdentity. Tests rely on
Pydantic ValidationError behavior and real parameter conversion; ensure entity
invariants and validation rules remain stable.
"""

import pytest
from pydantic import ValidationError

from core.agent.plugin_entities import (
    AgentFeature,
    AgentProviderEntityWithPlugin,
    AgentStrategyEntity,
    AgentStrategyIdentity,
    AgentStrategyParameter,
    AgentStrategyProviderEntity,
    AgentStrategyProviderIdentity,
)
from core.plugin.entities.parameters import PluginParameterOption
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolIdentity, ToolProviderIdentity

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


@pytest.fixture
def provider_identity() -> AgentStrategyProviderIdentity:
    return AgentStrategyProviderIdentity(
        author="test",
        name="test-provider",
        description=I18nObject(en_US="Test provider description"),
        icon="icon.svg",
        label=I18nObject(en_US="Test provider"),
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
    def test_valid_creation_minimal(self) -> None:
        """Given required strategy parameter fields, construct a valid parameter without help text."""
        param = AgentStrategyParameter(
            type=AgentStrategyParameter.AgentStrategyParameterType.STRING,
            name="test",
            label=I18nObject(en_US="label"),
            help=None,
        )
        assert param.type == AgentStrategyParameter.AgentStrategyParameterType.STRING
        assert param.help is None

    def test_valid_creation_with_help(self) -> None:
        """Given a localized label and help text, retain the supplied help model."""
        help_obj = I18nObject(en_US="test")

        param = AgentStrategyParameter(
            type=AgentStrategyParameter.AgentStrategyParameterType.STRING,
            name="test",
            label=I18nObject(en_US="label"),
            help=help_obj,
        )
        assert param.help == help_obj

    @pytest.mark.parametrize("invalid_type", [None, "invalid_type", 999, [], {}, ["bad"], {"bad": 1}])
    def test_invalid_type_raises_validation_error(self, invalid_type: object) -> None:
        with pytest.raises(ValidationError) as exc_info:
            AgentStrategyParameter(type=invalid_type, name="x", label=I18nObject(en_US="y", zh_Hans="y"))

        assert any(error["loc"] == ("type",) for error in exc_info.value.errors())

    @pytest.mark.parametrize(("value", "expected"), [("b", "b"), (None, "a")])
    def test_init_frontend_parameter(self, value: str | None, expected: str) -> None:
        """Return a valid option as is, and the declared default when no value is given."""
        assert _select_parameter().init_frontend_parameter(value) == expected

    def test_init_frontend_parameter_rejects_an_unknown_option(self) -> None:
        with pytest.raises(ValueError, match="tool parameter test value c not in options"):
            _select_parameter().init_frontend_parameter("c")


# =========================================================
# AgentStrategyProviderEntity Tests
# =========================================================


class TestAgentStrategyProviderEntity:
    @pytest.mark.parametrize("plugin_id", ["plugin-123", ""])
    def test_creation_with_plugin_id(self, provider_identity: AgentStrategyProviderIdentity, plugin_id: str) -> None:
        entity = AgentStrategyProviderEntity(identity=provider_identity, plugin_id=plugin_id)
        assert entity.plugin_id == plugin_id

    def test_creation_without_plugin_id(self, provider_identity: AgentStrategyProviderIdentity) -> None:
        entity = AgentStrategyProviderEntity(identity=provider_identity)
        assert entity.plugin_id is None


# =========================================================
# AgentStrategyEntity Tests
# =========================================================


class TestAgentStrategyEntity:
    def test_parameters_default_empty(self, strategy_identity: AgentStrategyIdentity) -> None:
        entity = AgentStrategyEntity(
            identity=strategy_identity,
            description=I18nObject(en_US="test"),
        )
        assert entity.parameters == []

    def test_parameters_none_converted_to_empty(self, strategy_identity: AgentStrategyIdentity) -> None:
        entity = AgentStrategyEntity(
            identity=strategy_identity,
            description=I18nObject(en_US="test"),
            parameters=None,
        )
        assert entity.parameters == []

    def test_parameters_preserved(self, strategy_identity: AgentStrategyIdentity) -> None:
        """Given complete strategy parameters, retain them in the strategy entity."""
        param = AgentStrategyParameter(
            type=AgentStrategyParameter.AgentStrategyParameterType.STRING,
            name="test",
            label=I18nObject(en_US="label"),
        )

        entity = AgentStrategyEntity(
            identity=strategy_identity,
            description=I18nObject(en_US="test"),
            parameters=[param],
        )
        assert entity.parameters == [param]

    def test_invalid_parameters_type_raises(self, strategy_identity: AgentStrategyIdentity) -> None:
        with pytest.raises(ValidationError):
            AgentStrategyEntity(
                identity=strategy_identity,
                description=I18nObject(en_US="test"),
                parameters="invalid",
            )

    @pytest.mark.parametrize(
        "features",
        [
            None,
            [],
            [AgentFeature.HISTORY_MESSAGES],
        ],
    )
    def test_features_valid(
        self, strategy_identity: AgentStrategyIdentity, features: list[AgentFeature] | None
    ) -> None:
        entity = AgentStrategyEntity(
            identity=strategy_identity,
            description=I18nObject(en_US="test"),
            features=features,
        )
        assert entity.features == features

    def test_invalid_features_type_raises(self, strategy_identity: AgentStrategyIdentity) -> None:
        with pytest.raises(ValidationError):
            AgentStrategyEntity(
                identity=strategy_identity,
                description=I18nObject(en_US="test"),
                features="invalid",
            )

    def test_output_schema_and_meta_version(self, strategy_identity: AgentStrategyIdentity) -> None:
        entity = AgentStrategyEntity(
            identity=strategy_identity,
            description=I18nObject(en_US="test"),
            output_schema={"type": "object"},
            meta_version="v1",
        )
        assert entity.output_schema == {"type": "object"}
        assert entity.meta_version == "v1"


# =========================================================
# AgentProviderEntityWithPlugin Tests
# =========================================================


class TestAgentProviderEntityWithPlugin:
    def test_default_strategies_empty(self, provider_identity: AgentStrategyProviderIdentity) -> None:
        entity = AgentProviderEntityWithPlugin(identity=provider_identity)
        assert entity.strategies == []

    def test_strategies_assignment(
        self, provider_identity: AgentStrategyProviderIdentity, strategy_identity: AgentStrategyIdentity
    ) -> None:
        strategy = AgentStrategyEntity.model_construct(
            identity=strategy_identity,
            description=I18nObject(en_US="test"),
            parameters=[],
        )

        entity = AgentProviderEntityWithPlugin(
            identity=provider_identity,
            strategies=[strategy],
        )
        assert entity.strategies == [strategy]


# =========================================================
# Inheritance Smoke Tests
# =========================================================


class TestInheritanceBehavior:
    def test_agent_strategy_identity_inherits(self) -> None:
        assert issubclass(AgentStrategyIdentity, ToolIdentity)

    def test_agent_strategy_provider_identity_inherits(self) -> None:
        assert issubclass(AgentStrategyProviderIdentity, ToolProviderIdentity)
