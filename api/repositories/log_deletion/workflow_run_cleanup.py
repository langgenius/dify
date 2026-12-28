"""Shared workflow-run hard-deletion cascade, active/shared guards, and keyset cursors.

Reused by both ``SQLAlchemyWorkflowLogDeleter`` (Step 3: standalone workflow apps)
and Chatflow conversation deletion (Step 4: exclusive linked workflow runs).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import batched
from typing import Any, Final, Protocol

from psycopg2.errors import QueryCanceled
from pymysql.constants import ER
from pymysql.err import OperationalError as PyMySQLOperationalError
from sqlalchemy import Select, delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from domain.log_deletion import ensure_naive_utc_datetime
from graphon.enums import WorkflowExecutionStatus
from libs.uuid_utils import canonical_uuid_or_none
from models.evaluation import EvaluationRunItem
from models.execution_extra_content import ExecutionExtraContent
from models.external_agent import ExternalWorkflowBudget
from models.human_input import (
    HumanInputDelivery,
    HumanInputForm,
    HumanInputFormRecipient,
    HumanInputFormUploadFile,
    HumanInputFormUploadToken,
)
from models.human_input_v2 import (
    HumanInputAuditEvent as HitlV2AuditEvent,
)
from models.human_input_v2 import (
    HumanInputDelivery as HitlV2Delivery,
)
from models.human_input_v2 import (
    HumanInputDeliveryAttempt as HitlV2DeliveryAttempt,
)
from models.human_input_v2 import (
    HumanInputForm as HitlV2Form,
)
from models.human_input_v2 import (
    HumanInputRecipient as HitlV2Recipient,
)
from models.model import App, Message
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    WorkflowAppLog,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowPause,
    WorkflowPauseReason,
    WorkflowRun,
)
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.external_agents.observability_repository import ExternalObservabilityRepository
from repositories.file.reference_queries import FileReclamationContext
from repositories.log_deletion.transaction import file_reclamation_transaction
from repositories.workflow.upload_file_references import get_referenced_upload_file_ids
from services.entities.upload_file import UploadFileReferenceCandidate
from services.external_agents.retention import ExternalDeletionKind
from services.file_reference_parser import TextLinkedUploadFileId, trusted_upload_file_ids

logger = logging.getLogger(__name__)

# One conversation may fan out to thousands of runs. Workspace retirement binds each run four times.
_ID_BATCH_SIZE = 2_000

TERMINAL_WORKFLOW_RUN_STATUSES: Final[tuple[WorkflowExecutionStatus, ...]] = (
    WorkflowExecutionStatus.SUCCEEDED,
    WorkflowExecutionStatus.FAILED,
    WorkflowExecutionStatus.STOPPED,
    WorkflowExecutionStatus.PARTIAL_SUCCEEDED,
)

ACTIVE_WORKFLOW_RUN_STATUSES: Final[frozenset[WorkflowExecutionStatus]] = frozenset(
    {
        WorkflowExecutionStatus.SCHEDULED,
        WorkflowExecutionStatus.RUNNING,
        WorkflowExecutionStatus.PAUSED,
    }
)


@dataclass(frozen=True, slots=True)
class WorkflowRunCleanupArtifacts:
    """Storage objects and candidate UploadFile IDs discovered before deleting DB rows."""

    exclusive_blob_keys: tuple[str, ...]
    candidate_upload_file_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkflowRunCascadeResult:
    """Exact counts and retired Agent Workspace IDs produced by one atomic cascade delete."""

    deleted_runs: int
    retired_workspace_ids: tuple[str, ...]


class UploadFileReclaimerPort(Protocol):
    def delete_unreferenced_files_in_session(
        self,
        session: Session,
        *,
        tenant_id: str,
        file_ids: Sequence[str],
        tool_file_ids: Sequence[str],
        delete_blob: Callable[[str], None],
        retry_on_contention: bool = True,
    ) -> tuple[str, ...]:
        """Stage released files in the supplied transaction. Delete blobs only after commit."""
        ...


class AgentResourceCollectorPort(Protocol):
    def __call__(self, *, tenant_id: str, workspace_ids: Sequence[str]) -> object: ...


def effective_log_deletion_upper_bound(
    *,
    dialect_name: str,
    filter_before: datetime,
    cutoff_at: datetime,
    submitted_at: datetime,
) -> datetime:
    """Return the inclusive UTC log bound for the requested end, task cutoff and submission time.

    PostgreSQL's ``CURRENT_TIMESTAMP(0)`` defaults and MySQL's second-precision columns
    can timestamp a later write at the start of the submission second. Exclude that
    entire second, preserving earlier fractional timestamps written explicitly on PostgreSQL.
    """
    normalized_before = ensure_naive_utc_datetime(filter_before)
    normalized_cutoff = ensure_naive_utc_datetime(cutoff_at)
    normalized_submitted = ensure_naive_utc_datetime(submitted_at)
    effective = min(normalized_before, normalized_cutoff)
    if dialect_name in {"postgresql", "mysql"}:
        last_safe_instant = normalized_submitted.replace(microsecond=0) - timedelta(microseconds=1)
        effective = min(effective, last_safe_instant)
    if dialect_name == "mysql":
        return effective.replace(microsecond=0)
    return effective


def encode_keyset_cursor(created_at: datetime, record_id: str) -> str:
    """Encode a deterministic ``(created_at, id)`` keyset pagination checkpoint."""
    normalized = ensure_naive_utc_datetime(created_at)
    return f"{normalized.isoformat()}|{record_id}"


def decode_keyset_cursor(cursor: str) -> tuple[datetime, str]:
    """Decode a persisted ``(created_at, id)`` keyset pagination checkpoint."""
    ts_part, sep, record_id = cursor.partition("|")
    if not sep or not ts_part or not record_id:
        raise ValueError(f"Malformed log-deletion keyset cursor: '{cursor}'.")
    return ensure_naive_utc_datetime(datetime.fromisoformat(ts_part)), record_id


def _decode_json_payload(payload: object) -> object:
    if isinstance(payload, Mapping):
        return {key: _decode_json_payload(value) for key, value in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [_decode_json_payload(value) for value in payload]
    if isinstance(payload, str):
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError):
            return payload
        if decoded == payload:
            return payload
        return _decode_json_payload(decoded)
    return payload


def extract_upload_ids_from_payloads(payloads: Iterable[object]) -> set[str]:
    """Collect canonical upload IDs from logs, ignoring text-only previews and malformed UUIDs.

    Accept only hyphenated or compact IDs. A bad UUID aborts the entire PostgreSQL lookup.
    """
    return {
        canonical
        for payload in payloads
        for file_id in trusted_upload_file_ids(_decode_json_payload(payload))
        if not isinstance(file_id, TextLinkedUploadFileId)
        and (canonical := canonical_uuid_or_none(file_id)) is not None
        and file_id.lower() in (canonical, canonical.replace("-", ""))
    }


def collect_payload_upload_ids(session: Session, *queries: Select[tuple[Any, ...]]) -> set[str]:
    """Stream payload-only projections in the caller's transaction and retain only file IDs.

    Close each cursor before issuing the next query, including on extraction errors.
    """
    file_ids: set[str] = set()
    for query in queries:
        with session.execute(query.execution_options(yield_per=64)) as rows:
            file_ids.update(extract_upload_ids_from_payloads(value for row in rows for value in row))
    return file_ids


def deleted_rowcount(result: object) -> int:
    if isinstance(result, CursorResult) and result.rowcount is not None and result.rowcount > 0:
        return int(result.rowcount)
    return 0


def id_batches(ids: Iterable[str]) -> Iterator[tuple[str, ...]]:
    """Bound SQL parameter lists without changing the caller's lock order or transaction."""
    return batched(ids, _ID_BATCH_SIZE, strict=False)


