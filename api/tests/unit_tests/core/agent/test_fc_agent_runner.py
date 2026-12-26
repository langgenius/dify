import json
from collections.abc import Generator, Iterator
from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import MagicMock, create_autospec

import pytest
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import TraceCorrelation, TraceEvent
from pydantic import JsonValue
from pytest_mock import MockerFixture
from sqlalchemy import event
from sqlalchemy.orm import Session

from core.agent.cot_chat_agent_runner import CotChatAgentRunner
from core.agent.entities import AgentEntity
from core.agent.errors import AgentMaxIterationError
from core.agent.fc_agent_runner import FunctionCallAgentRunner
from core.app.app_config.entities import DatasetRetrieveConfigEntity
from core.app.apps.agent_chat.app_config_manager import AgentChatAppConfig
from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import AgentChatAppGenerateEntity, CreditUsageCreatedBy, InvokeFrom, UserFrom
from core.app.entities.queue_entities import QueueMessageEndEvent, QueueMessageFileEvent
from core.app.file_access import FileAccessScope, bind_file_access_scope, get_current_file_access_scope
from core.credit_usage import CreditUsageAppType
from core.model_manager import ModelInstance
from core.plugin.impl.model import PluginModelClient
from core.prompt.utils.prompt_message_util import PromptMessageUtil
from core.tools.entities.tool_entities import ToolInvokeMeta
from core.tools.tool_engine import ToolEngine
from core.tools.utils.dataset_retriever_tool import DatasetRetrieverTool as AgentDatasetRetrieverTool
from enums.creator import CreatorUserRole
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    PromptMessage,
    PromptMessageContentType,
    PromptMessageContentUnionTypes,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)
from libs.datetime_utils import naive_utc_now
from models.enums import ConversationFromSource, MessageStatus
from models.model import AppMode, Conversation, Message, StorageType, UploadFile
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow_run_agg import WorkflowRunAgg
from tests.tool_fixtures import make_runtime_tool

# ==============================
# Dummy Helper Classes
# ==============================


def build_usage(pt: int = 1, ct: int = 1, tt: int = 2) -> LLMUsage:
    usage = LLMUsage.empty_usage()
    usage.prompt_tokens = pt
    usage.completion_tokens = ct
    usage.total_tokens = tt
    usage.prompt_price = Decimal(pt) * 2
    usage.completion_price = Decimal(ct) * 3
    usage.total_price = Decimal(tt) * 5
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


def _make_dataset_tool(*, tenant_id: str) -> AgentDatasetRetrieverTool:
    from core.tools.__base.tool_runtime import ToolRuntime
    from core.tools.entities.common_entities import I18nObject
    from core.tools.entities.tool_entities import ToolDescription, ToolEntity, ToolIdentity
    from core.tools.utils.dataset_retriever.dataset_retriever_tool import DatasetRetrieverTool

    return AgentDatasetRetrieverTool(
        entity=ToolEntity(
            identity=ToolIdentity(provider="dataset", author="Dify", name="dataset", label=I18nObject(en_US="Dataset")),
            parameters=[],
            description=ToolDescription(human=I18nObject(en_US="Retrieve dataset"), llm="Retrieve dataset"),
        ),
        runtime=ToolRuntime(tenant_id=tenant_id),
        retrieval_tool=DatasetRetrieverTool(
            tenant_id=tenant_id,
            app_id="app",
            user_id="user",
            user_from=CreatorUserRole.ACCOUNT.value,
            dataset_id="dataset-id",
            return_resource=True,
            retriever_from="dev",
            knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
            retrieve_config=DatasetRetrieveConfigEntity(
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE
            ),
            metadata_inputs={},
        ),
    )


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


def _chunk(message: AssistantPromptMessage, usage: LLMUsage | None = None) -> LLMResultChunk:
    return LLMResultChunk(model="m", delta=LLMResultChunkDelta(index=0, message=message, usage=usage))


def _result(message: AssistantPromptMessage, usage: LLMUsage | None = None) -> LLMResult:
    return LLMResult(model="m", message=message, prompt_messages=[], usage=usage or LLMUsage.empty_usage())


# ==============================
# Fixtures
# ==============================


