from collections.abc import Generator, Sequence

import pytest

from core.agent.entities import AgentInvokeMessage
from core.agent.strategy.base import BaseAgentStrategy
from core.plugin.entities.request import InvokeCredentials


class DummyStrategy(BaseAgentStrategy):
    """
    Concrete implementation for testing BaseAgentStrategy
    """

    def __init__(
        self, return_values: Sequence[AgentInvokeMessage] | None = None, raise_exception: Exception | None = None
    ) -> None:
        self.return_values = return_values or []
        self.raise_exception = raise_exception
        self.received_args: tuple[object, ...] | None = None

    def _invoke(
        self,
        params: dict[str, object],
        user_id: str,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
        credentials: InvokeCredentials | None = None,
    ) -> Generator[AgentInvokeMessage]:
        self.received_args = (
            params,
            user_id,
            conversation_id,
            app_id,
            message_id,
            credentials,
        )

        if self.raise_exception:
            raise self.raise_exception

        yield from self.return_values


class TestBaseAgentStrategyInstantiation:
    def test_cannot_instantiate_abstract_class(self) -> None:
        with pytest.raises(TypeError):
            BaseAgentStrategy()  # pyrefly: ignore[bad-instantiation]


def _message(text: str) -> AgentInvokeMessage:
    return AgentInvokeMessage(
        type=AgentInvokeMessage.MessageType.TEXT, message=AgentInvokeMessage.TextMessage(text=text)
    )


class TestBaseAgentStrategyInvoke:
    @pytest.mark.parametrize(
        ("params", "user_id", "conversation_id", "app_id", "message_id"),
        [
            ({"key": "value"}, "user1", "conv1", "app1", "msg1"),
            ({}, "user2", None, None, None),
            ({"a": 1}, "", "", "", ""),
            ({"nested": {"x": 1}}, "user3", None, "app3", None),
        ],
    )
    def test_invoke_success(
        self,
        params: dict[str, object],
        user_id: str,
        conversation_id: str | None,
        app_id: str | None,
        message_id: str | None,
    ) -> None:
        message = _message("only")
        credentials = InvokeCredentials(tool_credentials={"provider": "credential"})
        strategy = DummyStrategy(return_values=[message])

        result = list(
            strategy.invoke(
                params=params,
                user_id=user_id,
                conversation_id=conversation_id,
                app_id=app_id,
                message_id=message_id,
                credentials=credentials,
            )
        )

        assert result == [message]
        assert strategy.received_args == (params, user_id, conversation_id, app_id, message_id, credentials)

    @pytest.mark.parametrize("texts", [[], ["first", "second", "third"]])
    def test_invoke_yields_every_message_and_defaults_optional_arguments(self, texts: list[str]) -> None:
        messages = [_message(text) for text in texts]
        strategy = DummyStrategy(return_values=messages)

        assert list(strategy.invoke(params={}, user_id="user")) == messages
        assert strategy.received_args == ({}, "user", None, None, None, None)

    def test_invoke_propagates_exception(self) -> None:
        strategy = DummyStrategy(raise_exception=ValueError("failure"))

        with pytest.raises(ValueError, match="failure"):
            list(strategy.invoke(params={}, user_id="user"))

    @pytest.mark.parametrize("invalid_params", [None, "", 123, []])
    def test_invoke_does_not_validate_argument_types(self, invalid_params: object) -> None:
        strategy = DummyStrategy()

        assert list(strategy.invoke(params=invalid_params, user_id=None)) == []  # pyrefly: ignore[bad-argument-type]
        assert strategy.received_args == (invalid_params, None, None, None, None, None)


def test_get_parameters_returns_new_empty_list_each_time() -> None:
    strategy = DummyStrategy()

    first = strategy.get_parameters()
    second = strategy.get_parameters()

    assert first == second == []
    assert first is not second
