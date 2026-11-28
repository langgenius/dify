import json
import logging
import time
from collections.abc import Generator
from threading import Thread

from dify_agent.protocol.tool_call_limits import agent_tool_activity_from_metadata
from dify_trace_sdk.events import MessageCompleted

from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.exc import AppGenerateError
from core.app.entities.app_invoke_entities import (
    AgentChatAppGenerateEntity,
    ChatAppGenerateEntity,
    CompletionAppGenerateEntity,
    get_credit_usage_app_type,
)
from core.app.entities.queue_entities import (
    QueueAgentMessageEvent,
    QueueAgentThoughtEvent,
    QueueAnnotationReplyEvent,
    QueueErrorEvent,
    QueueLLMChunkEvent,
    QueueMessageEndEvent,
    QueueMessageFileEvent,
    QueueMessageReplaceEvent,
    QueuePingEvent,
    QueueRetrieverResourcesEvent,
    QueueStopEvent,
    QueueTextChunkEvent,
)
from core.app.entities.task_entities import (
    AgentMessageStreamResponse,
    AgentThoughtStreamResponse,
    ChatbotAppBlockingResponse,
    ChatbotAppStreamResponse,
    CompletionAppBlockingResponse,
    CompletionAppStreamResponse,
    EasyUITaskState,
    ErrorStreamResponse,
    MessageAudioEndStreamResponse,
    MessageAudioStreamResponse,
    MessageEndStreamResponse,
    MessageStreamResponse,
    StreamEvent,
    StreamResponse,
)
from core.app.task_pipeline.based_generate_task_pipeline import BasedGenerateTaskPipeline
from core.app.task_pipeline.message_file_utils import prepare_file_dict
from core.base.tts import AppGeneratorTTSPublisher
from core.model_manager import ModelInstance
from core.prompt.utils.prompt_message_util import PromptMessageUtil
from core.prompt.utils.prompt_template_parser import PromptTemplateParser
from events.message_event import message_was_created
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    TextPromptMessageContent,
)
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from models.model import AppMode, Conversation, Message
from services.app.generation.adapters.message_cycle import MessageCycleManager
from services.app.generation.ports import MessageIdentity, MessagePipelineRecords, MessageUpdate

logger = logging.getLogger(__name__)

type EasyUIAppGenerateEntity = ChatAppGenerateEntity | CompletionAppGenerateEntity | AgentChatAppGenerateEntity


