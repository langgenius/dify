"""Owner-scoped database adapter for the local published workflow runtime."""

import json

from dify_runner_core.file_reference import resolve_local_file_record_id
from dify_runner_core.tool_files import MAX_TEXT_BYTES
from sqlalchemy import CursorResult, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.environment_variables import load_environment_variables
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from core.workflow.node_execution_process_data import WORKFLOW_TOOL_INVOCATION_ID_KEY, WORKFLOW_TOOL_ROOT_APP_ID_KEY
from enums import WorkflowKind
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.dataset import AppDatasetJoin, Dataset
from models.enums import AppStatus, EndUserType, WorkflowRunTriggeredFrom
from models.model import App, AppMode, EndUser, UploadFile
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from models.workflow import (
    WorkflowNodeExecutionModel as NodeRow,
)
from repositories.app_definition_query_repository import load_published_workflow
from repositories.workflow.runtime_pins import (
    extractor_upload,
    load_publication,
    named_uploads,
    pinned_sources,
    resolve_text_inputs,
    resolve_tool_graph,
)
from services.app_runtime import (
    KnowledgeSearch,
    MissingPublicationError,
    NodeResult,
    Publication,
    Result,
    Revision,
    Run,
    RunConflictError,
    TextTool,
    ToolAllowlist,
    UnsupportedWorkflowError,
    Upload,
    knowledge_graph,
    text_tool,
)


def _reject_secret(*, tenant_id: str, token: str) -> str:
    """Do not decrypt secrets in the local development host."""
    raise UnsupportedWorkflowError("Secret variables are unsupported")


def _publication(session: Session, revision: Revision, *, lock: bool) -> Workflow:
    """Return the current enabled workflow in this transaction; lock the publication pointer on admission."""
    query = select(App).where(
        App.tenant_id == revision.tenant_id,
        App.id == revision.app_id,
        App.mode == AppMode.WORKFLOW,
        App.status == AppStatus.NORMAL,
        App.enable_api.is_(True),
        App.workflow_id == revision.revision_id,
    )
    app = session.scalar(query.with_for_update() if lock else query)
    workflow = load_published_workflow(app, session=session) if app else None
    if workflow is None or workflow.type != WorkflowType.WORKFLOW:
        raise MissingPublicationError("Publication unavailable")
    return workflow


def _require_actor(session: Session, revision: Revision, end_user_id: str) -> None:
    """Reject a missing or foreign service API end user in the caller's transaction."""
    actor = session.scalar(
        select(EndUser.id).where(
            EndUser.tenant_id == revision.tenant_id,
            EndUser.app_id == revision.app_id,
            EndUser.id == end_user_id,
            EndUser.type == EndUserType.SERVICE_API,
        )
    )
    if actor is None:
        raise MissingPublicationError("Actor unavailable")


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


