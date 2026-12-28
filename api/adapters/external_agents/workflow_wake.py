"""SQL-backed terminal projection and workflow wake; no workflow executor import."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from models.external_agent import ExternalAgentCommand
from models.external_agent_trace import ExternalAgentDataTombstone
from models.workflow import WorkflowNodeExecutionModel, WorkflowPause, WorkflowRun
from services.external_agents.execution_usage import ExternalExecutionUsageQuery
from services.external_agents.io_contracts import JsonObject, JsonValue
from services.external_agents.runtime_contracts import Invocation, LocalState, RuntimeScope
from services.file_service import UploadFileCreator

logger = logging.getLogger(__name__)


def last_run_inputs(parts: tuple[JsonObject, ...]) -> JsonObject:
    """Project admitted frozen parts without loading files or rerendering variables.

    Preconditions: parts come from the selected persisted Invocation.
    Postconditions: text is
    joined in its original order; file references retain their relative order
    and expose only the stored ID and supported reference kind. Extra fields,
    bytes, URLs and credentials never enter the Last Run projection.
    """
    texts: list[str] = []
    files: list[JsonValue] = []
    for part in parts:
        text = part.get("text")
        if isinstance(text, str):
            texts.append(text)
        reference = part.get("fileRef")
        if isinstance(reference, dict):
            identifier, kind = reference.get("file_id"), reference.get("kind")
            if (
                isinstance(identifier, str)
                and identifier
                and isinstance(kind, str)
                and kind in {"upload", "tool", "datasource"}
            ):
                files.append({"file_id": identifier, "kind": kind})
    result: JsonObject = {"agent_task": "".join(texts)}
    if files:
        result["file_refs"] = files
    return result


def _terminal_metadata(
    *,
    usage: ExternalExecutionUsageQuery,
    invocation: Invocation,
    agent_log: JsonObject,
    existing: Mapping[WorkflowNodeExecutionMetadataKey, object],
    now: datetime,
) -> dict[WorkflowNodeExecutionMetadataKey, object]:
    """Replace a terminal projection's usage; never add it to previous totals.

    Preconditions: invocation identifies the admitted persisted execution and
    existing metadata belongs to that caller. A complete reported call total,
    including zero, is published at the standard metadata key. Unknown usage
    or query failure adds no total and cannot change the business result.
    Recognized unrelated metadata survives every idempotent terminal projection; this
    projection replaces its owned total rather than retaining a stale number.
    """
    metadata = {
        **{key: value for key, value in existing.items() if key != WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS},
        WorkflowNodeExecutionMetadataKey.AGENT_LOG: agent_log,
    }
    try:
        total = usage.total_tokens(invocation.scope, invocation.id, now=now)
    except Exception:
        logger.warning("External execution usage could not be read: invocation_id=%s", invocation.id)
        total = None
    if total is not None:
        metadata[WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS] = total
    return metadata


def _retained_node_metadata(
    metadata: Mapping[str, object], *, invocation_id: str
) -> dict[WorkflowNodeExecutionMetadataKey, object]:
    """Retain legal metadata without making unsupported legacy keys executable.

    Preconditions: metadata is the existing caller's decoded JSON object.
    Postconditions: recognized metadata survives except the replaced token total.
    Unknown legacy keys retain the old projection's omission behavior and emit
    a bounded diagnostic with only an Invocation ID and field count. They never
    fail terminal publication or widen Graphon's closed metadata contract.
    """
    known = {key.value: key for key in WorkflowNodeExecutionMetadataKey}
    unknown_count = sum(key not in known for key in metadata)
    if unknown_count:
        logger.warning(
            "External terminal metadata omitted unsupported fields: invocation_id=%s unsupported_field_count=%s",
            invocation_id,
            unknown_count,
        )
    return {
        known[key]: value
        for key, value in metadata.items()
        if key in known and key != WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS
    }


class DifyExternalWorkflowWake:
    """Retry an early wake until a durable checkpoint exists; never revive stopped runs."""

    def __init__(
        self,
        *,
        sessions: sessionmaker[Session],
        enqueue_resume: Callable[[str], None],
        usage: ExternalExecutionUsageQuery,
        files: UploadFileCreator,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions, self._enqueue_resume = sessions, enqueue_resume
        self._usage = usage
        self._files = files
        self._now = now or (lambda: datetime.now(UTC))

    def wake(self, scope: RuntimeScope, invocation) -> bool:
        run_id = invocation.identity.workflow_run_id
        if run_id is None:
            return self._finish_node_debug(scope, invocation) if scope.origin == "node_debug" else True
        now = self._now()
        with self._sessions() as session, session.begin():
            if self._parent_deleted(session, scope, invocation):
                return True
            run = session.scalar(
                select(WorkflowRun)
                .where(
                    WorkflowRun.id == run_id,
                    WorkflowRun.tenant_id == scope.tenant_id,
                    WorkflowRun.app_id == scope.app_id,
                    WorkflowRun.created_by == scope.initiator_id,
                    WorkflowRun.created_by_role == scope.actor_role,
                )
                .with_for_update()
            )
            if run is None or run.stop_requested_at is not None or str(run.status) not in {"running", "paused"}:
                return True
            caller = session.scalar(
                select(WorkflowNodeExecutionModel)
                .where(
                    (WorkflowNodeExecutionModel.id == invocation.caller_execution_id)
                    if invocation.caller_execution_id
                    else or_(
                        WorkflowNodeExecutionModel.node_execution_id == invocation.identity.execution_id,
                        WorkflowNodeExecutionModel.id == invocation.identity.execution_id,
                    ),
                    WorkflowNodeExecutionModel.tenant_id == scope.tenant_id,
                    WorkflowNodeExecutionModel.app_id == scope.app_id,
                    WorkflowNodeExecutionModel.workflow_run_id == run_id,
                    WorkflowNodeExecutionModel.node_id == invocation.identity.node_id,
                )
                .with_for_update()
            )
            if caller is not None and str(caller.status) in {"succeeded", "failed", "exception"}:
                return True  # Progress is acknowledged by persisted caller state, never by queue delivery.
            if now >= invocation.logical_deadline:
                message = "Workflow logical budget expired before external result consumption."
                run.stop_requested_at = now.replace(tzinfo=None)
                run.status, run.error, run.finished_at = (
                    WorkflowExecutionStatus.FAILED,
                    message,
                    now.replace(tzinfo=None),
                )
                if caller is not None:
                    caller.status, caller.error, caller.finished_at = (
                        WorkflowNodeExecutionStatus.FAILED,
                        message,
                        now.replace(tzinfo=None),
                    )
                    caller.outputs = "{}"
                return True
            checkpoint = session.scalar(
                select(WorkflowPause).where(
                    WorkflowPause.workflow_run_id == run_id,
                    WorkflowPause.resumed_at.is_(None),
                )
            )
            if str(run.status) != "paused" or checkpoint is None:
                return False
            published = session.scalar(
                select(ExternalAgentCommand.id)
                .where(
                    ExternalAgentCommand.tenant_id == scope.tenant_id,
                    ExternalAgentCommand.invocation_id == invocation.id,
                    ExternalAgentCommand.kind == "wake",
                    ExternalAgentCommand.payload["resume_pause_id"].as_string() == checkpoint.id,
                    ExternalAgentCommand.payload["resume_publish_until"].as_string() > now.isoformat(),
                )
                .limit(1)
            )
            if published is not None:
                return False
            command = session.scalar(
                select(ExternalAgentCommand)
                .where(
                    ExternalAgentCommand.tenant_id == scope.tenant_id,
                    ExternalAgentCommand.invocation_id == invocation.id,
                    ExternalAgentCommand.kind == "wake",
                )
                .order_by(ExternalAgentCommand.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            if command is None:
                return False
            command.payload = {
                "resume_pause_id": checkpoint.id,
                "resume_publish_until": (now + timedelta(seconds=120)).isoformat(),
            }
        self._enqueue_resume(run_id)
        return False

    @staticmethod
    def _parent_deleted(session: Session, scope: RuntimeScope, invocation) -> bool:
        owners = [
            ("tenant", scope.tenant_id),
            ("app", scope.app_id),
            ("workflow_run", invocation.identity.workflow_run_id),
            ("conversation", invocation.identity.conversation_id),
        ]
        conditions = [
            (ExternalAgentDataTombstone.owner_kind == kind) & (ExternalAgentDataTombstone.owner_id == identity)
            for kind, identity in owners
            if identity
        ]
        return (
            session.scalar(
                select(ExternalAgentDataTombstone.id)
                .where(
                    ExternalAgentDataTombstone.tenant_id == scope.tenant_id,
                    or_(*conditions),
                )
                .limit(1)
            )
            is not None
        )

    def _finish_node_debug(self, scope: RuntimeScope, invocation) -> bool:
        """Project a durable terminal result into its exact standalone caller.

        Preconditions: the runtime supplies an admitted, persisted terminal
        Invocation. Owner, deletion and finalized-invocation fences still hold.
        Postconditions: SQL and the configured terminal append carry identical
        frozen inputs and metadata. Replay replaces totals without another Send;
        unavailable usage cannot change business status or inferred token use.
        """
        from graphon.entities import WorkflowNodeExecution
        from models.account import Account
        from models.workflow import WorkflowNodeExecutionTriggeredFrom
        from repositories.workflow.factory import WorkflowRepositoryFactory
        from services.workflow_draft_variable_service import DraftVariableSaver

        job = invocation.job.get("_node_debug")
        app_id = scope.app_id
        if not isinstance(job, dict) or app_id is None:
            return True
        terminal_metadata = _terminal_metadata(
            usage=self._usage,
            invocation=invocation,
            existing={},
            agent_log={
                "invocation_id": invocation.id,
                "agent_id": invocation.agent_id,
                "asset_snapshot": invocation.asset_snapshot,
                "external_task_id": invocation.remote_task_id,
                "external_task_status": invocation.remote_state,
                "submission_state": invocation.submission_state.value,
                "cancellation_state": invocation.cancel_state.value,
            },
            now=self._now(),
        )
        with self._sessions() as session, session.begin():
            if self._parent_deleted(session, scope, invocation):
                return True
            row = session.scalar(
                select(WorkflowNodeExecutionModel)
                .where(
                    (WorkflowNodeExecutionModel.id == invocation.caller_execution_id)
                    if invocation.caller_execution_id
                    else or_(
                        WorkflowNodeExecutionModel.node_execution_id == invocation.identity.execution_id,
                        WorkflowNodeExecutionModel.id == invocation.identity.execution_id,
                    ),
                    WorkflowNodeExecutionModel.tenant_id == scope.tenant_id,
                    WorkflowNodeExecutionModel.app_id == scope.app_id,
                    WorkflowNodeExecutionModel.workflow_id == job.get("workflow_id"),
                    WorkflowNodeExecutionModel.node_id == invocation.identity.node_id,
                    WorkflowNodeExecutionModel.workflow_run_id.is_(None),
                    WorkflowNodeExecutionModel.created_by == scope.initiator_id,
                    WorkflowNodeExecutionModel.created_by_role == scope.actor_role,
                )
                .with_for_update()
            )
            if row is None:
                return True
            if str(row.status) == "running":
                return False
            finalized = str(row.status) != "paused"
            if finalized and row.execution_metadata_dict.get("agent_log", {}).get("invocation_id") != invocation.id:
                return True
            outputs = invocation.outputs or {}
            status = (
                WorkflowNodeExecutionStatus.SUCCEEDED
                if invocation.local_state == LocalState.SUCCEEDED
                else WorkflowNodeExecutionStatus.FAILED
            )
            error = invocation.error_message
            strategy = job.get("error_strategy")
            if status == WorkflowNodeExecutionStatus.FAILED and strategy in {"default-value", "fail-branch"}:
                if not (invocation.error_code == "ambiguous_output" and strategy == "default-value"):
                    outputs = {"error_message": error, "error_type": invocation.error_code}
                    defaults = job.get("defaults")
                    if strategy == "default-value" and isinstance(defaults, dict):
                        outputs.update(defaults)
                    status = WorkflowNodeExecutionStatus.EXCEPTION
            row.status = status
            row.inputs = json.dumps(last_run_inputs(invocation.parts), ensure_ascii=False, allow_nan=False)
            row.outputs = json.dumps(outputs, ensure_ascii=False, allow_nan=False)
            row.error = error if status == WorkflowNodeExecutionStatus.FAILED else None
            finished_at = (invocation.local_wait_ended_at or datetime.now(UTC)).replace(tzinfo=None)
            row.finished_at = finished_at
            row.elapsed_time = max((finished_at - row.created_at).total_seconds(), 0)
            metadata = {
                **_retained_node_metadata(row.execution_metadata_dict, invocation_id=invocation.id),
                **terminal_metadata,
            }
            row.execution_metadata = json.dumps(metadata, ensure_ascii=False, allow_nan=False)
            latest = session.scalar(
                select(WorkflowNodeExecutionModel.id)
                .where(
                    WorkflowNodeExecutionModel.tenant_id == scope.tenant_id,
                    WorkflowNodeExecutionModel.app_id == scope.app_id,
                    WorkflowNodeExecutionModel.workflow_id == row.workflow_id,
                    WorkflowNodeExecutionModel.node_id == row.node_id,
                )
                .order_by(WorkflowNodeExecutionModel.created_at.desc(), WorkflowNodeExecutionModel.id.desc())
                .limit(1)
            )
            account = session.get(Account, scope.initiator_id)
            if latest == row.id and account is not None and not finalized:
                DraftVariableSaver(
                    session=session,
                    tenant_id=scope.tenant_id,
                    app_id=app_id,
                    node_id=row.node_id,
                    node_type=row.node_type,
                    node_execution_id=row.id,
                    user=account,
                    files=self._files,
                ).save(
                    process_data={"external_invocation_id": invocation.id},
                    outputs=outputs,
                )
            if account is None:
                return True
            repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
                session_factory=self._sessions,
                tenant_id=scope.tenant_id,
                user=account,
                app_id=app_id,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
                files=self._files,
            )
            terminal = WorkflowNodeExecution(
                id=row.id,
                node_execution_id=row.node_execution_id,
                workflow_id=row.workflow_id,
                index=row.index,
                predecessor_node_id=row.predecessor_node_id,
                node_id=row.node_id,
                node_type=row.node_type,
                title=row.title,
                inputs=row.inputs_dict,
                process_data=row.process_data_dict,
                outputs=outputs,
                metadata=metadata,
                status=row.status,
                error=row.error,
                elapsed_time=row.elapsed_time,
                created_at=row.created_at,
                finished_at=row.finished_at,
            )
        # Preserve the configured LogStore/Celery terminal append as well as SQL
        # Last Run. A failed append leaves WAKE leased for bounded replay. Its
        # next delivery reads this same terminal row and never repeats Send.
        repository.save(terminal)
        return True
