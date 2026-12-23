from collections.abc import Generator

import pytest

from core.agent.entities import AgentInvokeMessage
from core.agent.plugin_entities import AgentStrategyEntity, AgentStrategyIdentity, AgentStrategyParameter
from core.agent.strategy.plugin import PluginAgentStrategy
from core.plugin.entities.request import InvokeCredentials, PluginInvokeContext
from core.plugin.impl.agent import PluginAgentClient
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolSelector

ParameterType = AgentStrategyParameter.AgentStrategyParameterType
IDENTIFIER = "org/plugin:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
MESSAGES = [
    AgentInvokeMessage(type=AgentInvokeMessage.MessageType.TEXT, message=AgentInvokeMessage.TextMessage(text=text))
    for text in ("msg1", "msg2")
]


def _parameter(
    name: str, *, type_: ParameterType = ParameterType.STRING, required: bool = False, default: str | None = None
) -> AgentStrategyParameter:
    return AgentStrategyParameter(
        name=name, label=I18nObject(en_US=name), type=type_, required=required, default=default
    )


def _strategy(
    *parameters: AgentStrategyParameter, tenant_id: str = "tenant_123", meta_version: str | None = "v1"
) -> PluginAgentStrategy:
    return PluginAgentStrategy(
        tenant_id=tenant_id,
        declaration=AgentStrategyEntity(
            identity=AgentStrategyIdentity(
                author="author", name="strategy_x", label=I18nObject(en_US="Strategy"), provider="provider_x"
            ),
            description=I18nObject(en_US="Description"),
            parameters=list(parameters),
        ),
        plugin_unique_identifier=IDENTIFIER,
        meta_version=meta_version,
    )


@pytest.mark.parametrize("meta_version", ["meta_v", None])
def test_init_sets_attributes(meta_version: str | None) -> None:
    parameters = [_parameter("param1"), _parameter("param2")]
    strategy = _strategy(*parameters, tenant_id="tenant_test", meta_version=meta_version)

    assert strategy.tenant_id == "tenant_test"
    assert strategy.declaration.identity.name == "strategy_x"
    assert strategy.plugin_unique_identifier == IDENTIFIER
    assert strategy.meta_version == meta_version
    assert strategy.get_parameters() == parameters


class TestInitializeParameters:
    @pytest.mark.parametrize(
        ("params", "expected"),
        [
            ({"param1": "value1"}, {"param1": "value1", "param2": "fallback"}),
            ({}, {"param1": "", "param2": "fallback"}),
            ({"param1": None}, {"param1": "", "param2": "fallback"}),
            ({"param1": ""}, {"param1": "", "param2": "fallback"}),
            ({"param1": 0}, {"param1": "0", "param2": "fallback"}),
            ({"param1": []}, {"param1": "", "param2": "fallback"}),
            ({"param1": {}, "param2": "value"}, {"param1": "", "param2": "value"}),
        ],
    )
    def test_converts_values_and_fills_missing_parameters(
        self, params: dict[str, object], expected: dict[str, object]
    ) -> None:
        strategy = _strategy(_parameter("param1"), _parameter("param2", default="fallback"))

        assert strategy.initialize_parameters(params) == expected

    def test_initialize_parameters_allows_empty_tools_selection(self) -> None:
        strategy = _strategy(_parameter("tools", type_=ParameterType.TOOLS_SELECTOR, required=True))

        assert strategy.initialize_parameters({"tools": []}) == {"tools": []}

    def test_initialize_parameters_invalid_input_type(self) -> None:
        with pytest.raises(AttributeError):
            _strategy(_parameter("param1")).initialize_parameters(None)  # pyrefly: ignore[bad-argument-type]


