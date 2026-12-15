"""Synthetic historical app logs for the isolated gray log-deletion build."""

import json
import re
from collections import defaultdict
from datetime import datetime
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
from models import AppMode, Conversation, EndUser, Message, MessageFile, UploadFile
from models.base import TypeBase
from models.enums import ConversationFromSource, EndUserType, InvokeFrom, MessageFileBelongsTo, WorkflowRunTriggeredFrom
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
GRAY_END_USER_NAME: Final = "Gray log deletion test"
_BATCH_SIZE: Final = 200


def seed_gray_logs(
    session_factory: sessionmaker[Session],
    *,
    tenant_id: str,
    app_id: str,
    session_id: str,
    count: int,
    created_at: datetime,
    with_files: bool = False,
) -> str:
    """Insert one isolated history atomically, returning its new end-user ID.

    The caller supplies a fresh session marker for an allowed test app. All timestamps
    are identical to exercise cursor ties. Optional uploads have metadata only.
    Reject invalid requests before writing and roll back all batches on insertion errors.
    """
    match = re.fullmatch(r"logdel-test-([0-9a-f]{32})", session_id)
    if not match or (user_uuid := UUID(hex=match[1])).version != 4:
        raise ValueError("Expected a fresh logdel-test- session ID with a UUID4 hex suffix.")
    if not 1 <= count <= MAX_SEED_COUNT:
        raise ValueError(f"Seed count must be between 1 and {MAX_SEED_COUNT}.")
    end_user_id = str(user_uuid)
    created_at = ensure_naive_utc_datetime(created_at).replace(microsecond=0)
    with session_factory.begin() as session:
        app = find_gray_app(session, workspace_id=tenant_id, app_id=app_id)
        if app is None or app.mode not in SUPPORTED_LOG_DELETION_APP_MODES:
            raise ValueError("Expected a supported log-deletion app in the specified tenant.")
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
                "created_at": created_at,
                "updated_at": created_at,
            },
        )
        workflow_id = app.workflow_id or str(uuid4())
        shared_upload_id = str(uuid4()) if with_files and count > 1 else None
        for start in range(0, count, _BATCH_SIZE):
            _seed_batch(
                connection,
                tenant_id=tenant_id,
                app_id=app_id,
                mode=app.mode,
                workflow_id=workflow_id,
                end_user_id=end_user_id,
                session_id=session_id,
                created_at=created_at,
                indices=range(start, min(start + _BATCH_SIZE, count)),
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
    created_at: datetime,
    indices: range,
    with_files: bool,
    shared_upload_id: str | None,
) -> None:
    """Bulk-insert only the rows needed by this app mode, in parent-before-child order."""
    rows: dict[type[TypeBase], list[dict[str, object]]] = defaultdict(list)
    creator = {"created_by_role": CreatorUserRole.END_USER, "created_by": end_user_id, "created_at": created_at}
    workflow = {**creator, "tenant_id": tenant_id, "app_id": app_id, "workflow_id": workflow_id}
    for index in indices:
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

        run_id = None
        if mode in (AppMode.ADVANCED_CHAT, AppMode.WORKFLOW):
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
                    "total_steps": 1,
                    "finished_at": created_at,
                }
            )
            rows[WorkflowNodeExecutionModel].append(
                {
                    **workflow,
                    "workflow_run_id": run_id,
                    "triggered_from": WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    "index": 1,
                    "node_id": "start",
                    "node_type": "start",
                    "title": "Start",
                    "status": WorkflowNodeExecutionStatus.SUCCEEDED,
                    "finished_at": created_at,
                }
            )
            # A standalone app log would make a Chatflow run shared and block its cascade.
            if mode == AppMode.WORKFLOW:
                rows[WorkflowAppLog].append(
                    {**workflow, "workflow_run_id": run_id, "created_from": WorkflowAppLogCreatedFrom.SERVICE_API}
                )

        if mode != AppMode.WORKFLOW:
            conversation_id = str(uuid4())
            message_id = str(uuid4())
            common = {
                "app_id": app_id,
                "from_source": ConversationFromSource.API,
                "from_end_user_id": end_user_id,
                "invoke_from": InvokeFrom.WEB_APP if mode == AppMode.AGENT else InvokeFrom.SERVICE_API,
                "inputs": inputs,
                "created_at": created_at,
                "updated_at": created_at,
            }
            query = f"{GRAY_END_USER_NAME} {index + 1}"
            rows[Conversation].append(
                {**common, "id": conversation_id, "mode": mode, "name": query, "dialogue_count": 1}
            )
            rows[Message].append(
                {
                    **common,
                    "id": message_id,
                    "conversation_id": conversation_id,
                    "workflow_run_id": run_id,
                    "app_mode": mode,
                    "query": query,
                    "message": [{"role": "user", "text": query}],
                    "answer": "Synthetic response",
                }
            )
            if upload_id:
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

    for model, batch in rows.items():
        connection.execute(insert(model), batch)
