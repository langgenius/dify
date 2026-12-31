import hashlib
import logging
from threading import Thread, Timer

from flask import Flask, current_app
from sqlalchemy import select
from sqlalchemy.orm import Session

from configs import dify_config
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    AgentChatAppGenerateEntity,
    ChatAppGenerateEntity,
    CompletionAppGenerateEntity,
    InvokeFrom,
)
from core.app.entities.queue_entities import (
    QueueAnnotationReplyEvent,
    QueueMessageFileEvent,
    QueueRetrieverResourcesEvent,
)
from core.app.entities.task_entities import (
    AnnotationReply,
    AnnotationReplyAccount,
    EasyUITaskState,
    MessageFileStreamResponse,
    MessageReplaceStreamResponse,
    MessageStreamResponse,
    StreamEvent,
    WorkflowTaskState,
)
from core.app.task_pipeline.message_file_utils import (
    extract_tool_file_uuid,
    normalize_non_negative_size,
    normalize_tool_file_metadata,
    resolve_tool_file_url,
)
from core.db.session_factory import session_factory
from core.llm_generator.llm_generator import LLMGenerator
from extensions.ext_database import db
from extensions.ext_redis import redis_client
from graphon.file import FileTransferMethod
from libs.file_utils import normalize_basename
from libs.uuid_utils import canonical_uuid_or_none
from models.enums import MessageFileBelongsTo
from models.model import App, AppMode, Conversation, MessageAnnotation, MessageFile, UploadFile
from models.tools import ToolFile
from repositories.conversation_access import ConversationAccessDeniedError, require_web_message_access
from repositories.entities.web_execution import EndUserBusyError
from services.annotation_service import AppAnnotationService

logger = logging.getLogger(__name__)


def _load_tenant_upload_file(
    session: Session,
    *,
    record_id: str | None,
    tenant_id: str,
) -> UploadFile | None:
    if record_id is None:
        return None
    return session.scalar(select(UploadFile).where(UploadFile.id == record_id, UploadFile.tenant_id == tenant_id))


def _load_tenant_tool_file(
    session: Session,
    *,
    record_id: str | None,
    tenant_id: str,
) -> ToolFile | None:
    """Load one unscoped tenant-owned ToolFile, excluding run-scoped Agent Call files."""
    if record_id is None:
        return None
    return session.scalar(
        select(ToolFile).where(
            ToolFile.id == record_id,
            ToolFile.tenant_id == tenant_id,
            ToolFile.agent_run_id.is_(None),
        )
    )


