"""Synthetic historical app logs for the isolated gray log-deletion build."""

import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID, uuid4

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.file_reference import build_file_reference
from domain.log_deletion import SUPPORTED_LOG_DELETION_APP_MODES, ensure_naive_utc_datetime
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod, FileType
from models import (
    AppMode,
    Conversation,
    EndUser,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageFeedback,
    MessageFile,
    UploadFile,
)
from models.base import TypeBase
from models.enums import (
    ConversationFromSource,
    EndUserType,
    FeedbackFromSource,
    FeedbackRating,
    InvokeFrom,
    MessageFileBelongsTo,
    WorkflowRunTriggeredFrom,
)
from models.workflow import (
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.log_deletion.gray_schema import find_gray_app

MAX_SEED_COUNT: Final = 10_000
MAX_SEED_ROWS: Final = 100_000
MAX_MESSAGES_PER_CONVERSATION: Final = 100
MAX_NODES_PER_RUN: Final = 100
MAX_SPREAD_HOURS: Final = 8760
GRAY_END_USER_NAME: Final = "Gray log deletion test"
_BATCH_SIZE: Final = 200
_AGENT_MODES = (AppMode.AGENT_CHAT, AppMode.AGENT)
_RUN_MODES = (AppMode.ADVANCED_CHAT, AppMode.WORKFLOW)
type _SeedRows = dict[type[TypeBase], list[dict[str, object]]]


def validate_gray_seed(
    mode: AppMode,
    *,
    count: int,
    with_files: bool = False,
    messages_per_conversation: int = 1,
    nodes_per_run: int = 1,
    spread_hours: int = 0,
    with_details: bool = False,
) -> int:
    """Return the number of rows a valid seed will write, including the end user.

    Reject unsupported options and oversized transactions before any inserts. A Chatflow
    creates a separate workflow run for each message, so both fan-outs count towards the cap.
    """
    if mode not in SUPPORTED_LOG_DELETION_APP_MODES:
        raise ValueError("Expected a supported log-deletion app.")
    if not 1 <= count <= MAX_SEED_COUNT:
        raise ValueError(f"Seed count must be between 1 and {MAX_SEED_COUNT}.")
    if not 1 <= messages_per_conversation <= MAX_MESSAGES_PER_CONVERSATION:
        raise ValueError(f"Messages per conversation must be between 1 and {MAX_MESSAGES_PER_CONVERSATION}.")
    if not 1 <= nodes_per_run <= MAX_NODES_PER_RUN:
        raise ValueError(f"Nodes per run must be between 1 and {MAX_NODES_PER_RUN}.")
    if not 0 <= spread_hours <= MAX_SPREAD_HOURS:
        raise ValueError(f"Spread hours must be between 0 and {MAX_SPREAD_HOURS}.")
    if mode == AppMode.WORKFLOW and (messages_per_conversation != 1 or with_details):
        raise ValueError("Workflow apps do not support message counts or message details.")
    if mode not in _RUN_MODES and nodes_per_run != 1:
        raise ValueError("Only Workflow and Chatflow apps support multiple nodes per run.")

    conversations = 0 if mode == AppMode.WORKFLOW else count
    messages = conversations * messages_per_conversation
    runs = count * messages_per_conversation if mode in _RUN_MODES else 0
    rows = 1 + conversations + messages + runs * (1 + nodes_per_run)
    if mode == AppMode.WORKFLOW:
        rows += count  # Published app logs.
    if with_files:
        rows += count + int(count > 1) + conversations  # Exclusive uploads, shared upload, first-message attachments.
    if with_details:
        rows += messages + (conversations + 1) // 2  # Feedback and annotations.
        if mode in _AGENT_MODES:
            rows += messages
    if rows > MAX_SEED_ROWS:
        raise ValueError(f"Seed would insert {rows} rows. Reduce --count to stay within {MAX_SEED_ROWS} rows.")
    return rows


def seed_gray_logs(
    session_factory: sessionmaker[Session],
    *,
    tenant_id: str,
    app_id: str,
    session_id: str,
    count: int,
    created_at: datetime,
    with_files: bool = False,
    messages_per_conversation: int = 1,
    nodes_per_run: int = 1,
    spread_hours: int = 0,
    with_details: bool = False,
) -> str:
    """Insert one isolated history atomically, returning its new end-user ID.

    Require a fresh session marker and supported app. The newest log is at created_at,
    with older logs distributed over the preceding spread_hours. A zero spread exercises
    cursor ties. Optional uploads have metadata only. Optional annotations survive deletion.
    Invalid requests fail before writing. An insertion failure rolls back all batches.
    """
    match = re.fullmatch(r"logdel-test-([0-9a-f]{32})", session_id)
    if not match or (user_uuid := UUID(hex=match[1])).version != 4:
        raise ValueError("Expected a fresh logdel-test- session ID with a UUID4 hex suffix.")
    end_user_id = str(user_uuid)
    created_at = ensure_naive_utc_datetime(created_at).replace(microsecond=0)
    with session_factory.begin() as session:
        app = find_gray_app(session, workspace_id=tenant_id, app_id=app_id)
        if app is None:
            raise ValueError("Expected a supported log-deletion app in the specified tenant.")
        total_rows = validate_gray_seed(
            app.mode,
            count=count,
            with_files=with_files,
            messages_per_conversation=messages_per_conversation,
            nodes_per_run=nodes_per_run,
            spread_hours=spread_hours,
            with_details=with_details,
        )
        oldest = created_at - timedelta(hours=spread_hours if count > 1 else 0)
        duplicate = select(EndUser.id).where(EndUser.tenant_id == tenant_id, EndUser.session_id == session_id).limit(1)
        if session.scalar(duplicate) is not None:
            raise ValueError("The test session ID is already in use.")

        # Use Core so the gray build can run against a schema without newer optional ORM columns.
        connection = session.connection()
        connection.execute(
            insert(EndUser),
            {
                "id": end_user_id,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "session_id": session_id,
                "type": EndUserType.SERVICE_API,
                "name": GRAY_END_USER_NAME,
                "created_at": oldest,
                "updated_at": created_at,
            },
        )
        workflow_id = app.workflow_id or str(uuid4())
        shared_upload_id = str(uuid4()) if with_files and count > 1 else None
        # Synthetic annotations must not impersonate an existing workspace account.
        author_id = str(uuid4()) if with_details else None
        # Keep expanded batches near 5,000 rows, except when one conversation alone exceeds that size.
        batch_size = min(_BATCH_SIZE, max(1, 5000 * count // total_rows))
        for start in range(0, count, batch_size):
            _seed_batch(
                connection,
                tenant_id=tenant_id,
                app_id=app_id,
                mode=app.mode,
                workflow_id=workflow_id,
                end_user_id=end_user_id,
                session_id=session_id,
                newest=created_at,
                count=count,
                spread_hours=spread_hours,
                indices=range(start, min(start + batch_size, count)),
                messages_per_conversation=messages_per_conversation,
                nodes_per_run=nodes_per_run,
                author_id=author_id,
                with_files=with_files,
                shared_upload_id=shared_upload_id,
            )
    return end_user_id


def _seed_batch(
    connection: Connection,
    *,
    tenant_id: str,
    app_id: str,
    mode: AppMode,
    workflow_id: str,
    end_user_id: str,
    session_id: str,
    newest: datetime,
    count: int,
    spread_hours: int,
    indices: range,
    messages_per_conversation: int,
    nodes_per_run: int,
    author_id: str | None,
    with_files: bool,
    shared_upload_id: str | None,
) -> None:
    """Insert a validated slice in dependency order. Errors propagate to the caller's transaction."""
    rows: _SeedRows = defaultdict(list)
    for index in indices:
        seconds_ago = spread_hours * 3600 * (count - 1 - index) // max(count - 1, 1)
        created_at = newest - timedelta(seconds=seconds_ago)
        creator = {"created_by_role": CreatorUserRole.END_USER, "created_by": end_user_id, "created_at": created_at}
        inputs: dict[str, object] = {}
        upload_id = str(uuid4()) if with_files else None
        if upload_id:
            file_ids = [upload_id]
            if shared_upload_id:
                file_ids.append(shared_upload_id)
            inputs["documents"] = [
                File(
                    type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    reference=build_file_reference(record_id=file_id),
                    filename="test.txt",
                    extension=".txt",
                    mime_type="text/plain",
                    size=0,
                ).model_dump()
                for file_id in file_ids
            ]
            # Insert the shared file once. Subsequent logs only reuse its input reference.
            new_file_ids = file_ids if index == 0 else [upload_id]
            for file_id in new_file_ids:
                rows[UploadFile].append(
                    {
                        **creator,
                        "id": file_id,
                        "tenant_id": tenant_id,
                        "storage_type": StorageType.LOCAL,
                        "key": f"gray-log-deletion/{session_id}/{file_id}.txt",
                        "name": "test.txt",
                        "size": 0,
                        "extension": "txt",
                        "mime_type": "text/plain",
                        "used": True,
                    }
                )

        run_ids: list[str] = []
        if mode in _RUN_MODES:
            workflow: dict[str, object] = {
                **creator,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "workflow_id": workflow_id,
            }
            for _ in range(messages_per_conversation):
                run_ids.append(_append_run(rows, workflow, mode, inputs, nodes_per_run))

        if mode != AppMode.WORKFLOW:
            conversation_id = str(uuid4())
            common = {
                "app_id": app_id,
                "from_source": ConversationFromSource.API,
                "from_end_user_id": end_user_id,
                "invoke_from": InvokeFrom.WEB_APP if mode == AppMode.AGENT else InvokeFrom.SERVICE_API,
                "inputs": inputs,
                "created_at": created_at,
                "updated_at": created_at,
            }
            name = f"{GRAY_END_USER_NAME} {index + 1}"
            rows[Conversation].append(
                {
                    **common,
                    "id": conversation_id,
                    "mode": mode,
                    "name": name,
                    "dialogue_count": messages_per_conversation,
                }
            )
            parent_id = None
            for turn in range(messages_per_conversation):
                message_id = str(uuid4())
                query = name if turn == 0 else f"{name} turn {turn + 1}"
                rows[Message].append(
                    {
                        **common,
                        "id": message_id,
                        "parent_message_id": parent_id,
                        "conversation_id": conversation_id,
                        "workflow_run_id": run_ids[turn] if run_ids else None,
                        "app_mode": mode,
                        "query": query,
                        "message": [{"role": "user", "text": query}],
                        "answer": "Synthetic response",
                    }
                )
                if upload_id and turn == 0:
                    rows[MessageFile].append(
                        {
                            **creator,
                            "message_id": message_id,
                            "upload_file_id": upload_id,
                            "type": FileType.DOCUMENT,
                            "transfer_method": FileTransferMethod.LOCAL_FILE,
                            "belongs_to": MessageFileBelongsTo.USER,
                        }
                    )
                if author_id:
                    metadata = {
                        "app_id": app_id,
                        "conversation_id": conversation_id,
                        "message_id": message_id,
                        "created_at": created_at,
                        "updated_at": created_at,
                    }
                    rows[MessageFeedback].append(
                        {
                            **metadata,
                            "from_source": FeedbackFromSource.USER,
                            "from_end_user_id": end_user_id,
                            "rating": FeedbackRating.LIKE if turn % 2 == 0 else FeedbackRating.DISLIKE,
                        }
                    )
                    if turn == 0 and index % 2 == 0:
                        rows[MessageAnnotation].append(
                            {
                                **metadata,
                                "account_id": author_id,
                                "question": f"{session_id} {query}",
                                "content": "Synthetic annotation",
                            }
                        )
                    if mode in _AGENT_MODES:
                        rows[MessageAgentThought].append(
                            {
                                **creator,
                                "message_id": message_id,
                                "position": 1,
                                "thought": "Synthetic step",
                                "tool_labels_str": "{}",
                                "tool_meta_str": "{}",
                            }
                        )
                parent_id = message_id

    for model, batch in rows.items():
        connection.execute(insert(model), batch)


def _append_run(
    rows: _SeedRows, workflow: dict[str, object], mode: AppMode, inputs: dict[str, object], nodes_per_run: int
) -> str:
    """Append a completed Workflow or Chatflow run and its ordered nodes to a validated batch."""
    run_id = str(uuid4())
    rows[WorkflowRun].append(
        {
            **workflow,
            "id": run_id,
            "type": WorkflowType.from_app_mode(mode),
            "triggered_from": WorkflowRunTriggeredFrom.APP_RUN,
            "version": "gray-test",
            "inputs": json.dumps(inputs),
            "status": WorkflowExecutionStatus.SUCCEEDED,
            "total_steps": nodes_per_run,
            "finished_at": workflow["created_at"],
        }
    )
    previous = None
    for index in range(1, nodes_per_run + 1):
        node_id = "start" if index == 1 else f"node-{index}"
        rows[WorkflowNodeExecutionModel].append(
            {
                **workflow,
                "workflow_run_id": run_id,
                "triggered_from": WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                "index": index,
                "node_id": node_id,
                "predecessor_node_id": previous,
                "node_type": "start" if index == 1 else "llm",
                "title": "Start" if index == 1 else f"LLM {index}",
                "status": WorkflowNodeExecutionStatus.SUCCEEDED,
                "finished_at": workflow["created_at"],
            }
        )
        previous = node_id
    # A standalone app log would make a Chatflow run shared and block its cascade.
    if mode == AppMode.WORKFLOW:
        rows[WorkflowAppLog].append(
            {**workflow, "workflow_run_id": run_id, "created_from": WorkflowAppLogCreatedFrom.SERVICE_API}
        )
    return run_id
