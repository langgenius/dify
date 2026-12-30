"""Node execution history scoped to the owning run and tool invocation."""

import json
from dataclasses import dataclass

from dify_runner_core.constants import (
    ToolProviderKind,
)
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.node_execution_process_data import WORKFLOW_TOOL_INVOCATION_ID_KEY, WORKFLOW_TOOL_ROOT_APP_ID_KEY
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.workflow import (
    WorkflowNodeExecutionModel as NodeRow,
)
from models.workflow import (
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.workflow.runtime_pins import (
    workflow_sources_for_root,
)
from services.app_runtime import (
    MissingPublicationError,
    NodeResult,
    Run,
    RunConflictError,
    RuntimePolicy,
    UnsupportedWorkflowError,
)

from .scope import run_owner


def _node_result(row: NodeRow) -> NodeResult:
    """Project a stored terminal execution without exporting node inputs or provider details."""
    child = row.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
    return NodeResult.model_validate(
        {
            "execution_id": row.node_execution_id,
            "node_id": row.node_id,
            "status": row.status.value,
            "index": row.index,
            "parent_execution_id": row.triggered_from_node_execution_id if child else "",
            "workflow_tool_invocation_id": json.loads(row.process_data or "{}")[WORKFLOW_TOOL_INVOCATION_ID_KEY]
            if child
            else "",
            "source_workflow_id": row.workflow_id if child else "",
        }
    )


@dataclass
class SQLNodeExecutionStore:
    _sessions: sessionmaker[Session]
    _policy: RuntimePolicy

    def save_nodes(self, run: Run, nodes: list[NodeResult]) -> None:
        """Serialize batches against FinishRun. Repeated identical results are safe; conflicts roll back the batch."""
        from services.workflow.inspector_events import publish_node_changed

        changed = []
        with self._sessions.begin() as session:
            record = session.scalar(select(WorkflowRun).where(*run_owner(run)).with_for_update())
            if not record or record.status != WorkflowExecutionStatus.RUNNING:
                raise MissingPublicationError("Active run unavailable")
            batch = _NodeBatch(session, record, nodes, self._policy)
            for item in sorted(nodes, key=lambda n: n.index):
                if batch.stage(session, item):
                    changed.append(item)

        for item in changed:
            publish_node_changed(workflow_run_id=run.run_id, node_id=item.node_id, status=item.status.value)

    def load_nodes(self, run: Run, after: int, limit: int) -> list[NodeResult]:
        """Read one page of standalone execution metadata after an exclusive start index."""
        with self._sessions() as session:
            if not session.scalar(select(WorkflowRun.id).where(*run_owner(run))):
                raise MissingPublicationError("Run unavailable")
            rows = session.scalars(
                select(NodeRow)
                .where(
                    NodeRow.workflow_run_id == run.run_id,
                    NodeRow.tenant_id == run.revision.tenant_id,
                    NodeRow.status != WorkflowNodeExecutionStatus.PAUSED,
                    or_(
                        (NodeRow.app_id == run.revision.app_id) & (NodeRow.workflow_id == run.revision.revision_id),
                        NodeRow.workflow_tool_owned_by_app(
                            tenant_id=run.revision.tenant_id, app_id=run.revision.app_id
                        ),
                    ),
                    NodeRow.index > after,
                )
                .order_by(NodeRow.index)
                .limit(limit)
            )
            return [_node_result(row) for row in rows]


class _NodeBatch:
    """Keep parent ownership, execution IDs and indices consistent across one locked run batch."""

    def __init__(self, session: Session, record: WorkflowRun, nodes: list[NodeResult], policy: RuntimePolicy) -> None:
        self.record = record
        if not record.graph:
            raise MissingPublicationError("Active run unavailable")
        try:
            self.single_step = bool(json.loads(record.inputs or "{}").get("__single_container_run__"))
        except (TypeError, ValueError):
            self.single_step = False
        parents = {n.parent_execution_id for n in nodes if n.parent_execution_id}
        if parents and not (policy.allow_tools or policy.allow_workflow_tools):
            raise UnsupportedWorkflowError("Workflow Tool persistence disabled")
        sources = (
            workflow_sources_for_root(
                session,
                record.tenant_id,
                record.workflow_id,
                record.graph,
                policy=policy,
            )
            if parents
            else {}
        )
        graphs = {
            source.id: {n["id"]: n["data"] for n in json.loads(source.graph)["nodes"]} for source in sources.values()
        }
        graphs[record.workflow_id] = {n["id"]: n["data"] for n in json.loads(record.graph)["nodes"]}
        rows = session.scalars(
            select(NodeRow).where(
                NodeRow.workflow_run_id == record.id,
                NodeRow.tenant_id == record.tenant_id,
                or_(
                    NodeRow.index.in_([n.index for n in nodes]),
                    NodeRow.node_execution_id.in_(parents | {n.execution_id for n in nodes}),
                    NodeRow.triggered_from_node_execution_id.in_(parents),
                ),
            )
        )
        paused: dict[str, NodeRow] = {}
        existing: dict[str, NodeResult] = {}
        for row in rows:
            if row.status == WorkflowNodeExecutionStatus.PAUSED:
                paused[row.id] = row
            else:
                entry = _node_result(row)
                existing[entry.execution_id] = entry
        indices = {entry.index for entry in existing.values()}
        invocations = {
            entry.parent_execution_id: entry.workflow_tool_invocation_id
            for entry in existing.values()
            if entry.parent_execution_id
        }
        self.sources, self.graphs = sources, graphs
        self.existing, self.paused = existing, paused
        self.indices, self.invocations = indices, invocations

    def stage(self, session: Session, item: NodeResult) -> bool:
        record = self.record
        app_id, workflow_id = record.app_id, record.workflow_id
        caller_id = process_data = None
        if item.parent_execution_id:
            parent = self.existing.get(item.parent_execution_id)
            if not parent or parent.index >= item.index:
                raise MissingPublicationError("Invalid parent execution")
            caller_id = parent.source_workflow_id or record.workflow_id
            tool = self.graphs.get(caller_id, {}).get(parent.node_id, {})
            source = self.sources.get(tool.get("provider_id"))
            if (
                tool.get("type") != "tool"
                or tool.get("provider_type") != ToolProviderKind.WORKFLOW
                or not source
                or source.id != item.source_workflow_id
            ):
                raise MissingPublicationError("Invalid child source")
            if (
                self.invocations.setdefault(parent.execution_id, item.workflow_tool_invocation_id)
                != item.workflow_tool_invocation_id
            ):
                raise RunConflictError("Conflicting child invocation")
            app_id, workflow_id = source.app_id, source.id
            process_data = json.dumps(
                {
                    WORKFLOW_TOOL_ROOT_APP_ID_KEY: record.app_id,
                    WORKFLOW_TOOL_INVOCATION_ID_KEY: item.workflow_tool_invocation_id,
                }
            )
        data = self.graphs[workflow_id].get(item.node_id)
        if not data:
            raise MissingPublicationError("Unknown workflow node")
        if self.existing.get(item.execution_id) == item:
            return False
        if item.index in self.indices or item.execution_id in self.existing:
            raise RunConflictError("Conflicting node execution")
        execution = self.paused.pop(item.execution_id, None)
        if execution is not None:
            if execution.node_id != item.node_id or caller_id:
                raise RunConflictError("Mismatched approval execution")
            execution.index = item.index
        else:
            execution = NodeRow(
                tenant_id=record.tenant_id,
                app_id=app_id,
                workflow_id=workflow_id,
                workflow_run_id=record.id,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
                if caller_id
                else (
                    WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP
                    if self.single_step
                    else WorkflowNodeExecutionTriggeredFrom.RAG_PIPELINE_RUN
                    if record.type == WorkflowType.RAG_PIPELINE
                    else WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
                ),
                triggered_from_workflow_id=caller_id,
                triggered_from_node_execution_id=item.parent_execution_id or None,
                node_execution_id=item.execution_id,
                node_id=item.node_id,
                index=item.index,
                node_type=data["type"],
                title=data.get("title") or item.node_id,
                created_by=record.created_by,
                created_by_role=record.created_by_role,
            )
            session.add(execution)
        self._apply_detail(execution, item, process_data)
        self.existing[item.execution_id] = item
        self.indices.add(item.index)
        record.total_steps = (record.total_steps or 0) + 1
        return True

    @staticmethod
    def _apply_detail(execution: NodeRow, item: NodeResult, process_data: str | None) -> None:
        detail = item.detail or {}
        node_inputs = json.dumps(detail["inputs"], ensure_ascii=False, allow_nan=False) if "inputs" in detail else None
        node_outputs = (
            json.dumps(detail["outputs"], ensure_ascii=False, allow_nan=False) if "outputs" in detail else None
        )
        node_process_data = process_data
        if node_process_data is None and "process_data" in detail:
            node_process_data = json.dumps(detail["process_data"], ensure_ascii=False, allow_nan=False)
        node_metadata = (
            json.dumps(detail["execution_metadata"], ensure_ascii=False, allow_nan=False)
            if "execution_metadata" in detail
            else None
        )
        raw_elapsed = detail.get("elapsed_time")
        node_elapsed = float(raw_elapsed) if isinstance(raw_elapsed, (int, float)) else 0.0
        raw_err = detail.get("error")
        node_error = str(raw_err) if isinstance(raw_err, str) and raw_err else None
        execution.status = WorkflowNodeExecutionStatus(item.status)
        execution.finished_at = naive_utc_now()
        execution.inputs = node_inputs
        execution.outputs = node_outputs
        execution.process_data = node_process_data
        execution.execution_metadata = node_metadata
        execution.elapsed_time = node_elapsed
        execution.error = node_error
