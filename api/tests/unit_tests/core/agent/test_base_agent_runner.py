import json
from datetime import datetime
from decimal import Decimal
from unittest.mock import create_autospec
from uuid import NAMESPACE_OID, uuid5

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session

import core.agent.base_agent_runner as module
from core.agent.base_agent_runner import BaseAgentRunner
from core.agent.entities import AgentEntity, AgentToolEntity
from core.app.app_config.entities import (
    AppAdditionalFeatures,
    DatasetEntity,
    DatasetRetrieveConfigEntity,
    EasyUIBasedAppModelConfigFrom,
    ModelConfigEntity,
    PromptTemplateEntity,
)
from core.app.apps.agent_chat.app_config_manager import AgentChatAppConfig
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import (
    AgentChatAppGenerateEntity,
    InvokeFrom,
)
from core.model_manager import ModelInstance
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolDescription,
    ToolEntity,
    ToolIdentity,
    ToolParameter,
    ToolProviderType,
)
from core.tools.utils.dataset_retriever.dataset_retriever_tool import DatasetRetrieverTool as DatasetQueryTool
from core.tools.utils.dataset_retriever_tool import DatasetRetrieverTool
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from extensions.storage.storage_type import StorageType
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities import LLMUsage, PromptMessageTool
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelFeature, ModelType
from models.enums import ConversationFromSource, MessageFileBelongsTo
from models.model import AppMode, AppModelConfig, Conversation, Message, MessageAgentThought, MessageFile, UploadFile
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow_run_agg import WorkflowRunAgg
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.tool_fixtures import make_runtime_tool


def _message(
    *,
    message_id: str = "msg_current",
    conversation_id: str = "conv1",
    query: str = "hello",
    answer: str = "",
) -> Message:
    message = Message(
        id=message_id,
        app_id="app1",
        conversation_id=conversation_id,
        query=query,
        message={"role": "user", "content": query},
        answer=answer,
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id="user",
    )
    message._inputs = {}
    return message


def _conversation(*, app_model_config_id: str | None = None) -> Conversation:
    conversation = Conversation(
        id="conv1",
        app_id="app1",
        app_model_config_id=app_model_config_id,
        mode=AppMode.AGENT_CHAT,
        name="Conversation",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id="user",
        is_deleted=False,
    )
    conversation._inputs = {}
    return conversation


def _thought(
    *,
    thought_id: str,
    message_id: str = "m1",
    tool: str | None = None,
    tool_input: str | None = None,
    observation: str | None = None,
    thought: str = "thinking",
) -> MessageAgentThought:
    row = MessageAgentThought(
        message_id=message_id,
        position=1,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user",
        thought=thought,
        tool=tool,
        tool_input=tool_input,
        observation=observation,
        tool_labels_str="{}",
        tool_meta_str="{}",
    )
    row.id = thought_id
    return row


def _persist_history(session: Session, *messages: Message, thoughts: list[MessageAgentThought] | None = None) -> None:
    session.add_all([_conversation(), *messages, *(thoughts or [])])
    session.commit()


def _app_config(
    *,
    simple_prompt_template: str | None = "",
    agent: AgentEntity | None = None,
    dataset: DatasetEntity | None = None,
    additional_features: AppAdditionalFeatures | None = None,
) -> AgentChatAppConfig:
    return AgentChatAppConfig(
        tenant_id="tenant",
        app_id="app1",
        app_mode=AppMode.AGENT_CHAT,
        app_model_config_from=EasyUIBasedAppModelConfigFrom.ARGS,
        app_model_config_dict={},
        model=ModelConfigEntity(provider="provider", model="model"),
        prompt_template=PromptTemplateEntity(
            prompt_type=PromptTemplateEntity.PromptType.SIMPLE,
            simple_prompt_template=simple_prompt_template,
        ),
        agent=agent,
        dataset=dataset,
        additional_features=additional_features,
    )


