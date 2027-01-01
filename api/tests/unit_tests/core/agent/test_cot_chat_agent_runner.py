import json
from collections.abc import Mapping
from typing import override

import pytest
from sqlalchemy.orm import Session

from core.agent.cot_chat_agent_runner import CotChatAgentRunner
from core.agent.entities import AgentEntity, AgentPromptEntity, AgentScratchpadUnit
from core.app.app_config.entities import (
    EasyUIBasedAppModelConfigFrom,
    ModelConfigEntity,
    PromptTemplateEntity,
)
from core.app.apps.agent_chat.app_config_manager import AgentChatAppConfig
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import AgentChatAppGenerateEntity, InvokeFrom, UserFrom
from core.model_manager import ModelInstance
from core.plugin.impl.model import PluginModelClient
from core.plugin.impl.model_runtime import PluginModelRuntime
from core.plugin.plugin_service import PluginService
from extensions.ext_application_services import ApplicationServices
from graphon.file import File, FileTransferMethod, FileType, FileUploadConfig, ImageConfig
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    ImagePromptMessageContent,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
    UserPromptMessage,
)
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelType
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from models.model import AppMode, Conversation, Message
from services.workflow_run_agg import WorkflowRunAgg
from tests.helpers.unit.core.model_fixtures import make_model_config


def _agent(*, prompt: AgentPromptEntity | None) -> AgentEntity:
    return AgentEntity(
        provider="provider",
        model="model",
        strategy=AgentEntity.Strategy.CHAIN_OF_THOUGHT,
        prompt=prompt,
    )


def _app_config(*, agent: AgentEntity | None = None) -> AgentChatAppConfig:
    return AgentChatAppConfig(
        tenant_id="tenant-id",
        app_id="app-id",
        app_mode=AppMode.AGENT_CHAT,
        app_model_config_from=EasyUIBasedAppModelConfigFrom.ARGS,
        app_model_config_dict={},
        model=ModelConfigEntity(provider="provider", model="model"),
        prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
        agent=agent,
    )


def _generate_entity(*, file_upload_config: FileUploadConfig | None = None) -> AgentChatAppGenerateEntity:
    return AgentChatAppGenerateEntity(
        task_id="task-id",
        model_conf=make_model_config(provider="provider", model="model", mode="chat"),
        app_config=_app_config(),
        inputs={},
        files=[],
        user_id="user-id",
        user_from=UserFrom.ACCOUNT,
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        file_upload_config=file_upload_config,
    )


def _file(file_type: FileType) -> File:
    return File(type=file_type, transfer_method=FileTransferMethod.LOCAL_FILE, reference="file1")


def _tool(*, name: str) -> PromptMessageTool:
    return PromptMessageTool(name=name, description=name, parameters={})


class _DeclaredSchemaRuntime(PluginModelRuntime):
    """Serve a declared model schema instead of asking the plugin daemon."""

    def __init__(self, model_schema: AIModelEntity) -> None:
        super().__init__(tenant_id="tenant-id", user_id=None, client=PluginModelClient(), plugin_service=PluginService)
        self.model_schema = model_schema

    @override
    def get_model_schema(
        self, *, provider: str, model_type: ModelType, model: str, credentials: Mapping[str, object]
    ) -> AIModelEntity | None:
        return self.model_schema


@pytest.fixture
def runner(
    sqlite_session: Session,
    agent_records: tuple[Conversation, Message],
    agent_queue_manager: MessageBasedAppQueueManager,
    application_service_graph: ApplicationServices,
) -> CotChatAgentRunner:
    """Build the real runner over persisted conversation rows.

    ``run`` assigns the react state before organizing prompts; the test sets the
    same attributes up front so ``_organize_*`` can be exercised in isolation.
    """

    conversation, message = agent_records
    app_config = _app_config(
        agent=_agent(prompt=AgentPromptEntity(first_prompt="{{instruction}}", next_iteration="next")),
    )
    model_config = make_model_config(provider="provider", model="model", mode="chat")
    provider_model_bundle = model_config.provider_model_bundle.model_copy(
        update={
            "model_type_instance": LargeLanguageModel(
                provider_schema=model_config.provider_model_bundle.configuration.provider,
                model_runtime=_DeclaredSchemaRuntime(model_config.model_schema),
            )
        }
    )
    model_instance = ModelInstance(
        provider_model_bundle=provider_model_bundle,
        model=model_config.model,
        credentials=model_config.credentials,
    )

    runner = CotChatAgentRunner(
        execution_driver=WorkflowRunAgg.run,
        knowledge_retrieval=application_service_graph.knowledge.retrieval,
        session=sqlite_session,
        tenant_id="tenant-id",
        application_generate_entity=_generate_entity(),
        conversation=conversation,
        app_config=app_config,
        model_config=model_config,
        config=_agent(prompt=None),
        queue_manager=agent_queue_manager,
        message=message,
        user_id="user-id",
        model_instance=model_instance,
    )
    runner._instruction = "test_instruction"
    runner._prompt_messages_tools = [_tool(name="tool1"), _tool(name="tool2")]
    runner._init_react_state("user query")
    return runner


