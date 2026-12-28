import json
import logging
import re
from collections.abc import Generator
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.agent.base_agent_runner import BaseAgentRunner
from core.agent.errors import AgentMaxIterationError
from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.entities.queue_entities import QueueAgentThoughtEvent, QueueMessageEndEvent, QueueMessageFileEvent
from core.app.file_access import DatabaseFileAccessController
from core.credit_usage import CreditUsageAppType, CreditUsageCreatedBy
from core.model_context import use_credit_usage_metadata
from core.prompt.agent_history_prompt_transform import AgentHistoryPromptTransform
from core.tools.entities.tool_entities import ToolInvokeMeta
from core.tools.signature import sign_upload_file_preview_url
from core.tools.tool_engine import ToolEngine
from core.tools.utils.dataset_retriever_tool import DatasetRetrieverTool
from core.workflow.file_reference import build_file_reference
from graphon.file import File, FileTransferMethod, FileType, file_manager
from graphon.model_runtime.entities import (
    AssistantPromptMessage,
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMUsage,
    PromptMessage,
    PromptMessageContentType,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)
from graphon.model_runtime.entities.message_entities import ImagePromptMessageContent, PromptMessageContentUnionTypes
from graphon.model_runtime.model_providers.base.large_language_model import LLMResultAccumulator
from models import UploadFile
from models.model import AgentToolCall, Message

logger = logging.getLogger(__name__)

_FILE_PREVIEW_ID_PATTERN = re.compile(r"/files/([a-fA-F0-9-]{36})/file-preview")
_KNOWLEDGE_RETRIEVAL_PROMPT_NAME = "knowledge_retrieval"
_file_access_controller = DatabaseFileAccessController()
_TOOL_CALL_ARGUMENTS_ADAPTER: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)


@dataclass(frozen=True, slots=True)
class _ParsedToolCallArguments:
    arguments: dict[str, JsonValue]
    raw_arguments: JsonValue
    parse_error: str | None = None


@dataclass(frozen=True, slots=True)
class _ExtractedToolCall:
    tool_call_id: str
    tool_name: str
    parsed_arguments: _ParsedToolCallArguments