class MessageCycleManager:
    def __init__(
        self,
        *,
        application_generate_entity: ChatAppGenerateEntity
        | CompletionAppGenerateEntity
        | AgentChatAppGenerateEntity
        | AdvancedChatAppGenerateEntity,
        task_state: EasyUITaskState | WorkflowTaskState,
    ):
        self._application_generate_entity = application_generate_entity
        self._task_state = task_state
        self._message_has_file: set[str] = set()

    def get_message_event_type(self, message_id: str) -> StreamEvent:
        # Fast path: cached determination from prior QueueMessageFileEvent
        if message_id in self._message_has_file:
            return StreamEvent.MESSAGE_FILE

        # Use SQLAlchemy 2.x style session.scalar(select(...))
        with session_factory.create_session() as session:
            message_file = session.scalar(
                select(MessageFile).where(MessageFile.message_id == message_id, MessageFile.belongs_to == "assistant")
            )

        if message_file:
            self._message_has_file.add(message_id)
            return StreamEvent.MESSAGE_FILE

        return StreamEvent.MESSAGE

    def generate_conversation_name(
        self, *, conversation_id: str, query: str, message_id: str | None = None
    ) -> Thread | None:
        """
        Generate conversation name.
        :param conversation_id: conversation id
        :param query: query
        :return: thread
        """
        if isinstance(self._application_generate_entity, CompletionAppGenerateEntity):
            return None

        is_first_message = self._application_generate_entity.is_new_conversation
        extras = self._application_generate_entity.extras
        auto_generate_conversation_name = extras.get("auto_generate_conversation_name", True)

        thread: Thread | None = None
        if auto_generate_conversation_name and is_first_message:
            # start generate thread
            # time.sleep not block other logic
            thread = Timer(
                1,
                self._generate_conversation_name_worker,
                kwargs={
                    "flask_app": current_app._get_current_object(),  # type: ignore
                    "conversation_id": conversation_id,
                    "query": query,
                    "message_id": message_id,
                },
            )
            thread.daemon = True
            thread.start()

        if is_first_message:
            self._application_generate_entity.is_new_conversation = False

        return thread

    def _generate_conversation_name_worker(
        self,
        flask_app: Flask,
        conversation_id: str,
        query: str,
        message_id: str | None = None,
    ):
        """Generate outside transactions, then rename only for the original actor.

        Ownership loss or a concurrent migration discards this best-effort title.
        No database transaction spans the provider call or cache access.
        """
        with flask_app.app_context():
            entity = self._application_generate_entity
            check_owner = (
                isinstance(entity, ChatAppGenerateEntity)
                and entity.app_config.app_mode == AppMode.CHAT
                and entity.invoke_from == InvokeFrom.WEB_APP
                and dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED
            )
            with session_factory.create_session() as session:
                # get conversation and message
                stmt = select(Conversation).where(Conversation.id == conversation_id)
                conversation = session.scalar(stmt)

                if not conversation:
                    return

                if conversation.mode == AppMode.COMPLETION:
                    return
                app_model = session.get(App, conversation.app_id)
                if not app_model:
                    return
                tenant_id, app_id = app_model.tenant_id, app_model.id

            query_hash = hashlib.md5(query.encode()).hexdigest()[:16]
            cache_key = f"conv_name:{conversation_id}:{query_hash}"
            cached_name = redis_client.get(cache_key)
            if cached_name:
                name = cached_name.decode("utf-8")
            else:
                try:
                    name = LLMGenerator.generate_conversation_name(
                        tenant_id,
                        query,
                        conversation_id,
                        app_id,
                        message_id=message_id,
                        trace_scope=entity.trace_scope,
                    )
                    redis_client.setex(cache_key, 3600, name)
                except Exception:
                    if dify_config.DEBUG:
                        logger.exception("generate conversation name failed, conversation_id: %s", conversation_id)
                    name = query[:47] + "..." if len(query) > 50 else query
            try:
                with session_factory.create_session() as session:
                    if check_owner:
                        require_web_message_access(
                            session,
                            tenant_id=entity.app_config.tenant_id,
                            app_id=entity.app_config.app_id,
                            end_user_id=entity.user_id,
                            conversation_id=conversation_id,
                        )
                    current = session.get(Conversation, conversation_id)
                    if current is not None:
                        current.name = name
                    session.commit()
            except (ConversationAccessDeniedError, EndUserBusyError):
                logger.info("Discarded title after conversation ownership changed, conversation_id=%s", conversation_id)

    def handle_annotation_reply(self, event: QueueAnnotationReplyEvent, session: Session) -> MessageAnnotation | None:
        """
        Handle annotation reply.
        :param event: event
        :return:
        """
        reply = AppAnnotationService.get_annotation_reply_by_id(event.message_annotation_id, session)
        if reply:
            annotation, account_name = reply
            self._task_state.metadata.annotation_reply = AnnotationReply(
                id=annotation.id,
                account=AnnotationReplyAccount(
                    id=annotation.account_id,
                    name=account_name if account_name is not None else "Dify user",
                ),
            )

            return annotation

        return None

    def handle_retriever_resources(self, event: QueueRetrieverResourcesEvent):
        """
        Handle retriever resources.
        :param event: event
        :return:
        """
        if not self._application_generate_entity.app_config.additional_features:
            raise ValueError("Additional features not found")
        if self._application_generate_entity.app_config.additional_features.show_retrieve_source:
            merged_resources = [r for r in self._task_state.metadata.retriever_resources or [] if r]
            existing_ids = {(r.dataset_id, r.document_id) for r in merged_resources if r.dataset_id and r.document_id}
            receipt_ids = {r.knowledge_fs_citation.id for r in merged_resources if r.knowledge_fs_citation}

            # Add new unique resources from the event
            for resource in event.retriever_resources or []:
                if not resource:
                    continue

                is_duplicate = (
                    resource.knowledge_fs_citation.id in receipt_ids
                    if resource.knowledge_fs_citation
                    else (
                        resource.knowledge_fs_citation is None
                        and resource.dataset_id
                        and resource.document_id
                        and (resource.dataset_id, resource.document_id) in existing_ids
                    )
                )

                if not is_duplicate:
                    merged_resources.append(resource)
                    if resource.knowledge_fs_citation:
                        receipt_ids.add(resource.knowledge_fs_citation.id)

            for i, resource in enumerate(merged_resources, 1):
                resource.position = i

            self._task_state.metadata.retriever_resources = merged_resources

    def _resolve_stream_file_metadata(
        self,
        session: Session,
        message_file: MessageFile,
        *,
        extension: str,
    ) -> tuple[str | None, str | None, int | None, str | None]:
        """Resolve filename, MIME type, size, and backing file ID for a streamed attachment.

        Enforces fail-closed tenant scoping: metadata lookups run only when `app_config.tenant_id`
        is a non-empty string and the candidate identifier parses as a valid UUID, always filtering
        by `tenant_id` (and `ToolFile.agent_run_id.is_(None)` for tool files so run-scoped Agent
        Call materials are never exposed). Returned filenames are normalized to safe basenames,
        and `size` is emitted only when it is a non-negative integer.
        """
        raw_tenant_id = self._application_generate_entity.app_config.tenant_id
        if not isinstance(raw_tenant_id, str) or not raw_tenant_id:
            return None, None, None, message_file.upload_file_id

        if message_file.transfer_method == FileTransferMethod.TOOL_FILE:
            tool_file = _load_tenant_tool_file(
                session,
                record_id=extract_tool_file_uuid(message_file),
                tenant_id=raw_tenant_id,
            )
            if tool_file is None:
                return None, None, None, message_file.upload_file_id
            filename, size = normalize_tool_file_metadata(tool_file, extension=extension)
            return filename, tool_file.mimetype or None, size, tool_file.id

        upload_file = _load_tenant_upload_file(
            session,
            record_id=canonical_uuid_or_none(message_file.upload_file_id),
            tenant_id=raw_tenant_id,
        )
        if upload_file is None:
            return None, None, None, message_file.upload_file_id
        return (
            normalize_basename(upload_file.name),
            upload_file.mime_type or None,
            normalize_non_negative_size(upload_file.size),
            upload_file.id,
        )

    def message_file_to_stream_response(self, event: QueueMessageFileEvent) -> MessageFileStreamResponse | None:
        """
        Message file to stream response.
        :param event: event
        :return:
        """
        with Session(db.engine, expire_on_commit=False) as session:
            message_file = session.scalar(select(MessageFile).where(MessageFile.id == event.message_file_id))
            if not message_file or message_file.url is None:
                return None

            self._message_has_file.add(message_file.message_id)
            resolved_url = resolve_tool_file_url(message_file.url)
            filename, mime_type, size, upload_file_id = self._resolve_stream_file_metadata(
                session,
                message_file,
                extension=resolved_url.extension,
            )

        return MessageFileStreamResponse(
            task_id=self._application_generate_entity.task_id,
            id=message_file.id,
            type=message_file.type,
            belongs_to=message_file.belongs_to or MessageFileBelongsTo.USER,
            url=resolved_url.url,
            filename=filename,
            mime_type=mime_type,
            size=size,
            transfer_method=message_file.transfer_method,
            upload_file_id=upload_file_id,
        )

    def message_to_stream_response(
        self,
        answer: str,
        message_id: str,
        from_variable_selector: list[str] | None = None,
        event_type: StreamEvent | None = None,
    ) -> MessageStreamResponse:
        """
        Message to stream response.
        :param answer: answer
        :param message_id: message id
        :return:
        """
        return MessageStreamResponse(
            task_id=self._application_generate_entity.task_id,
            id=message_id,
            answer=answer,
            from_variable_selector=from_variable_selector or [],
            event=event_type or StreamEvent.MESSAGE,
        )

    def message_replace_to_stream_response(self, answer: str, reason: str = "") -> MessageReplaceStreamResponse:
        """
        Message replace to stream response.
        :param answer: answer
        :return:
        """
        return MessageReplaceStreamResponse(
            task_id=self._application_generate_entity.task_id, answer=answer, reason=reason
        )