class _RunnerUnderTest(FunctionCallAgentRunner):
    session: Session
    model_instance: MagicMock
    queue_manager: MagicMock
    _init_prompt_tools: MagicMock
    create_agent_thought: MagicMock
    save_agent_thought: MagicMock
    recalc_llm_max_tokens: MagicMock
    update_prompt_message_tool: MagicMock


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
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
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
def runner(mocker: MockerFixture, sqlite_session: Session) -> Iterator[_RunnerUnderTest]:
    # Completely bypass BaseAgentRunner __init__ to avoid DB / Flask context
    mocker.patch(
        "core.agent.base_agent_runner.BaseAgentRunner.__init__",
        return_value=None,
    )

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

    runner = _RunnerUnderTest(
        execution_driver=WorkflowRunAgg.run,
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        session=sqlite_session,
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
    runner.session = sqlite_session

    runner._init_prompt_tools = MagicMock(return_value=({}, []))
    runner.create_agent_thought = MagicMock(return_value="thought1")
    runner.save_agent_thought = MagicMock()
    runner.recalc_llm_max_tokens = MagicMock()
    runner.update_prompt_message_tool = MagicMock()

    try:
        yield runner
    finally:
        runner.session.close()


class TestExtractToolCalls:
    def test_extract_blocking_tool_calls(self, real_runner: FunctionCallAgentRunner) -> None:
        result = LLMResult(
            model="m",
            prompt_messages=[],
            usage=LLMUsage.empty_usage(),
            message=AssistantPromptMessage(tool_calls=[_tool_call("2", "block", json.dumps({"x": 2}))]),
        )
        calls = real_runner.extract_blocking_tool_calls(result)

        assert calls == [("2", "block", {"x": 2})]

    @pytest.mark.parametrize("raw_arguments", ["   ", "\n\t", "{truncated", "[1, 2]", "null"])
    def test_extract_blocking_tool_calls_tolerates_whitespace_and_invalid_arguments(
        self, real_runner: FunctionCallAgentRunner, raw_arguments: str
    ) -> None:
        result = LLMResult(
            model="m",
            prompt_messages=[],
            usage=LLMUsage.empty_usage(),
            message=AssistantPromptMessage(tool_calls=[_tool_call("1", "block", raw_arguments)]),
        )
        calls = real_runner.extract_blocking_tool_calls(result)

        assert calls == [("1", "block", {})]

    def test_parse_tool_call_arguments_handles_deep_nesting(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def _raise_recursion_error(_raw: str) -> object:
            raise RecursionError("maximum recursion depth exceeded")

        monkeypatch.setattr("core.agent.fc_agent_runner.json.loads", _raise_recursion_error)

        args, parse_error = FunctionCallAgentRunner._parse_tool_call_arguments("{}")

        assert args == {}
        assert parse_error == "invalid tool arguments JSON: nesting too deep"


# ==============================
# System Message Initialization
# ==============================


class TestInitSystemMessage:
    @pytest.mark.parametrize(
        ("prompt_template", "history", "expected"),
        [
            pytest.param("system", [], [SystemPromptMessage(content="system")], id="empty-history"),
            pytest.param(
                "system",
                [UserPromptMessage(content="query")],
                [SystemPromptMessage(content="system"), UserPromptMessage(content="query")],
                id="insert-at-start",
            ),
            pytest.param("", [], [], id="no-template"),
        ],
    )
    def test_init_system_message(
        self,
        real_runner: FunctionCallAgentRunner,
        prompt_template: str,
        history: list[PromptMessage],
        expected: list[PromptMessage],
    ) -> None:
        assert real_runner._init_system_message(prompt_template, history) == expected


# ==============================
# Organize User Query
# ==============================


class TestOrganizeUserQuery:
    def test_without_files(self, runner: _RunnerUnderTest) -> None:
        assert runner._organize_user_query("query", []) == [UserPromptMessage(content="query")]

    def test_with_files_uses_image_detail_config(self, runner: _RunnerUnderTest, mocker: MockerFixture) -> None:
        def _to_prompt_message_content(
            file: File, *, image_detail_config: ImagePromptMessageContent.DETAIL
        ) -> ImagePromptMessageContent:
            return ImagePromptMessageContent(
                url=f"https://example.test/files/{file.id}",
                format="url",
                mime_type="image/png",
                detail=image_detail_config,
            )

        mocker.patch(
            "core.agent.fc_agent_runner.file_manager.to_prompt_message_content",
            side_effect=_to_prompt_message_content,
        )

        image_config = MagicMock(detail=ImagePromptMessageContent.DETAIL.HIGH)
        runner.application_generate_entity.file_upload_config = MagicMock(image_config=image_config)
        file = File(
            id="file1",
            file_type=FileType.IMAGE,
            transfer_method=FileTransferMethod.LOCAL_FILE,
            reference="file1",
        )
        runner.files = [file]

        result = runner._organize_user_query("query", [])

        assert len(result) == 1
        content = result[0].content
        assert isinstance(content, list)
        assert len(content) == 2
        image_content = content[0]
        assert isinstance(image_content, ImagePromptMessageContent)
        assert image_content.detail == ImagePromptMessageContent.DETAIL.HIGH
        assert content[1] == TextPromptMessageContent(data="query")


# ==============================
# Clear User Prompt Images
# ==============================


class TestClearUserPromptImageMessages:
    @pytest.mark.parametrize("url", ["https://example.test/image.png", ""])
    def test_replaces_an_image_without_a_file(self, real_runner: FunctionCallAgentRunner, url: str) -> None:
        text = TextPromptMessageContent(data="hello")
        image = ImagePromptMessageContent(format="url", mime_type="image/png", url=url)
        user_msg = UserPromptMessage(content=[text, image])

        result = real_runner._clear_user_prompt_image_messages([user_msg])
        assert result == [UserPromptMessage(content="hello\n[image]")]
        assert user_msg.content == [text, image]

    @pytest.mark.parametrize("url", ["https://example.test/image.png", ""])
    def test_replaces_images_and_files_with_placeholders(self, real_runner: FunctionCallAgentRunner, url: str) -> None:
        text = TextPromptMessageContent(data="hello")
        image = ImagePromptMessageContent(format="url", mime_type="image/png", url=url)
        document = DocumentPromptMessageContent(format="url", mime_type="application/pdf")
        user_msg = UserPromptMessage(content=[text, image, document])

        result = real_runner._clear_user_prompt_image_messages([user_msg])
        assert result == [UserPromptMessage(content="hello\n[image]\n[file]")]
        assert user_msg.content == [text, image, document]

    def test_keeps_knowledge_retrieval_image_message(self, runner: _RunnerUnderTest) -> None:
        text = TextPromptMessageContent(data="query")
        image = ImagePromptMessageContent(format="url", mime_type="image/png")
        user_msg = UserPromptMessage(name="knowledge_retrieval", content=[image, text])

        result = runner._clear_user_prompt_image_messages([user_msg])

        assert result[0].content == [image, text]


# ==============================
# Dataset Tool Image Content
# ==============================


class TestBuildDatasetToolImageContents:
    def test_builds_image_contents_from_dataset_tool_preview_links(
        self, runner: _RunnerUnderTest, mocker: MockerFixture
    ) -> None:
        runner.vision_enabled = True
        image_content = ImagePromptMessageContent(format="url", mime_type="image/png")
        mocker.patch(
            "core.agent.fc_agent_runner.file_manager.to_prompt_message_content",
            return_value=image_content,
        )
        mocker.patch(
            "core.agent.fc_agent_runner.sign_upload_file_preview_url",
            return_value="http://localhost:5001/files/file-id/file-preview?sign=1",
        )
        mocker.patch("core.agent.fc_agent_runner.build_file_reference", return_value="file-ref")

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

        tool = _make_dataset_tool(tenant_id=upload_file.tenant_id)
        scope = FileAccessScope(
            tenant_id=upload_file.tenant_id,
            user_id="end-user-id",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.WEB_APP,
            granted_upload_file_ids=frozenset({upload_file.id}),
        )
        with bind_file_access_scope(scope):
            contents = runner._build_dataset_tool_image_contents(session, response, tool)
            current_scope = get_current_file_access_scope()

        assert contents == [image_content]
        assert contents[0].type == PromptMessageContentType.IMAGE
        assert current_scope == scope
        assert len(contents) == 1
        assert contents[0].format == "url"
        assert contents[0].mime_type == "image/png"

    @pytest.mark.parametrize(
        ("file_tenant_id", "created_by_role", "created_by", "pregranted", "vision", "dataset_tool", "expected"),
        [
            pytest.param(
                "tenant-id", CreatorUserRole.END_USER, "other-end-user", False, True, True, False, id="other-end-user"
            ),
            pytest.param(
                "tenant-id",
                CreatorUserRole.END_USER,
                "request-user",
                False,
                True,
                True,
                False,
                id="owned-but-ungranted",
            ),
            pytest.param(
                "tenant-id", CreatorUserRole.ACCOUNT, "account-id", False, True, True, False, id="same-tenant"
            ),
            pytest.param(
                "foreign-tenant", CreatorUserRole.ACCOUNT, "account-id", True, True, True, False, id="foreign-tenant"
            ),
            pytest.param(
                "tenant-id", CreatorUserRole.ACCOUNT, "account-id", True, True, True, True, id="retrieval-grant"
            ),
            pytest.param(
                "tenant-id", CreatorUserRole.ACCOUNT, "account-id", True, False, True, False, id="vision-disabled"
            ),
            pytest.param("tenant-id", CreatorUserRole.ACCOUNT, "account-id", True, True, False, False, id="other-tool"),
        ],
    )
    def test_preview_images_require_vision_dataset_tool_and_file_grant(
        self,
        runner: _RunnerUnderTest,
        monkeypatch: pytest.MonkeyPatch,
        file_tenant_id: str,
        created_by_role: CreatorUserRole,
        created_by: str,
        pregranted: bool,
        vision: bool,
        dataset_tool: bool,
        expected: bool,
    ) -> None:
        runner.vision_enabled = vision
        upload_file = UploadFile(
            tenant_id=file_tenant_id,
            storage_type=StorageType.LOCAL,
            key="image_files/private.png",
            name="private.png",
            size=123,
            extension="png",
            mime_type="image/png",
            created_by_role=created_by_role,
            created_by=created_by,
            created_at=datetime.now(UTC),
            used=True,
        )
        upload_file.id = "890985e9-c2f1-484e-bc7b-62010a337e6d"
        runner.session.add(upload_file)
        runner.session.commit()
        prompt_content = ImagePromptMessageContent(format="url", mime_type="image/png")
        monkeypatch.setattr(
            "core.agent.fc_agent_runner.file_manager.to_prompt_message_content",
            lambda _file, *, image_detail_config: prompt_content if image_detail_config else prompt_content,
        )
        monkeypatch.setattr(
            "core.agent.fc_agent_runner.sign_upload_file_preview_url",
            lambda _file_id, _extension: "https://example.test/signed-preview",
        )
        scope = FileAccessScope(
            tenant_id="tenant-id",
            user_id="request-user",
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.WEB_APP,
            granted_upload_file_ids=frozenset({upload_file.id}) if pregranted else frozenset(),
        )
        response = f"arbitrary unsigned output /files/{upload_file.id}/file-preview"
        tool = (
            _make_dataset_tool(tenant_id="tenant-id")
            if dataset_tool
            else make_runtime_tool(base_params=[], runtime_params=[])
        )

        with bind_file_access_scope(scope):
            contents = runner._build_dataset_tool_image_contents(runner.session, response, tool)
            current_scope = get_current_file_access_scope()

        assert bool(contents) is expected
        assert current_scope == scope

    def test_dataset_tool_preview_requires_a_bound_file_access_scope(
        self,
        runner: _RunnerUnderTest,
    ) -> None:
        runner.vision_enabled = True
        upload_file = UploadFile(
            tenant_id="tenant-id",
            storage_type=StorageType.LOCAL,
            key="image_files/private.png",
            name="private.png",
            size=123,
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.END_USER,
            created_by="request-user",
            created_at=datetime.now(UTC),
            used=True,
        )
        upload_file.id = "890985e9-c2f1-484e-bc7b-62010a337e6d"
        runner.session.add(upload_file)
        runner.session.commit()

        assert (
            runner._build_dataset_tool_image_contents(
                runner.session,
                f"/files/{upload_file.id}/file-preview",
                _make_dataset_tool(tenant_id="tenant-id"),
            )
            == []
        )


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
        reply = _result(AssistantPromptMessage(content="thinking", tool_calls=calls))
        monkeypatch.setattr(real_runner.model_instance, "invoke_llm", lambda **_kwargs: reply)
        with pytest.raises(AgentMaxIterationError):
            list(real_runner.run(sqlite_session, real_runner.message, "query"))

        (pending,) = real_runner.message.agent_thoughts_with_session(session=sqlite_session)
        records = pending.ordered_tool_calls
        assert records is not None
        assert [record["output"] for record in records] == [None, None]
        cot = CotChatAgentRunner(
            execution_driver=WorkflowRunAgg.run,
            knowledge_retrieval=real_runner._knowledge_retrieval,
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

        def invoke_model(*_args: object, **_kwargs: object) -> Generator[LLMResultChunk]:
            yield _chunk(next(replies))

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

        monkeypatch.setattr(PluginModelClient, "invoke_llm", invoke_model)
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
    @pytest.mark.parametrize(
        ("stream", "content"),
        [
            pytest.param(False, [], id="blocking-empty-array"),
            pytest.param(
                True,
                [TextPromptMessageContent(data="", opaque_body={"signature": "block"})],
                id="stream-signed-empty-text",
            ),
        ],
    )
    @pytest.mark.parametrize("state", [None, False, 0, "", [], {}, {"signature": "signed", "id": 9007199254740993}])
    def test_run_replays_tool_calls_without_visible_text(
        self,
        real_runner: FunctionCallAgentRunner,
        sqlite_session: Session,
        agent_records: tuple[Conversation, Message],
        monkeypatch: pytest.MonkeyPatch,
        stream: bool,
        state: JsonValue,
        content: list[TextPromptMessageContent],
    ) -> None:
        """Replay a tool round with provider-compatible content and intact model state."""
        real_runner.stream_tool_call = stream
        reply = AssistantPromptMessage(
            content=content,
            opaque_body=state,
            tool_calls=[_tool_call("call-1", "lookup", '{"id":9007199254740993}')],
        )
        requests: list[list[PromptMessage]] = []

        def invoke(
            _client: PluginModelClient, *, prompt_messages: list[PromptMessage], **_kwargs: object
        ) -> Generator[LLMResultChunk]:
            requests.append(deepcopy(prompt_messages))
            response = reply.model_copy(deep=True) if len(requests) == 1 else AssistantPromptMessage(content="done")
            yield _chunk(response)

        monkeypatch.setattr(PluginModelClient, "invoke_llm", invoke)
        list(real_runner.run(sqlite_session, agent_records[1], "query"))

        assert len(requests) == 2
        assistant = next(item for item in requests[1] if isinstance(item, AssistantPromptMessage))
        assert assistant.content == (content or "")
        assert assistant.tool_calls == reply.tool_calls
        assert assistant.opaque_body == state
        assert type(assistant.opaque_body) is type(state)
        assert [item.tool_call_id for item in requests[1] if isinstance(item, ToolPromptMessage)] == ["call-1"]
        thought, _ = agent_records[1].agent_thoughts_with_session(session=sqlite_session)
        assert thought.tool_process_data is None
        assert thought.tool_input == '{"lookup": {"id": 9007199254740993}}'

    @pytest.mark.usefixtures("agent_runtime_app")
    @pytest.mark.parametrize("stream", [False, True])
    def test_run_accumulates_usage_and_text_over_a_missing_tool_round(
        self,
        real_runner: FunctionCallAgentRunner,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        stream: bool,
    ) -> None:
        """Each thought keeps the usage of its own round; the end event carries the sum of all rounds."""
        real_runner.stream_tool_call = stream
        message = real_runner.message
        call = _tool_call("1", "missing", '{"q": "中文"}')
        replies = iter(
            [
                _chunk(
                    AssistantPromptMessage(content=[TextPromptMessageContent(data="hi")], tool_calls=[call]),
                    build_usage(1, 2, 3),
                ),
                _chunk(AssistantPromptMessage(content="done"), build_usage(10, 20, 30)),
            ]
        )

        def invoke_model(*_args: object, **_kwargs: object) -> Generator[LLMResultChunk]:
            yield next(replies)

        monkeypatch.setattr(PluginModelClient, "invoke_llm", invoke_model)

        outputs = list(real_runner.run(sqlite_session, message, "query"))

        assert [output.delta.message.get_text_content() for output in outputs] == ["hi", "done"]
        thoughts = message.agent_thoughts_with_session(session=sqlite_session)
        assert [(thought.position, thought.tokens, thought.answer) for thought in thoughts] == [
            (1, 3, "hi"),
            (2, 30, "done"),
        ]
        assert thoughts[0].tool_input == '{"missing": {"q": "中文"}}'
        assert thoughts[0].observation == '{"missing": "there is not a tool named missing"}'
        (end_event,) = [
            queued.event
            for queued in real_runner.queue_manager.listen()
            if isinstance(queued.event, QueueMessageEndEvent)
        ]
        assert end_event.llm_result is not None
        assert end_event.llm_result.message.content == "hi\ndone\n"
        usage = end_event.llm_result.usage
        assert (usage.prompt_tokens, usage.completion_tokens, usage.total_tokens) == (11, 22, 33)
        assert (usage.prompt_price, usage.completion_price, usage.total_price) == (22, 66, 165)

    @pytest.mark.usefixtures("agent_runtime_app")
    def test_run_with_an_empty_stream_ends_with_an_empty_answer(
        self, real_runner: FunctionCallAgentRunner, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real_runner.stream_tool_call = True

        def invoke_model(*_args: object, **_kwargs: object) -> Generator[LLMResultChunk]:
            yield from ()

        monkeypatch.setattr(PluginModelClient, "invoke_llm", invoke_model)

        assert list(real_runner.run(sqlite_session, real_runner.message, "query")) == []

        (end_event,) = [
            queued.event
            for queued in real_runner.queue_manager.listen()
            if isinstance(queued.event, QueueMessageEndEvent)
        ]
        assert end_event.llm_result is not None
        assert end_event.llm_result.message.content == "\n"
        assert end_event.llm_result.usage == LLMUsage.empty_usage()

    @pytest.mark.parametrize("stream", [False, True])
    @pytest.mark.parametrize(
        ("content", "text"),
        [
            pytest.param("hello", "hello", id="text"),
            pytest.param(None, "", id="none"),
            pytest.param([TextPromptMessageContent(data="hi")], "hi", id="content-list"),
        ],
    )
    def test_run_non_streaming_no_tool_calls(
        self,
        runner: _RunnerUnderTest,
        stream: bool,
        content: str | list[PromptMessageContentUnionTypes] | None,
        text: str,
    ) -> None:
        # A model may answer with a complete result even when a stream is requested.
        runner.stream_tool_call = stream
        message = _make_message()
        dummy_message = AssistantPromptMessage(content=content)
        result = _result(message=dummy_message, usage=build_usage())

        runner.model_instance.invoke_llm.return_value = result

        outputs = list(runner.run(runner.session, message, "query"))
        assert len(outputs) == 1
        assert outputs[0].delta.message.content == (content or "")
        assert outputs[0].delta.usage == result.usage
        assert result.message.content == content
        assert runner.save_agent_thought.call_args.kwargs["thought"] == text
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

    @pytest.mark.parametrize("stream_first", [True, False], ids=["stream-then-result", "result-then-stream"])
    def test_run_accepts_another_response_kind_in_the_next_round(
        self, runner: _RunnerUnderTest, stream_first: bool
    ) -> None:
        runner.stream_tool_call = True
        tool_round = AssistantPromptMessage(content="hi", tool_calls=[_tool_call("1", "missing", "{}")])
        last_round = AssistantPromptMessage(content="done")

        def stream(message: AssistantPromptMessage) -> Generator[LLMResultChunk]:
            yield _chunk(message, build_usage())

        runner.model_instance.invoke_llm.side_effect = (
            [stream(tool_round), _result(last_round, build_usage())]
            if stream_first
            else [_result(tool_round, build_usage()), stream(last_round)]
        )

        outputs = list(runner.run(runner.session, _make_message(), "query"))

        assert [output.delta.message.content for output in outputs] == ["hi", "done"]

    def test_run_streaming_branch(self, runner: _RunnerUnderTest) -> None:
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
        chunk = _chunk(message=AssistantPromptMessage(content=content), usage=build_usage())

        def generator() -> Generator[LLMResultChunk]:
            events.append("first-chunk")
            yield chunk

        runner.model_instance.invoke_llm.return_value = generator()

        outputs = list(runner.run(session, message, "query"))
        assert events == ["commit", "close", "first-chunk"]
        assert len(outputs) == 1

    def test_run_with_tool_instance_and_files(self, runner: _RunnerUnderTest, mocker: MockerFixture) -> None:
        message = _make_message()
        trace_scope = _trace_scope()
        runner.application_generate_entity.trace_scope = trace_scope

        tool_call = _tool_call("1", "tool", json.dumps({"a": 1}))

        dummy_message = AssistantPromptMessage(content="", tool_calls=[tool_call])
        result = _result(message=dummy_message, usage=build_usage())
        final_result = _result(message=AssistantPromptMessage(content="done", tool_calls=[]), usage=build_usage())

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

    @pytest.mark.usefixtures("agent_runtime_app")
    def test_run_returns_error_observation_on_malformed_tool_arguments_json(
        self, real_runner: FunctionCallAgentRunner, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        message = real_runner.message
        tool = make_runtime_tool(base_params=[], runtime_params=[])
        requests: list[list[PromptMessage]] = []
        invoked: list[dict[str, object]] = []
        replies = iter(
            [
                AssistantPromptMessage(content="", tool_calls=[_tool_call("call-1", "search", "{truncated")]),
                AssistantPromptMessage(content="fixed"),
            ]
        )

        def invoke_model(
            _client: PluginModelClient, *, prompt_messages: list[PromptMessage], **_kwargs: object
        ) -> Generator[LLMResultChunk]:
            requests.append(deepcopy(prompt_messages))
            yield _chunk(next(replies))

        def invoke_tool(
            *, tool_parameters: dict[str, object], **_kwargs: object
        ) -> tuple[str, list[str], ToolInvokeMeta]:
            invoked.append(tool_parameters)
            return "unused", [], ToolInvokeMeta.empty()

        monkeypatch.setattr(PluginModelClient, "invoke_llm", invoke_model)
        monkeypatch.setattr(real_runner, "_init_prompt_tools", lambda: ({"search": tool}, []))
        monkeypatch.setattr(ToolEngine, "agent_invoke", invoke_tool)

        outputs = list(real_runner.run(sqlite_session, message, "query"))

        assert invoked == []
        assert len(requests) == 2
        tool_messages = [item for item in requests[1] if isinstance(item, ToolPromptMessage)]
        assert len(tool_messages) == 1
        assert tool_messages[0].tool_call_id == "call-1"
        assert tool_messages[0].name == "search"
        assert isinstance(tool_messages[0].content, str)
        assert "failed to parse arguments for tool search" in tool_messages[0].content
        assert "invalid tool arguments JSON" in tool_messages[0].content

        thought, final = message.agent_thoughts_with_session(session=sqlite_session)
        assert thought.tool_outputs_dict == {"search": tool_messages[0].content}
        assert "failed to parse arguments for tool search" in thought.tool_meta["search"]["error"]
        assert final.answer == "fixed"
        assert outputs[-1].delta.message.content == "fixed"

    @pytest.mark.usefixtures("agent_runtime_app")
    @pytest.mark.parametrize(
        ("raw_arguments", "expected_type", "expected_input"),
        [
            ("null", "NoneType", None),
            ("[1, 2]", "list", [1, 2]),
            ('"text"', "str", "text"),
            ("123", "int", 123),
            ("true", "bool", True),
        ],
    )
    def test_run_returns_error_observation_on_non_object_tool_arguments(
        self,
        real_runner: FunctionCallAgentRunner,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        raw_arguments: str,
        expected_type: str,
        expected_input: JsonValue,
    ) -> None:
        message = real_runner.message
        tool = make_runtime_tool(base_params=[], runtime_params=[])
        requests: list[list[PromptMessage]] = []
        invoked: list[dict[str, object]] = []
        replies = iter(
            [
                AssistantPromptMessage(content="", tool_calls=[_tool_call("call-1", "search", raw_arguments)]),
                AssistantPromptMessage(content="done"),
            ]
        )

        def invoke_model(
            _client: PluginModelClient, *, prompt_messages: list[PromptMessage], **_kwargs: object
        ) -> Generator[LLMResultChunk]:
            requests.append(deepcopy(prompt_messages))
            yield _chunk(next(replies))

        def invoke_tool(
            *, tool_parameters: dict[str, object], **_kwargs: object
        ) -> tuple[str, list[str], ToolInvokeMeta]:
            invoked.append(tool_parameters)
            return "unused", [], ToolInvokeMeta.empty()

        monkeypatch.setattr(PluginModelClient, "invoke_llm", invoke_model)
        monkeypatch.setattr(real_runner, "_init_prompt_tools", lambda: ({"search": tool}, []))
        monkeypatch.setattr(ToolEngine, "agent_invoke", invoke_tool)

        list(real_runner.run(sqlite_session, message, "query"))

        expected_error = (
            f"failed to parse arguments for tool search: invalid tool arguments: "
            f"expected a JSON object, got {expected_type}"
        )
        assert invoked == []
        assert len(requests) == 2
        tool_messages = [item for item in requests[1] if isinstance(item, ToolPromptMessage)]
        assert tool_messages == [ToolPromptMessage(content=expected_error, tool_call_id="call-1", name="search")]

        thought, final = message.agent_thoughts_with_session(session=sqlite_session)
        assert thought.tool_inputs_dict == {"search": expected_input}
        assert thought.tool_outputs_dict == {"search": expected_error}
        assert thought.tool_meta["search"] == ToolInvokeMeta.error_instance(expected_error).to_dict()
        assert final.answer == "done"

    @pytest.mark.usefixtures("agent_runtime_app")
    def test_run_mixed_valid_and_invalid_tool_calls_preserves_all_tool_call_ids(
        self, real_runner: FunctionCallAgentRunner, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        message = real_runner.message
        tool = make_runtime_tool(base_params=[], runtime_params=[])
        requests: list[list[PromptMessage]] = []
        invoked: list[dict[str, object]] = []
        calls = [
            _tool_call("call-1", "search", '{"q": "ok"}'),
            _tool_call("call-2", "search", "{bad"),
            _tool_call("call-3", "search", "[1, 2]"),
        ]
        replies = iter(
            [
                AssistantPromptMessage(content="", tool_calls=calls),
                AssistantPromptMessage(content="all handled"),
            ]
        )

        def invoke_model(
            _client: PluginModelClient, *, prompt_messages: list[PromptMessage], **_kwargs: object
        ) -> Generator[LLMResultChunk]:
            requests.append(deepcopy(prompt_messages))
            yield _chunk(next(replies))

        def invoke_tool(
            *, tool_parameters: dict[str, object], **_kwargs: object
        ) -> tuple[str, list[str], ToolInvokeMeta]:
            invoked.append(deepcopy(tool_parameters))
            return "ok result", [], ToolInvokeMeta(time_cost=0.5, tool_config={})

        monkeypatch.setattr(PluginModelClient, "invoke_llm", invoke_model)
        monkeypatch.setattr(real_runner, "_init_prompt_tools", lambda: ({"search": tool}, []))
        monkeypatch.setattr(ToolEngine, "agent_invoke", invoke_tool)

        list(real_runner.run(sqlite_session, message, "query"))

        assert invoked == [{"q": "ok"}]
        assert len(requests) == 2
        tool_messages = [item for item in requests[1] if isinstance(item, ToolPromptMessage)]
        assert [item.tool_call_id for item in tool_messages] == ["call-1", "call-2", "call-3"]
        assert tool_messages[0].content == "ok result"
        assert isinstance(tool_messages[1].content, str)
        assert "invalid tool arguments JSON" in tool_messages[1].content
        assert tool_messages[2].content == (
            "failed to parse arguments for tool search: invalid tool arguments: expected a JSON object, got list"
        )

        thought, final = message.agent_thoughts_with_session(session=sqlite_session)
        records = thought.ordered_tool_calls
        assert records is not None
        assert [record["tool_call_id"] for record in records] == ["call-1", "call-2", "call-3"]
        assert [record["input"] for record in records] == [{"q": "ok"}, {}, [1, 2]]
        assert [record["output"] for record in records] == [
            "ok result",
            tool_messages[1].content,
            tool_messages[2].content,
        ]
        assert records[0]["meta"] == ToolInvokeMeta(time_cost=0.5, tool_config={}).to_dict()
        assert records[1]["meta"] == ToolInvokeMeta.error_instance(tool_messages[1].content).to_dict()
        assert records[2]["meta"] == ToolInvokeMeta.error_instance(tool_messages[2].content).to_dict()
        assert final.answer == "all handled"

    def test_run_max_iteration_error(self, runner: _RunnerUnderTest) -> None:
        assert runner.app_config.agent is not None
        runner.app_config.agent.max_iteration = 0

        message = _make_message()

        tool_call = _tool_call("1", "tool", "{}")

        dummy_message = AssistantPromptMessage(content="", tool_calls=[tool_call])
        result = _result(message=dummy_message, usage=build_usage())

        runner.model_instance.invoke_llm.return_value = result

        with pytest.raises(AgentMaxIterationError):
            list(runner.run(runner.session, message, "query"))