class FunctionCallAgentRunner(BaseAgentRunner):
    def _build_dataset_tool_image_contents(
        self, session: Session, tool_response: str, tool_instance: Any
    ) -> list[PromptMessageContentUnionTypes]:
        if not self.vision_enabled or not isinstance(tool_instance, DatasetRetrieverTool):
            return []

        upload_file_ids = list(dict.fromkeys(_FILE_PREVIEW_ID_PATTERN.findall(tool_response)))
        if not upload_file_ids:
            return []

        scope = _file_access_controller.current_scope()
        if scope is None:
            return []
        authorized_upload_file_ids = [
            upload_file_id for upload_file_id in upload_file_ids if upload_file_id in scope.granted_upload_file_ids
        ]
        if not authorized_upload_file_ids:
            return []
        stmt = _file_access_controller.apply_upload_file_filters(
            select(UploadFile).where(UploadFile.id.in_(authorized_upload_file_ids)),
            scope=scope,
        )
        upload_files = session.scalars(stmt).all()
        upload_file_map = {str(upload_file.id): upload_file for upload_file in upload_files}
        ordered_upload_files = [
            upload_file_map[upload_file_id]
            for upload_file_id in authorized_upload_file_ids
            if upload_file_id in upload_file_map
        ]
        image_upload_files = [
            upload_file for upload_file in ordered_upload_files if (upload_file.mime_type or "").startswith("image/")
        ]
        if not image_upload_files:
            return []

        image_detail_config = (
            self.application_generate_entity.file_upload_config.image_config.detail
            if (
                self.application_generate_entity.file_upload_config
                and self.application_generate_entity.file_upload_config.image_config
            )
            else None
        )
        image_detail_config = image_detail_config or ImagePromptMessageContent.DETAIL.LOW

        prompt_message_contents: list[PromptMessageContentUnionTypes] = []
        for upload_file in image_upload_files:
            prompt_file = File(
                file_id=upload_file.id,
                filename=upload_file.name,
                extension="." + upload_file.extension,
                mime_type=upload_file.mime_type,
                file_type=FileType.IMAGE,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                remote_url=upload_file.source_url,
                reference=build_file_reference(record_id=str(upload_file.id)),
                size=upload_file.size,
                storage_key=upload_file.key,
                url=sign_upload_file_preview_url(upload_file.id, upload_file.extension),
            )
            prompt_message_contents.append(
                file_manager.to_prompt_message_content(prompt_file, image_detail_config=image_detail_config)
            )

        return prompt_message_contents

    def run(self, session: Session, message: Message, query: str, **kwargs: Any) -> Generator[LLMResultChunk]:
        """Run configured tool rounds, yielding model chunks and saving thoughts.

        Requires an initialized agent configuration and a persisted message.
        Replay uses empty strings for empty content arrays while preserving
        tool calls, content blocks, and provider state.
        Repeated names retain per-call data alongside the last value per name
        used by the classic thought API, both before and after tool execution.
        Exhausting the configured tool rounds raises AgentMaxIterationError.
        """
        self.query = query
        app_generate_entity = self.application_generate_entity

        app_config = self.app_config
        assert app_config is not None, "app_config is required"
        assert app_config.agent is not None, "app_config.agent is required"

        # convert tools into ModelRuntime Tool format
        tool_instances, prompt_messages_tools = self._init_prompt_tools()

        assert app_config.agent

        iteration_step = 1
        max_iteration_steps = min(app_config.agent.max_iteration, 99) + 1

        # continue to run until there is not any tool call
        function_call_state = True
        llm_usage: dict[str, LLMUsage | None] = {"usage": None}
        final_answer = ""
        prompt_messages: list = []  # Initialize prompt_messages

        trace_scope = app_generate_entity.trace_scope

        def increase_usage(final_llm_usage_dict: dict[str, LLMUsage | None], usage: LLMUsage):
            if not final_llm_usage_dict["usage"]:
                final_llm_usage_dict["usage"] = usage
            else:
                llm_usage = final_llm_usage_dict["usage"]
                llm_usage.prompt_tokens += usage.prompt_tokens
                llm_usage.completion_tokens += usage.completion_tokens
                llm_usage.total_tokens += usage.total_tokens
                llm_usage.prompt_price += usage.prompt_price
                llm_usage.completion_price += usage.completion_price
                llm_usage.total_price += usage.total_price

        model_instance = self.model_instance

        while function_call_state and iteration_step <= max_iteration_steps:
            function_call_state = False

            if iteration_step == max_iteration_steps:
                # the last iteration, remove all tools
                prompt_messages_tools = []

            message_file_ids: list[str] = []
            agent_thought_id = self.create_agent_thought(
                message_id=message.id,
                message="",
                tool_name="",
                tool_input="",
                messages_ids=message_file_ids,
            )

            # recalc llm max tokens
            prompt_messages = self._organize_prompt_messages()
            self.recalc_llm_max_tokens(self.model_config, prompt_messages)

            # Release any setup/tool transaction before waiting on the provider stream.
            session.commit()
            session.close()

            # invoke model
            request_metadata: dict[str, object] = {
                "app_id": self.app_config.app_id,
                "app_type": CreditUsageAppType.AGENT,
                "created_by": CreditUsageCreatedBy.APP,
            }

            chunks: Generator[LLMResultChunk] | LLMResult = model_instance.invoke_llm(
                prompt_messages=prompt_messages,
                model_parameters=app_generate_entity.model_conf.parameters,
                tools=prompt_messages_tools,
                stop=app_generate_entity.model_conf.stop,
                stream=self.stream_tool_call,
                callbacks=[],
                request_metadata=request_metadata,
            )

            current_llm_usage = None
            if isinstance(chunks, Generator):
                accumulator = LLMResultAccumulator()
                is_first_chunk = True
                for chunk in chunks:
                    if is_first_chunk:
                        self.queue_manager.publish(
                            QueueAgentThoughtEvent(agent_thought_id=agent_thought_id), PublishFrom.APPLICATION_MANAGER
                        )
                        is_first_chunk = False
                    accumulator.consume(chunk)
                    if chunk.delta.usage:
                        current_llm_usage = chunk.delta.usage
                        increase_usage(llm_usage, current_llm_usage)
                    yield chunk
                result = accumulator.to_result(model=model_instance.model_name, prompt_messages=prompt_messages)
            else:
                result = chunks
                current_llm_usage = result.usage
                increase_usage(llm_usage, current_llm_usage)
                if result.message.content is None:
                    result = result.model_copy(update={"message": result.message.model_copy(update={"content": ""})})
                self.queue_manager.publish(
                    QueueAgentThoughtEvent(agent_thought_id=agent_thought_id), PublishFrom.APPLICATION_MANAGER
                )
                yield LLMResultChunk(
                    model=model_instance.model_name,
                    prompt_messages=result.prompt_messages,
                    system_fingerprint=result.system_fingerprint,
                    delta=LLMResultChunkDelta(index=0, message=result.message, usage=result.usage),
                )

            assistant_message = result.message
            if assistant_message.content == []:
                assistant_message = assistant_message.model_copy(update={"content": ""})
            response = assistant_message.get_text_content()
            tool_calls = self._extract_blocking_tool_calls_with_errors(result)
            function_call_state = bool(tool_calls)
            tool_call_names = ";".join(tool_call.tool_name for tool_call in tool_calls)
            inputs_by_name = {tool_call.tool_name: tool_call.parsed_arguments.raw_arguments for tool_call in tool_calls}
            ordered_calls: list[AgentToolCall] | None = None
            if len(inputs_by_name) != len(tool_calls):
                # Tool.invoke can merge runtime parameters into args in place. Snapshot only the model input.
                ordered_calls = [
                    AgentToolCall(
                        tool_call_id=tool_call.tool_call_id,
                        tool_name=tool_call.tool_name,
                        input=deepcopy(tool_call.parsed_arguments.raw_arguments),
                        output=None,
                        meta={},
                    )
                    for tool_call in tool_calls
                ]
            self._current_thoughts.append(assistant_message)

            # save thought
            self.save_agent_thought(
                agent_thought_id=agent_thought_id,
                tool_name=tool_call_names,
                tool_input=json.dumps(inputs_by_name, ensure_ascii=False) if tool_calls else "",
                thought=response,
                tool_invoke_meta=None,
                observation=None,
                answer=response,
                messages_ids=[],
                llm_usage=current_llm_usage,
                ordered_tool_calls=ordered_calls,
            )
            self.queue_manager.publish(
                QueueAgentThoughtEvent(agent_thought_id=agent_thought_id), PublishFrom.APPLICATION_MANAGER
            )

            final_answer += response + "\n"

            # Check if max iteration is reached and model still wants to call tools
            if iteration_step == max_iteration_steps and tool_calls:
                raise AgentMaxIterationError(app_config.agent.max_iteration)

            # call tools
            outputs_by_name = {}
            meta_by_name = {}
            for index, tool_call in enumerate(tool_calls):
                tool_call_id = tool_call.tool_call_id
                tool_call_name = tool_call.tool_name
                parsed_args = tool_call.parsed_arguments
                tool_instance = tool_instances.get(tool_call_name)
                if not tool_instance:
                    tool_invoke_response = f"there is not a tool named {tool_call_name}"
                    tool_invoke_meta = ToolInvokeMeta.error_instance(tool_invoke_response)
                elif parsed_args.parse_error is not None:
                    tool_invoke_response = (
                        f"failed to parse arguments for tool {tool_call_name}: {parsed_args.parse_error}"
                    )
                    tool_invoke_meta = ToolInvokeMeta.error_instance(tool_invoke_response)
                else:
                    # invoke tool
                    with use_credit_usage_metadata({"app_type": CreditUsageAppType.AGENT}):
                        tool_invoke_response, message_files, tool_invoke_meta = ToolEngine.agent_invoke(
                            session=session,
                            tool=tool_instance,
                            tool_parameters=parsed_args.arguments,
                            user_id=self.user_id,
                            tenant_id=self.tenant_id,
                            message=self.message,
                            invoke_from=self.application_generate_entity.invoke_from,
                            agent_tool_callback=self.agent_callback,
                            trace_scope=trace_scope,
                            app_id=self.application_generate_entity.app_config.app_id,
                            message_id=self.message.id,
                            conversation_id=self.conversation.id,
                        )
                    session.commit()
                    session.close()
                    # publish files
                    for message_file_id in message_files:
                        # publish message file
                        self.queue_manager.publish(
                            QueueMessageFileEvent(message_file_id=message_file_id), PublishFrom.APPLICATION_MANAGER
                        )
                        # add message file ids
                        message_file_ids.append(message_file_id)

                meta = tool_invoke_meta.to_dict()
                tool_response_text = str(tool_invoke_response) if tool_invoke_response is not None else None
                if ordered_calls is not None:
                    ordered_calls[index]["output"] = tool_response_text
                    ordered_calls[index]["meta"] = meta
                outputs_by_name[tool_call_name] = tool_invoke_response
                meta_by_name[tool_call_name] = meta
                if tool_response_text is not None:
                    dataset_image_contents = self._build_dataset_tool_image_contents(
                        session=session,
                        tool_response=tool_response_text,
                        tool_instance=tool_instance,
                    )
                    self._current_thoughts.append(
                        ToolPromptMessage(
                            content=tool_response_text,
                            tool_call_id=tool_call_id,
                            name=tool_call_name,
                        )
                    )
                    if dataset_image_contents:
                        self._current_thoughts.append(
                            UserPromptMessage(
                                name=_KNOWLEDGE_RETRIEVAL_PROMPT_NAME,
                                content=[
                                    *dataset_image_contents,
                                    TextPromptMessageContent(data=self.query or tool_response_text),
                                ],
                            )
                        )

            if tool_calls:
                # save agent thought
                self.save_agent_thought(
                    agent_thought_id=agent_thought_id,
                    tool_name="",
                    tool_input="",
                    thought="",
                    tool_invoke_meta=meta_by_name,
                    observation=outputs_by_name,
                    ordered_tool_calls=ordered_calls,
                    answer="",
                    messages_ids=message_file_ids,
                )
                self.queue_manager.publish(
                    QueueAgentThoughtEvent(agent_thought_id=agent_thought_id), PublishFrom.APPLICATION_MANAGER
                )

            # update prompt tool
            for prompt_tool in prompt_messages_tools:
                tool_instance = tool_instances.get(prompt_tool.name)
                if tool_instance:
                    self.update_prompt_message_tool(tool_instance, prompt_tool)

            iteration_step += 1

        # publish end event
        self.queue_manager.publish(
            QueueMessageEndEvent(
                llm_result=LLMResult(
                    model=model_instance.model_name,
                    prompt_messages=prompt_messages,
                    message=AssistantPromptMessage(content=final_answer),
                    usage=llm_usage["usage"] or LLMUsage.empty_usage(),
                    system_fingerprint="",
                )
            ),
            PublishFrom.APPLICATION_MANAGER,
        )

    @staticmethod
    def _parse_tool_call_arguments(raw_arguments: str) -> _ParsedToolCallArguments:
        stripped = raw_arguments.strip()
        if not stripped:
            return _ParsedToolCallArguments(arguments={}, raw_arguments={})

        try:
            parsed = _TOOL_CALL_ARGUMENTS_ADAPTER.validate_json(stripped)
        except ValidationError as exc:
            detail = exc.errors()[0]["msg"]
            return _ParsedToolCallArguments(
                arguments={},
                raw_arguments={},
                parse_error=f"invalid tool arguments JSON: {detail}",
            )

        if not isinstance(parsed, dict):
            return _ParsedToolCallArguments(
                arguments={},
                raw_arguments=parsed,
                parse_error=f"invalid tool arguments: expected a JSON object, got {type(parsed).__name__}",
            )

        return _ParsedToolCallArguments(arguments=parsed, raw_arguments=parsed)

    def _extract_blocking_tool_calls_with_errors(self, llm_result: LLMResult) -> list[_ExtractedToolCall]:
        return [
            _ExtractedToolCall(
                tool_call_id=prompt_message.id,
                tool_name=prompt_message.function.name,
                parsed_arguments=self._parse_tool_call_arguments(prompt_message.function.arguments),
            )
            for prompt_message in llm_result.message.tool_calls
        ]

    def extract_blocking_tool_calls(self, llm_result: LLMResult) -> list[tuple[str, str, dict[str, JsonValue]]]:
        """
        Extract blocking tool calls from llm result

        Returns:
            List[Tuple[str, str, Dict[str, JsonValue]]]: [(tool_call_id, tool_call_name, tool_call_args)]
        """
        return [
            (call.tool_call_id, call.tool_name, call.parsed_arguments.arguments)
            for call in self._extract_blocking_tool_calls_with_errors(llm_result)
        ]

    def _init_system_message(self, prompt_template: str, prompt_messages: list[PromptMessage]) -> list[PromptMessage]:
        """
        Initialize system message
        """
        if not prompt_messages and prompt_template:
            return [
                SystemPromptMessage(content=prompt_template),
            ]

        if prompt_messages and not isinstance(prompt_messages[0], SystemPromptMessage) and prompt_template:
            prompt_messages.insert(0, SystemPromptMessage(content=prompt_template))

        return prompt_messages or []

    def _organize_user_query(self, query: str, prompt_messages: list[PromptMessage]) -> list[PromptMessage]:
        """
        Organize user query
        """
        if self.files:
            # get image detail config
            image_detail_config = (
                self.application_generate_entity.file_upload_config.image_config.detail
                if (
                    self.application_generate_entity.file_upload_config
                    and self.application_generate_entity.file_upload_config.image_config
                )
                else None
            )
            image_detail_config = image_detail_config or ImagePromptMessageContent.DETAIL.LOW

            prompt_message_contents: list[PromptMessageContentUnionTypes] = []
            for file in self.files:
                prompt_message_contents.append(
                    file_manager.to_prompt_message_content(
                        file,
                        image_detail_config=image_detail_config,
                    )
                )
            prompt_message_contents.append(TextPromptMessageContent(data=query))

            prompt_messages.append(UserPromptMessage(content=prompt_message_contents))
        else:
            prompt_messages.append(UserPromptMessage(content=query))

        return prompt_messages

    def _clear_user_prompt_image_messages(self, prompt_messages: list[PromptMessage]) -> list[PromptMessage]:
        """
        As for now, gpt supports both fc and vision at the first iteration.
        We need to remove the image messages from the prompt messages at the first iteration.
        """
        prompt_messages = deepcopy(prompt_messages)

        for prompt_message in prompt_messages:
            if isinstance(prompt_message, UserPromptMessage):
                if prompt_message.name == _KNOWLEDGE_RETRIEVAL_PROMPT_NAME:
                    continue
                if isinstance(prompt_message.content, list):
                    prompt_message.content = "\n".join(
                        [
                            content.data
                            if content.type == PromptMessageContentType.TEXT
                            else "[image]"
                            if content.type == PromptMessageContentType.IMAGE
                            else "[file]"
                            for content in prompt_message.content
                        ]
                    )

        return prompt_messages

    def _organize_prompt_messages(self):
        prompt_template = self.app_config.prompt_template.simple_prompt_template or ""
        self.history_prompt_messages = self._init_system_message(prompt_template, self.history_prompt_messages)
        query_prompt_messages = self._organize_user_query(self.query or "", [])

        self.history_prompt_messages = AgentHistoryPromptTransform(
            model_config=self.model_config,
            prompt_messages=[*query_prompt_messages, *self._current_thoughts],
            history_messages=self.history_prompt_messages,
            memory=self.memory,
        ).get_prompt()

        prompt_messages = [*self.history_prompt_messages, *query_prompt_messages, *self._current_thoughts]
        if len(self._current_thoughts) != 0:
            # clear messages after the first iteration
            prompt_messages = self._clear_user_prompt_image_messages(prompt_messages)
        return prompt_messages