def find_active_workflow_run_ids(
    session: Session,
    *,
    tenant_id: str,
    run_ids: Sequence[str] | None,
) -> set[str]:
    """Return active, paused or waiting run IDs in the tenant, propagating read errors.

    A deletion batch passes its selected IDs. Only post-commit file cleanup uses
    None to include active runs in other apps that might share a candidate.
    """
    if run_ids is not None and not run_ids:
        return set()

    runs = select(WorkflowRun.id).where(WorkflowRun.tenant_id == tenant_id)
    pauses = select(WorkflowPause.workflow_run_id).where(WorkflowPause.resumed_at.is_(None))
    forms = select(HumanInputForm.workflow_run_id).where(
        HumanInputForm.tenant_id == tenant_id, HumanInputForm.status == HumanInputFormStatus.WAITING
    )
    v2_forms = select(HitlV2Form.workflow_run_id).where(
        HitlV2Form.tenant_id == tenant_id, HitlV2Form.status == HumanInputFormStatus.WAITING
    )
    if run_ids is None:
        runs = runs.where(WorkflowRun.status.in_(ACTIVE_WORKFLOW_RUN_STATUSES))
        pauses = pauses.join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id).where(
            WorkflowRun.tenant_id == tenant_id
        )
        return {run_id for run_id in session.scalars(runs.union_all(pauses, forms, v2_forms)) if run_id is not None}

    # A conversation batch may reference many runs. Keep each ID list in a separate statement.
    queries = (
        runs.where(WorkflowRun.id.in_(run_ids), WorkflowRun.status.notin_(TERMINAL_WORKFLOW_RUN_STATUSES)),
        pauses.where(WorkflowPause.workflow_run_id.in_(run_ids)),
        forms.where(HumanInputForm.workflow_run_id.in_(run_ids)),
        v2_forms.where(HitlV2Form.workflow_run_id.in_(run_ids)),
    )
    return {run_id for query in queries for run_id in session.scalars(query) if run_id is not None}


