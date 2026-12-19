import json
import logging
import uuid
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.agent.entities import AgentEntity, AgentToolEntity
from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.app.apps.agent_chat.app_config_manager import AgentChatAppConfig
from core.app.apps.base_app_queue_manager import AppQueueManager
from core.app.apps.base_app_runner import AppRunner
from core.app.entities.app_invoke_entities import (
    AgentChatAppGenerateEntity,
    DifyRunContext,
    InvokeFrom,
    ModelConfigWithCredentialsEntity,
    UserFrom,
)
from core.app.file_access import DatabaseFileAccessController
from core.callback_handler.agent_tool_callback_handler import DifyAgentCallbackHandler
from core.callback_handler.index_tool_callback_handler import DatasetIndexToolCallbackHandler
from core.memory.token_buffer_memory import TokenBufferMemory
from core.model_manager import ModelInstance
from core.prompt.utils.extract_thread_messages import extract_thread_messages
from core.tools.__base.tool import Tool
from core.tools.tool_manager import ToolManager
from core.tools.utils.dataset_retriever_tool import DatasetRetrieverTool
from enums.creator import CreatorUserRole
from extensions.ext_database import db
from factories import file_factory
from graphon.file import file_manager
from graphon.file.enums import FileType
from graphon.model_runtime.entities import (
    AssistantPromptMessage,
    LLMUsage,
    PromptMessage,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)
from graphon.model_runtime.entities.message_entities import ImagePromptMessageContent, PromptMessageContentUnionTypes
from graphon.model_runtime.entities.model_entities import ModelFeature
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from models.model import (
    AgentToolCall,
    AgentToolCallData,
    Conversation,
    Message,
    MessageAgentThought,
    MessageFile,
    load_annotation_reply_config,
)

if TYPE_CHECKING:
    from core.app.apps.workflow_app_runner import WorkflowRunDriver
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever

logger = logging.getLogger(__name__)
_file_access_controller = DatabaseFileAccessController()

# Maps each file type to the model feature required to pass it to the LLM.
# Mirrors _REQUIRED_MODEL_FEATURE_BY_CONTENT_TYPE in graphon so that non-image
# files (e.g. documents) are not dropped just because the model lacks vision.
_REQUIRED_MODEL_FEATURE_BY_FILE_TYPE: dict[FileType, ModelFeature] = {
    FileType.IMAGE: ModelFeature.VISION,
    FileType.DOCUMENT: ModelFeature.DOCUMENT,
    FileType.AUDIO: ModelFeature.AUDIO,
    FileType.VIDEO: ModelFeature.VIDEO,
}