class TestInvoke:
    @pytest.fixture
    def requests(self, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str | None, dict[str, object]]]:
        """Record the package identifier and arguments of each daemon request, and answer with MESSAGES."""
        requests: list[tuple[str | None, dict[str, object]]] = []

        def invoke(client: PluginAgentClient, **kwargs: object) -> Generator[AgentInvokeMessage]:
            requests.append((client._plugin_unique_identifier, kwargs))
            yield from MESSAGES

        monkeypatch.setattr(PluginAgentClient, "invoke", invoke)
        return requests

    @pytest.mark.parametrize("tenant_id", ["tenant_123", "tenant_456"])
    @pytest.mark.parametrize(
        ("conversation_id", "app_id", "message_id", "credentials"),
        [
            ("conv_1", "app_1", "msg_1", None),
            (None, None, None, InvokeCredentials(tool_credentials={"provider": "credential"})),
            (None, None, None, None),
            ("conv", None, None, None),
            (None, "app", None, None),
            (None, None, "msg", None),
        ],
    )
    def test_invoke_forwards_all_arguments(
        self,
        requests: list[tuple[str | None, dict[str, object]]],
        tenant_id: str,
        conversation_id: str | None,
        app_id: str | None,
        message_id: str | None,
        credentials: InvokeCredentials | None,
    ) -> None:
        strategy = _strategy(_parameter("param1"), _parameter("param2", default="fallback"), tenant_id=tenant_id)

        result = list(
            strategy.invoke(
                params={"param1": "value"},
                user_id="user_1",
                conversation_id=conversation_id,
                app_id=app_id,
                message_id=message_id,
                credentials=credentials,
            )
        )

        assert result == MESSAGES
        assert requests == [
            (
                IDENTIFIER,
                {
                    "tenant_id": tenant_id,
                    "user_id": "user_1",
                    "agent_provider": "provider_x",
                    "agent_strategy": "strategy_x",
                    "agent_params": {"param1": "value", "param2": "fallback"},
                    "conversation_id": conversation_id,
                    "app_id": app_id,
                    "message_id": message_id,
                    "context": PluginInvokeContext(credentials=credentials or InvokeCredentials()),
                },
            )
        ]

    def test_invoke_converts_parameters_to_plugin_format(
        self, requests: list[tuple[str | None, dict[str, object]]]
    ) -> None:
        strategy = _strategy(_parameter("tools", type_=ParameterType.TOOLS_SELECTOR))
        selector = ToolSelector(
            provider_id="provider",
            tool_name="search",
            tool_description="Search",
            tool_configuration={},
            tool_parameters={},
        )

        list(strategy.invoke(params={"tools": [selector]}, user_id="user_1"))

        ((_, request),) = requests
        assert request["agent_params"] == {
            "tools": [
                {
                    "dify_model_identity": "__dify__tool_selector__",
                    "provider_id": "provider",
                    "credential_id": None,
                    "tool_name": "search",
                    "tool_description": "Search",
                    "tool_configuration": {},
                    "tool_parameters": {},
                }
            ]
        }

    def test_invoke_rejects_a_missing_required_parameter_before_the_request(
        self, requests: list[tuple[str | None, dict[str, object]]]
    ) -> None:
        strategy = _strategy(_parameter("param1", required=True))

        with pytest.raises(ValueError, match="tool parameter param1 not found in tool config"):
            list(strategy.invoke(params={}, user_id="user_1"))

        assert requests == []

    def test_invoke_convert_raises_exception(
        self, requests: list[tuple[str | None, dict[str, object]]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def convert(_parameters: dict[str, object]) -> dict[str, object]:
            raise ValueError("conversion failed")

        monkeypatch.setattr("core.agent.strategy.plugin.convert_parameters_to_plugin_format", convert)

        with pytest.raises(ValueError, match="conversion failed"):
            list(_strategy().invoke(params={}, user_id="user_1"))

        assert requests == []

    def test_invoke_client_raises_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def invoke(_client: PluginAgentClient, **_kwargs: object) -> Generator[AgentInvokeMessage]:
            raise RuntimeError("invoke failed")

        monkeypatch.setattr(PluginAgentClient, "invoke", invoke)

        with pytest.raises(RuntimeError, match="invoke failed"):
            list(_strategy().invoke(params={}, user_id="user_1"))