class EasyUIBasedGenerateTaskPipeline(BasedGenerateTaskPipeline[EasyUIAppGenerateEntity]):
    """
    EasyUIBasedGenerateTaskPipeline is a class that generate stream output and state management for Application.
    """

    _task_state: EasyUITaskState

    def __init__(
        self,
        application_generate_entity: EasyUIAppGenerateEntity,
        queue_manager: AppQueueManager,
        conversation: Conversation,
        message: Message,
        stream: bool,
        *,
        records: MessagePipelineRecords,
    ):
        super().__init__(
            application_generate_entity=application_generate_entity,
            queue_manager=queue_manager,
            stream=stream,
        )
        self._records = records
        self._identity = MessageIdentity(
            application_generate_entity.app_config.tenant_id,
            application_generate_entity.app_config.app_id,
            conversation.id,
            message.id,
        )
        self._model_config = application_generate_entity.model_conf
        self._app_config = application_generate_entity.app_config

        self._conversation_id = conversation.id
        self._conversation_mode = conversation.mode

        self._message_id = message.id
        self._message_created_at = int(message.created_at.timestamp())

        self._task_state = EasyUITaskState(
            llm_result=LLMResult(
                model=self._model_config.model,
                prompt_messages=[],
                message=AssistantPromptMessage(content=""),
                usage=LLMUsage.empty_usage(),
            )
        )

        self._message_cycle_manager = MessageCycleManager(
            application_generate_entity=application_generate_entity,
            task_state=self._task_state,
            records=records,
        )

        self._conversation_name_generate_thread: Thread | None = None

    def process(
        self,
    ) -> (
        ChatbotAppBlockingResponse
        | CompletionAppBlockingResponse
        | Generator[ChatbotAppStreamResponse | CompletionAppStreamResponse]
    ):
        if self._application_generate_entity.app_config.app_mode != AppMode.COMPLETION:
            # start generate conversation name thread
            self._conversation_name_generate_thread = self._message_cycle_manager.generate_conversation_name(
                conversation_id=self._conversation_id,
                query=self._application_generate_entity.query,
                message_id=self._message_id,
            )

        generator = self._wrapper_process_stream_response()
        if self.stream:
            return self._to_stream_response(generator)
        else:
            return self._to_blocking_response(generator)

    def _to_blocking_response(
        self, generator: Generator[StreamResponse]
    ) -> ChatbotAppBlockingResponse | CompletionAppBlockingResponse:
        """
        Process blocking response.
        :return:
        """
        for stream_response in generator:
            match stream_response:
                case ErrorStreamResponse():
                    raise stream_response.err
                case MessageEndStreamResponse():
                    extras = {"usage": self._task_state.llm_result.usage.model_dump()}
                    if self._task_state.metadata:
                        extras["metadata"] = self._task_state.metadata.model_dump()
                    response: ChatbotAppBlockingResponse | CompletionAppBlockingResponse
                    if self._conversation_mode == AppMode.COMPLETION:
                        response = CompletionAppBlockingResponse(
                            task_id=self._application_generate_entity.task_id,
                            data=CompletionAppBlockingResponse.Data(
                                id=self._message_id,
                                mode=self._conversation_mode,
                                message_id=self._message_id,
                                answer=self._task_state.llm_result.message.get_text_content(),
                                created_at=self._message_created_at,
                                **extras,
                            ),
                        )
                    else:
                        response = ChatbotAppBlockingResponse(
                            task_id=self._application_generate_entity.task_id,
                            data=ChatbotAppBlockingResponse.Data(
                                id=self._message_id,
                                mode=self._conversation_mode,
                                conversation_id=self._conversation_id,
                                message_id=self._message_id,
                                answer=self._task_state.llm_result.message.get_text_content(),
                                created_at=self._message_created_at,
                                **extras,
                            ),
                        )

                    return response
                case _:
                    continue

        raise RuntimeError("queue listening stopped unexpectedly.")

    def _to_stream_response(
        self, generator: Generator[StreamResponse]
    ) -> Generator[ChatbotAppStreamResponse | CompletionAppStreamResponse]:
        """
        To stream response.
        :return:
        """
        for stream_response in generator:
            if isinstance(self._application_generate_entity, CompletionAppGenerateEntity):
                yield CompletionAppStreamResponse(
                    message_id=self._message_id,
                    created_at=self._message_created_at,
                    stream_response=stream_response,
                )
            else:
                yield ChatbotAppStreamResponse(
                    conversation_id=self._conversation_id,
                    message_id=self._message_id,
                    created_at=self._message_created_at,
                    stream_response=stream_response,
                )

    def _listen_audio_msg(self, publisher: AppGeneratorTTSPublisher | None, task_id: str):
        if publisher is None:
            return None
        audio_msg = publisher.check_and_get_audio()
        if audio_msg is None:
            return None
        if audio_msg.status == "responding":
            return MessageAudioStreamResponse(audio=audio_msg.audio, audio_type=audio_msg.audio_type, task_id=task_id)
        if audio_msg.status in {"finish", "error"}:
            return None
        raise RuntimeError(f"TTS publisher returned an unknown status: {audio_msg.status}")

    def _wrapper_process_stream_response(self) -> Generator[StreamResponse]:
        tenant_id = self._application_generate_entity.app_config.tenant_id
        task_id = self._application_generate_entity.task_id
        publisher = None
        raw_text_to_speech = self._app_config.app_model_config_dict.get("text_to_speech")
        text_to_speech_dict = raw_text_to_speech if isinstance(raw_text_to_speech, dict) else None
        if (
            self.stream
            and text_to_speech_dict
            and text_to_speech_dict.get("autoPlay") == "enabled"
            and text_to_speech_dict.get("enabled")
        ):
            publisher = AppGeneratorTTSPublisher(
                tenant_id,
                text_to_speech_dict.get("voice", ""),
                text_to_speech_dict.get("language", None),
                get_credit_usage_app_type(self._app_config.app_mode),
            )
        try:
            for response in self._process_stream_response(publisher=publisher):
                while audio_response := self._listen_audio_msg(publisher, task_id):
                    yield audio_response
                if publisher and isinstance(response, ErrorStreamResponse):
                    publisher.cancel()
                    yield MessageAudioEndStreamResponse(audio="", task_id=task_id)
                    yield response
                    return
                yield response

            if publisher is None:
                return

            publisher.publish(None)
            while True:
                audio = publisher.check_and_get_audio(block=True)
                assert audio is not None
                if audio.status == "responding":
                    yield MessageAudioStreamResponse(audio=audio.audio, audio_type=audio.audio_type, task_id=task_id)
                    continue
                if audio.status not in {"finish", "error"}:
                    raise RuntimeError(f"TTS publisher returned an unknown status: {audio.status}")

                yield MessageAudioEndStreamResponse(audio="", task_id=task_id)
                if audio.status == "error":
                    if audio.error is None:
                        raise RuntimeError("TTS publisher returned an error terminal without an exception")
                    yield ErrorStreamResponse(err=audio.error, task_id=task_id)
                return
        finally:
            if publisher:
                publisher.cancel()

    def _process_stream_response(self, publisher: AppGeneratorTTSPublisher | None) -> Generator[StreamResponse]:
        """Translate invocation failures into persisted error events for streaming and blocking consumers."""
        try:
            yield from self._process_stream_events(publisher)
        except AppGenerateError as error:
            yield from self._handle_error_event(QueueErrorEvent(error=error))

    def _handle_error_event(self, event: QueueErrorEvent) -> Generator[ErrorStreamResponse]:
        """Persist the message error before exposing its existing transport classification."""
        err = self.handle_error(event=event)
        self._records.fail_message(self._identity, self._error_to_desc(err))
        self._emit_message_trace()
        yield self.error_to_stream_response(err)

    def _process_stream_events(self, publisher: AppGeneratorTTSPublisher | None) -> Generator[StreamResponse]:
        """
        Process response events, preserving moderation replies without another provider call.

        A rendered moderation rejection is not a provider stop and does not
        require token estimation or rebuilding already settled model usage.
        """
        for message in self.queue_manager.listen():
            moderated = self.output_moderation_handler is not None
            if publisher and not (moderated and isinstance(message.event, QueueLLMChunkEvent)):
                publisher.publish(message)
            event = message.event
            moderation_reply = False

            if isinstance(event, QueueErrorEvent):
                replacement = self.moderation_replacement(event.error)
                if replacement is not None:
                    moderation_reply = True
                    answer, phase = replacement
                    had_answer = bool(self._task_state.llm_result.message.get_text_content())
                    self._task_state.llm_result.message.content = answer
                    if had_answer:
                        yield self._message_cycle_manager.message_replace_to_stream_response(answer=answer)
                    else:
                        yield self._message_cycle_manager.message_to_stream_response(
                            answer=answer, message_id=self._message_id
                        )
                    event = QueueStopEvent(
                        stopped_by=QueueStopEvent.StopBy.INPUT_MODERATION
                        if phase == "input"
                        else QueueStopEvent.StopBy.OUTPUT_MODERATION
                    )

            match event:
                case QueueErrorEvent():
                    yield from self._handle_error_event(event)
                    break
                case QueueStopEvent() | QueueMessageEndEvent():
                    delivered_answer = self._task_state.llm_result.message.get_text_content()
                    if isinstance(event, QueueMessageEndEvent):
                        if event.llm_result is not None:
                            self._task_state.llm_result = event.llm_result
                    elif not moderation_reply:
                        self._handle_stop(event)

                    # handle output moderation
                    output_moderation_answer = self.handle_output_moderation_when_task_finished(
                        self._task_state.llm_result.message.get_text_content()
                    )
                    if output_moderation_answer is not None:
                        self._task_state.llm_result.message.content = output_moderation_answer
                    final_answer = self._task_state.llm_result.message.get_text_content()
                    if (moderated or output_moderation_answer is not None) and final_answer != delivered_answer:
                        if final_answer.startswith(delivered_answer):
                            tail = final_answer[len(delivered_answer) :]
                            if publisher:
                                publisher.publish(message.model_copy(update={"event": QueueTextChunkEvent(text=tail)}))
                            yield self._message_cycle_manager.message_to_stream_response(
                                answer=tail, message_id=self._message_id
                            )
                        else:
                            yield self._message_cycle_manager.message_replace_to_stream_response(answer=final_answer)

                    stopped = isinstance(event, QueueStopEvent)
                    # Closing an Agent consumer records intent; the worker owns its runtime terminal.
                    agent_stop_requested = stopped and self._app_config.app_mode == AppMode.AGENT
                    # Preserve authoritative usage that may arrive after the SSE stream stops.
                    saved_message = self._save_message(
                        preserve_existing_usage=stopped, agent_stop_requested=agent_stop_requested
                    )
                    if agent_stop_requested:
                        # Provider/billing subscribers may perform external I/O.
                        # The repository has released the stop-save row lock before this notification.
                        message_was_created.send(
                            saved_message,
                            application_generate_entity=self._application_generate_entity,
                        )
                    else:
                        self._emit_message_trace()
                    message_end_resp = self._message_end_to_stream_response()
                    yield message_end_resp
                case QueueRetrieverResourcesEvent():
                    self._message_cycle_manager.handle_retriever_resources(event)
                case QueueAnnotationReplyEvent():
                    annotation_content = None
                    annotation = self._message_cycle_manager.handle_annotation_reply(event)
                    if annotation:
                        annotation_content = annotation.content
                    if annotation_content:
                        self._task_state.llm_result.message.content = annotation_content
                case QueueAgentThoughtEvent():
                    agent_thought_response = self._agent_thought_to_stream_response(event)
                    if agent_thought_response is not None:
                        yield agent_thought_response
                case QueueMessageFileEvent():
                    response = self._message_cycle_manager.message_file_to_stream_response(event)
                    if response:
                        yield response
                case QueueAgentMessageEvent():
                    chunk = event.chunk
                    delta_text = self._chunk_delta_text(chunk)
                    if delta_text is None:
                        continue
                    yield self._agent_message_to_stream_response(
                        answer=delta_text,
                        message_id=self._message_id,
                    )
                case QueueLLMChunkEvent():
                    chunk = event.chunk
                    delta_text = self._chunk_delta_text(chunk)
                    if delta_text is None:
                        continue

                    if not self._task_state.llm_result.prompt_messages:
                        self._task_state.llm_result.prompt_messages = chunk.prompt_messages

                    for response in self._handle_output_moderation_chunk(delta_text):
                        if publisher and moderated and isinstance(response, MessageStreamResponse):
                            publisher.publish(
                                message.model_copy(update={"event": QueueTextChunkEvent(text=response.answer)})
                            )
                        yield response
                case QueueMessageReplaceEvent():
                    yield self._message_cycle_manager.message_replace_to_stream_response(answer=event.text)
                case QueuePingEvent():
                    yield self.ping_stream_response()
                case _:
                    continue
        if self._conversation_name_generate_thread:
            logger.debug("Conversation name generation running as daemon thread")

    @staticmethod
    def _chunk_delta_text(chunk: LLMResultChunk) -> str | None:
        delta_content = chunk.delta.message.content
        if delta_content is None:
            return None
        if not isinstance(delta_content, list):
            return delta_content

        delta_text = ""
        # EasyUI streams text only; structured multimodal chunks contribute their text parts.
        delta_items: list[object] = [*delta_content]
        for content in delta_items:
            logger.debug("The content type %s in LLM chunk delta message content.: %r", type(content), content)
            match content:
                case TextPromptMessageContent():
                    delta_text += content.data
                case str():
                    delta_text += content
                case _:
                    logger.warning(
                        "Unsupported content type %s in LLM chunk delta message content.: %r",
                        type(content),
                        content,
                    )
                    continue
        return delta_text

    def _save_message(self, *, preserve_existing_usage: bool, agent_stop_requested: bool) -> Message:
        """Commit the final answer before notifying ``message_was_created`` subscribers.

        The owned message must exist. ``agent_stop_requested`` is true only for
        a stopped Agent App consumer and implies ``preserve_existing_usage``.
        Successful saves record stop intent for trace recovery, not a runtime
        outcome. Repository failures propagate without notification or tracing.
        Return the committed detached message; for Agent stops the caller owns
        post-commit notification, without emitting a consumer terminal trace.
        """
        llm_result = self._task_state.llm_result
        usage = llm_result.usage
        usage.latency = time.perf_counter() - self.start_at
        self._task_state.metadata.usage = usage
        metadata = self._task_state.metadata.model_dump(mode="json")
        if agent_stop_requested:
            metadata["agent_stop_requested"] = True
        saved = self._records.save_message(
            self._identity,
            MessageUpdate(
                answer=(
                    PromptTemplateParser.remove_template_variables(llm_result.message.get_text_content().strip())
                    if llm_result.message.content
                    else ""
                ),
                latency=usage.latency,
                metadata=metadata,
                files=[],
                usage=usage,
                prompt=PromptMessageUtil.prompt_messages_to_prompt_for_saving(
                    self._model_config.mode, llm_result.prompt_messages
                ),
                preserve_existing_usage=preserve_existing_usage,
            ),
        )
        saved_metadata = json.loads(saved.message_metadata) if saved.message_metadata else {}
        if "usage" in saved_metadata:
            self._task_state.llm_result.usage = LLMUsage.from_metadata(saved_metadata["usage"])
        # Consumers observe a committed, detached message.
        if not agent_stop_requested:
            message_was_created.send(saved, application_generate_entity=self._application_generate_entity)
        return saved

    def _emit_message_trace(self) -> None:
        """Emit one completion through the request scope after its outcome is committed.

        Callers must persist the message first. With no trace scope this is a no-op.
        """
        trace_scope = self._application_generate_entity.trace_scope
        if trace_scope is not None:
            trace_scope.emit(MessageCompleted(message_id=self._message_id, conversation_id=self._conversation_id))

    def _handle_stop(self, event: QueueStopEvent):
        """
        Handle stop.
        :return:
        """
        model_config = self._model_config
        model = model_config.model

        model_instance = ModelInstance(
            provider_model_bundle=model_config.provider_model_bundle, model=model_config.model
        )

        # calculate num tokens
        prompt_tokens = 0
        if event.stopped_by != QueueStopEvent.StopBy.ANNOTATION_REPLY:
            prompt_tokens = model_instance.get_llm_num_tokens(self._task_state.llm_result.prompt_messages)

        completion_tokens = 0
        if event.stopped_by == QueueStopEvent.StopBy.USER_MANUAL:
            completion_tokens = model_instance.get_llm_num_tokens([self._task_state.llm_result.message])

        credentials = model_config.credentials

        # transform usage
        model_type_instance = model_config.provider_model_bundle.model_type_instance
        if not isinstance(model_type_instance, LargeLanguageModel):
            raise TypeError(f"Expected LargeLanguageModel, got {type(model_type_instance).__name__}")
        self._task_state.llm_result.usage = model_type_instance.calc_response_usage(
            model, credentials, prompt_tokens, completion_tokens
        )

    def _message_end_to_stream_response(self) -> MessageEndStreamResponse:
        """
        Message end to stream response.
        :return:
        """
        self._task_state.metadata.usage = self._task_state.llm_result.usage
        metadata_dict = self._task_state.metadata.model_dump(exclude_none=True)

        message_files, uploads = self._records.message_files(self._identity)
        files = [prepare_file_dict(file, uploads) for file in message_files]

        return MessageEndStreamResponse(
            task_id=self._application_generate_entity.task_id,
            id=self._message_id,
            metadata=metadata_dict,
            files=files,
        )

    def _agent_message_to_stream_response(self, answer: str, message_id: str) -> AgentMessageStreamResponse:
        """
        Agent message to stream response.
        :param answer: answer
        :param message_id: message id
        :return:
        """
        return AgentMessageStreamResponse(
            task_id=self._application_generate_entity.task_id, id=message_id, answer=answer
        )

    def _agent_thought_to_stream_response(self, event: QueueAgentThoughtEvent) -> AgentThoughtStreamResponse | None:
        """Serialize a committed thought snapshot and its validated tool sidecar.

        The queue carries the owning thought id. Legacy rows remain unchanged;
        raw tool metadata is never exposed, and execution is not inferred from
        its observation. A missing row produces no SSE update.
        """
        agent_thought = self._records.agent_thought(self._identity, event.agent_thought_id)

        if agent_thought:
            return AgentThoughtStreamResponse(
                task_id=self._application_generate_entity.task_id,
                id=agent_thought.id,
                position=agent_thought.position,
                thought=agent_thought.thought or "",
                observation=agent_thought.observation or "",
                tool=agent_thought.tool or "",
                tool_labels=agent_thought.tool_labels,
                tool_input=agent_thought.tool_input or "",
                message_files=agent_thought.files,
                tool_activity=agent_tool_activity_from_metadata(agent_thought.tool_meta),
            )

        return None

    def _handle_output_moderation_chunk(self, text: str) -> Generator[StreamResponse]:
        """Check new text on this consumer and render replacement before consuming another queued chunk."""
        handler = self.output_moderation_handler
        if handler is not None and handler.should_direct_output():
            return
        current_content = self._task_state.llm_result.message.get_text_content()
        text, replacement = (
            handler.append_new_token(text, prefix=current_content) if handler is not None else (text, None)
        )
        if replacement is None:
            if text:
                self._task_state.llm_result.message.content = current_content + text
                yield self._message_cycle_manager.message_to_stream_response(
                    answer=text, message_id=self._message_id, event_type=StreamEvent.MESSAGE
                )
        else:
            self._task_state.llm_result.message.content = replacement
            if current_content:
                yield self._message_cycle_manager.message_replace_to_stream_response(answer=replacement)
            else:
                yield self._message_cycle_manager.message_to_stream_response(
                    answer=replacement, message_id=self._message_id
                )
            if handler is not None and handler.should_direct_output():
                self.queue_manager.publish(
                    QueueStopEvent(stopped_by=QueueStopEvent.StopBy.OUTPUT_MODERATION), PublishFrom.TASK_PIPELINE
                )