class BaseAgentRunner(AppRunner):
    def __init__(
        self,
        *,
        execution_driver: "WorkflowRunDriver",
        knowledge_retrieval: "KnowledgeRetriever",
        session: Session,
        tenant_id: str,
        application_generate_entity: AgentChatAppGenerateEntity,
        conversation: Conversation,
        app_config: AgentChatAppConfig,
        model_config: ModelConfigWithCredentialsEntity,
        config: AgentEntity,
        queue_manager: AppQueueManager,
        message: Message,
        user_id: str,
        model_instance: ModelInstance,
        memory: TokenBufferMemory | None = None,
        prompt_messages: list[PromptMessage] | None = None,
    ):
        self._execution_driver = execution_driver
        self._knowledge_retrieval = knowledge_retrieval
        self.tenant_id = tenant_id
        self.application_generate_entity = application_generate_entity
        self.conversation = conversation
        self.app_config = app_config
        self.model_config = model_config
        self.config = config
        self.queue_manager = queue_manager
        self.message = message
        self.user_id = user_id
        self.memory = memory
        self.history_prompt_messages = self.organize_agent_history(
            session=session, prompt_messages=prompt_messages or []
        )
        self.model_instance = model_instance

        # init callback
        self.agent_callback = DifyAgentCallbackHandler()
        # init dataset tools
        hit_callback = DatasetIndexToolCallbackHandler(queue_manager=queue_manager)
        self.dataset_tools = DatasetRetrieverTool.get_dataset_tools(
            knowledge_retrieval=knowledge_retrieval,
            app_id=self.app_config.app_id,
            tenant_id=tenant_id,
            dataset_ids=app_config.dataset.dataset_ids if app_config.dataset else [],
            retrieve_config=app_config.dataset.retrieve_config if app_config.dataset else None,
            return_resource=(
                app_config.additional_features.show_retrieve_source if app_config.additional_features else False
            ),
            invoke_from=application_generate_entity.invoke_from,
            hit_callback=hit_callback,
            user_id=user_id,
            inputs=cast(dict, application_generate_entity.inputs),
        )
        # get how many agent thoughts have been created
        self.agent_thought_count = (
            session.scalar(
                select(func.count())
                .select_from(MessageAgentThought)
                .where(
                    MessageAgentThought.message_id == self.message.id,
                )
            )
            or 0
        )
        session.close()

        # check if model supports stream tool call
        llm_model = cast(LargeLanguageModel, model_instance.model_type_instance)
        model_schema = llm_model.get_model_schema(model_instance.model_name, model_instance.credentials)
        features = model_schema.features if model_schema and model_schema.features else []
        self.stream_tool_call = ModelFeature.STREAM_TOOL_CALL in features
        self.vision_enabled = ModelFeature.VISION in features
        # Filter files by the model feature each file type requires, instead of
        # gating all files on vision alone. Without this, document/audio/video
        # files are silently dropped when the model does not support vision.
        file_type_feature = _REQUIRED_MODEL_FEATURE_BY_FILE_TYPE.get
        self.files = [
            f
            for f in (application_generate_entity.files or [])
            if not hasattr(f, "type") or file_type_feature(f.type, ModelFeature.VISION) in features
        ]
        self.query: str = ""
        self._current_thoughts: list[PromptMessage] = []

    def _repack_app_generate_entity(
        self, app_generate_entity: AgentChatAppGenerateEntity
    ) -> AgentChatAppGenerateEntity:
        """
        Repack app generate entity
        """
        if app_generate_entity.app_config.prompt_template.simple_prompt_template is None:
            app_generate_entity.app_config.prompt_template.simple_prompt_template = ""

        return app_generate_entity

    def _convert_tool_to_prompt_message_tool(self, tool: AgentToolEntity) -> tuple[PromptMessageTool, Tool]:
        """
        convert tool to prompt message tool
        """
        tool_entity = ToolManager.get_agent_tool_runtime(
            execution_driver=self._execution_driver,
            tenant_id=self.tenant_id,
            app_id=self.app_config.app_id,
            agent_tool=tool,
            user_id=self.user_id,
            invoke_from=self.application_generate_entity.invoke_from,
            knowledge_retrieval=self._knowledge_retrieval,
        )
        invoke_from = self.application_generate_entity.invoke_from
        if isinstance(invoke_from, InvokeFrom):
            tool_entity.runtime.dify_run_context = DifyRunContext(
                tenant_id=self.tenant_id,
                app_id=self.app_config.app_id,
                user_id=self.user_id,
                user_from=(UserFrom.ACCOUNT if invoke_from.runs_as_account() else UserFrom.END_USER),
                invoke_from=invoke_from,
            )
        assert tool_entity.entity.description
        message_tool = PromptMessageTool(
            name=tool.tool_name,
            description=tool_entity.entity.description.llm,
            parameters=tool_entity.get_llm_parameters_json_schema(),
        )

        return message_tool, tool_entity

    def _convert_dataset_retriever_tool_to_prompt_message_tool(self, tool: DatasetRetrieverTool) -> PromptMessageTool:
        """
        convert dataset retriever tool to prompt message tool
        """
        assert tool.entity.description

        prompt_tool = PromptMessageTool(
            name=tool.entity.identity.name,
            description=tool.entity.description.llm,
            parameters={
                "type": "object",
                "properties": {},
                "required": [],
            },
        )

        for parameter in tool.get_runtime_parameters():
            parameter_type = "string"

            prompt_tool.parameters["properties"][parameter.name] = {
                "type": parameter_type,
                "description": parameter.llm_description or "",
            }

            if parameter.required:
                if parameter.name not in prompt_tool.parameters["required"]:
                    prompt_tool.parameters["required"].append(parameter.name)

        return prompt_tool

    def _init_prompt_tools(self) -> tuple[dict[str, Tool], list[PromptMessageTool]]:
        """
        Init tools
        """
        tool_instances = {}
        prompt_messages_tools = []

        for tool in self.app_config.agent.tools or [] if self.app_config.agent else []:
            try:
                prompt_tool, tool_entity = self._convert_tool_to_prompt_message_tool(tool)
            except Exception:
                # api tool may be deleted
                continue
            # save tool entity
            tool_instances[tool.tool_name] = tool_entity
            # save prompt tool
            prompt_messages_tools.append(prompt_tool)

        # convert dataset tools into ModelRuntime Tool format
        for dataset_tool in self.dataset_tools:
            prompt_tool = self._convert_dataset_retriever_tool_to_prompt_message_tool(dataset_tool)
            # save prompt tool
            prompt_messages_tools.append(prompt_tool)
            # save tool entity
            tool_instances[dataset_tool.entity.identity.name] = dataset_tool

        return tool_instances, prompt_messages_tools

    def update_prompt_message_tool(self, tool: Tool, prompt_tool: PromptMessageTool) -> PromptMessageTool:
        """
        update prompt message tool
        """
        prompt_tool.parameters = tool.get_llm_parameters_json_schema()
        return prompt_tool

    def create_agent_thought(
        self, message_id: str, message: str, tool_name: str, tool_input: str, messages_ids: list[str]
    ) -> str:
        """
        Create agent thought
        """
        thought = MessageAgentThought(
            message_id=message_id,
            message_chain_id=None,
            tool_process_data=None,
            thought="",
            tool=tool_name,
            tool_labels_str="{}",
            tool_meta_str="{}",
            tool_input=tool_input,
            message=message,
            message_token=0,
            message_unit_price=Decimal(0),
            message_price_unit=Decimal("0.001"),
            message_files=json.dumps(messages_ids) if messages_ids else "",
            answer="",
            observation="",
            answer_token=0,
            answer_unit_price=Decimal(0),
            answer_price_unit=Decimal("0.001"),
            tokens=0,
            total_price=Decimal(0),
            position=self.agent_thought_count + 1,
            currency="USD",
            latency=0,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=self.user_id,
        )

        db.session.add(thought)
        db.session.commit()
        agent_thought_id = str(thought.id)
        self.agent_thought_count += 1
        db.session.close()

        return agent_thought_id

    def save_agent_thought(
        self,
        agent_thought_id: str,
        tool_name: str | None,
        tool_input: str | dict | None,
        thought: str | None,
        observation: str | dict | None,
        tool_invoke_meta: str | dict | None,
        answer: str | None,
        messages_ids: list[str],
        llm_usage: LLMUsage | None = None,
        ordered_tool_calls: list[AgentToolCall] | None = None,
    ):
        """Update a persisted thought, raising ValueError for an unknown ID.

        When supplied, ordered calls are committed alongside the public name-keyed
        fields. Other updates leave private process data untouched.
        """
        stmt = select(MessageAgentThought).where(MessageAgentThought.id == agent_thought_id)
        agent_thought = db.session.scalar(stmt)
        if not agent_thought:
            raise ValueError("agent thought not found")

        if thought:
            existing_thought = agent_thought.thought or ""
            agent_thought.thought = f"{existing_thought}{thought}"

        if tool_name:
            agent_thought.tool = tool_name

        if tool_input:
            if isinstance(tool_input, dict):
                try:
                    tool_input = json.dumps(tool_input, ensure_ascii=False)
                except Exception:
                    tool_input = json.dumps(tool_input)

            agent_thought.tool_input = tool_input

        if observation:
            if isinstance(observation, dict):
                try:
                    observation = json.dumps(observation, ensure_ascii=False)
                except Exception:
                    observation = json.dumps(observation)

            agent_thought.observation = observation

        if answer:
            agent_thought.answer = answer

        if messages_ids is not None and len(messages_ids) > 0:
            agent_thought.message_files = json.dumps(messages_ids)

        if llm_usage:
            agent_thought.message_token = llm_usage.prompt_tokens
            agent_thought.message_price_unit = llm_usage.prompt_price_unit
            agent_thought.message_unit_price = llm_usage.prompt_unit_price
            agent_thought.answer_token = llm_usage.completion_tokens
            agent_thought.answer_price_unit = llm_usage.completion_price_unit
            agent_thought.answer_unit_price = llm_usage.completion_unit_price
            agent_thought.tokens = llm_usage.total_tokens
            agent_thought.total_price = llm_usage.total_price

        # check if tool labels is not empty
        labels = agent_thought.tool_labels or {}
        tools = agent_thought.tool.split(";") if agent_thought.tool else []
        for tool in tools:
            if not tool:
                continue
            if tool not in labels:
                tool_label = ToolManager.get_tool_label(tool)
                if tool_label:
                    labels[tool] = tool_label.to_dict()
                else:
                    labels[tool] = {"en_US": tool, "zh_Hans": tool}

        agent_thought.tool_labels_str = json.dumps(labels)

        if tool_invoke_meta is not None:
            if isinstance(tool_invoke_meta, dict):
                try:
                    tool_invoke_meta = json.dumps(tool_invoke_meta, ensure_ascii=False)
                except Exception:
                    tool_invoke_meta = json.dumps(tool_invoke_meta)

            agent_thought.tool_meta_str = tool_invoke_meta

        if ordered_tool_calls is not None:
            agent_thought.tool_process_data = json.dumps(
                AgentToolCallData(fc_tool_calls_v1=ordered_tool_calls), ensure_ascii=False
            )

        db.session.commit()
        db.session.close()

    @staticmethod
    def _history_tool_calls(thought: MessageAgentThought) -> list[AgentToolCall]:
        """Prepare a loaded thought for replay without changing the persisted log.

        Ordered results use empty text for interrupted calls and stable, nonblank,
        distinct IDs within the thought. Legacy rows keep their name-based lookup.
        """
        records = thought.ordered_tool_calls
        if records is not None:
            # Reserve even later provider IDs so a generated replacement cannot displace a valid call.
            provider_ids = {call["tool_call_id"] for call in records}
            seen_ids: set[str] = set()
            for index, call in enumerate(records):
                call_id = call["tool_call_id"]
                if not call_id.strip() or call_id in seen_ids:
                    seed = f"{thought.id}:{index}:{call['tool_name']}"
                    call_id = str(uuid.uuid5(uuid.NAMESPACE_OID, seed))
                    suffix = 0
                    while call_id in seen_ids or call_id in provider_ids:
                        suffix += 1
                        call_id = str(uuid.uuid5(uuid.NAMESPACE_OID, f"{seed}:{suffix}"))
                    call["tool_call_id"] = call_id
                seen_ids.add(call_id)
                if call["output"] is None:
                    call["output"] = ""
            return records

        def by_name(payload: str | None) -> dict[str, Any]:
            """Decode legacy JSON objects, leaving missing or raw text values to the caller's defaults."""
            try:
                data = json.loads(payload) if payload else {}
            except (ValueError, RecursionError):
                return {}
            return data if isinstance(data, dict) else {}

        inputs = by_name(thought.tool_input)
        outputs = by_name(thought.observation)
        legacy_calls: list[AgentToolCall] = []
        for index, name in enumerate(thought.tools):
            output = outputs.get(name, thought.observation)
            # Prompts accept text or content blocks. Preserve object-valued observations as JSON text.
            if isinstance(output, dict):
                output = json.dumps(output, ensure_ascii=False)
            legacy_calls.append(
                AgentToolCall(
                    tool_call_id=str(uuid.uuid5(uuid.NAMESPACE_OID, f"{thought.id}:{index}:{name}")),
                    tool_name=name,
                    input=inputs.get(name, {}),
                    output=output,
                    meta={},
                )
            )
        return legacy_calls

    def organize_agent_history(self, prompt_messages: list[PromptMessage], *, session: Session) -> list[PromptMessage]:
        """Replay prior thread messages and pair each function result with its call, then close the session.

        The current message is excluded. Legacy thoughts retain deterministic per-position IDs.
        """
        result: list[PromptMessage] = []
        # check if there is a system message in the beginning of the conversation
        for prompt_message in prompt_messages:
            if isinstance(prompt_message, SystemPromptMessage):
                result.append(prompt_message)

        messages = (
            (
                session.execute(
                    select(Message)
                    .where(Message.conversation_id == self.message.conversation_id)
                    .order_by(Message.created_at.desc())
                )
            )
            .scalars()
            .all()
        )

        messages = list(reversed(extract_thread_messages(messages)))

        for message in messages:
            if message.id == self.message.id:
                continue

            result.append(self.organize_agent_user_prompt(message, session=session))
            agent_thoughts = message.agent_thoughts_with_session(session=session)
            if agent_thoughts:
                for agent_thought in agent_thoughts:
                    if agent_thought.tool:
                        tool_calls: list[AssistantPromptMessage.ToolCall] = []
                        tool_call_response: list[ToolPromptMessage] = []
                        for call in self._history_tool_calls(agent_thought):
                            tool_calls.append(
                                AssistantPromptMessage.ToolCall(
                                    id=call["tool_call_id"],
                                    type="function",
                                    function=AssistantPromptMessage.ToolCall.ToolCallFunction(
                                        name=call["tool_name"],
                                        arguments=json.dumps(call["input"]),
                                    ),
                                )
                            )
                            tool_call_response.append(
                                ToolPromptMessage(
                                    content=call["output"],
                                    name=call["tool_name"],
                                    tool_call_id=call["tool_call_id"],
                                )
                            )

                        result.extend(
                            [
                                AssistantPromptMessage(
                                    content=agent_thought.thought,
                                    tool_calls=tool_calls,
                                ),
                                *tool_call_response,
                            ]
                        )
                    else:
                        result.append(AssistantPromptMessage(content=agent_thought.thought))
            else:
                if message.answer:
                    result.append(AssistantPromptMessage(content=message.answer))

        session.close()

        return result

    def organize_agent_user_prompt(self, message: Message, *, session: Session) -> UserPromptMessage:
        stmt = select(MessageFile).where(MessageFile.message_id == message.id)
        files = session.scalars(stmt).all()
        if not files:
            return UserPromptMessage(content=message.query)
        app_model_config = message.app_model_config_with_session(session=session)
        if app_model_config:
            annotation_reply = load_annotation_reply_config(session, app_model_config.app_id)
            file_extra_config = FileUploadConfigManager.convert(
                app_model_config.to_dict(annotation_reply=annotation_reply)
            )
        else:
            file_extra_config = None

        if not file_extra_config:
            return UserPromptMessage(content=message.query)

        image_detail_config = file_extra_config.image_config.detail if file_extra_config.image_config else None
        image_detail_config = image_detail_config or ImagePromptMessageContent.DETAIL.LOW

        file_objs = file_factory.build_from_message_files(
            message_files=files,
            tenant_id=self.tenant_id,
            access_controller=_file_access_controller,
        )
        if not file_objs:
            return UserPromptMessage(content=message.query)
        prompt_message_contents: list[PromptMessageContentUnionTypes] = []
        for file in file_objs:
            prompt_message_contents.append(
                file_manager.to_prompt_message_content(
                    file,
                    image_detail_config=image_detail_config,
                )
            )
        prompt_message_contents.append(TextPromptMessageContent(data=message.query))

        return UserPromptMessage(content=prompt_message_contents)
