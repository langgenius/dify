"""Conversation ownership, turn creation, history and message persistence."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from dify_runner_core.file_reference import resolve_local_file_record_id
from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from configs import dify_config
from constants import UUID_NIL
from context.connection_execution import ConnectionExecutionContext
from core.app.entities.app_invoke_entities import (
    InvokeFrom,
)
from enums.creator import CreatorUserRole
from graphon.file import FileTransferMethod, FileType
from models.enums import (
    ConversationStatus,
    MessageFileBelongsTo,
)
from models.model import App, AppMode, Conversation, Message, MessageFile
from models.workflow import (
    ConversationVariable,
    Workflow,
)
from repositories.conversation_access import conversation_messages, tenant_conversation_scope
from repositories.message_repository import MessageRepository
from services.app_runtime import (
    ChatTurn,
    MissingPublicationError,
)

from .admission import Admission, StartRequest
from .scope import active_snapshot, run_message_scope

type AnnotationLookup = Callable[[Session, str, str, Message, str, str, str], dict[str, JsonValue] | None]


@dataclass(frozen=True)
class ChatStart:
    conv_id: str = ""
    msg_id: str = ""
    conv_vars_json: bytes = b"{}"
    history: tuple[ChatTurn, ...] = ()
    is_new_conversation: bool = False
    lookup_annotation: bool = False
    moderation_policy: bytes = b""
    dialogue_count: int = 0
    clean_query: str = ""


@dataclass
class _ChatTurnBuilder:
    _query_annotation_reply: AnnotationLookup | None
    _initialize_connections: Callable[[Session, ConnectionExecutionContext, Conversation], None]

    def start_turn(self, session: Session, req: StartRequest, actor: Admission, started_at: datetime) -> ChatStart:
        """Create a message in the run transaction after checking conversation ownership."""
        clean_query = req.query.replace("\x00", "")
        if not clean_query and not req.root_node_id:
            raise ValueError("query is required for chatflow")

        conversation = self._find(session, req, actor)
        is_new = conversation is None
        if conversation is None:
            conversation = self._create(session, req, actor, clean_query)
        else:
            conversation.updated_at = started_at
        variables = self._variables(session, actor.workflow, conversation.id)
        revision = req.run.revision
        messages = conversation_messages(
            tenant_id=revision.tenant_id, app_id=revision.app_id, conversation_id=conversation.id
        )
        count = int(session.scalar(messages.with_only_columns(func.count(Message.id))) or 0)
        history = tuple(
            MessageRepository.recent_turns(
                session, tenant_id=revision.tenant_id, app_id=revision.app_id, conversation_id=conversation.id
            )
        )
        message = self._message(session, req, actor, conversation.id, clean_query, started_at)
        self._attachments(session, req, actor, message.id)
        annotation = actor.workflow.features_dict.get("annotation_reply")
        return ChatStart(
            conversation.id,
            message.id,
            variables,
            history,
            is_new,
            not req.is_draft and isinstance(annotation, Mapping) and bool(annotation.get("enabled")),
            self._moderation(actor.workflow),
            count,
            clean_query,
        )

    @staticmethod
    def _find(session: Session, req: StartRequest, actor: Admission) -> Conversation | None:
        conversation: Conversation | None = None
        if req.conversation_id:
            scoped = (
                select(Conversation)
                .join(App, App.id == Conversation.app_id)
                .where(
                    *tenant_conversation_scope(
                        tenant_id=req.run.revision.tenant_id,
                        app_id=req.run.revision.app_id,
                        conversation_id=req.conversation_id,
                    )
                )
            )
            if actor.web_passport_actor is not None:
                from repositories.conversation_access import conversation_owner_scope

                conversation = session.scalar(
                    scoped.where(*conversation_owner_scope(req.run.revision.app_id, actor.web_passport_actor))
                )
            else:
                conv_filter = (
                    Conversation.from_account_id == req.run.end_user_id
                    if actor.created_by_role == CreatorUserRole.ACCOUNT
                    else Conversation.from_end_user_id == req.run.end_user_id
                )
                conversation = session.scalar(scoped.where(conv_filter))
            if conversation is None and req.effective_invoke != InvokeFrom.SERVICE_API:
                raise MissingPublicationError("Conversation unavailable")

        return conversation

    def _create(self, session: Session, req: StartRequest, actor: Admission, clean_query: str) -> Conversation:
        conv_name = (clean_query[:20] + "…") if len(clean_query) > 20 else (clean_query or "Draft")
        conversation = Conversation(
            app_id=req.run.revision.app_id,
            app_model_config_id=None,
            model_provider=None,
            model_id=None,
            override_model_configs=None,
            mode=AppMode.ADVANCED_CHAT,
            name=conv_name,
            _inputs=dict(req.parsed_inputs),
            introduction="",
            system_instruction="",
            system_instruction_tokens=0,
            status=ConversationStatus.NORMAL,
            invoke_from=actor.invoke_from_enum,
            from_source=actor.conv_from_source,
            from_end_user_id=actor.from_end_user_id,
            from_account_id=actor.from_account_id,
        )
        session.add(conversation)
        session.flush()
        if req.conn_ctx is not None and req.effective_invoke in (InvokeFrom.WEB_APP, InvokeFrom.EXPLORE):
            self._initialize_connections(session, req.conn_ctx, conversation)

        return conversation

    @staticmethod
    def _variables(session: Session, workflow: Workflow, conv_id: str) -> bytes:
        # Initialize / sync conversation variables from the chatflow definition.
        existing_cv = list(
            session.scalars(
                select(ConversationVariable)
                .join(Conversation, Conversation.id == ConversationVariable.conversation_id)
                .join(App, App.id == Conversation.app_id)
                .where(
                    *tenant_conversation_scope(
                        tenant_id=workflow.tenant_id, app_id=workflow.app_id, conversation_id=conv_id
                    ),
                    ConversationVariable.app_id == App.id,
                )
            ).all()
        )
        existing_ids = {cv.id for cv in existing_cv}
        for wf_var in workflow.conversation_variables:
            storage_id = ConversationVariable.storage_id(wf_var)
            if storage_id not in existing_ids:
                created_cv = ConversationVariable.from_variable(
                    app_id=workflow.app_id, conversation_id=conv_id, variable=wf_var
                )
                session.add(created_cv)
                existing_cv.append(created_cv)
                existing_ids.add(storage_id)
        session.flush()
        conv_vars_map = {cv.to_variable().name: cv.to_variable().value for cv in existing_cv}
        conv_vars_json = json.dumps(conv_vars_map, ensure_ascii=False, allow_nan=False).encode()

        return conv_vars_json

    @staticmethod
    def _message(
        session: Session, req: StartRequest, actor: Admission, conv_id: str, clean_query: str, started_at: datetime
    ) -> Message:
        message = Message(
            app_id=req.run.revision.app_id,
            model_provider=None,
            model_id=None,
            override_model_configs=None,
            conversation_id=conv_id,
            workflow_run_id=req.run.run_id,
            _inputs=dict(req.parsed_inputs),
            query=clean_query,
            message="",
            message_tokens=0,
            message_unit_price=Decimal(0),
            message_price_unit=Decimal(0),
            answer="",
            answer_tokens=0,
            answer_unit_price=Decimal(0),
            answer_price_unit=Decimal(0),
            parent_message_id=req.parent_message_id or UUID_NIL,
            provider_response_latency=0,
            total_price=Decimal(0),
            currency="USD",
            invoke_from=actor.invoke_from_enum,
            from_source=actor.conv_from_source,
            from_end_user_id=actor.from_end_user_id,
            from_account_id=actor.from_account_id,
            app_mode=AppMode.ADVANCED_CHAT,
        )
        message.created_at = started_at
        session.add(message)
        session.flush()

        return message

    @staticmethod
    def _attachments(session: Session, req: StartRequest, actor: Admission, msg_id: str) -> None:
        if req.top_files:
            user_msg_files: list[MessageFile] = []
            for tf_item in req.top_files:
                tf_tm = str(tf_item.get("transfer_method") or "local_file")
                tf_type = str(tf_item.get("type") or "document")
                tf_uid = (
                    None
                    if tf_tm == "remote_url"
                    else (
                        tf_item.get("upload_file_id")
                        or tf_item.get("tool_file_id")
                        or tf_item.get("related_id")
                        or resolve_local_file_record_id(tf_item)
                    )
                )
                tf_url = tf_item.get("url") or tf_item.get("remote_url")
                user_msg_files.append(
                    MessageFile(
                        message_id=msg_id,
                        type=FileType(tf_type),
                        transfer_method=FileTransferMethod(tf_tm),
                        url=str(tf_url) if isinstance(tf_url, str) else None,
                        belongs_to=MessageFileBelongsTo.USER,
                        upload_file_id=str(tf_uid) if isinstance(tf_uid, str) and tf_uid else None,
                        created_by_role=actor.created_by_role,
                        created_by=req.run.end_user_id,
                    )
                )
            session.add_all(user_msg_files)

    @staticmethod
    def _moderation(workflow: Workflow) -> bytes:
        moderation_policy = b""
        mod_cfg = workflow.features_dict.get("sensitive_word_avoidance")
        if isinstance(mod_cfg, Mapping) and mod_cfg.get("enabled") and mod_cfg.get("type"):
            moderation_policy = json.dumps(
                {
                    "enabled": True,
                    "buffer_size": dify_config.MODERATION_BUFFER_SIZE,
                    "non_stream_segment_size": dify_config.MODERATION_NON_STREAM_SEGMENT_SIZE,
                }
            ).encode()

        return moderation_policy

    def annotation(self, session: Session, req: StartRequest, chat: ChatStart) -> bytes:
        """Run optional vector search after admission releases its publication and conversation locks."""
        short_circuit_response = b""
        if self._query_annotation_reply is not None:
            message = session.scalar(select(Message).where(*run_message_scope(req.run), Message.id == chat.msg_id))
            if message is None:
                raise MissingPublicationError("Message unavailable")
            hit = self._query_annotation_reply(
                session,
                req.run.revision.tenant_id,
                req.run.revision.app_id,
                message,
                chat.clean_query,
                req.run.end_user_id,
                str(req.effective_invoke),
            )
            if hit is not None:
                active_snapshot(session, req.run)
                ann_answer = str(hit.get("answer") or "")
                ann_meta = hit.get("chat_metadata") if isinstance(hit.get("chat_metadata"), dict) else {}
                message.answer = ann_answer
                message.message_metadata = json.dumps(ann_meta, ensure_ascii=False, allow_nan=False)
                short_circuit_response = json.dumps(
                    {
                        "kind": "annotation_reply",
                        "answer": ann_answer,
                        "chat_metadata": ann_meta,
                    },
                    ensure_ascii=False,
                    allow_nan=False,
                ).encode()

        return short_circuit_response