def get_log_deletion_workflow_file_reference_ids(
    session: Session, *, tenant_id: str, candidates: Sequence[UploadFileReferenceCandidate]
) -> set[str]:
    """Check locked files after a log batch commits, excluding finished run history.

    Preserve the other workflow owners and propagate failures to abort reclamation.
    """
    active_ids = find_active_workflow_run_ids(session, tenant_id=tenant_id, run_ids=None)
    return get_referenced_upload_file_ids(session, tenant_id=tenant_id, candidates=candidates, run_ids=active_ids)


def workflow_run_message_references(*, tenant_id: str) -> Select[tuple[str | None]]:
    """Select run references for preview and execution across all apps in the owning workspace.

    Callers supply the run predicate. Scoping by app also makes the existing
    (app_id, workflow_run_id) index prefix available without excluding sibling apps.
    """
    tenant_apps = select(App.id).where(App.tenant_id == tenant_id)
    return select(Message.workflow_run_id).where(Message.app_id.in_(tenant_apps), Message.workflow_run_id.is_not(None))


def find_shared_workflow_run_ids(
    session: Session,
    *,
    tenant_id: str,
    run_ids: Sequence[str],
    ignored_conversation_ids: Sequence[str] = (),
    check_workflow_app_logs: bool = False,
) -> set[str]:
    """Return runs referenced outside the batch, excluding only conversations being deleted in full."""
    if not run_ids:
        return set()

    shared_ids: set[str] = set()
    shared_ids.update(
        run_id
        for run_id in session.scalars(
            select(EvaluationRunItem.workflow_run_id).where(
                EvaluationRunItem.workflow_run_id.in_(run_ids),
            )
        )
        if run_id is not None
    )

    msg_stmt = workflow_run_message_references(tenant_id=tenant_id).where(Message.workflow_run_id.in_(run_ids))
    if ignored_conversation_ids:
        msg_stmt = msg_stmt.where(Message.conversation_id.notin_(ignored_conversation_ids))
    shared_ids.update(run_id for run_id in session.scalars(msg_stmt) if run_id is not None)

    if check_workflow_app_logs:
        shared_ids.update(
            session.scalars(
                select(WorkflowAppLog.workflow_run_id).where(
                    WorkflowAppLog.tenant_id == tenant_id,
                    WorkflowAppLog.workflow_run_id.in_(run_ids),
                )
            )
        )
    return shared_ids


