import json
import logging
import time
from collections.abc import Generator, Mapping, Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from threading import Thread
from typing import Any, TypedDict, cast

from dify_agent.protocol.tool_call_limits import agent_tool_activity_from_metadata
from dify_trace_sdk.events import MessageCompleted
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.exc import AppGenerateError
from core.app.entities.app_invoke_entities import (
    AgentAppGenerateEntity,
    AgentChatAppGenerateEntity,
    ChatAppGenerateEntity,
    CompletionAppGenerateEntity,
    InvokeFrom,
    get_credit_usage_app_type,
)
from core.app.entities.queue_entities import (
    QueueAgentCallEvent,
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
    AgentCallStreamResponse,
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
    ReasoningChunkStreamResponse,
    StreamEvent,
    StreamResponse,
)
from core.app.task_pipeline.based_generate_task_pipeline import BasedGenerateTaskPipeline
from core.app.task_pipeline.message_cycle_manager import MessageCycleManager
from core.app.task_pipeline.message_file_utils import prepare_file_dict
from core.base.tts import AppGeneratorTTSPublisher
from core.db.session_factory import session_factory
from core.model_manager import ModelInstance
from core.prompt.utils.prompt_message_util import PromptMessageUtil
from core.prompt.utils.prompt_template_parser import PromptTemplateParser
from events.message_event import message_was_created
from graphon.file import FileTransferMethod
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    TextPromptMessageContent,
)
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from libs.datetime_utils import naive_utc_now
from libs.think_split import REASONING, ThinkSplitter, split_think
from models.model import AppMode, Conversation, Message, MessageAgentThought, MessageFile, UploadFile
from repositories.conversation_access import ConversationAccessDeniedError, require_web_message_owner
from repositories.entities.web_execution import EndUserBusyError
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.entities.message_entities import MessageAccount, MessageEndUser
from services.file_reference_parser import trusted_upload_file_ids

logger = logging.getLogger(__name__)

type EasyUIAppGenerateEntity = ChatAppGenerateEntity | CompletionAppGenerateEntity | AgentChatAppGenerateEntity