def _app_generate(
    *,
    app_config: AgentChatAppConfig | None = None,
    files: list[File] | None = None,
) -> AgentChatAppGenerateEntity:
    """Given optional valid config and files, return a complete entity without I/O."""

    return AgentChatAppGenerateEntity(
        task_id="task",
        model_conf=make_model_config(provider="provider", model="model", mode="chat"),
        app_config=app_config or _app_config(),
        inputs={},
        files=files or [],
        user_id="user",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
    )


def _agent_tool(tool_name: str) -> AgentToolEntity:
    return AgentToolEntity(
        provider_type=ToolProviderType.BUILT_IN,
        provider_id="provider",
        tool_name=tool_name,
    )


def _agent(*tools: AgentToolEntity) -> AgentEntity:
    return AgentEntity(
        provider="provider",
        model="model",
        strategy=AgentEntity.Strategy.FUNCTION_CALLING,
        tools=list(tools),
    )


def _tool_entity(name: str) -> ToolEntity:
    return ToolEntity(
        identity=ToolIdentity(
            author="author",
            name=name,
            label=I18nObject(en_US=name),
            provider="provider",
        ),
        description=ToolDescription(
            human=I18nObject(en_US="Description"),
            llm="desc",
        ),
    )


def _dataset_tool(name: str) -> DatasetRetrieverTool:
    return DatasetRetrieverTool(
        entity=_tool_entity(name),
        runtime=ToolRuntime(tenant_id="tenant"),
        retrieval_tool=DatasetQueryTool(
            tenant_id="tenant",
            app_id="app1",
            user_id="user",
            user_from=CreatorUserRole.ACCOUNT.value,
            dataset_id="dataset",
            return_resource=False,
            retriever_from="dev",
            knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
            retrieve_config=DatasetRetrieveConfigEntity(
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.SINGLE,
            ),
            metadata_inputs={},
        ),
    )


