import json
from collections.abc import Generator, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TypedDict, Unpack, override
from unittest.mock import MagicMock

import pytest
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import TraceCorrelation, TraceEvent
from pytest_mock import MockerFixture
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from core.agent.cot_agent_runner import CotAgentRequestMetadata, CotAgentRunner
from core.agent.entities import AgentEntity, AgentScratchpadUnit
from core.agent.errors import AgentMaxIterationError
from core.app.app_config.easy_ui_based_app.model_config.converter import CompletionParameters
from core.app.apps.agent_chat.app_config_manager import AgentChatAppConfig
from core.app.apps.base_app_queue_manager import AppQueueManager
from core.app.entities.app_invoke_entities import (
    AgentChatAppGenerateEntity,
    CreditUsageCreatedBy,
    InvokeFrom,
    ModelConfigWithCredentialsEntity,
)
from core.app.entities.queue_entities import QueueMessageFileEvent
from core.callback_handler.agent_tool_callback_handler import DifyAgentCallbackHandler
from core.credit_usage import CreditUsageAppType
from core.model_manager import ModelInstance
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolEntity,
    ToolIdentity,
    ToolInvokeMessage,
    ToolParameter,
    ToolProviderType,
)
from graphon.model_runtime.callbacks.base_callback import Callback
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMUsage
from graphon.model_runtime.entities.message_entities import PromptMessage, PromptMessageTool
from graphon.model_runtime.model_providers.base.large_language_model import LLMResultAccumulator
from libs.datetime_utils import naive_utc_now
from models.enums import ConversationFromSource, MessageStatus
from models.model import AppMode, Conversation, Message


def _make_conversation(*, conversation_id: str = "conv1") -> Conversation:
    return Conversation(
        id=conversation_id,
        app_id="app",
        mode=AppMode.AGENT_CHAT,
        name="Agent Conversation",
        _inputs={},
        from_source=ConversationFromSource.API,
    )


def _make_message(*, message_id: str = "msg-id", conversation_id: str = "conv1") -> Message:
    message = Message(
        id=message_id,
        app_id="app",
        conversation_id=conversation_id,
        _inputs={},
        query="query",
        message={},
        answer="",
        status=MessageStatus.NORMAL,
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.API,
    )
    message.created_at = naive_utc_now()
    return message


class _Recorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


def _trace_scope() -> TraceScope:
    return TraceScope(
        emitter=_Recorder(),
        tenant_id="tenant",
        app_id="app",
        user_id="user",
        correlation=TraceCorrelation(
            external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
        ),
    )


class _DummyRunnerInitKwargs(TypedDict):
    tenant_id: str
    application_generate_entity: AgentChatAppGenerateEntity
    conversation: Conversation
    app_config: AgentChatAppConfig
    model_config: ModelConfigWithCredentialsEntity
    config: AgentEntity
    queue_manager: AppQueueManager
    message: Message
    user_id: str
    model_instance: ModelInstance


class DummyRunner(CotAgentRunner):
    """Concrete implementation for testing abstract methods."""

    session: Session

    def __init__(self, **kwargs: Unpack[_DummyRunnerInitKwargs]) -> None:
        # Completely bypass BaseAgentRunner __init__ to avoid DB/session usage
        for k, v in kwargs.items():
            setattr(self, k, v)
        # Minimal required defaults
        self.history_prompt_messages = list[PromptMessage]()
        self.memory = None

    def _organize_prompt_messages(self) -> list[PromptMessage]:
        return list[PromptMessage]()


