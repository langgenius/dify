from collections.abc import Callable, Iterable

import pytest
from pydantic_core import PydanticSerializationError

from core.callback_handler.agent_tool_callback_handler import get_colored_text
from core.callback_handler.workflow_tool_callback_handler import (
    DifyWorkflowCallbackHandler,
)
from core.tools.entities.tool_entities import ToolInvokeMessage


def _text_message(text: str) -> ToolInvokeMessage:
    """Build a serializable text ``ToolInvokeMessage`` for callback execution tests.

    Accepts any string ``text`` and returns a pure ``TEXT`` ``ToolInvokeMessage``
    with ``meta=None`` and no side effects.
    """
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.TEXT,
        message=ToolInvokeMessage.TextMessage(text=text),
    )


@pytest.fixture
def handler() -> DifyWorkflowCallbackHandler:
    """Fixture to create handler instance with deterministic color."""
    instance = DifyWorkflowCallbackHandler()
    instance.color = "blue"
    return instance


@pytest.fixture
def enable_debug(config_overrides: Callable[..., None]) -> None:
    """Force DEBUG on so the handler emits its verbose stdout traces."""
    config_overrides(DEBUG=True)


@pytest.fixture
def unserializable_message() -> ToolInvokeMessage:
    """Build a valid message whose metadata cannot be encoded as JSON."""
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.TEXT,
        message=ToolInvokeMessage.TextMessage(text="tool output"),
        meta={"test_value": object()},
    )


class TestDifyWorkflowCallbackHandler:
    def test_on_tool_execution_single_output_success(
        self,
        handler: DifyWorkflowCallbackHandler,
        capsys: pytest.CaptureFixture[str],
        enable_debug: None,
    ) -> None:
        # Arrange
        tool_name = "test_tool"
        tool_inputs = {"a": 1}
        message = _text_message('{"key": "value"}')

        # Act
        results = list(
            handler.on_tool_execution(
                tool_name=tool_name,
                tool_inputs=tool_inputs,
                tool_outputs=[message],
            )
        )

        # Assert
        captured = capsys.readouterr()
        assert results == [message]
        assert captured.out == (
            get_colored_text("\n[on_tool_execution]\n", "blue")
            + get_colored_text("Tool: test_tool\n", "blue")
            + get_colored_text(f"Outputs: {message.model_dump_json()[:1000]}\n", "blue")
            + "\n"
        )

    def test_on_tool_execution_multiple_outputs(
        self,
        handler: DifyWorkflowCallbackHandler,
        capsys: pytest.CaptureFixture[str],
        enable_debug: None,
    ) -> None:
        # Arrange
        tool_name = "multi_tool"
        outputs = [
            _text_message('{"id": 1}'),
            _text_message('{"id": 2}'),
        ]

        # Act
        results = list(
            handler.on_tool_execution(
                tool_name=tool_name,
                tool_inputs={},
                tool_outputs=outputs,
            )
        )

        # Assert
        captured = capsys.readouterr()
        assert results == outputs
        assert captured.out.count("[on_tool_execution]") == len(outputs)
        for output in outputs:
            assert f"Outputs: {output.model_dump_json()[:1000]}\n" in captured.out

    def test_on_tool_execution_empty_iterable(
        self,
        handler: DifyWorkflowCallbackHandler,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        # Arrange
        tool_name = "empty_tool"

        # Act
        results = list(
            handler.on_tool_execution(
                tool_name=tool_name,
                tool_inputs={},
                tool_outputs=[],
            )
        )

        # Assert
        assert results == []
        assert capsys.readouterr().out == ""

    def test_on_tool_execution_skips_print_when_debug_disabled(
        self,
        handler: DifyWorkflowCallbackHandler,
        capsys: pytest.CaptureFixture[str],
        config_overrides: Callable[..., None],
        unserializable_message: ToolInvokeMessage,
    ) -> None:
        """When DEBUG is off, yield even a non-JSON-serializable message without logging."""
        config_overrides(DEBUG=False)

        # Act
        results = list(
            handler.on_tool_execution(
                tool_name="quiet_tool",
                tool_inputs={},
                tool_outputs=[unserializable_message],
            )
        )

        # Assert
        assert len(results) == 1
        assert results[0] is unserializable_message
        assert capsys.readouterr().out == ""

    @pytest.mark.parametrize(
        ("invalid_outputs", "expected_exception"),
        [
            (None, TypeError),
            (123, TypeError),
            ("not_iterable", AttributeError),
        ],
    )
    def test_on_tool_execution_invalid_outputs_type(
        self,
        handler: DifyWorkflowCallbackHandler,
        invalid_outputs: Iterable[ToolInvokeMessage],
        expected_exception: type[BaseException],
        enable_debug: None,
    ) -> None:
        # Arrange
        tool_name = "invalid_tool"

        # Act & Assert
        with pytest.raises(expected_exception):
            list(
                handler.on_tool_execution(
                    tool_name=tool_name,
                    tool_inputs={},
                    tool_outputs=invalid_outputs,
                )
            )

    def test_on_tool_execution_long_json_truncation(
        self,
        handler: DifyWorkflowCallbackHandler,
        capsys: pytest.CaptureFixture[str],
        enable_debug: None,
    ) -> None:
        # Arrange
        tool_name = "long_json_tool"
        long_json = "x" * 1500
        message = _text_message(long_json)

        # Act
        results = list(
            handler.on_tool_execution(
                tool_name=tool_name,
                tool_inputs={},
                tool_outputs=[message],
            )
        )

        # Assert
        captured = capsys.readouterr()
        serialized = message.model_dump_json()
        assert len(serialized) > 1000
        assert results == [message]
        assert f"Outputs: {serialized[:1000]}\n" in captured.out
        assert serialized[:1001] not in captured.out

    def test_on_tool_execution_model_dump_json_exception(
        self,
        handler: DifyWorkflowCallbackHandler,
        capsys: pytest.CaptureFixture[str],
        enable_debug: None,
        unserializable_message: ToolInvokeMessage,
    ) -> None:
        stream = handler.on_tool_execution(
            tool_name="exception_tool",
            tool_inputs={},
            tool_outputs=[unserializable_message],
        )

        with pytest.raises(PydanticSerializationError, match="Unable to serialize unknown type"):
            next(stream)

        captured = capsys.readouterr()
        assert list(stream) == []
        assert "[on_tool_execution]" in captured.out
        assert "Tool: exception_tool\n" in captured.out
        assert "Outputs:" not in captured.out
