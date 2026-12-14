import json
from collections.abc import Generator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

import pytest
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import TraceCorrelation, TraceEvent
from pytest_mock import MockerFixture
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from core.agent.cot_chat_agent_runner import CotChatAgentRunner
from core.agent.entities import AgentEntity
from core.agent.errors import AgentMaxIterationError
from core.agent.fc_agent_runner import FunctionCallAgentRunner
from core.app.app_config.entities import DatasetRetrieveConfigEntity
from core.app.apps.agent_chat.app_config_manager import AgentChatAppConfig
from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import AgentChatAppGenerateEntity, CreditUsageCreatedBy
from core.app.entities.queue_entities import QueueMessageFileEvent
from core.credit_usage import CreditUsageAppType
from core.model_manager import ModelInstance
from core.prompt.utils.prompt_message_util import PromptMessageUtil
from core.tools.entities.tool_entities import ToolInvokeMeta
from core.tools.tool_engine import ToolEngine
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    PromptMessageContentType,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)
from libs.datetime_utils import naive_utc_now
from models.enums import ConversationFromSource, CreatorUserRole, MessageStatus
from models.model import AppMode, Conversation, Message, StorageType, UploadFile
from services.workflow_run_agg import WorkflowRunAgg
from tests.tool_fixtures import make_runtime_tool

# ==============================
# Dummy Helper Classes
# ==============================


def build_usage(pt=1, ct=1, tt=2) -> LLMUsage:
    usage = LLMUsage.empty_usage()
    usage.prompt_tokens = pt
    usage.completion_tokens = ct
    usage.total_tokens = tt
    usage.prompt_price = 0
    usage.completion_price = 0
    usage.total_price = 0
    return usage


def _make_conversation(*, conversation_id: str = "conv1") -> Conversation:
    return Conversation(
        id=conversation_id,
        app_id="app",
        mode=AppMode.AGENT_CHAT,
        name="Agent Conversation",
        _inputs={},
        from_source=ConversationFromSource.API,
    )


def _make_message(*, message_id: str = "m1", conversation_id: str = "conv1") -> Message:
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


class DummyMessage:
    def __init__(self, content: str | None = None, tool_calls: list[Any] | None = None):
        self.content: str | None = content
        self.tool_calls: list[Any] = tool_calls or []


@dataclass(eq=False, repr=False)
class DummyDelta:
    message: DummyMessage | None = None
    usage: LLMUsage | None = None


class DummyChunk:
    def __init__(self, message: DummyMessage | None = None, usage: LLMUsage | None = None):
        self.delta: DummyDelta = DummyDelta(message=message, usage=usage)


class DummyResult:
    def __init__(
        self,
        message: DummyMessage | None = None,
        usage: LLMUsage | None = None,
        prompt_messages: list[DummyMessage] | None = None,
    ):
        self.message: DummyMessage | None = message
        self.usage: LLMUsage | None = usage
        self.prompt_messages: list[DummyMessage] = prompt_messages or []
        self.system_fingerprint: str = ""


# ==============================
# Fixtures
# ==============================


@pytest.fixture
def real_runner(
    sqlite_session: Session,
    agent_records: tuple[Conversation, Message],
    agent_generate_entity: AgentChatAppGenerateEntity,
    agent_queue_manager: MessageBasedAppQueueManager,
) -> FunctionCallAgentRunner:
    """Construct the production runner, including its history, callbacks and schema lookup."""
    conversation, message = agent_records
    app_config = agent_generate_entity.app_config
    assert isinstance(app_config, AgentChatAppConfig)
    assert app_config.agent is not None
    app_config.agent.strategy = AgentEntity.Strategy.FUNCTION_CALLING
    return FunctionCallAgentRunner(
        execution_driver=WorkflowRunAgg.run,
        session=sqlite_session,
        tenant_id=app_config.tenant_id,
        application_generate_entity=agent_generate_entity,
        conversation=conversation,
        app_config=app_config,
        model_config=agent_generate_entity.model_conf,
        config=app_config.agent,
        queue_manager=agent_queue_manager,
        message=message,
        user_id=agent_generate_entity.user_id,
        model_instance=ModelInstance(
            provider_model_bundle=agent_generate_entity.model_conf.provider_model_bundle,
            model=agent_generate_entity.model_conf.model,
        ),
    )