class _ReplyFileView(TypedDict):
    """Assistant file card projected from a verified delivery into message_end."""

    related_id: str
    upload_file_id: str
    remote_url: str
    type: str
    transfer_method: str
    filename: str | None
    mime_type: str | None
    size: int | None
    url: str | None
    belongs_to: str | None
    extension: str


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
    ):
        super().__init__(
            application_generate_entity=application_generate_entity,
            queue_manager=queue_manager,
            stream=stream,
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
        # Reasoning models embed <think> reasoning in the message content. Keep it
        # out of the answer and publish it on the dedicated reasoning channel.
        self._think_splitter = ThinkSplitter()

        self._message_cycle_manager = MessageCycleManager(
            application_generate_entity=application_generate_entity,
            task_state=self._task_state,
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
        text_to_speech_dict = cast(dict[str, Any], self._app_config.app_model_config_dict.get("text_to_speech"))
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
        except (ConversationAccessDeniedError, EndUserBusyError) as error:
            yield self.error_to_stream_response(error)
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
        with session_factory.create_session() as session:
            err = self.handle_error(event=event, session=session, message_id=self._message_id)
            session.commit()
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
                    if (
                        not (isinstance(event, QueueMessageEndEvent) and event.llm_result is not None)
                        and not moderation_reply
                    ):
                        for kind, piece in self._think_splitter.finalize():
                            if kind == REASONING:
                                yield self._reasoning_to_stream_response(piece)
                            elif piece:
                                for response in self._handle_output_moderation_chunk(piece):
                                    if publisher and moderated and isinstance(response, MessageStreamResponse):
                                        publisher.publish(
                                            replace(message, event=QueueTextChunkEvent(text=response.answer))
                                        )
                                    yield response
                    delivered_answer = self._task_state.llm_result.message.get_text_content()
                    if isinstance(event, QueueMessageEndEvent):
                        if event.llm_result is not None:
                            # Flush buffered text, then strip reasoning from the final
                            # content so blocking responses and the stored message agree
                            # with the streamed answer.
                            for kind, piece in self._think_splitter.finalize():
                                if kind == REASONING:
                                    yield self._reasoning_to_stream_response(piece)
                                elif piece:
                                    buffered = cast(str, event.llm_result.message.content)
                                    event.llm_result.message.content = buffered + piece
                            final_content = event.llm_result.message.content
                            if isinstance(final_content, str) and final_content:
                                clean_content, reasoning = split_think(final_content)
                                if reasoning:
                                    yield self._reasoning_to_stream_response(reasoning)
                                if clean_content != final_content:
                                    event.llm_result.message.content = clean_content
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
                                publisher.publish(replace(message, event=QueueTextChunkEvent(text=tail)))
                            yield self._message_cycle_manager.message_to_stream_response(
                                answer=tail, message_id=self._message_id
                            )
                        else:
                            yield self._message_cycle_manager.message_replace_to_stream_response(answer=final_answer)

                    stopped_agent_message: Message | None = None
                    completed_chat_message: Message | None = None
                    with session_factory.create_session() as session:
                        # A stopped Agent run may persist provider-reported usage after
                        # cancellation completes. Do not replace it with local token estimates.
                        if isinstance(event, QueueStopEvent):
                            saved_message = self._save_message(session=session, preserve_existing_usage=True)
                            if self._app_config.app_mode == AppMode.AGENT:
                                stopped_agent_message = saved_message
                        else:
                            saved_message = self._save_message(session=session)
                        if self._requires_web_chat_ownership_check():
                            completed_chat_message = saved_message
                        session.commit()
                    if completed_chat_message is not None:
                        message_was_created.send(
                            completed_chat_message,
                            application_generate_entity=self._application_generate_entity,
                        )
                    if stopped_agent_message is not None:
                        # Provider/billing subscribers may perform external I/O.
                        # Release the stop-save row lock before notifying them.
                        message_was_created.send(
                            stopped_agent_message,
                            application_generate_entity=self._application_generate_entity,
                        )
                    else:
                        # The Agent worker reports a stopped Agent run's terminal itself.
                        self._emit_message_trace()
                    message_end_resp = self._message_end_to_stream_response()
                    yield message_end_resp
                case QueueRetrieverResourcesEvent():
                    self._message_cycle_manager.handle_retriever_resources(event)
                case QueueAnnotationReplyEvent():
                    annotation_content = None
                    with session_factory.create_session() as session:
                        annotation = self._message_cycle_manager.handle_annotation_reply(event, session)
                        if annotation:
                            annotation_content = annotation.content
                    if annotation_content:
                        self._task_state.llm_result.message.content = annotation_content
                case QueueAgentCallEvent():
                    yield AgentCallStreamResponse(task_id=self._application_generate_entity.task_id, data=event.data)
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
                    for kind, piece in self._think_splitter.feed(delta_text):
                        if kind == REASONING:
                            yield self._reasoning_to_stream_response(piece)
                        elif piece:
                            yield self._agent_message_to_stream_response(
                                answer=piece,
                                message_id=self._message_id,
                            )
                case QueueLLMChunkEvent():
                    chunk = event.chunk
                    delta_text = self._chunk_delta_text(chunk)
                    if delta_text is None:
                        continue

                    if not self._task_state.llm_result.prompt_messages:
                        self._task_state.llm_result.prompt_messages = chunk.prompt_messages

                    for kind, piece in self._think_splitter.feed(delta_text):
                        if kind == REASONING:
                            yield self._reasoning_to_stream_response(piece)
                            continue
                        if not piece:
                            continue

                        for response in self._handle_output_moderation_chunk(piece):
                            if publisher and moderated and isinstance(response, MessageStreamResponse):
                                publisher.publish(replace(message, event=QueueTextChunkEvent(text=response.answer)))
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
        for content in cast(list[object], delta_content):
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

    def _save_message(
        self,
        *,
        session: Session,
        preserve_existing_usage: bool = False,
    ) -> Message:
        """
        Stage message output only while the original Chatbot actor still owns its history.

        The caller commits or rolls back this short transaction. Ownership loss
        raises before mutation or completion signals; no replacement actor is inferred.
        :return:
        """
        entity = self._application_generate_entity
        check_owner = self._requires_web_chat_ownership_check()
        if check_owner:
            require_web_message_owner(
                session,
                tenant_id=entity.app_config.tenant_id,
                app_id=entity.app_config.app_id,
                end_user_id=entity.user_id,
                message_id=self._message_id,
            )
        llm_result = self._task_state.llm_result
        usage = llm_result.usage

        agent_stop_requested = preserve_existing_usage and self._app_config.app_mode == AppMode.AGENT
        message_stmt = select(Message).where(Message.id == self._message_id)
        if agent_stop_requested:
            message_stmt = message_stmt.with_for_update().execution_options(populate_existing=True)
        message = session.scalar(message_stmt)
        if not message:
            raise ValueError(f"message {self._message_id} not found")
        conversation_stmt = select(Conversation).where(Conversation.id == self._conversation_id)
        conversation = session.scalar(conversation_stmt)
        if not conversation:
            raise ValueError(f"Conversation {self._conversation_id} not found")

        saved_prompt = PromptMessageUtil.prompt_messages_to_prompt_for_saving(
            self._model_config.mode, self._task_state.llm_result.prompt_messages
        )
        object.__setattr__(message, "message", saved_prompt)
        try:
            existing_metadata = json.loads(message.message_metadata) if message.message_metadata else {}
        except (json.JSONDecodeError, TypeError):
            existing_metadata = {}
        if not isinstance(existing_metadata, dict):
            existing_metadata = {}
        has_persisted_usage = preserve_existing_usage and (
            int(message.message_tokens or 0) + int(message.answer_tokens or 0) > 0 or bool(message.total_price)
        )
        if not has_persisted_usage:
            message.message_tokens = usage.prompt_tokens
            message.message_unit_price = usage.prompt_unit_price
            message.message_price_unit = usage.prompt_price_unit
        answer = (
            PromptTemplateParser.remove_template_variables(llm_result.message.get_text_content().strip())
            if llm_result.message.content
            else ""
        )
        introduced_file_ids = trusted_upload_file_ids(answer) - trusted_upload_file_ids(message.answer)
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=self._app_config.tenant_id,
            upload_file_ids=tuple(sorted(introduced_file_ids)),
        )
        message.answer = answer
        message.updated_at = naive_utc_now()
        if not has_persisted_usage:
            message.answer_tokens = usage.completion_tokens
            message.answer_unit_price = usage.completion_unit_price
            message.answer_price_unit = usage.completion_price_unit
            message.provider_response_latency = time.perf_counter() - self.start_at
            message.total_price = usage.total_price
            message.currency = usage.currency
            self._task_state.llm_result.usage.latency = message.provider_response_latency
            self._task_state.metadata.usage = self._task_state.llm_result.usage

        metadata = self._task_state.metadata.model_dump(mode="json")
        if existing_metadata.get("agent_stop_confirmed") is True:
            metadata["agent_stop_confirmed"] = True
        if has_persisted_usage and "usage" in existing_metadata:
            metadata["usage"] = existing_metadata["usage"]
        if agent_stop_requested:
            # Closing the consumer records a request, not a runtime outcome.
            # The Agent worker owns the terminal after cancellation/cleanup.
            metadata["agent_stop_requested"] = True
        message.message_metadata = json.dumps(metadata, ensure_ascii=False)

        if not agent_stop_requested and not check_owner:
            message_was_created.send(
                message,
                application_generate_entity=self._application_generate_entity,
            )
        return message

    def _emit_message_trace(self) -> None:
        """Report the finished message once its records are committed."""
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
        model_type_instance = cast(LargeLanguageModel, model_type_instance)
        self._task_state.llm_result.usage = model_type_instance.calc_response_usage(
            model, credentials, prompt_tokens, completion_tokens
        )

    def _agent_reply_files(self, entity: AgentAppGenerateEntity) -> list[_ReplyFileView]:
        """Resolve reply cards for a streamed Agent turn after the message has committed."""
        from extensions.ext_application_services import application_services

        actor = (
            MessageAccount(entity.user_id)
            if entity.invoke_from == InvokeFrom.DEBUGGER
            else MessageEndUser(entity.user_id, is_web_app=True)
        )
        cards = application_services().agent_call_files.reply_files(
            tenant_id=entity.app_config.tenant_id,
            app_id=entity.app_config.app_id,
            conversation_id=self._conversation_id,
            actor=actor,
            message_ids=(self._message_id,),
        )
        return [
            {
                "related_id": card.id,
                "upload_file_id": "",
                "remote_url": "",
                "type": card.type,
                "transfer_method": card.transfer_method,
                "filename": card.filename,
                "mime_type": card.mime_type,
                "size": card.size,
                "url": card.url,
                "belongs_to": card.belongs_to,
                "extension": PurePosixPath(card.filename or "").suffix,
            }
            for card in cards.get(self._message_id, [])
        ]

    def _message_end_to_stream_response(self) -> MessageEndStreamResponse:
        """
        Message end to stream response.
        :return:
        """
        self._task_state.metadata.usage = self._task_state.llm_result.usage
        metadata_dict = self._task_state.metadata.model_dump(exclude_none=True)

        # Agent inputs belong on the question, never on the assistant's reply.
        if isinstance(
            self._application_generate_entity, AgentAppGenerateEntity
        ) and self._application_generate_entity.invoke_from in (InvokeFrom.DEBUGGER, InvokeFrom.WEB_APP):
            return MessageEndStreamResponse(
                task_id=self._application_generate_entity.task_id,
                id=self._message_id,
                metadata=metadata_dict,
                files=self._agent_reply_files(self._application_generate_entity),
            )

        # Fetch files associated with this message
        files: Sequence[Mapping[str, Any]] = []
        with session_factory.create_session() as session:
            message_files = session.scalars(select(MessageFile).where(MessageFile.message_id == self._message_id)).all()

            if message_files:
                # Fetch all required UploadFile objects in a single query to avoid N+1 problem
                upload_file_ids = list(
                    dict.fromkeys(
                        mf.upload_file_id
                        for mf in message_files
                        if mf.transfer_method == FileTransferMethod.LOCAL_FILE and mf.upload_file_id
                    )
                )
                upload_files_map = {}
                if upload_file_ids:
                    upload_files = session.scalars(select(UploadFile).where(UploadFile.id.in_(upload_file_ids))).all()
                    upload_files_map = {uf.id: uf for uf in upload_files}

                files_list = []
                for message_file in message_files:
                    file_dict = prepare_file_dict(message_file, upload_files_map)
                    files_list.append(file_dict)

                files = cast(Sequence[Mapping[str, Any]], files_list)

        return MessageEndStreamResponse(
            task_id=self._application_generate_entity.task_id,
            id=self._message_id,
            metadata=metadata_dict,
            files=files,
        )

    def _reasoning_to_stream_response(self, reasoning: str) -> ReasoningChunkStreamResponse:
        """Publish reasoning on its own channel; it never enters the answer."""
        return ReasoningChunkStreamResponse(
            task_id=self._application_generate_entity.task_id,
            data=ReasoningChunkStreamResponse.Data(
                message_id=self._message_id,
                reasoning=reasoning,
                node_id=None,
                is_final=False,
            ),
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
        with session_factory.create_session() as session:
            agent_thought: MessageAgentThought | None = session.scalar(
                select(MessageAgentThought).where(MessageAgentThought.id == event.agent_thought_id).limit(1)
            )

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