def _workflow_payload_upload_ids(session: Session, *, tenant_id: str, run_ids: Sequence[str]) -> set[str]:
    """Collect input, output, offload and form file IDs for one bounded group of runs."""
    # Read node and form payloads without materializing their IDs or the entire result set.
    nodes = (
        WorkflowNodeExecutionModel.tenant_id == tenant_id,
        WorkflowNodeExecutionModel.workflow_run_id.in_(run_ids),
    )
    forms = (HumanInputForm.tenant_id == tenant_id, HumanInputForm.workflow_run_id.in_(run_ids))
    candidate_file_ids = collect_payload_upload_ids(
        session,
        select(WorkflowRun.inputs, WorkflowRun.outputs).where(
            WorkflowRun.tenant_id == tenant_id, WorkflowRun.id.in_(run_ids)
        ),
        select(
            WorkflowNodeExecutionModel.inputs,
            WorkflowNodeExecutionModel.process_data,
            WorkflowNodeExecutionModel.outputs,
            WorkflowNodeExecutionModel.execution_metadata,
        ).where(*nodes),
        select(HumanInputForm.form_definition, HumanInputForm.rendered_content, HumanInputForm.submitted_data).where(
            *forms
        ),
        select(HitlV2Form.raw_submission_inputs, HitlV2Form.normalized_submission_data).where(
            HitlV2Form.tenant_id == tenant_id, HitlV2Form.workflow_run_id.in_(run_ids)
        ),
    )
    candidate_file_ids.update(
        session.scalars(
            select(WorkflowNodeExecutionOffload.file_id).where(
                WorkflowNodeExecutionOffload.tenant_id == tenant_id,
                WorkflowNodeExecutionOffload.node_execution_id.in_(select(WorkflowNodeExecutionModel.id).where(*nodes)),
            )
        )
    )
    candidate_file_ids.update(
        session.scalars(
            select(HumanInputFormUploadFile.upload_file_id).where(
                HumanInputFormUploadFile.tenant_id == tenant_id,
                HumanInputFormUploadFile.form_id.in_(select(HumanInputForm.id).where(*forms)),
            )
        )
    )

    return candidate_file_ids


def collect_workflow_run_cleanup_artifacts(
    session: Session,
    *,
    tenant_id: str,
    run_ids: Sequence[str],
) -> WorkflowRunCleanupArtifacts:
    """Collect exclusive storage keys and candidate UploadFile IDs before deleting DB rows."""
    blob_keys: set[str] = set()
    candidate_file_ids: set[str] = set()
    for batch in id_batches(run_ids):
        blob_keys.update(
            key
            for key in session.scalars(
                select(WorkflowPause.state_object_key).where(WorkflowPause.workflow_run_id.in_(batch))
            )
            if key
        )
        candidate_file_ids.update(_workflow_payload_upload_ids(session, tenant_id=tenant_id, run_ids=batch))

    # External Agent lease keys belong to its retention sweep, including pending writes and retries.
    return WorkflowRunCleanupArtifacts(
        exclusive_blob_keys=tuple(sorted(blob_keys)),
        candidate_upload_file_ids=tuple(sorted(candidate_file_ids)),
    )


def delete_storage_blobs(
    keys: Sequence[str],
    *,
    tenant_id: str,
    task_id: str,
    delete_blob: Callable[[str], None],
) -> None:
    """Delete exclusive keys from a committed batch. Ignore missing objects and log other failures by task and key."""
    for key in keys:
        if not key:
            continue
        try:
            delete_blob(key)
        except FileNotFoundError:
            continue
        except Exception as exc:
            logger.warning(
                "Failed to delete log-deletion storage object: tenant=%s task=%s key=%s: %s",
                tenant_id,
                task_id,
                key,
                exc,
                extra={"tenant_id": tenant_id, "task_id": task_id},
            )


def run_post_commit_log_deletion_cleanup(
    *,
    tenant_id: str,
    task_id: str,
    blob_keys: Sequence[str],
    workspace_ids: Sequence[str],
    delete_blob: Callable[[str], None],
    enqueue_agent_resource_collection: AgentResourceCollectorPort | None,
) -> None:
    """Remove exclusive blobs and enqueue retired workspaces for one committed log batch.

    Log individual failures and continue. The worker groups potentially shared
    files across batches and checks their owners separately.
    """
    if blob_keys:
        delete_storage_blobs(blob_keys, tenant_id=tenant_id, task_id=task_id, delete_blob=delete_blob)

    if workspace_ids and enqueue_agent_resource_collection is not None:
        try:
            enqueue_agent_resource_collection(tenant_id=tenant_id, workspace_ids=workspace_ids)
        except Exception:
            logger.warning(
                "Failed to enqueue Agent Workspace collection after log deletion: tenant=%s task=%s",
                tenant_id,
                task_id,
                exc_info=True,
            )