def _tool_call(call_id: str, name: str, arguments: str) -> AssistantPromptMessage.ToolCall:
    return AssistantPromptMessage.ToolCall(
        id=call_id,
        type="function",
        function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=name, arguments=arguments),
    )


@pytest.fixture
def runner(mocker: MockerFixture, sqlite_engine: Engine) -> Iterator[FunctionCallAgentRunner]:
    # Completely bypass BaseAgentRunner __init__ to avoid DB / Flask context
    mocker.patch(
        "core.agent.base_agent_runner.BaseAgentRunner.__init__",
        return_value=None,
    )

    # Patch streaming chunk models to avoid validation on dummy message objects
    mocker.patch("core.agent.fc_agent_runner.LLMResultChunk", MagicMock)
    mocker.patch("core.agent.fc_agent_runner.LLMResultChunkDelta", MagicMock)

    app_config = MagicMock()
    app_config.app_id = "app"
    app_config.agent = MagicMock(max_iteration=2)
    app_config.prompt_template = MagicMock(simple_prompt_template="system")

    application_generate_entity = MagicMock()
    application_generate_entity.model_conf = MagicMock(parameters={}, stop=None)
    application_generate_entity.trace_scope = None
    application_generate_entity.invoke_from = "test"
    application_generate_entity.app_config = MagicMock(app_id="app")
    application_generate_entity.file_upload_config = None

    queue_manager = MagicMock()
    model_instance = MagicMock()
    model_instance.model = "test-model"
    model_instance.model_name = "test-model"

    message = _make_message(message_id="msg1")
    conversation = _make_conversation()

    runner = FunctionCallAgentRunner(
        execution_driver=WorkflowRunAgg.run,
        tenant_id="tenant",
        application_generate_entity=application_generate_entity,
        conversation=conversation,
        app_config=app_config,
        model_config=MagicMock(),
        config=MagicMock(),
        queue_manager=queue_manager,
        message=message,
        user_id="user",
        model_instance=model_instance,
    )

    # Manually inject required attributes normally set by BaseAgentRunner
    runner.tenant_id = "tenant"
    runner.application_generate_entity = application_generate_entity
    runner.conversation = conversation
    runner.app_config = app_config
    runner.model_config = MagicMock()
    runner.config = MagicMock()
    runner.queue_manager = queue_manager
    runner.message = message
    runner.user_id = "user"
    runner.model_instance = model_instance

    runner.stream_tool_call = False
    runner.memory = None
    runner.history_prompt_messages = []
    runner._current_thoughts = []
    runner.files = []
    runner.vision_enabled = False
    runner.agent_callback = MagicMock()
    runner.session = Session(sqlite_engine)

    runner._init_prompt_tools = MagicMock(return_value=({}, []))
    runner.create_agent_thought = MagicMock(return_value="thought1")
    runner.save_agent_thought = MagicMock()
    runner.recalc_llm_max_tokens = MagicMock()
    runner.update_prompt_message_tool = MagicMock()

    try:
        yield runner
    finally:
        runner.session.close()


# ==============================
# Tool Call Checks
# ==============================


class TestToolCallChecks:
    @pytest.mark.parametrize("has_tools", [False, True])
    def test_check_tool_calls(self, real_runner: FunctionCallAgentRunner, has_tools: bool) -> None:
        chunk = LLMResultChunk(
            model="m",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(tool_calls=[_tool_call("1", "tool", "{}")] if has_tools else [])
            ),
        )
        assert real_runner.check_tool_calls(chunk) is has_tools

    @pytest.mark.parametrize("has_tools", [False, True])
    def test_check_blocking_tool_calls(self, real_runner: FunctionCallAgentRunner, has_tools: bool) -> None:
        result = LLMResult(
            model="m",
            prompt_messages=[],
            usage=LLMUsage.empty_usage(),
            message=AssistantPromptMessage(tool_calls=[_tool_call("1", "tool", "{}")] if has_tools else []),
        )
        assert real_runner.check_blocking_tool_calls(result) is has_tools


