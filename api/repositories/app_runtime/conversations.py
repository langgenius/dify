"""Conversation ownership, turn creation, history and message persistence."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from dify_runner_core.file_reference import resolve_local_file_record_id
from pydantic import JsonValue
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants import UUID_NIL
from context.connection_execution import ConnectionExecutionContext
from core.app.entities.app_invoke_entities import (
    InvokeFrom,
)
from enums.creator import CreatorUserRole
from graphon.file import FileTransferMethod, FileType
from libs.datetime_utils import naive_utc_now
from models.enums import (
    ConversationStatus,
    MessageFileBelongsTo,
    MessageStatus,
)
from models.model import AppMode, Conversation, Message, MessageFile
from models.workflow import (
    ConversationVariable,
    Workflow,
)
from services.app_runtime import (
    ChatTurn,
    MissingPublicationError,
    Run,
)

from .admission import Admission, StartRequest
from .scope import active_snapshot

type AnnotationLookup = Callable[[Session, str, Message, str, str, str], dict[str, JsonValue] | None]


@dataclass(frozen=True)
class ChatStart:
    conv_id: str = ""
    msg_id: str = ""
    conv_vars_json: bytes = b"{}"
    history: tuple[ChatTurn, ...] = ()
    is_new_conversation: bool = False
    short_circuit_response: bytes = b""
    moderation_policy: bytes = b""
    dialogue_count: int = 0
    clean_query: str = ""


@dataclass
class SQLConversationStore:
    _sessions: sessionmaker[Session]
    _query_annotation_reply: AnnotationLookup | None
    _initialize_connections: Callable[[Session, ConnectionExecutionContext, Conversation], None]

    def update_conversation_variable(
        self, run: Run, conversation_id: str, variable_name: str, value: JsonValue
    ) -> None:
        """Persist a conversation variable mutation for an active chatflow run."""
        with self._sessions.begin() as session:
            active_snapshot(session, run)
            linked = session.scalar(
                select(Message.id).where(
                    Message.workflow_run_id == run.run_id,
                    Message.app_id == run.revision.app_id,
                    Message.conversation_id == conversation_id,
                )
            )
            if linked is None:
                raise MissingPublicationError("Conversation unavailable")
            rows = list(
                session.scalars(
                    select(ConversationVariable)
                    .where(
                        ConversationVariable.app_id == run.revision.app_id,
                        ConversationVariable.conversation_id == conversation_id,
                    )
                    .with_for_update()
                ).all()
            )
            for row in rows:
                var = row.to_variable()
                if variable_name in {var.name, row.id}:
                    updated = var.model_copy(update={"value": value})
                    row.data = updated.model_dump_json()
                    row.updated_at = naive_utc_now()
                    return
            raise MissingPublicationError("Conversation variable unavailable")

    def save_chat_message(
        self, run: Run, conversation_id: str, message_id: str, answer: str, metadata: str = "{}"
    ) -> None:
        """Persist the final assistant answer and metadata for an active chatflow run."""
        with self._sessions.begin() as session:
            active_snapshot(session, run)
            msg = session.scalar(
                select(Message)
                .where(
                    Message.id == message_id,
                    Message.app_id == run.revision.app_id,
                    Message.conversation_id == conversation_id,
                    Message.workflow_run_id == run.run_id,
                )
                .with_for_update()
            )
            if msg is None:
                raise MissingPublicationError("Chat message unavailable")
            now = naive_utc_now()
            parsed_meta = json.loads(metadata or "{}")
            assistant_files = parsed_meta.pop("__assistant_files__", None) if isinstance(parsed_meta, dict) else None
            clean_metadata = json.dumps(parsed_meta, ensure_ascii=False, allow_nan=False)
            msg.answer = answer
            msg.message_metadata = clean_metadata
            msg.updated_at = now
            if isinstance(assistant_files, list) and assistant_files:
                existing_af = session.scalar(
                    select(MessageFile.id)
                    .where(
                        MessageFile.message_id == msg.id,
                        MessageFile.belongs_to == MessageFileBelongsTo.ASSISTANT,
                    )
                    .limit(1)
                )
                if existing_af is None:
                    msg_role = CreatorUserRole.ACCOUNT if msg.from_account_id is not None else CreatorUserRole.END_USER
                    msg_actor = msg.from_account_id or msg.from_end_user_id or run.end_user_id
                    new_af_rows: list[MessageFile] = []
                    for af in assistant_files:
                        if not isinstance(af, dict):
                            continue
                        af_type = str(af.get("type") or "document")
                        af_tm = str(af.get("transfer_method") or "tool_file")
                        af_rel = af.get("related_id")
                        af_remote = af.get("remote_url") or (af.get("url") if af_tm == "remote_url" else None)
                        new_af_rows.append(
                            MessageFile(
                                message_id=msg.id,
                                type=FileType(af_type),
                                transfer_method=FileTransferMethod(af_tm),
                                url=str(af_remote) if isinstance(af_remote, str) else None,
                                belongs_to=MessageFileBelongsTo.ASSISTANT,
                                upload_file_id=str(af_rel) if isinstance(af_rel, str) and af_rel else None,
                                created_by_role=msg_role,
                                created_by=msg_actor,
                            )
                        )
                    if new_af_rows:
                        session.add_all(new_af_rows)
            conv = session.get(Conversation, conversation_id)
            if conv is not None:
                conv.updated_at = now

    def load_conversation_history(
        self, run: Run, conversation_id: str, before_message_id: str = "", limit: int = 20
    ) -> list[ChatTurn]:
        """Load recent chronological conversation turns for an active chatflow run."""
        bounded = max(1, min(limit or 20, 100))
        with self._sessions() as session:
            active_snapshot(session, run)
            linked = session.scalar(
                select(Message.id).where(
                    Message.workflow_run_id == run.run_id,
                    Message.app_id == run.revision.app_id,
                    Message.conversation_id == conversation_id,
                )
            )
            if linked is None:
                raise MissingPublicationError("Conversation unavailable")
            stmt = select(Message).where(
                Message.conversation_id == conversation_id,
                Message.app_id == run.revision.app_id,
                Message.status == MessageStatus.NORMAL,
                Message.id != linked,
            )
            if before_message_id:
                anchor = session.get(Message, before_message_id)
                if anchor is not None and anchor.conversation_id == conversation_id:
                    stmt = stmt.where(Message.created_at < anchor.created_at)
            rows = list(session.scalars(stmt.order_by(desc(Message.created_at)).limit(bounded)).all())
            return [
                ChatTurn(
                    message_id=m.id,
                    query=m.query or "",
                    answer=m.answer or "",
                    metadata=m.message_metadata or "{}",
                )
                for m in reversed(rows)
            ]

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
        count, history = self._history(session, conversation.id)
        message = self._message(session, req, actor, conversation.id, clean_query, started_at)
        self._attachments(session, req, actor, message.id)
        return ChatStart(
            conversation.id,
            message.id,
            variables,
            history,
            is_new,
            self._annotation(session, req, actor, message, clean_query),
            self._moderation(actor.workflow),
            count,
            clean_query,
        )

    @staticmethod
    def _find(session: Session, req: StartRequest, actor: Admission) -> Conversation | None:
        conversation: Conversation | None = None
        if req.conversation_id:
            if actor.web_passport_actor is not None:
                from repositories.conversation_access import conversation_owner_scope

                conversation = session.scalar(
                    select(Conversation).where(
                        Conversation.id == req.conversation_id,
                        *conversation_owner_scope(req.run.revision.app_id, actor.web_passport_actor),
                        Conversation.is_deleted.is_(False),
                    )
                )
            else:
                conv_filter = (
                    Conversation.from_account_id == req.run.end_user_id
                    if actor.created_by_role == CreatorUserRole.ACCOUNT
                    else Conversation.from_end_user_id == req.run.end_user_id
                )
                conversation = session.scalar(
                    select(Conversation).where(
                        Conversation.id == req.conversation_id,
                        Conversation.app_id == req.run.revision.app_id,
                        conv_filter,
                        Conversation.is_deleted.is_(False),
                    )
                )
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
                select(ConversationVariable).where(
                    ConversationVariable.app_id == workflow.app_id,
                    ConversationVariable.conversation_id == conv_id,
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
    def _history(session: Session, conv_id: str) -> tuple[int, tuple[ChatTurn, ...]]:
        dialogue_count = int(
            session.scalar(select(func.count(Message.id)).where(Message.conversation_id == conv_id)) or 0
        )
        recent_rows = list(
            session.scalars(
                select(Message)
                .where(Message.conversation_id == conv_id, Message.status == MessageStatus.NORMAL)
                .order_by(desc(Message.created_at))
                .limit(20)
            ).all()
        )
        history = [
            ChatTurn(
                message_id=m.id,
                query=m.query or "",
                answer=m.answer or "",
                metadata=m.message_metadata or "{}",
            )
            for m in reversed(recent_rows)
        ]

        return dialogue_count, tuple(history)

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
                    tf_item.get("upload_file_id")
                    or tf_item.get("tool_file_id")
                    or tf_item.get("related_id")
                    or resolve_local_file_record_id(tf_item)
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

    def _annotation(
        self, session: Session, req: StartRequest, actor: Admission, message: Message, clean_query: str
    ) -> bytes:
        short_circuit_response = b""
        ann_cfg = actor.workflow.features_dict.get("annotation_reply")
        if (
            not req.is_draft
            and self._query_annotation_reply is not None
            and isinstance(ann_cfg, Mapping)
            and ann_cfg.get("enabled")
        ):
            hit = self._query_annotation_reply(
                session, req.run.revision.app_id, message, clean_query, req.run.end_user_id, str(req.effective_invoke)
            )
            if hit is not None:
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