def reclaim_log_deletion_files(
    *,
    session_factory: sessionmaker[Session],
    upload_file_reclaimer: UploadFileReclaimerPort,
    delete_blob: Callable[[str], None],
    tenant_id: str,
    task_id: str,
    upload_file_ids: tuple[str, ...],
    tool_file_ids: tuple[str, ...],
    deadline: float,
) -> tuple[str, ...]:
    """Recheck committed candidates under a shared monotonic deadline and return released IDs.

    Roll back failed checks before reporting a timeout or propagating other errors.
    The reclaimer publishes blob deletions only after metadata commits and
    identifies failed or skipped deletes by their original tenant and task.
    """
    context = FileReclamationContext(tenant_id=tenant_id, task_id=task_id, deadline=deadline)
    try:
        with file_reclamation_transaction(session_factory, context) as session:
            return upload_file_reclaimer.delete_unreferenced_files_in_session(
                session,
                tenant_id=tenant_id,
                file_ids=upload_file_ids,
                tool_file_ids=tool_file_ids,
                delete_blob=delete_blob,
                # Surface owner lock conflicts so the worker can report the affected IDs.
                retry_on_contention=True,
            )
    except DBAPIError as error:
        original = error.orig
        if isinstance(original, QueryCanceled) or (
            isinstance(original, PyMySQLOperationalError) and original.args and original.args[0] == ER.QUERY_TIMEOUT
        ):
            raise TimeoutError("Log deletion file reference query canceled or timed out.") from error
        raise