class TestOrganizeSystemPrompt:
    def test_organize_system_prompt_success(self, runner: CotChatAgentRunner) -> None:
        first_prompt = "Instruction: {{instruction}}, Tools: {{tools}}, Names: {{tool_names}}"
        runner.app_config = _app_config(
            agent=_agent(prompt=AgentPromptEntity(first_prompt=first_prompt, next_iteration="next")),
        )
        tools: list[dict[str, object]] = [
            {"name": "tool1", "description": "tool1", "parameters": {}},
            {"name": "tool2", "description": "tool2", "parameters": {}},
        ]

        assert runner._organize_system_prompt() == SystemPromptMessage(
            content=f"Instruction: test_instruction, Tools: {json.dumps(tools)}, Names: tool1, tool2"
        )

    def test_organize_system_prompt_missing_agent(self, runner: CotChatAgentRunner) -> None:
        runner.app_config = _app_config(agent=None)
        with pytest.raises(AssertionError):
            runner._organize_system_prompt()

    def test_organize_system_prompt_missing_prompt(self, runner: CotChatAgentRunner) -> None:
        runner.app_config = _app_config(agent=_agent(prompt=None))
        with pytest.raises(AssertionError):
            runner._organize_system_prompt()


class TestOrganizeUserQuery:
    def test_organize_user_query_no_files(self, runner: CotChatAgentRunner) -> None:
        runner.files = []
        assert runner._organize_user_query("query", []) == [UserPromptMessage(content="query")]

    @pytest.mark.parametrize(
        ("file_upload_config", "expected_detail"),
        [
            pytest.param(None, ImagePromptMessageContent.DETAIL.LOW, id="default-detail"),
            pytest.param(
                FileUploadConfig(image_config=ImageConfig(detail=ImagePromptMessageContent.DETAIL.HIGH)),
                ImagePromptMessageContent.DETAIL.HIGH,
                id="configured-detail",
            ),
        ],
    )
    def test_organize_user_query_with_image_file(
        self,
        runner: CotChatAgentRunner,
        monkeypatch: pytest.MonkeyPatch,
        file_upload_config: FileUploadConfig | None,
        expected_detail: ImagePromptMessageContent.DETAIL,
    ) -> None:
        image = _file(FileType.IMAGE)

        def to_prompt_message_content(
            file: File, *, image_detail_config: ImagePromptMessageContent.DETAIL
        ) -> ImagePromptMessageContent:
            assert file == image
            return ImagePromptMessageContent(
                url=f"http://test/{file.reference}", format="png", mime_type="image/png", detail=image_detail_config
            )

        monkeypatch.setattr(
            "core.agent.cot_chat_agent_runner.file_manager.to_prompt_message_content", to_prompt_message_content
        )
        runner.files = [image]
        runner.application_generate_entity = _generate_entity(file_upload_config=file_upload_config)

        assert runner._organize_user_query("query", []) == [
            UserPromptMessage(
                content=[
                    ImagePromptMessageContent(
                        url="http://test/file1", format="png", mime_type="image/png", detail=expected_detail
                    ),
                    TextPromptMessageContent(data="query"),
                ]
            )
        ]

    def test_organize_user_query_with_text_file_no_config(
        self, runner: CotChatAgentRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        document = _file(FileType.DOCUMENT)

        def to_prompt_message_content(
            file: File, *, image_detail_config: ImagePromptMessageContent.DETAIL
        ) -> TextPromptMessageContent:
            assert file == document
            return TextPromptMessageContent(data=f"{file.type} {file.reference} {image_detail_config}")

        monkeypatch.setattr(
            "core.agent.cot_chat_agent_runner.file_manager.to_prompt_message_content", to_prompt_message_content
        )
        runner.files = [document]
        runner.application_generate_entity = _generate_entity(file_upload_config=None)

        assert runner._organize_user_query("query", []) == [
            UserPromptMessage(
                content=[
                    TextPromptMessageContent(data="document file1 low"),
                    TextPromptMessageContent(data="query"),
                ]
            )
        ]


class TestOrganizePromptMessages:
    def test_no_scratchpad(self, runner: CotChatAgentRunner) -> None:
        assert runner._organize_prompt_messages() == [
            SystemPromptMessage(content="test_instruction"),
            UserPromptMessage(content="user query"),
        ]
        assert runner._historic_prompt_messages == []

    @pytest.mark.parametrize(
        ("scratchpad", "expected"),
        [
            pytest.param([AgentScratchpadUnit(agent_response="done")], "Final Answer: done", id="final"),
            pytest.param(
                [
                    AgentScratchpadUnit(
                        thought="thinking",
                        action_str="action",
                        observation="observe",
                        action=AgentScratchpadUnit.Action(action_name="tool", action_input={}),
                    )
                ],
                "Thought: thinking\n\nAction: action\n\nObservation: observe\n\n",
                id="thought-action-observation",
            ),
            pytest.param(
                [
                    AgentScratchpadUnit(
                        thought="t1",
                        action=AgentScratchpadUnit.Action(action_name="tool", action_input={}),
                    ),
                    AgentScratchpadUnit(agent_response="done"),
                ],
                "Thought: t1\n\nFinal Answer: done",
                id="thought-then-final",
            ),
        ],
    )
    def test_with_scratchpad(
        self, runner: CotChatAgentRunner, scratchpad: list[AgentScratchpadUnit], expected: str
    ) -> None:
        runner._agent_scratchpad = scratchpad

        assert runner._organize_prompt_messages() == [
            SystemPromptMessage(content="test_instruction"),
            UserPromptMessage(content="user query"),
            AssistantPromptMessage(content=expected),
            UserPromptMessage(content="continue"),
        ]