@pytest.fixture
def database_session(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """Bind legacy global-session writes to a real SQLite Session."""

    monkeypatch.setattr(module.db, "session", sqlite_session)
    return sqlite_session


@pytest.fixture
def queue_manager(mocker: MockerFixture) -> MessageBasedAppQueueManager:
    mocker.patch("core.app.apps.base_app_queue_manager.redis_client.setex")
    return MessageBasedAppQueueManager(
        task_id="task",
        user_id="user",
        invoke_from=InvokeFrom.DEBUGGER,
        conversation_id="conv1",
        app_mode=AppMode.AGENT_CHAT,
        message_id="msg_current",
    )


@pytest.fixture
def runner(
    sqlite_session: Session, mocker: MockerFixture, queue_manager: MessageBasedAppQueueManager
) -> BaseAgentRunner:
    app_config = _app_config()
    model_config = make_model_config(provider="provider", model="model", mode="chat")
    model_instance = ModelInstance(
        provider_model_bundle=model_config.provider_model_bundle,
        model=model_config.model,
        credentials=model_config.credentials,
    )
    mocker.patch.object(model_instance.model_type_instance, "get_model_schema", return_value=None)

    return BaseAgentRunner(
        execution_driver=WorkflowRunAgg.run,
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        session=sqlite_session,
        tenant_id="tenant",
        application_generate_entity=_app_generate(app_config=app_config),
        conversation=_conversation(),
        app_config=app_config,
        model_config=model_config,
        config=_agent(),
        queue_manager=queue_manager,
        message=_message(),
        user_id="user",
        model_instance=model_instance,
    )


def _tool(name: str, parameter_names: list[str]) -> Tool:
    tool = make_runtime_tool(
        base_params=[
            ToolParameter(
                name=parameter_name,
                label=I18nObject(en_US=parameter_name),
                human_description=I18nObject(en_US="desc"),
                llm_description="desc",
                type=ToolParameter.ToolParameterType.STRING,
                form=ToolParameter.ToolParameterForm.LLM,
                required=True,
            )
            for parameter_name in parameter_names
        ],
        runtime_params=[],
    )
    tool.entity.identity.name = name
    return tool


@pytest.mark.parametrize(("template", "expected"), [(None, ""), ("abc", "abc")])
def test_repack_replaces_only_a_missing_prompt_template(
    runner: BaseAgentRunner, template: str | None, expected: str
) -> None:
    entity = _app_generate(app_config=_app_config(simple_prompt_template=template))
    result = runner._repack_app_generate_entity(entity)
    assert result.app_config.prompt_template.simple_prompt_template == expected


def test_update_prompt_tool_replaces_parameters(runner: BaseAgentRunner) -> None:
    tool = _tool("tool", ["p1"])
    schema = {
        "type": "object",
        "properties": {"p1": {"type": "string", "description": "desc"}},
        "required": ["p1"],
    }
    prompt_tool = PromptMessageTool(name="tool", description="", parameters={"properties": {}, "required": []})

    result = runner.update_prompt_message_tool(tool, prompt_tool)

    assert result.parameters == schema


@pytest.mark.parametrize(("files", "expected_files"), [(["f1"], '["f1"]'), ([], "")])
def test_create_agent_thought_persists_row(
    runner: BaseAgentRunner,
    database_session: Session,
    files: list[str],
    expected_files: str,
) -> None:
    thought_id = runner.create_agent_thought("message-1", "message", "tool", "input", files)

    stored = database_session.get(MessageAgentThought, thought_id)
    assert stored is not None
    assert stored.message_id == "message-1"
    assert stored.message == "message"
    assert stored.tool == "tool"
    assert stored.tool_input == "input"
    assert stored.message_files == expected_files
    assert stored.position == 1
    assert runner.agent_thought_count == 1


def _persist_thought(session: Session, *, tool: str = "tool1;tool2") -> MessageAgentThought:
    thought = _thought(thought_id="thought-1", tool=tool, thought="")
    session.add(thought)
    session.commit()
    return thought


def test_save_agent_thought_rejects_missing_row(runner: BaseAgentRunner, database_session: Session) -> None:
    assert database_session.get(MessageAgentThought, "missing") is None
    with pytest.raises(ValueError, match="agent thought not found"):
        runner.save_agent_thought("missing", None, None, None, None, None, None, [], None)


def test_save_agent_thought_full_update(
    runner: BaseAgentRunner,
    database_session: Session,
    mocker: MockerFixture,
) -> None:
    thought = _persist_thought(database_session)
    label = I18nObject(en_US="label")
    mocker.patch.object(module.ToolManager, "get_tool_label", return_value=label)
    usage = LLMUsage(
        prompt_tokens=1,
        prompt_price_unit=Decimal("0.1"),
        prompt_unit_price=Decimal("0.1"),
        prompt_price=Decimal("0.1"),
        completion_tokens=2,
        completion_price_unit=Decimal("0.2"),
        completion_unit_price=Decimal("0.2"),
        completion_price=Decimal("0.2"),
        total_tokens=3,
        total_price=Decimal("0.3"),
        currency="USD",
        latency=0,
    )

    runner.save_agent_thought(
        thought.id,
        "tool1;tool2",
        {"a": 1},
        "thought",
        {"b": 2},
        {"meta": 1},
        "answer",
        ["f1"],
        usage,
    )

    stored = database_session.get(MessageAgentThought, thought.id)
    assert stored is not None
    assert stored.thought == "thought"
    assert stored.answer == "answer"
    assert stored.message_token == 1
    assert stored.answer_token == 2
    assert stored.tokens == 3
    assert stored.tool_input == '{"a": 1}'
    assert stored.observation == '{"b": 2}'
    assert stored.message_files == '["f1"]'
    assert stored.tool_meta_str == '{"meta": 1}'
    assert json.loads(stored.tool_labels_str) == {"tool1": label.to_dict(), "tool2": label.to_dict()}


def test_save_agent_thought_uses_label_fallback(
    runner: BaseAgentRunner,
    database_session: Session,
    mocker: MockerFixture,
) -> None:
    thought = _persist_thought(database_session, tool="unknown_tool")
    mocker.patch.object(module.ToolManager, "get_tool_label", return_value=None)

    runner.save_agent_thought(thought.id, None, None, None, None, None, None, [], None)

    stored = database_session.get(MessageAgentThought, thought.id)
    assert stored is not None
    assert json.loads(stored.tool_labels_str) == {"unknown_tool": {"en_US": "unknown_tool", "zh_Hans": "unknown_tool"}}


def test_save_agent_thought_preserves_existing_labels(
    runner: BaseAgentRunner,
    database_session: Session,
) -> None:
    thought = _persist_thought(database_session, tool="tool1")
    thought.tool_labels_str = json.dumps({"tool1": {"en_US": "existing"}})
    database_session.commit()

    runner.save_agent_thought(thought.id, None, None, None, None, None, None, [], None)

    stored = database_session.get(MessageAgentThought, thought.id)
    assert stored is not None
    assert json.loads(stored.tool_labels_str) == {"tool1": {"en_US": "existing"}}


def test_save_agent_thought_serialization_fallbacks(
    runner: BaseAgentRunner,
    database_session: Session,
    mocker: MockerFixture,
) -> None:
    thought = _persist_thought(database_session, tool="tool1;;")
    mocker.patch.object(module.ToolManager, "get_tool_label", return_value=None)
    tool_input = {"a": 1}
    observation = {"b": 2}
    tool_meta = {"c": 3}
    real_dumps = json.dumps

    def dumps_side_effect(value: object, *, ensure_ascii: bool = True) -> str:
        if value in (tool_input, observation, tool_meta) and ensure_ascii is False:
            raise TypeError("fail")
        return real_dumps(value, ensure_ascii=ensure_ascii)

    mocker.patch.object(module.json, "dumps", side_effect=dumps_side_effect)

    runner.save_agent_thought(
        thought.id,
        "tool1;;",
        tool_input,
        None,
        observation,
        tool_meta,
        None,
        [],
        None,
    )

    stored = database_session.get(MessageAgentThought, thought.id)
    assert stored is not None
    assert stored.tool_input == '{"a": 1}'
    assert stored.observation == '{"b": 2}'
    assert stored.tool_meta_str == '{"c": 3}'
    assert json.loads(stored.tool_labels_str) == {"tool1": {"en_US": "tool1", "zh_Hans": "tool1"}}


@pytest.mark.parametrize("messages_ids", [None, []])
def test_save_agent_thought_accepts_empty_message_ids(
    runner: BaseAgentRunner,
    database_session: Session,
    messages_ids: list[str] | None,
) -> None:
    thought = _persist_thought(database_session)
    runner.save_agent_thought(thought.id, None, None, None, None, "meta_string", None, messages_ids, None)  # type: ignore[arg-type]

    stored = database_session.get(MessageAgentThought, thought.id)
    assert stored is not None
    assert stored.tool_meta_str == "meta_string"
    assert stored.message_files is None


def _message_file(
    *,
    message_id: str = "m1",
    belongs_to: MessageFileBelongsTo = MessageFileBelongsTo.ASSISTANT,
    upload_file_id: str = "upload-1",
) -> MessageFile:
    return MessageFile(
        message_id=message_id,
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user",
        belongs_to=belongs_to,
        upload_file_id=upload_file_id,
    )


def _file_enabled_app_model_config() -> AppModelConfig:
    return AppModelConfig(
        app_id="app1",
        file_upload=json.dumps(
            {
                "enabled": True,
                "allowed_file_types": [FileType.IMAGE],
                "allowed_file_extensions": [".png"],
                "allowed_file_upload_methods": [FileTransferMethod.LOCAL_FILE],
                "number_limits": 1,
                "image": {"detail": "low"},
            }
        ),
    )


def _upload_file() -> UploadFile:
    return UploadFile(
        tenant_id="tenant",
        storage_type=StorageType.LOCAL,
        key="image.png",
        name="image.png",
        size=1,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user",
        created_at=datetime.now(),
        used=False,
    )


def test_organize_user_prompt_without_files(runner: BaseAgentRunner, sqlite_session: Session) -> None:
    result = runner.organize_agent_user_prompt(_message(message_id="m1"), session=sqlite_session)
    assert result.content == "hello"


def test_organize_user_prompt_with_files_but_no_config(runner: BaseAgentRunner, sqlite_session: Session) -> None:
    sqlite_session.add(_message_file())
    sqlite_session.commit()

    result = runner.organize_agent_user_prompt(_message(message_id="m1"), session=sqlite_session)

    assert result.content == "hello"


def test_organize_user_prompt_uses_file_config(
    runner: BaseAgentRunner,
    sqlite_session: Session,
) -> None:
    config = _file_enabled_app_model_config()
    sqlite_session.add_all([config, _conversation(app_model_config_id=config.id), _message_file()])
    sqlite_session.commit()

    result = runner.organize_agent_user_prompt(
        _message(message_id="m1"),
        session=sqlite_session,
    )

    assert result.content == "hello"


def test_organize_user_prompt_builds_file_content(
    runner: BaseAgentRunner,
    sqlite_session: Session,
    mocker: MockerFixture,
) -> None:
    config = _file_enabled_app_model_config()
    upload_file = _upload_file()
    message_file = _message_file(
        belongs_to=MessageFileBelongsTo.USER,
        upload_file_id=upload_file.id,
    )
    sqlite_session.add_all([config, _conversation(app_model_config_id=config.id), upload_file, message_file])
    sqlite_session.commit()
    mocker.patch.object(storage, "load", return_value=b"image")

    result = runner.organize_agent_user_prompt(
        _message(message_id="m1"),
        session=sqlite_session,
    )

    assert isinstance(result.content, list)
    assert isinstance(result.content[0], module.ImagePromptMessageContent)
    assert isinstance(result.content[-1], module.TextPromptMessageContent)


def test_organize_history_empty_preserves_system_prompt(runner: BaseAgentRunner, sqlite_session: Session) -> None:
    system_message = module.SystemPromptMessage(content="sys")
    result = runner.organize_agent_history([system_message], session=sqlite_session)
    assert result == [system_message]


def test_organize_history_with_answer_only(runner: BaseAgentRunner, sqlite_session: Session) -> None:
    _persist_history(sqlite_session, _message(message_id="m1", answer="answer"))
    result = runner.organize_agent_history([], session=sqlite_session)
    assert result == [
        module.UserPromptMessage(content="hello"),
        module.AssistantPromptMessage(content="answer"),
    ]


def test_organize_history_skips_current_message(runner: BaseAgentRunner, sqlite_session: Session) -> None:
    _persist_history(sqlite_session, _message(message_id="msg_current", answer="answer"))
    result = runner.organize_agent_history([], session=sqlite_session)
    assert result == []


@pytest.mark.parametrize(
    ("tool", "tool_input", "observation", "expected_calls"),
    [
        ("tool1", "invalid", "invalid", [("tool1", "{}", "invalid")]),
        (";", None, None, [("", "{}", None), ("", "{}", None)]),
        ("tool1", None, None, [("tool1", "{}", None)]),
        ("tool1", '{"tool1": {}}', '{"tool1": {"result": 1}}', [("tool1", "{}", '{"result": 1}')]),
        (
            "tool1;tool2",
            '{"tool1": {"q": 1}, "tool2": {}}',
            '{"tool1": "o1", "tool2": "o2"}',
            [("tool1", '{"q": 1}', "o1"), ("tool2", "{}", "o2")],
        ),
    ],
)
def test_organize_history_reconstructs_tool_flows(
    runner: BaseAgentRunner,
    sqlite_session: Session,
    tool: str,
    tool_input: str | None,
    observation: str | None,
    expected_calls: list[tuple[str, str, str | None]],
) -> None:
    message = _message(message_id="m2")
    thought = _thought(
        thought_id="thought-1",
        message_id=message.id,
        tool=tool,
        tool_input=tool_input,
        observation=observation,
    )
    _persist_history(sqlite_session, message, thoughts=[thought])

    result = runner.organize_agent_history([], session=sqlite_session)

    user, assistant, *responses = result
    assert user == module.UserPromptMessage(content="hello")
    assert isinstance(assistant, module.AssistantPromptMessage)
    assert assistant.content == "thinking"
    call_ids = [
        str(uuid5(NAMESPACE_OID, f"thought-1:{index}:{name}")) for index, (name, _, _) in enumerate(expected_calls)
    ]
    assert [(call.id, call.function.name, call.function.arguments) for call in assistant.tool_calls] == [
        (call_id, name, arguments) for call_id, (name, arguments, _) in zip(call_ids, expected_calls, strict=True)
    ]
    assert responses == [
        module.ToolPromptMessage(tool_call_id=call_id, name=name, content=output)
        for call_id, (name, _, output) in zip(call_ids, expected_calls, strict=True)
    ]


def test_organize_history_reuses_stable_tool_call_ids(
    runner: BaseAgentRunner,
    sqlite_session: Session,
) -> None:
    message = _message(message_id="m2")
    thought = _thought(
        thought_id="thought-1",
        message_id=message.id,
        tool="tool1;tool2",
        tool_input=json.dumps({"tool1": {}, "tool2": {}}),
        observation=json.dumps({"tool1": "o1", "tool2": "o2"}),
    )
    _persist_history(sqlite_session, message, thoughts=[thought])

    first = runner.organize_agent_history([], session=sqlite_session)
    second = runner.organize_agent_history([], session=sqlite_session)

    def tool_call_ids(messages: list[module.PromptMessage]) -> tuple[list[str], list[str]]:
        call_ids = [
            tool_call.id
            for prompt in messages
            if isinstance(prompt, module.AssistantPromptMessage)
            for tool_call in prompt.tool_calls or []
        ]
        response_ids = [prompt.tool_call_id for prompt in messages if isinstance(prompt, module.ToolPromptMessage)]
        return call_ids, response_ids

    first_call_ids, first_response_ids = tool_call_ids(first)
    second_call_ids, second_response_ids = tool_call_ids(second)

    assert first_call_ids == second_call_ids
    assert first_call_ids == first_response_ids == second_response_ids
    assert len(set(first_call_ids)) == 2


def test_ordered_history_repairs_blank_and_duplicate_ids_without_replacing_valid_ids(
    runner: BaseAgentRunner, sqlite_session: Session
) -> None:
    message = _message(message_id="m2")
    # Provider IDs can themselves be the generated UUID for an earlier or later position.
    occupied = str(uuid5(NAMESPACE_OID, "thought-1:1:search"))
    reserved = str(uuid5(NAMESPACE_OID, "thought-1:2:search"))
    ids = [occupied, "", "  ", "original", "original", reserved]
    thought = _thought(thought_id="thought-1", message_id=message.id, tool=";".join(["search"] * len(ids)))
    records = [
        {
            "tool_call_id": call_id,
            "tool_name": "search",
            "input": {"query": index},
            "output": f"result-{index}",
            "meta": {"time_cost": index},
        }
        for index, call_id in enumerate(ids)
    ]
    thought.tool_process_data = json.dumps({"fc_tool_calls_v1": records})
    _persist_history(sqlite_session, message, thoughts=[thought])

    first = runner.organize_agent_history([], session=sqlite_session)
    assert runner.organize_agent_history([], session=sqlite_session) == first
    _, assistant, *responses = first
    assert isinstance(assistant, module.AssistantPromptMessage)
    replay_ids = [call.id for call in assistant.tool_calls]
    assert len(set(replay_ids)) == len(ids)
    assert all(call_id.strip() for call_id in replay_ids)
    assert replay_ids[0] == occupied
    assert replay_ids[3] == "original"
    assert replay_ids[4] == str(uuid5(NAMESPACE_OID, "thought-1:4:search"))
    assert replay_ids[5] == reserved
    assert [json.loads(call.function.arguments) for call in assistant.tool_calls] == [r["input"] for r in records]
    assert responses == [
        module.ToolPromptMessage(tool_call_id=call_id, name="search", content=f"result-{index}")
        for index, call_id in enumerate(replay_ids)
    ]
    assert thought.ordered_tool_calls == records


@pytest.mark.parametrize("process_data", [None, "broken", '{"fc_tool_calls_v1": []}'])
def test_legacy_repeated_names_replay_by_name_with_distinct_stable_ids(
    runner: BaseAgentRunner, sqlite_session: Session, process_data: str | None
) -> None:
    message = _message(message_id="m2")
    thought = _thought(
        thought_id="thought-1",
        message_id=message.id,
        tool="search;search",
        tool_input=json.dumps({"search": [{"query": "last"}]}),
        observation=json.dumps({"search": "only surviving result"}),
    )
    thought.tool_process_data = process_data
    _persist_history(sqlite_session, message, thoughts=[thought])

    _, assistant, *responses = runner.organize_agent_history([], session=sqlite_session)

    assert isinstance(assistant, module.AssistantPromptMessage)
    ids = [str(uuid5(NAMESPACE_OID, f"thought-1:{index}:search")) for index in range(2)]
    assert [call.id for call in assistant.tool_calls] == ids
    assert [json.loads(call.function.arguments) for call in assistant.tool_calls] == [[{"query": "last"}]] * 2
    assert responses == [
        module.ToolPromptMessage(tool_call_id=call_id, name="search", content="only surviving result")
        for call_id in ids
    ]


def test_organize_history_without_tool_name(runner: BaseAgentRunner, sqlite_session: Session) -> None:
    message = _message(message_id="m3")
    thought = _thought(thought_id="thought-1", message_id=message.id, tool=None)
    _persist_history(sqlite_session, message, thoughts=[thought])

    result = runner.organize_agent_history([], session=sqlite_session)

    assert result == [
        module.UserPromptMessage(content="hello"),
        module.AssistantPromptMessage(content="thinking"),
    ]


def test_convert_tool_to_prompt_message_tool(runner: BaseAgentRunner, mocker: MockerFixture) -> None:
    tool = _agent_tool("tool1")
    tool_entity = _tool("tool1", ["param1"])
    schema = {
        "type": "object",
        "properties": {"param1": {"type": "string", "description": "desc"}},
        "required": ["param1"],
    }
    mocker.patch.object(module.ToolManager, "get_agent_tool_runtime", return_value=tool_entity)

    prompt_tool, entity = runner._convert_tool_to_prompt_message_tool(tool)

    assert entity is tool_entity
    assert prompt_tool.parameters == schema


def test_convert_dataset_retriever_tool(runner: BaseAgentRunner) -> None:
    dataset_tool = _dataset_tool("ds")

    prompt = runner._convert_dataset_retriever_tool_to_prompt_message_tool(dataset_tool)

    assert prompt.name == "ds"
    assert prompt.parameters["required"] == ["query"]


def test_init_prompt_tools_adds_agent_and_dataset_tools(runner: BaseAgentRunner, mocker: MockerFixture) -> None:
    agent_tool = _agent_tool("agent_tool")
    agent_runtime = _tool("agent_tool", [])
    mocker.patch.object(module.ToolManager, "get_agent_tool_runtime", return_value=agent_runtime)
    dataset_tool = _dataset_tool("dataset_tool")
    runner.app_config.agent = _agent(agent_tool)
    runner.dataset_tools = [dataset_tool]

    tools, prompts = runner._init_prompt_tools()

    assert tools == {"agent_tool": agent_runtime, "dataset_tool": dataset_tool}
    assert len(prompts) == 2


def test_init_prompt_tools_skips_deleted_agent_tool(runner: BaseAgentRunner, mocker: MockerFixture) -> None:
    agent_tool = _agent_tool("bad_tool")
    runner.app_config.agent = _agent(agent_tool)
    mocker.patch.object(module.ToolManager, "get_agent_tool_runtime", side_effect=Exception)

    tools, prompts = runner._init_prompt_tools()

    assert tools == {}
    assert prompts == []


def test_init_uses_real_session_for_count_and_dependencies(
    sqlite_session: Session,
    mocker: MockerFixture,
    queue_manager: MessageBasedAppQueueManager,
) -> None:
    """Given a real session and complete file model, retain files and initialize agent dependencies."""
    sqlite_session.add_all(
        [
            _thought(thought_id="thought-1", message_id="msg1"),
            _thought(thought_id="thought-2", message_id="msg1"),
            _thought(thought_id="decoy-thought", message_id="other-message"),
        ]
    )
    sqlite_session.commit()
    get_dataset_tools = mocker.patch.object(
        module.DatasetRetrieverTool,
        "get_dataset_tools",
        return_value=["ds_tool"],
    )
    model_config = make_model_config(provider="provider", model="m", mode="chat")
    model_config.model_schema.features = [module.ModelFeature.STREAM_TOOL_CALL, module.ModelFeature.VISION]
    model_instance = ModelInstance(
        provider_model_bundle=model_config.provider_model_bundle,
        model=model_config.model,
        credentials=model_config.credentials,
    )
    mocker.patch.object(model_instance.model_type_instance, "get_model_schema", return_value=model_config.model_schema)
    app_config = _app_config(
        dataset=DatasetEntity(
            dataset_ids=["d1"],
            retrieve_config=DatasetRetrieveConfigEntity(
                retrieve_strategy=DatasetRetrieveConfigEntity.RetrieveStrategy.MULTIPLE,
            ),
        ),
        additional_features=AppAdditionalFeatures(show_retrieve_source=True),
    )
    file = File(type=FileType.IMAGE, transfer_method=FileTransferMethod.LOCAL_FILE, reference="file1")
    app_generate = _app_generate(app_config=app_config, files=[file])
    message = _message(message_id="msg1")
    knowledge_retrieval = create_autospec(KnowledgeRetriever, instance=True, spec_set=True)

    initialized = BaseAgentRunner(
        execution_driver=WorkflowRunAgg.run,
        knowledge_retrieval=knowledge_retrieval,
        session=sqlite_session,
        tenant_id="tenant",
        application_generate_entity=app_generate,
        conversation=_conversation(),
        app_config=app_config,
        model_config=model_config,
        config=_agent(),
        queue_manager=queue_manager,
        message=message,
        user_id="user",
        model_instance=model_instance,
    )

    assert initialized.stream_tool_call is True
    assert initialized.files == [file]
    assert initialized.dataset_tools == ["ds_tool"]
    assert initialized.agent_thought_count == 2
    assert initialized.history_prompt_messages == []
    assert get_dataset_tools.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval
    assert "session" not in get_dataset_tools.call_args.kwargs


def test_init_filters_files_by_type_not_vision(
    database_session: Session,
    mocker: MockerFixture,
    queue_manager: MessageBasedAppQueueManager,
) -> None:
    """Regression test for https://github.com/langgenius/dify/issues/39431

    Documents should be kept when the model supports DOCUMENT, even if it
    does not support VISION. The old code gated all files on VISION alone.
    """
    from graphon.file.enums import FileTransferMethod, FileType
    from graphon.file.models import File

    mocker.patch.object(BaseAgentRunner, "organize_agent_history", return_value=[])
    mocker.patch.object(module.DatasetRetrieverTool, "get_dataset_tools", return_value=[])

    app_config = _app_config()
    model_config = make_model_config(provider="provider", model="model", mode="chat")
    model_instance = ModelInstance(
        provider_model_bundle=model_config.provider_model_bundle,
        model=model_config.model,
        credentials=model_config.credentials,
    )
    # Real schema object: the model supports DOCUMENT but NOT VISION.
    model_schema = AIModelEntity(
        model=model_config.model,
        label=model_config.model_schema.label,
        model_type=ModelType.LLM,
        fetch_from=model_config.model_schema.fetch_from,
        model_properties={},
        features=[ModelFeature.DOCUMENT],
    )
    mocker.patch.object(model_instance.model_type_instance, "get_model_schema", return_value=model_schema)

    doc_file = File(
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        upload_file_id="doc1",
        url="http://x",
    )
    image_file = File(
        file_type=FileType.IMAGE,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        upload_file_id="img1",
        url="http://y",
    )
    app_generate = _app_generate(app_config=app_config, files=[doc_file, image_file])

    runner = BaseAgentRunner(
        session=database_session,
        tenant_id="tenant",
        application_generate_entity=app_generate,
        conversation=_conversation(),
        app_config=app_config,
        model_config=model_config,
        config=_agent(),
        queue_manager=queue_manager,
        message=_message(message_id="msg1"),
        user_id="user",
        model_instance=model_instance,
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        execution_driver=WorkflowRunAgg.run,
    )

    # Document file should be kept; image file should be filtered out
    assert doc_file in runner.files
    assert image_file not in runner.files
    assert len(runner.files) == 1