@pytest.fixture
def runner(mocker: MockerFixture, sqlite_engine: Engine) -> Iterator[DummyRunner]:
    # Prevent BaseAgentRunner __init__ from hitting database
    mocker.patch(
        "core.agent.base_agent_runner.BaseAgentRunner.organize_agent_history",
        return_value=[],
    )
    # Prepare required constructor dependencies for BaseAgentRunner
    application_generate_entity = MagicMock()
    application_generate_entity.model_conf = MagicMock()
    application_generate_entity.model_conf.stop = list[str]()
    application_generate_entity.model_conf.provider = "openai"
    application_generate_entity.model_conf.parameters = CompletionParameters()
    application_generate_entity.trace_scope = None
    application_generate_entity.invoke_from = "test"

    app_config = MagicMock()
    app_config.app_id = "app"
    app_config.agent = MagicMock()
    app_config.agent.max_iteration = 1
    app_config.prompt_template.simple_prompt_template = "Hello {{name}}"

    model_instance = MagicMock()
    model_instance.model = "test-model"
    model_instance.model_name = "test-model"
    model_instance.invoke_llm.return_value = list[LLMResultChunk]()

    model_config = MagicMock()
    model_config.model = "test-model"

    queue_manager = MagicMock()
    message = _make_message()

    runner = DummyRunner(
        tenant_id="tenant",
        application_generate_entity=application_generate_entity,
        conversation=_make_conversation(),
        app_config=app_config,
        model_config=model_config,
        config=MagicMock(),
        queue_manager=queue_manager,
        message=message,
        user_id="user",
        model_instance=model_instance,
    )

    # Patch internal methods to isolate behavior
    mocker.patch.object(runner, "_repack_app_generate_entity")
    mocker.patch.object(runner, "_init_prompt_tools", return_value=({}, []))
    mocker.patch.object(runner, "recalc_llm_max_tokens")
    mocker.patch.object(runner, "create_agent_thought", return_value="thought-id")
    mocker.patch.object(runner, "save_agent_thought")
    mocker.patch.object(runner, "update_prompt_message_tool")
    runner.agent_callback = DifyAgentCallbackHandler()
    runner.memory = None
    runner.history_prompt_messages = []
    runner.session = Session(sqlite_engine)

    try:
        yield runner
    finally:
        runner.session.close()


class TestFillInputs:
    @pytest.mark.parametrize(
        ("instruction", "inputs", "expected"),
        [
            ("Hello {{name}}", {"name": "John"}, "Hello John"),
            ("No placeholders", {"name": "John"}, "No placeholders"),
            ("{{a}}{{b}}", {"a": 1, "b": 2}, "12"),
            ("{{x}}", {"x": None}, "None"),
            ("", {"x": "y"}, ""),
        ],
    )
    def test_fill_in_inputs(
        self, runner: DummyRunner, instruction: str, inputs: Mapping[str, str | int | None], expected: str
    ) -> None:
        result = runner._fill_in_inputs_from_external_data_tools(instruction, inputs)
        assert result == expected


class TestConvertDictToAction:
    def test_convert_valid_dict(self, runner: DummyRunner) -> None:
        action_dict = {"action": "test", "action_input": {"a": 1}}
        action = runner._convert_dict_to_action(action_dict)
        assert action.action_name == "test"
        assert action.action_input == {"a": 1}


class TestFormatAssistantMessage:
    def test_format_assistant_message_multiple_scratchpads(self, runner: DummyRunner) -> None:
        sp1 = AgentScratchpadUnit(
            agent_response="resp1",
            thought="thought1",
            action_str="action1",
            action=AgentScratchpadUnit.Action(action_name="tool", action_input={}),
            observation="obs1",
        )
        sp2 = AgentScratchpadUnit(
            agent_response="final",
            thought="",
            action_str="",
            action=AgentScratchpadUnit.Action(action_name="Final Answer", action_input="done"),
            observation=None,
        )
        result = runner._format_assistant_message([sp1, sp2])
        assert "Final Answer:" in result

    def test_format_with_final(self, runner: DummyRunner) -> None:
        scratchpad = AgentScratchpadUnit(
            agent_response="Done",
            thought="",
            action_str="",
            action=None,
            observation=None,
        )
        # Simulate final state via action name
        scratchpad.action = AgentScratchpadUnit.Action(action_name="Final Answer", action_input="Done")
        result = runner._format_assistant_message([scratchpad])
        assert "Final Answer" in result

    def test_format_with_action_and_observation(self, runner: DummyRunner) -> None:
        scratchpad = AgentScratchpadUnit(
            agent_response="resp",
            thought="thinking",
            action_str="action",
            action=None,
            observation="obs",
        )
        # Non-final state: provide a non-final action
        scratchpad.action = AgentScratchpadUnit.Action(action_name="tool", action_input={})
        result = runner._format_assistant_message([scratchpad])
        assert "Thought:" in result
        assert "Action:" in result
        assert "Observation:" in result