def delete_workflow_runs_in_session(
    session: Session,
    *,
    tenant_id: str,
    app_id: str,
    run_ids: Sequence[str],
) -> WorkflowRunCascadeResult:
    """Delete exclusive terminal runs and revoke their External Agent data in one transaction.

    Caller owns the enclosing transaction and must have verified active task lease
    ownership beforehand.
    """
    if not run_ids:
        return WorkflowRunCascadeResult(deleted_runs=0, retired_workspace_ids=())

    run_id_list = list(dict.fromkeys(run_ids))

    # 1. Stage Agent Workspace retirement BEFORE removing node executions (which identify nested tool ownership).
    retired_workspace_ids = AgentWorkspaceRepository(session=session).retire_workflow_runs(
        tenant_id=tenant_id, app_id=app_id, workflow_run_ids=run_id_list
    )

    # 2. Workflow pauses and pause reasons.
    pause_ids = list(session.scalars(select(WorkflowPause.id).where(WorkflowPause.workflow_run_id.in_(run_id_list))))
    for batch in id_batches(pause_ids):
        session.execute(delete(WorkflowPauseReason).where(WorkflowPauseReason.pause_id.in_(batch)))
        session.execute(delete(WorkflowPause).where(WorkflowPause.id.in_(batch)))

    # 3. Uploads lock form -> recipient -> token. Lock the form first so deleting
    # a token cannot deadlock with an uploader holding the recipient lock.
    legacy_form_ids = list(
        session.scalars(
            select(HumanInputForm.id)
            .where(
                HumanInputForm.tenant_id == tenant_id,
                HumanInputForm.workflow_run_id.in_(run_id_list),
            )
            .order_by(HumanInputForm.id)
            .with_for_update()
        )
    )
    for batch in id_batches(legacy_form_ids):
        session.execute(
            delete(HumanInputFormUploadFile).where(
                HumanInputFormUploadFile.tenant_id == tenant_id,
                HumanInputFormUploadFile.form_id.in_(batch),
            )
        )
        session.execute(
            delete(HumanInputFormUploadToken).where(
                HumanInputFormUploadToken.tenant_id == tenant_id,
                HumanInputFormUploadToken.form_id.in_(batch),
            )
        )
        session.execute(delete(HumanInputFormRecipient).where(HumanInputFormRecipient.form_id.in_(batch)))
        session.execute(delete(HumanInputDelivery).where(HumanInputDelivery.form_id.in_(batch)))
        session.execute(
            delete(HumanInputForm).where(
                HumanInputForm.tenant_id == tenant_id,
                HumanInputForm.id.in_(batch),
            )
        )

    # 4. HITL v2 forms and child tables.
    v2_form_ids = list(
        session.scalars(
            select(HitlV2Form.id).where(
                HitlV2Form.tenant_id == tenant_id,
                HitlV2Form.workflow_run_id.in_(run_id_list),
            )
        )
    )
    for batch in id_batches(v2_form_ids):
        session.execute(
            delete(HitlV2AuditEvent).where(
                HitlV2AuditEvent.tenant_id == tenant_id,
                HitlV2AuditEvent.form_id.in_(batch),
            )
        )
        session.execute(
            delete(HitlV2DeliveryAttempt).where(
                HitlV2DeliveryAttempt.tenant_id == tenant_id,
                HitlV2DeliveryAttempt.form_id.in_(batch),
            )
        )
        session.execute(
            delete(HitlV2Delivery).where(
                HitlV2Delivery.tenant_id == tenant_id,
                HitlV2Delivery.form_id.in_(batch),
            )
        )
        session.execute(
            delete(HitlV2Recipient).where(
                HitlV2Recipient.tenant_id == tenant_id,
                HitlV2Recipient.form_id.in_(batch),
            )
        )
        session.execute(
            delete(HitlV2Form).where(
                HitlV2Form.tenant_id == tenant_id,
                HitlV2Form.id.in_(batch),
            )
        )

    # 5. Execution extra contents.
    session.execute(delete(ExecutionExtraContent).where(ExecutionExtraContent.workflow_run_id.in_(run_id_list)))

    # 6. Revoke External Agent activity before removing the run. Its owner drains outstanding I/O.
    ExternalObservabilityRepository.fence_log_parents_in_session(
        session, tenant_id=tenant_id, app_id=app_id, kind=ExternalDeletionKind.WORKFLOW_RUN, owner_ids=run_id_list
    )
    session.execute(
        delete(ExternalWorkflowBudget).where(
            ExternalWorkflowBudget.tenant_id == tenant_id,
            ExternalWorkflowBudget.workflow_run_id.in_(run_id_list),
        )
    )

    # 7. Node executions (including nested workflow-tool rows with the same workflow_run_id) & offloads.
    nodes = (
        WorkflowNodeExecutionModel.tenant_id == tenant_id,
        WorkflowNodeExecutionModel.workflow_run_id.in_(run_id_list),
    )
    session.execute(
        delete(WorkflowNodeExecutionOffload)
        .where(
            WorkflowNodeExecutionOffload.tenant_id == tenant_id,
            WorkflowNodeExecutionOffload.node_execution_id.in_(select(WorkflowNodeExecutionModel.id).where(*nodes)),
        )
        .execution_options(synchronize_session=False)
    )
    session.execute(delete(WorkflowNodeExecutionModel).where(*nodes).execution_options(synchronize_session=False))

    # 8. Trigger logs, app logs, and root workflow runs.
    session.execute(
        delete(WorkflowTriggerLog).where(
            WorkflowTriggerLog.tenant_id == tenant_id,
            WorkflowTriggerLog.app_id == app_id,
            WorkflowTriggerLog.workflow_run_id.in_(run_id_list),
        )
    )
    session.execute(
        delete(WorkflowAppLog).where(
            WorkflowAppLog.tenant_id == tenant_id,
            WorkflowAppLog.app_id == app_id,
            WorkflowAppLog.workflow_run_id.in_(run_id_list),
        )
    )
    runs_result = session.execute(
        delete(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id,
            WorkflowRun.app_id == app_id,
            WorkflowRun.id.in_(run_id_list),
        )
    )
    return WorkflowRunCascadeResult(
        deleted_runs=deleted_rowcount(runs_result),
        retired_workspace_ids=tuple(retired_workspace_ids),
    )