# ==============================
# Extract Tool Calls
# ==============================


class TestExtractToolCalls:
    def test_extract_tool_calls_with_valid_json(self, real_runner: FunctionCallAgentRunner) -> None:
        chunk = LLMResultChunk(
            model="m",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(tool_calls=[_tool_call("1", "tool", json.dumps({"a": 1}))])
            ),
        )
        calls = real_runner.extract_tool_calls(chunk)

        assert calls == [("1", "tool", {"a": 1})]

    def test_extract_tool_calls_empty_arguments(self, real_runner: FunctionCallAgentRunner) -> None:
        chunk = LLMResultChunk(
            model="m",
            delta=LLMResultChunkDelta(
                index=0, message=AssistantPromptMessage(tool_calls=[_tool_call("1", "tool", "")])
            ),
        )
        calls = real_runner.extract_tool_calls(chunk)

        assert calls == [("1", "tool", {})]

    def test_extract_blocking_tool_calls(self, real_runner: FunctionCallAgentRunner) -> None:
        result = LLMResult(
            model="m",
            prompt_messages=[],
            usage=LLMUsage.empty_usage(),
            message=AssistantPromptMessage(tool_calls=[_tool_call("2", "block", json.dumps({"x": 2}))]),
        )
        calls = real_runner.extract_blocking_tool_calls(result)

        assert calls == [("2", "block", {"x": 2})]


# ==============================
# System Message Initialization
# ==============================


class TestInitSystemMessage:
    def test_init_system_message_empty_prompt_messages(self, runner: FunctionCallAgentRunner):
        result = runner._init_system_message("system", [])
        assert len(result) == 1

    def test_init_system_message_insert_at_start(self, real_runner: FunctionCallAgentRunner) -> None:
        query = UserPromptMessage(content="query")
        result = real_runner._init_system_message("system", [query])
        assert result == [SystemPromptMessage(content="system"), query]

    def test_init_system_message_no_template(self, runner: FunctionCallAgentRunner):
        result = runner._init_system_message("", [])
        assert result == []


# ==============================
# Organize User Query
# ==============================


class TestOrganizeUserQuery:
    def test_without_files(self, runner: FunctionCallAgentRunner):
        result = runner._organize_user_query("query", [])
        assert len(result) == 1

    def test_with_none_query(self, runner: FunctionCallAgentRunner):
        result = runner._organize_user_query(None, [])
        assert len(result) == 1

    def test_with_files_uses_image_detail_config(self, runner: FunctionCallAgentRunner, mocker: MockerFixture):
        file_content = TextPromptMessageContent(data="file-content")
        mock_to_prompt = mocker.patch(
            "core.agent.fc_agent_runner.file_manager.to_prompt_message_content",
            return_value=file_content,
        )

        image_config = MagicMock(detail=ImagePromptMessageContent.DETAIL.HIGH)
        runner.application_generate_entity.file_upload_config = MagicMock(image_config=image_config)
        runner.files = ["file1"]

        result = runner._organize_user_query("query", [])

        assert len(result) == 1
        assert isinstance(result[0].content, list)
        mock_to_prompt.assert_called_once_with("file1", image_detail_config=ImagePromptMessageContent.DETAIL.HIGH)


# ==============================
# Clear User Prompt Images
# ==============================