class TestHandleInvokeAction:
    def test_handle_invoke_action_tool_not_present(self, runner: DummyRunner) -> None:
        action = AgentScratchpadUnit.Action(action_name="missing", action_input={})
        response, meta = runner._handle_invoke_action(runner.session, action, {}, [], trace_scope=None)
        assert "there is not a tool named" in response

    def test_tool_with_json_string_args(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        action = AgentScratchpadUnit.Action(action_name="tool", action_input=json.dumps({"a": 1}))
        tool_instance = MagicMock()
        tool_instances = {"tool": tool_instance}

        mocker.patch(
            "core.agent.cot_agent_runner.ToolEngine.agent_invoke",
            return_value=("result", [], MagicMock(to_dict=lambda: {})),
        )

        response, meta = runner._handle_invoke_action(runner.session, action, tool_instances, [], trace_scope=None)
        assert response == "result"


class TestOrganizeHistoricPromptMessages:
    def test_empty_history(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        mocker.patch(
            "core.agent.cot_agent_runner.AgentHistoryPromptTransform.get_prompt",
            return_value=[],
        )
        result = runner._organize_historic_prompt_messages([])
        assert result == []


class TestRun:
    def test_run_handles_empty_parser_output(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[],
        )

        results = list(runner.run(runner.session, message, "query", {}))
        assert results
        assert all(isinstance(result, LLMResultChunk) for result in results)

    def test_run_with_action_and_tool_invocation(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        action = AgentScratchpadUnit.Action(action_name="tool", action_input={})

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[action],
        )

        mocker.patch(
            "core.agent.cot_agent_runner.ToolEngine.agent_invoke",
            return_value=("ok", [], MagicMock(to_dict=lambda: {})),
        )

        with pytest.raises(AgentMaxIterationError):
            list(runner.run(runner.session, message, "query", {"tool": MagicMock()}))

    def test_run_respects_max_iteration_boundary(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        assert runner.app_config.agent is not None
        runner.app_config.agent.max_iteration = 1
        message = _make_message()
        message.id = "msg-id"

        action = AgentScratchpadUnit.Action(action_name="tool", action_input={})

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[action],
        )

        mocker.patch(
            "core.agent.cot_agent_runner.ToolEngine.agent_invoke",
            return_value=("ok", [], MagicMock(to_dict=lambda: {})),
        )

        with pytest.raises(AgentMaxIterationError):
            list(runner.run(runner.session, message, "query", {"tool": MagicMock()}))

    def test_run_basic_flow(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[],
        )

        results = list(runner.run(runner.session, message, "query", {"name": "John"}))
        assert results

    def test_run_max_iteration_error(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        assert runner.app_config.agent is not None
        runner.app_config.agent.max_iteration = 0
        message = _make_message()
        message.id = "msg-id"

        action = AgentScratchpadUnit.Action(action_name="tool", action_input={})

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[action],
        )

        with pytest.raises(AgentMaxIterationError):
            list(runner.run(runner.session, message, "query", {}))

    def test_run_increase_usage_aggregation(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"
        assert runner.app_config.agent is not None
        runner.app_config.agent.max_iteration = 2

        usage_1 = LLMUsage.empty_usage()
        usage_1.prompt_tokens = 1
        usage_1.completion_tokens = 1
        usage_1.total_tokens = 2
        usage_1.prompt_price = Decimal(1)
        usage_1.completion_price = Decimal(1)
        usage_1.total_price = Decimal(2)

        usage_2 = LLMUsage.empty_usage()
        usage_2.prompt_tokens = 1
        usage_2.completion_tokens = 1
        usage_2.total_tokens = 2
        usage_2.prompt_price = Decimal(1)
        usage_2.completion_price = Decimal(1)
        usage_2.total_price = Decimal(2)

        action = AgentScratchpadUnit.Action(action_name="tool", action_input={})

        handle_output = mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            side_effect=[
                [action],
                [],
            ],
        )

        def _handle_side_effect(
            chunks: Iterable[LLMResultChunk],
            usage_dict: dict[str, LLMUsage | None],
            *,
            result: LLMResultAccumulator | None,
        ) -> list[AgentScratchpadUnit.Action]:
            call_index = handle_output.call_count
            usage_dict["usage"] = usage_1 if call_index == 1 else usage_2
            return [action] if call_index == 1 else []

        handle_output.side_effect = _handle_side_effect
        mocker.patch.object(runner.model_instance, "invoke_llm", return_value=[])
        mocker.patch(
            "core.agent.cot_agent_runner.ToolEngine.agent_invoke",
            return_value=("ok", [], MagicMock(to_dict=lambda: {})),
        )

        prompt_tool = PromptMessageTool(name="tool", description="A test tool", parameters={})
        mocker.patch.object(runner, "_init_prompt_tools", return_value=({"tool": MagicMock()}, [prompt_tool]))

        results = list(runner.run(runner.session, message, "query", {}))
        final_usage = results[-1].delta.usage
        assert final_usage is not None
        assert final_usage.prompt_tokens == 2
        assert final_usage.completion_tokens == 2
        assert final_usage.total_tokens == 4
        assert final_usage.prompt_price == 2
        assert final_usage.completion_price == 2
        assert final_usage.total_price == 4

    def test_run_when_no_action_branch(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        events: list[str] = []
        session = runner.session
        conversation = _make_conversation()
        message = _make_message(conversation_id=conversation.id)
        session.add_all([conversation, message])
        session.commit()

        def record_commit(_session: Session) -> None:
            events.append("commit")

        def record_detach(_session: Session, instance: object) -> None:
            if instance is message:
                events.append("close")

        event.listen(session, "after_commit", record_commit)
        event.listen(session, "persistent_to_detached", record_detach)

        def provider_chunks() -> Generator[str]:
            events.append("first-chunk")
            yield "chunk"

        received_request_metadata: object | None = None

        def invoke_llm(
            prompt_messages: Sequence[PromptMessage],
            model_parameters: Mapping[str, object] | None = None,
            tools: Sequence[PromptMessageTool] | None = None,
            stop: Sequence[str] | None = None,
            stream: bool = True,
            callbacks: list[Callback] | None = None,
            request_metadata: Mapping[str, object] | None = None,
        ) -> Generator[str]:
            nonlocal received_request_metadata
            received_request_metadata = request_metadata
            return provider_chunks()

        mocker.patch.object(runner.model_instance, "invoke_llm", side_effect=invoke_llm)
        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            side_effect=lambda chunks, _usage, **_kwargs: list(chunks),
        )

        results = list(runner.run(session, message, "query", {}))
        assert events == ["commit", "close", "first-chunk"]
        expected_request_metadata: CotAgentRequestMetadata = {
            "app_id": "app",
            "app_type": CreditUsageAppType.AGENT,
            "created_by": CreditUsageCreatedBy.APP,
        }
        assert received_request_metadata == expected_request_metadata
        assert results[-1].delta.message.content == ""

    def test_run_usage_missing_key_branch(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[],
        )

        mocker.patch.object(runner.model_instance, "invoke_llm", return_value=[])

        list(runner.run(runner.session, message, "query", {}))

    def test_run_prompt_tool_update_branch(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"
        trace_scope = _trace_scope()
        runner.application_generate_entity.trace_scope = trace_scope

        action = AgentScratchpadUnit.Action(action_name="tool", action_input={})

        # First iteration → action
        # Second iteration → no action (empty list)
        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            side_effect=[[action], []],
        )

        agent_invoke = mocker.patch(
            "core.agent.cot_agent_runner.ToolEngine.agent_invoke",
            return_value=("ok", [], MagicMock(to_dict=lambda: {})),
        )

        assert runner.app_config.agent is not None
        runner.app_config.agent.max_iteration = 5

        prompt_tool = PromptMessageTool(name="tool", description="A test tool", parameters={})
        mocker.patch.object(runner, "_init_prompt_tools", return_value=({"tool": MagicMock()}, [prompt_tool]))
        update_prompt_message_tool = mocker.patch.object(runner, "update_prompt_message_tool")

        list(runner.run(runner.session, message, "query", {}))

        update_prompt_message_tool.assert_called_once()
        assert agent_invoke.call_args.kwargs["trace_scope"] is trace_scope

    def test_historic_with_assistant_and_tool_calls(self, runner: DummyRunner) -> None:
        from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, ToolPromptMessage

        assistant = AssistantPromptMessage(content="thinking")
        assistant.tool_calls = [MagicMock(function=MagicMock(name="tool", arguments='{"a":1}'))]

        tool_msg = ToolPromptMessage(content="obs", tool_call_id="1")

        runner.history_prompt_messages = [assistant, tool_msg]

        result = runner._organize_historic_prompt_messages([])
        assert isinstance(result, list)

    def test_historic_final_flush_branch(self, runner: DummyRunner) -> None:
        from graphon.model_runtime.entities.message_entities import AssistantPromptMessage

        assistant = AssistantPromptMessage(content="final")
        runner.history_prompt_messages = [assistant]

        result = runner._organize_historic_prompt_messages([])
        assert isinstance(result, list)


class TestInitReactState:
    def test_init_react_state_resets_state(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        mocker.patch.object(runner, "_organize_historic_prompt_messages", return_value=["historic"])
        runner._agent_scratchpad = [AgentScratchpadUnit(thought="old")]
        runner._query = "old"

        runner._init_react_state("new-query")

        assert runner._query == "new-query"
        assert runner._agent_scratchpad == []
        assert runner._historic_prompt_messages == ["historic"]


class TestHandleInvokeActionExtended:
    def test_tool_with_invalid_json_string_args(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        action = AgentScratchpadUnit.Action(action_name="tool", action_input="not-json")
        tool_instance = MagicMock()
        tool_instances = {"tool": tool_instance}

        mocker.patch(
            "core.agent.cot_agent_runner.ToolEngine.agent_invoke",
            return_value=("ok", ["file1"], MagicMock(to_dict=lambda: {"k": "v"})),
        )

        published_events: list[object] = []

        def capture_published_event(event: object, _publish_from: object) -> None:
            published_events.append(event)

        mocker.patch.object(runner.queue_manager, "publish", side_effect=capture_published_event)

        message_file_ids = []
        response, meta = runner._handle_invoke_action(
            runner.session,
            action,
            tool_instances,
            message_file_ids,
            trace_scope=None,
        )

        assert response == "ok"
        assert message_file_ids == ["file1"]
        assert published_events == [QueueMessageFileEvent(message_file_id="file1")]


class _StubRuntimeTool(Tool):
    invocations: list[dict[str, object]]

    def __init__(self, entity: ToolEntity, runtime: ToolRuntime) -> None:
        super().__init__(entity=entity, runtime=runtime)
        self.invocations = []

    def tool_provider_type(self) -> ToolProviderType:
        return ToolProviderType.BUILT_IN

    @override
    def _invoke(
        self,
        session: Session,
        user_id: str,
        tool_parameters: Mapping[str, object],
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]:
        del session, user_id, conversation_id, app_id, message_id
        self.invocations.append(dict(tool_parameters))
        yield self.create_text_message("ok")


def _make_stub_tool(name: str, param_names: Sequence[str]) -> _StubRuntimeTool:
    parameters = [
        ToolParameter.get_simple_instance(
            name=param_name,
            llm_description=param_name,
            typ=ToolParameter.ToolParameterType.STRING,
            required=False,
        )
        for param_name in param_names
    ]
    entity = ToolEntity(
        identity=ToolIdentity(author="author", name=name, label=I18nObject(en_US=name), provider="provider"),
        parameters=parameters,
    )
    runtime = ToolRuntime(tenant_id="tenant", invoke_from=InvokeFrom.DEBUGGER)
    return _StubRuntimeTool(entity=entity, runtime=runtime)


class TestHandleInvokeActionMalformedArguments:
    @pytest.mark.parametrize("param_names", [(), ("a", "b")])
    @pytest.mark.parametrize(
        "raw_input",
        [
            "[1, 2]",
            "null",
            "123",
            "true",
            "{bad",
            "plain text",
            "[" * 2000,
        ],
    )
    def test_returns_error_observation_for_non_object_or_malformed_string(
        self,
        runner: DummyRunner,
        param_names: tuple[str, ...],
        raw_input: str,
    ) -> None:
        runner.application_generate_entity.invoke_from = InvokeFrom.DEBUGGER
        tool = _make_stub_tool("target_tool", param_names)
        action = AgentScratchpadUnit.Action(action_name="target_tool", action_input=raw_input)

        response, meta = runner._handle_invoke_action(
            runner.session,
            action,
            {"target_tool": tool},
            [],
            trace_scope=None,
        )

        assert "tool_parameters should be a dict" in response
        assert meta.error == response
        assert tool.invocations == []

    @pytest.mark.parametrize(
        ("raw_input", "expected_value"),
        [
            ("hello", "hello"),
            ("2026", "2026"),
            ("true", "true"),
            ("[1, 2]", "[1, 2]"),
            ('{"query": "hi"}', "hi"),
        ],
    )
    def test_single_llm_parameter_tool_preserves_string_and_dict_inputs(
        self,
        runner: DummyRunner,
        sqlite_engine: Engine,
        monkeypatch: pytest.MonkeyPatch,
        raw_input: str,
        expected_value: str,
    ) -> None:
        @dataclass(eq=False, repr=False)
        class _DatabaseBinding:
            engine: Engine

        monkeypatch.setattr("core.tools.tool_engine.db", _DatabaseBinding(sqlite_engine))
        runner.application_generate_entity.invoke_from = InvokeFrom.DEBUGGER
        tool = _make_stub_tool("search", ("query",))
        action = AgentScratchpadUnit.Action(action_name="search", action_input=raw_input)

        response, meta = runner._handle_invoke_action(
            runner.session,
            action,
            {"search": tool},
            [],
            trace_scope=None,
        )

        assert response == "ok"
        assert meta.error is None
        assert tool.invocations == [{"query": expected_value}]

    def test_run_recovers_after_non_object_action_input(
        self,
        runner: DummyRunner,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        assert runner.app_config.agent is not None
        runner.app_config.agent.max_iteration = 2
        runner.application_generate_entity.invoke_from = InvokeFrom.DEBUGGER

        tool = _make_stub_tool("multi_tool", ("a", "b"))
        prompt_tool = PromptMessageTool(name="multi_tool", description="Two-arg tool", parameters={})
        monkeypatch.setattr(runner, "_init_prompt_tools", lambda: ({"multi_tool": tool}, [prompt_tool]))

        rounds = iter(
            [
                [AgentScratchpadUnit.Action(action_name="multi_tool", action_input="[1, 2]")],
                [AgentScratchpadUnit.Action(action_name="Final Answer", action_input="recovered")],
            ]
        )

        def fake_handle_react_stream_output(
            chunks: Iterable[LLMResultChunk],
            usage_dict: dict[str, LLMUsage | None],
            *,
            result: LLMResultAccumulator | None = None,
        ) -> list[AgentScratchpadUnit.Action]:
            del chunks, usage_dict, result
            return next(rounds)

        monkeypatch.setattr(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            fake_handle_react_stream_output,
        )

        message = _make_message()
        results = list(runner.run(runner.session, message, "query", {}))

        assert tool.invocations == []
        assert len(runner._current_thoughts) == 2
        observation_content = runner._current_thoughts[1].content
        assert isinstance(observation_content, str)
        assert "Observation: tool_parameters should be a dict" in observation_content
        assert results[-1].delta.message.content == "recovered"


class TestFillInputsEdgeCases:
    def test_fill_inputs_with_empty_inputs(self, runner: DummyRunner) -> None:
        result = runner._fill_in_inputs_from_external_data_tools("Hello {{x}}", {})
        assert result == "Hello {{x}}"

    def test_fill_inputs_with_exception_in_replace(self, runner: DummyRunner) -> None:
        class BadValue:
            def __str__(self) -> str:
                raise Exception("fail")

        # Should silently continue on exception
        result = runner._fill_in_inputs_from_external_data_tools("Hello {{x}}", {"x": BadValue()})
        assert result == "Hello {{x}}"


class TestOrganizeHistoricPromptMessagesExtended:
    def test_user_message_flushes_scratchpad(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        from graphon.model_runtime.entities.message_entities import UserPromptMessage

        user_message = UserPromptMessage(content="Hi")

        runner.history_prompt_messages = [user_message]

        mock_transform = mocker.patch(
            "core.agent.cot_agent_runner.AgentHistoryPromptTransform",
        )
        mock_transform.return_value.get_prompt.return_value = ["final"]

        result = runner._organize_historic_prompt_messages([])
        assert result == ["final"]

    def test_tool_message_without_scratchpad_raises(self, runner: DummyRunner) -> None:
        from graphon.model_runtime.entities.message_entities import ToolPromptMessage

        runner.history_prompt_messages = [ToolPromptMessage(content="obs", tool_call_id="1")]

        with pytest.raises(NotImplementedError):
            runner._organize_historic_prompt_messages([])

    def test_agent_history_transform_invocation(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        mock_transform = MagicMock()
        mock_transform.get_prompt.return_value = list[PromptMessage]()

        mocker.patch(
            "core.agent.cot_agent_runner.AgentHistoryPromptTransform",
            return_value=mock_transform,
        )

        runner.history_prompt_messages = []
        result = runner._organize_historic_prompt_messages([])
        assert result == []


class TestRunAdditionalBranches:
    def test_run_with_no_action_final_answer_empty(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=["thinking"],
        )

        results = list(runner.run(runner.session, message, "query", {}))
        assert any(hasattr(r, "delta") for r in results)

    def test_run_with_final_answer_action_string(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        action = AgentScratchpadUnit.Action(action_name="Final Answer", action_input="done")

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[action],
        )

        results = list(runner.run(runner.session, message, "query", {}))
        assert results[-1].delta.message.content == "done"

    def test_run_with_final_answer_action_dict(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        action = AgentScratchpadUnit.Action(action_name="Final Answer", action_input={"a": 1})

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[action],
        )

        results = list(runner.run(runner.session, message, "query", {}))
        assert json.loads(results[-1].delta.message.content) == {"a": 1}

    def test_run_with_string_final_answer(self, runner: DummyRunner, mocker: MockerFixture) -> None:
        message = _make_message()
        message.id = "msg-id"

        # Remove invalid branch: Pydantic enforces str|dict for action_input
        action = AgentScratchpadUnit.Action(action_name="Final Answer", action_input="12345")

        mocker.patch(
            "core.agent.cot_agent_runner.CotAgentOutputParser.handle_react_stream_output",
            return_value=[action],
        )

        results = list(runner.run(runner.session, message, "query", {}))
        assert results[-1].delta.message.content == "12345"