class SQLRuntimeStore:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        allow_tools: bool,
        allow_uploads: bool,
        read_only_tools: ToolAllowlist,
        allow_knowledge: bool,
    ) -> None:
        """Bind an independent session factory; each RPC owns its transaction."""
        self._sessions = sessions
        self._allow_tools = allow_tools
        self._allow_uploads = allow_uploads
        self._read_only_tools = read_only_tools
        self._allow_knowledge = allow_knowledge

    def _check_search(self, session: Session, tenant: str, app_id: str, graph: str) -> tuple[KnowledgeSearch, bytes]:
        """Require every published dataset to remain internal, tenant-owned and bound to the application."""
        if not self._allow_knowledge:
            raise UnsupportedWorkflowError("Knowledge retrieval disabled")
        spec, dsl = knowledge_graph(graph)
        ids = {str(uid) for uid in spec.dataset_ids}
        bound = session.scalars(
            select(Dataset.id)
            .join(AppDatasetJoin, AppDatasetJoin.dataset_id == Dataset.id)
            .join(App, App.id == AppDatasetJoin.app_id)
            .where(
                App.id == app_id,
                App.tenant_id == tenant,
                App.mode == AppMode.WORKFLOW,
                App.enable_api.is_(True),
                App.status == AppStatus.NORMAL,
                Dataset.tenant_id == tenant,
                Dataset.provider == "vendor",
                Dataset.id.in_(ids),
            )
        )
        if set(bound) != ids:
            raise MissingPublicationError("Knowledge binding unavailable")
        return spec, dsl

    def _publication_data(self, session: Session, workflow: Workflow, inputs: str | None = None) -> Publication:
        """Project an owned publication under the same policy at fetch and admission."""
        if any(n["data"]["type"] == "knowledge-retrieval" for n in json.loads(workflow.graph)["nodes"]):
            if workflow.resolved_kind != WorkflowKind.STANDARD or json.loads(workflow._environment_variables or "{}"):
                raise UnsupportedWorkflowError("Knowledge environment unsupported")
            spec, dsl = self._check_search(session, workflow.tenant_id, workflow.app_id, workflow.graph)
            if inputs is not None:
                spec.query(inputs)
            return Publication(dsl, {})
        return load_publication(session, workflow, allow_tools=self._allow_tools, allowed=self._read_only_tools)

    def active_search(self, run: Run) -> tuple[KnowledgeSearch, str]:
        """An active standalone root may search only its saved text against still-bound datasets."""
        with self._sessions() as session:
            row = self._active_snapshot(session, run)
            spec, _ = self._check_search(session, row.tenant_id, row.app_id, row.graph)
            return spec, spec.query(row.inputs)

    def _active_snapshot(self, session: Session, run: Run):
        """Read the actor-owned running publication and its saved inputs; fail on stop or missing snapshot."""
        _require_actor(session, run.revision, run.end_user_id)
        row = session.execute(
            select(WorkflowRun.graph, WorkflowRun.inputs, WorkflowRun.app_id, WorkflowRun.tenant_id).where(
                *self._owner(run),
                WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                WorkflowRun.stop_requested_at.is_(None),
                WorkflowRun.type == WorkflowType.WORKFLOW,
                WorkflowRun.version != Workflow.VERSION_DRAFT,
            )
        ).one_or_none()
        if not row or not row.graph or not row.inputs:
            raise MissingPublicationError("Active run unavailable")
        return row

    def active_tool(self, run: Run, path: tuple[str, ...]) -> tuple[TextTool, dict[str, str]]:
        """Recheck actor and running task before resolving arguments from its immutable snapshot."""
        with self._sessions() as session:
            row = self._active_snapshot(session, run)
            graph, app_id, inputs = row.graph, row.app_id, row.inputs
            if path:
                if not self._allow_tools:
                    raise MissingPublicationError("Workflow Tool unavailable")
                graph, app_id, inputs = resolve_text_inputs(session, run.revision, graph, inputs, path)
            spec, _ = text_tool(graph, self._read_only_tools, app_id)
            return spec, spec.arguments(inputs)

    def _text_uploads(self, session: Session, run: Run, ids: set[str]) -> list[Upload]:
        """Return bounded, tenant- and actor-owned text uploads or reject the entire set."""
        if not ids:
            return []
        if not self._allow_uploads or not self._allow_tools or len(ids) > 32:
            raise UnsupportedWorkflowError("Standalone uploads unavailable")
        rows = session.scalars(
            select(UploadFile).where(
                UploadFile.tenant_id == run.revision.tenant_id,
                UploadFile.created_by_role == CreatorUserRole.END_USER,
                UploadFile.created_by == run.end_user_id,
                UploadFile.id.in_(ids),
                UploadFile.mime_type == "text/plain",
                UploadFile.extension == "txt",
                UploadFile.size.between(0, MAX_TEXT_BYTES),
            )
        )
        uploads = [Upload(f.id, f.key, f.size) for f in rows]
        if len(uploads) != len(ids):
            raise MissingPublicationError("Upload unavailable")
        return uploads

    def extractor_file(self, run: Run, path: tuple[str, ...], node_id: str, file_id: str) -> Upload:
        """Recheck live standalone ownership and exact variable forwarding before opening storage."""
        with self._sessions() as session:
            _require_actor(session, run.revision, run.end_user_id)
            record = session.scalar(
                select(WorkflowRun).where(
                    *self._owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not record or not record.graph or not record.inputs or not self._allow_tools or not self._allow_uploads:
                raise MissingPublicationError("Upload unavailable")
            if extractor_upload(session, run.revision, record.graph, record.inputs, path, node_id) != file_id:
                raise MissingPublicationError("Upload unavailable")
            return self._text_uploads(session, run, {file_id})[0]

    def publication(self, revision: Revision) -> Publication:
        """Return a scoped cacheable graph with validated child versions or fail closed."""
        with self._sessions() as session:
            return self._publication_data(session, _publication(session, revision, lock=False))

    def uploads(self, run: Run, task_id: str, file_ids: list[str]) -> list[Upload]:
        """Return only owned uploads explicitly present in the running local task's saved system files."""
        rev = run.revision
        with self._sessions() as session:
            _require_actor(session, rev, run.end_user_id)
            inputs = session.scalar(
                select(WorkflowRun.inputs).where(
                    *self._owner(run, local_task_id=task_id),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.type == WorkflowType.WORKFLOW,
                    WorkflowRun.version != Workflow.VERSION_DRAFT,
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            files = json.loads(inputs or "{}").get("sys.files") or []
            allowed = {
                resolve_local_file_record_id(f)
                for f in files
                if isinstance(f, dict) and f.get("transfer_method") == "local_file"
            }
            if not set(file_ids) <= allowed:
                raise MissingPublicationError("Upload unavailable")
            rows = session.scalars(
                select(UploadFile).where(
                    UploadFile.id.in_(file_ids),
                    UploadFile.tenant_id == rev.tenant_id,
                    UploadFile.created_by_role == CreatorUserRole.END_USER,
                    UploadFile.created_by == run.end_user_id,
                )
            )
            uploads = {f.id: Upload(f.id, f.key, f.size) for f in rows if 0 <= f.size <= 32 << 20}
            if len(uploads) != len(file_ids):
                raise MissingPublicationError("Upload unavailable")
            return [uploads[file_id] for file_id in file_ids]

    def save_nodes(self, run: Run, nodes: list[NodeResult]) -> None:
        """Serialize batches against FinishRun. Repeated identical results are safe; conflicts roll back the batch."""
        with self._sessions.begin() as session:
            record = session.scalar(select(WorkflowRun).where(*self._owner(run)).with_for_update())
            if not record or not record.graph or record.status != WorkflowExecutionStatus.RUNNING:
                raise MissingPublicationError("Active run unavailable")
            parents = {n.parent_execution_id for n in nodes if n.parent_execution_id}
            if parents and not self._allow_tools:
                raise UnsupportedWorkflowError("Workflow Tool persistence disabled")
            sources = pinned_sources(session, record.tenant_id, record.workflow_id) if parents else {}
            graphs = {
                source.id: {n["id"]: n["data"] for n in json.loads(source.graph)["nodes"]}
                for source in sources.values()
            }
            graphs[record.workflow_id] = {n["id"]: n["data"] for n in json.loads(record.graph)["nodes"]}
            rows = session.scalars(
                select(NodeRow).where(
                    NodeRow.workflow_run_id == run.run_id,
                    NodeRow.tenant_id == record.tenant_id,
                    or_(
                        NodeRow.index.in_([n.index for n in nodes]),
                        NodeRow.node_execution_id.in_(parents | {n.execution_id for n in nodes}),
                        NodeRow.triggered_from_node_execution_id.in_(parents),
                    ),
                )
            )
            existing = {entry.execution_id: entry for entry in map(_node_result, rows)}
            indices = {entry.index for entry in existing.values()}
            invocations = {
                entry.parent_execution_id: entry.workflow_tool_invocation_id
                for entry in existing.values()
                if entry.parent_execution_id
            }
            for item in sorted(nodes, key=lambda n: n.index):
                app_id, workflow_id = record.app_id, record.workflow_id
                caller_id = process_data = None
                if item.parent_execution_id:
                    parent = existing.get(item.parent_execution_id)
                    if not parent or parent.index >= item.index:
                        raise MissingPublicationError("Invalid parent execution")
                    caller_id = parent.source_workflow_id or record.workflow_id
                    tool = graphs.get(caller_id, {}).get(parent.node_id, {})
                    source = sources.get(tool.get("provider_id"))
                    if (
                        tool.get("type") != "tool"
                        or tool.get("provider_type") != "workflow"
                        or not source
                        or source.id != item.source_workflow_id
                    ):
                        raise MissingPublicationError("Invalid child source")
                    if (
                        invocations.setdefault(parent.execution_id, item.workflow_tool_invocation_id)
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
                data = graphs[workflow_id].get(item.node_id)
                if not data:
                    raise MissingPublicationError("Unknown workflow node")
                if existing.get(item.execution_id) != item:
                    if item.index in indices or item.execution_id in existing:
                        raise RunConflictError("Conflicting node execution")
                    session.add(
                        NodeRow(
                            tenant_id=record.tenant_id,
                            app_id=app_id,
                            workflow_id=workflow_id,
                            workflow_run_id=run.run_id,
                            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
                            if caller_id
                            else WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                            triggered_from_workflow_id=caller_id,
                            triggered_from_node_execution_id=item.parent_execution_id or None,
                            process_data=process_data,
                            node_execution_id=item.execution_id,
                            node_id=item.node_id,
                            index=item.index,
                            node_type=data["type"],
                            title=data.get("title") or item.node_id,
                            created_by=record.created_by,
                            created_by_role=record.created_by_role,
                            status=WorkflowNodeExecutionStatus(item.status),
                            finished_at=naive_utc_now(),
                        )
                    )
                    existing[item.execution_id] = item
                    indices.add(item.index)
                    record.total_steps = (record.total_steps or 0) + 1

    def load_nodes(self, run: Run, after: int, limit: int) -> list[NodeResult]:
        """Read one page of standalone execution metadata after an exclusive start index."""
        with self._sessions() as session:
            if not session.scalar(select(WorkflowRun.id).where(*self._owner(run))):
                raise MissingPublicationError("Run unavailable")
            rows = session.scalars(
                select(NodeRow)
                .where(
                    NodeRow.workflow_run_id == run.run_id,
                    NodeRow.tenant_id == run.revision.tenant_id,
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

    def graph(self, revision: Revision, end_user_id: str | None) -> str:
        """Read the owner's enabled publication for warmup or execution."""
        with self._sessions() as session:
            if end_user_id is not None:
                _require_actor(session, revision, end_user_id)
            return _publication(session, revision, lock=False).graph

    def start(self, run: Run, inputs: str) -> tuple[bytes, Publication, list[Upload]]:
        """Insert RUNNING once after scoped publication and end-user checks; failures roll back."""
        rev = run.revision
        with self._sessions.begin() as session:
            workflow = _publication(session, rev, lock=True)
            _require_actor(session, rev, run.end_user_id)
            publication = self._publication_data(session, workflow, inputs)
            uploads = (
                self._text_uploads(session, run, set(named_uploads(workflow.graph, inputs).values()))
                if publication.tools
                else []
            )
            variables = load_environment_variables(
                tenant_id=rev.tenant_id,
                serialized_variables=workflow._environment_variables,
                decrypt_token=_reject_secret,
            )
            if any(isinstance(variable, LLMEnvironmentVariable) for variable in variables):
                raise UnsupportedWorkflowError("Model variables are unsupported")
            environment = json.dumps({v.name: v.value for v in variables}, allow_nan=False).encode()
            record = WorkflowRun(
                id=run.run_id,
                task_id=run.task_id,
                tenant_id=rev.tenant_id,
                app_id=rev.app_id,
                workflow_id=rev.revision_id,
                type=WorkflowType.WORKFLOW,
                version=workflow.version,
                graph=workflow.graph,
                inputs=inputs,
                triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                created_by_role=CreatorUserRole.END_USER,
                created_by=run.end_user_id,
                status=WorkflowExecutionStatus.RUNNING,
            )
            session.add(record)
            try:
                session.flush()
            except IntegrityError:
                raise RunConflictError("Run already exists") from None
            return environment, publication, uploads

    def active_graph(self, run: Run, *, local_task_id: str | None, tool_path: tuple[str, ...]) -> str:
        """Check live ownership before resolving child edges. Local tasks can only access the root."""
        with self._sessions() as session:
            if local_task_id is not None:
                _require_actor(session, run.revision, run.end_user_id)
                if run.revision.generation or not local_task_id:
                    raise MissingPublicationError("Active run unavailable")
            graph = session.scalar(
                select(WorkflowRun.graph).where(
                    *self._owner(run, local_task_id=local_task_id),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.version != Workflow.VERSION_DRAFT,
                    WorkflowRun.type == WorkflowType.WORKFLOW,
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not graph:
                raise MissingPublicationError("Active run unavailable")
            if tool_path:
                if local_task_id or not self._allow_tools:
                    raise MissingPublicationError("Workflow Tool unavailable")
                return resolve_tool_graph(session, run.revision, graph, tool_path)
            return graph

    @staticmethod
    def _owner(run: Run, *, local_task_id: str | None = None):
        """Bind callbacks to the same persisted workflow and actor."""
        rev = run.revision
        return (
            WorkflowRun.id == run.run_id,
            WorkflowRun.task_id == (local_task_id or run.task_id),
            WorkflowRun.tenant_id == rev.tenant_id,
            WorkflowRun.app_id == rev.app_id,
            WorkflowRun.workflow_id == rev.revision_id,
            WorkflowRun.created_by_role == CreatorUserRole.END_USER,
            WorkflowRun.created_by == run.end_user_id,
            WorkflowRun.triggered_from == WorkflowRunTriggeredFrom.APP_RUN,
        )

    def finish(self, run: Run, result: Result) -> None:
        """Settle only a matching running record, even if the publication has since changed."""
        owner = self._owner(run)
        terminal = WorkflowExecutionStatus(result.status.value.lower())
        with self._sessions.begin() as session:
            row = session.scalar(select(WorkflowRun).where(*owner).with_for_update())
            if row is None:
                raise MissingPublicationError("Run unavailable")
            if row.status == terminal and row.outputs == result.outputs and (row.error or "") == result.error:
                return
            now = naive_utc_now()
            changed = session.execute(
                update(WorkflowRun)
                .where(*owner, WorkflowRun.status == WorkflowExecutionStatus.RUNNING)
                .values(
                    status=terminal,
                    outputs=result.outputs,
                    error=result.error or None,
                    finished_at=now,
                    elapsed_time=max(0.0, (now - row.created_at).total_seconds()),
                )
            )
            if not isinstance(changed, CursorResult) or changed.rowcount != 1:
                raise RunConflictError("Run already settled")