class TestClearUserPromptImageMessages:
    def test_clear_text_and_image_content(self, real_runner: FunctionCallAgentRunner) -> None:
        text = TextPromptMessageContent(data="hello")
        image = ImagePromptMessageContent(format="url", mime_type="image/png", url="https://example.test/image.png")
        user_msg = UserPromptMessage(content=[text, image])

        result = real_runner._clear_user_prompt_image_messages([user_msg])
        assert result == [UserPromptMessage(content="hello\n[image]")]
        assert user_msg.content == [text, image]

    def test_clear_includes_file_placeholder(self, runner: FunctionCallAgentRunner):
        text = TextPromptMessageContent(data="hello")
        image = ImagePromptMessageContent(format="url", mime_type="image/png")
        document = DocumentPromptMessageContent(format="url", mime_type="application/pdf")

        user_msg = UserPromptMessage(content=[text, image, document])

        result = runner._clear_user_prompt_image_messages([user_msg])

        assert result[0].content == "hello\n[image]\n[file]"

    def test_keeps_knowledge_retrieval_image_message(self, runner: FunctionCallAgentRunner):
        text = TextPromptMessageContent(data="query")
        image = ImagePromptMessageContent(format="url", mime_type="image/png")
        user_msg = UserPromptMessage(name="knowledge_retrieval", content=[image, text])

        result = runner._clear_user_prompt_image_messages([user_msg])

        assert result[0].content == [image, text]


# ==============================
# Dataset Tool Image Content
# ==============================


class TestBuildDatasetToolImageContents:
    def test_returns_empty_when_vision_disabled(self, runner: FunctionCallAgentRunner):
        tool = MagicMock()
        tool.__class__.__name__ = "DatasetRetrieverTool"
        response = "![image](http://localhost:5001/files/890985e9-c2f1-484e-bc7b-62010a337e6d/file-preview)"

        assert runner._build_dataset_tool_image_contents(runner.session, response, tool) == []

    def test_builds_image_contents_from_dataset_tool_preview_links(
        self, runner: FunctionCallAgentRunner, mocker: MockerFixture
    ):
        from core.tools.utils.dataset_retriever_tool import DatasetRetrieverTool

        runner.vision_enabled = True
        image_content = ImagePromptMessageContent(format="url", mime_type="image/png")
        to_prompt_content = mocker.patch(
            "core.agent.fc_agent_runner.file_manager.to_prompt_message_content",
            return_value=image_content,
        )
        grant_access = mocker.patch("core.agent.fc_agent_runner.grant_upload_file_access")
        sign_preview = mocker.patch(
            "core.agent.fc_agent_runner.sign_upload_file_preview_url",
            return_value="http://localhost:5001/files/file-id/file-preview?sign=1",
        )
        build_reference = mocker.patch("core.agent.fc_agent_runner.build_file_reference", return_value="file-ref")

        upload_file = UploadFile(
            tenant_id="00000000-0000-0000-0000-000000000001",
            storage_type=StorageType.LOCAL,
            key="image_files/chart.png",
            name="chart.png",
            size=123,
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="00000000-0000-0000-0000-000000000002",
            created_at=datetime.now(UTC),
            used=True,
        )
        upload_file.id = "890985e9-c2f1-484e-bc7b-62010a337e6d"
        non_image_file = UploadFile(
            tenant_id=upload_file.tenant_id,
            storage_type=StorageType.LOCAL,
            key="files/report.pdf",
            name="report.pdf",
            size=10,
            extension="pdf",
            mime_type="application/pdf",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=upload_file.created_by,
            created_at=datetime.now(UTC),
            used=True,
        )
        non_image_file.id = "11111111-1111-1111-1111-111111111111"
        session = runner.session
        session.add_all([upload_file, non_image_file])
        session.commit()

        response = (
            "![image](http://localhost:5001/files/890985e9-c2f1-484e-bc7b-62010a337e6d/file-preview?sign=1)\n"
            "duplicate ![image](http://localhost:5001/files/890985e9-c2f1-484e-bc7b-62010a337e6d/file-preview)\n"
            "file ![file](http://localhost:5001/files/11111111-1111-1111-1111-111111111111/file-preview)"
        )

        from core.tools.__base.tool_runtime import ToolRuntime
        from core.tools.entities.common_entities import I18nObject
        from core.tools.entities.tool_entities import ToolDescription, ToolEntity, ToolIdentity
        from core.tools.utils.dataset_retriever.dataset_retriever_tool import DatasetRetrieverTool as RetrievalTool

        tool = DatasetRetrieverTool(
            entity=ToolEntity(
                identity=ToolIdentity(
                    provider="dataset", author="Dify", name="dataset", label=I18nObject(en_US="Dataset")
                ),
                parameters=[],
                description=ToolDescription(human=I18nObject(en_US="Retrieve dataset"), llm="Retrieve dataset"),
            ),
            runtime=ToolRuntime(tenant_id=upload_file.tenant_id),
            retrieval_tool=RetrievalTool(
                tenant_id=upload_file.tenant_id,
                dataset_id="dataset-id",
                return_resource=True,
                retriever_from="dev",
                retrieve_config=DatasetRetrieveConfigEntity(
                    retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE
                ),
                inputs={},
            ),
        )
        contents = runner._build_dataset_tool_image_contents(session, response, tool)

        assert contents == [image_content]
        assert contents[0].type == PromptMessageContentType.IMAGE
        grant_access.assert_called_once()
        assert list(grant_access.call_args.args[0]) == ["890985e9-c2f1-484e-bc7b-62010a337e6d"]
        sign_preview.assert_called_once_with(upload_file.id, upload_file.extension)
        build_reference.assert_called_once_with(record_id=str(upload_file.id))
        to_prompt_content.assert_called_once()


# ==============================
# Run Method Tests
# ==============================


class TestRunMethod:
    @pytest.mark.usefixtures("agent_runtime_app")
    def test_interrupted_duplicate_calls_replay_as_empty_text_for_saved_prompts_and_cot(
        self, real_runner: FunctionCallAgentRunner, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The iteration limit can stop a round between saving the model input and running the tools."""
        real_runner.config.max_iteration = 0
        calls = [_tool_call("first", "search", '{"q": 1}'), _tool_call("second", "search", '{"q": 2}')]
        reply = LLMResult(
            model="m",
            message=AssistantPromptMessage(content="thinking", tool_calls=calls),
            prompt_messages=[],
            usage=build_usage(),
        )
        monkeypatch.setattr(real_runner.model_instance, "invoke_llm", lambda **_kwargs: reply)
        with pytest.raises(AgentMaxIterationError):
            list(real_runner.run(sqlite_session, real_runner.message, "query"))

        (pending,) = real_runner.message.agent_thoughts_with_session(session=sqlite_session)
        records = pending.ordered_tool_calls
        assert records is not None
        assert [record["output"] for record in records] == [None, None]
        cot = CotChatAgentRunner(
            execution_driver=WorkflowRunAgg.run,
            session=sqlite_session,
            tenant_id=real_runner.tenant_id,
            application_generate_entity=real_runner.application_generate_entity,
            conversation=real_runner.conversation,
            app_config=real_runner.app_config,
            model_config=real_runner.model_config,
            config=real_runner.config,
            queue_manager=real_runner.queue_manager,
            message=_make_message(message_id="next", conversation_id=real_runner.message.conversation_id),
            user_id=real_runner.user_id,
            model_instance=real_runner.model_instance,
        )
        history = cot.history_prompt_messages
        assert history[2:] == [ToolPromptMessage(content="", name="search", tool_call_id=call.id) for call in calls]
        saved = PromptMessageUtil.prompt_messages_to_prompt_for_saving("chat", history)
        assert [prompt["text"] for prompt in saved if prompt["role"] == "tool"] == ["", ""]
        # CoT consumes the observations before dropping history when memory is disabled.
        assert cot._organize_historic_prompt_messages() == []
        assert pending.ordered_tool_calls == records

    @pytest.mark.usefixtures("agent_runtime_app")
    @pytest.mark.parametrize("stream", [False, True])
    @pytest.mark.parametrize("result", ["JS result", 0])
    def test_interleaved_calls_survive_persistence_and_history_replay(
        self,
        real_runner: FunctionCallAgentRunner,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        stream: bool,
        result: str | int,
    ) -> None:
        """A failed call and a later success keep their own inputs, results, metadata and IDs."""
        real_runner.stream_tool_call = stream
        message = real_runner.message
        inputs = [{"queries": ["Python", "中文"]}, ["value", 2], {"queries": ["JS"]}]
        names = ["search", "missing", "search"]
        ids = ["call-1", "call-2", "call-3"]
        calls = [
            _tool_call(call_id, name, json.dumps(args)) for call_id, name, args in zip(ids, names, inputs, strict=True)
        ]
        replies = iter(
            [AssistantPromptMessage(content="thinking", tool_calls=calls), AssistantPromptMessage(content="done")]
        )
        tool = make_runtime_tool(base_params=[], runtime_params=[])
        results = iter(
            [
                ("timeout", ToolInvokeMeta(time_cost=1.5, error="timeout", tool_config={})),
                (result, ToolInvokeMeta(time_cost=2.5, tool_config={})),
            ]
        )

        def chunks(message: AssistantPromptMessage) -> Generator[LLMResultChunk]:
            # Split repeated names across chunks to exercise the streaming accumulation path.
            if message.tool_calls:
                for index, call in enumerate(message.tool_calls):
                    delta = AssistantPromptMessage(content=message.content if index == 0 else "", tool_calls=[call])
                    yield LLMResultChunk(model="m", delta=LLMResultChunkDelta(index=index, message=delta))
            else:
                yield LLMResultChunk(
                    model="m", delta=LLMResultChunkDelta(index=0, message=message, usage=build_usage())
                )

        def invoke_model(**kwargs: object) -> Generator[LLMResultChunk] | LLMResult:
            assert kwargs["stream"] is stream
            reply = next(replies)
            if stream:
                return chunks(reply)
            return LLMResult(model="m", message=reply, prompt_messages=[], usage=build_usage())

        def invoke_tool(
            *, tool_parameters: dict[str, object], **_kwargs: object
        ) -> tuple[str | int, list[str], ToolInvokeMeta]:
            (pending,) = message.agent_thoughts_with_session(session=sqlite_session)
            records = pending.ordered_tool_calls
            assert records is not None
            assert [record["input"] for record in records] == inputs
            assert all(record["output"] is None for record in records)
            # Real tools can add runtime parameters to the argument dictionary in place.
            tool_parameters["runtime"] = "private"
            output, meta = next(results)
            return output, [], meta

        monkeypatch.setattr(real_runner.model_instance, "invoke_llm", invoke_model)
        monkeypatch.setattr(real_runner, "_init_prompt_tools", lambda: ({"search": tool}, []))
        monkeypatch.setattr(ToolEngine, "agent_invoke", invoke_tool)
        list(real_runner.run(sqlite_session, message, "query"))

        thought, final = message.agent_thoughts_with_session(session=sqlite_session)
        assert thought.tools == names
        assert thought.tool_inputs_dict == {"search": inputs[-1], "missing": inputs[1]}
        missing = "there is not a tool named missing"
        assert thought.tool_outputs_dict == {"search": result, "missing": missing}
        assert thought.tool_meta == {
            "search": ToolInvokeMeta(time_cost=2.5, tool_config={}).to_dict(),
            "missing": ToolInvokeMeta.error_instance(missing).to_dict(),
        }
        assert final.tool_process_data is None
        real_runner.message = _make_message(message_id="next", conversation_id=message.conversation_id)
        history = real_runner.organize_agent_history([], session=sqlite_session)
        assistant = history[1]
        assert isinstance(assistant, AssistantPromptMessage)
        assert assistant.tool_calls == calls
        assert [
            (item.tool_call_id, item.name, item.content) for item in history if isinstance(item, ToolPromptMessage)
        ] == [
            ("call-1", "search", "timeout"),
            ("call-2", "missing", missing),
            ("call-3", "search", str(result)),
        ]
        records = thought.ordered_tool_calls
        assert records is not None
        assert [record["tool_call_id"] for record in records] == ids
        assert [record["tool_name"] for record in records] == names
        assert [record["input"] for record in records] == inputs
        assert [record["output"] for record in records] == ["timeout", missing, str(result)]
        assert [record["meta"] for record in records] == [
            ToolInvokeMeta(time_cost=1.5, error="timeout", tool_config={}).to_dict(),
            ToolInvokeMeta.error_instance(missing).to_dict(),
            ToolInvokeMeta(time_cost=2.5, tool_config={}).to_dict(),
        ]

    @pytest.mark.usefixtures("agent_runtime_app")
    def test_single_tool_keeps_legacy_thought_fields(
        self, real_runner: FunctionCallAgentRunner, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A unique name keeps the original input projection and needs no extra process data."""
        call = _tool_call("call-1", "lookup", '{"id": 9007199254740993}')
        replies = iter([AssistantPromptMessage(content="", tool_calls=[call]), AssistantPromptMessage(content="done")])

        def invoke_model(**_kwargs: object) -> LLMResult:
            return LLMResult(model="m", message=next(replies), prompt_messages=[], usage=build_usage())

        monkeypatch.setattr(real_runner.model_instance, "invoke_llm", invoke_model)
        list(real_runner.run(sqlite_session, real_runner.message, "query"))
        thought, _ = real_runner.message.agent_thoughts_with_session(session=sqlite_session)
        assert thought.tool_process_data is None
        assert thought.tool_input == '{"lookup": {"id": 9007199254740993}}'

    def test_run_non_streaming_no_tool_calls(self, runner: FunctionCallAgentRunner):
        message = _make_message()
        dummy_message = DummyMessage(content="hello")
        result = DummyResult(message=dummy_message, usage=build_usage())

        runner.model_instance.invoke_llm.return_value = result

        outputs = list(runner.run(runner.session, message, "query"))
        assert len(outputs) == 1
        assert "session" not in runner.create_agent_thought.call_args.kwargs
        assert "session" not in runner.save_agent_thought.call_args.kwargs
        assert runner.model_instance.invoke_llm.call_args.kwargs["request_metadata"] == {
            "app_id": "app",
            "app_type": CreditUsageAppType.AGENT,
            "created_by": CreditUsageCreatedBy.APP.value,
        }
        runner.queue_manager.publish.assert_called()

        queue_calls = runner.queue_manager.publish.call_args_list
        assert any(call.args and call.args[0].__class__.__name__ == "QueueMessageEndEvent" for call in queue_calls)

    def test_run_streaming_branch(self, runner: FunctionCallAgentRunner):
        runner.stream_tool_call = True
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

        content = [TextPromptMessageContent(data="hi")]
        chunk = DummyChunk(message=DummyMessage(content=content), usage=build_usage())

        def generator():
            events.append("first-chunk")
            yield chunk

        runner.model_instance.invoke_llm.return_value = generator()

        outputs = list(runner.run(session, message, "query"))
        assert events == ["commit", "close", "first-chunk"]
        assert len(outputs) == 1

    def test_run_streaming_tool_calls_list_content(self, runner: FunctionCallAgentRunner):
        message = _make_message()
        runner.stream_tool_call = True

        tool_call = MagicMock()
        tool_call.id = "1"
        tool_call.function.name = "tool"
        tool_call.function.arguments = json.dumps({"a": 1})

        content = [TextPromptMessageContent(data="hi")]
        chunk = DummyChunk(message=DummyMessage(content=content, tool_calls=[tool_call]), usage=build_usage())

        def generator():
            yield chunk

        final_message = DummyMessage(content="done", tool_calls=[])
        final_result = DummyResult(message=final_message, usage=build_usage())

        runner.model_instance.invoke_llm.side_effect = [generator(), final_result]

        outputs = list(runner.run(runner.session, message, "query"))
        assert len(outputs) >= 1

    def test_run_non_streaming_list_content(self, runner: FunctionCallAgentRunner):
        message = _make_message()
        content = [TextPromptMessageContent(data="hi")]
        dummy_message = DummyMessage(content=content)
        result = DummyResult(message=dummy_message, usage=build_usage())

        runner.model_instance.invoke_llm.return_value = result

        outputs = list(runner.run(runner.session, message, "query"))
        assert len(outputs) == 1
        assert runner.save_agent_thought.call_args.kwargs["thought"] == "hi"

    def test_run_streaming_tool_call_inputs_type_error(self, runner: FunctionCallAgentRunner, mocker: MockerFixture):
        message = _make_message()
        runner.stream_tool_call = True

        tool_call = MagicMock()
        tool_call.id = "1"
        tool_call.function.name = "tool"
        tool_call.function.arguments = json.dumps({"a": 1})

        chunk = DummyChunk(message=DummyMessage(content="hi", tool_calls=[tool_call]), usage=build_usage())

        def generator():
            yield chunk

        runner.model_instance.invoke_llm.return_value = generator()

        real_dumps = json.dumps

        def flaky_dumps(obj, *args, **kwargs):
            if kwargs.get("ensure_ascii") is False:
                return real_dumps(obj, *args, **kwargs)
            raise TypeError("boom")

        mocker.patch("core.agent.fc_agent_runner.json.dumps", side_effect=flaky_dumps)

        outputs = list(runner.run(runner.session, message, "query"))
        assert len(outputs) == 1

    def test_run_with_missing_tool_instance(self, runner: FunctionCallAgentRunner):
        message = _make_message()

        tool_call = MagicMock()
        tool_call.id = "1"
        tool_call.function.name = "missing"
        tool_call.function.arguments = json.dumps({})

        dummy_message = DummyMessage(content="", tool_calls=[tool_call])
        result = DummyResult(message=dummy_message, usage=build_usage())
        final_message = DummyMessage(content="done", tool_calls=[])
        final_result = DummyResult(message=final_message, usage=build_usage())

        runner.model_instance.invoke_llm.side_effect = [result, final_result]

        outputs = list(runner.run(runner.session, message, "query"))
        assert len(outputs) >= 1

    def test_run_with_tool_instance_and_files(self, runner: FunctionCallAgentRunner, mocker: MockerFixture):
        message = _make_message()
        trace_scope = _trace_scope()
        runner.application_generate_entity.trace_scope = trace_scope

        tool_call = MagicMock()
        tool_call.id = "1"
        tool_call.function.name = "tool"
        tool_call.function.arguments = json.dumps({"a": 1})

        dummy_message = DummyMessage(content="", tool_calls=[tool_call])
        result = DummyResult(message=dummy_message, usage=build_usage())
        final_result = DummyResult(message=DummyMessage(content="done", tool_calls=[]), usage=build_usage())

        runner.model_instance.invoke_llm.side_effect = [result, final_result]

        tool_instance = MagicMock()
        prompt_tool = MagicMock()
        prompt_tool.name = "tool"
        runner._init_prompt_tools.return_value = ({"tool": tool_instance}, [prompt_tool])

        tool_invoke_meta = MagicMock()
        tool_invoke_meta.to_dict.return_value = {"ok": True}
        agent_invoke = mocker.patch(
            "core.agent.fc_agent_runner.ToolEngine.agent_invoke",
            return_value=("ok", ["file1"], tool_invoke_meta),
        )

        outputs = list(runner.run(runner.session, message, "query"))
        assert len(outputs) >= 1
        assert agent_invoke.call_args.kwargs["trace_scope"] is trace_scope
        assert any(
            isinstance(call.args[0], QueueMessageFileEvent)
            and call.args[0].message_file_id == "file1"
            and call.args[1] == PublishFrom.APPLICATION_MANAGER
            for call in runner.queue_manager.publish.call_args_list
        )

    def test_run_max_iteration_error(self, runner: FunctionCallAgentRunner):
        runner.app_config.agent.max_iteration = 0

        message = _make_message()

        tool_call = MagicMock()
        tool_call.id = "1"
        tool_call.function.name = "tool"
        tool_call.function.arguments = "{}"

        dummy_message = DummyMessage(content="", tool_calls=[tool_call])
        result = DummyResult(message=dummy_message, usage=build_usage())

        runner.model_instance.invoke_llm.return_value = result

        with pytest.raises(AgentMaxIterationError):
            list(runner.run(runner.session, message, "query"))
