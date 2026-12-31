"""Workflow publication projection and runtime authorization."""

import json
from dataclasses import dataclass

from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    ToolProviderKind,
)
from pydantic import JsonValue
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import (
    InvokeFrom,
)
from core.workflow.environment_variables import load_environment_variables
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from enums import WorkflowKind
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus
from graphon.variables import SecretVariable
from models.dataset import AppDatasetJoin, Dataset
from models.enums import (
    AppStatus,
    EndUserType,
    WorkflowRunTriggeredFrom,
)
from models.model import App, AppMode, EndUser
from models.workflow import (
    Workflow,
    WorkflowRun,
    WorkflowType,
)
from repositories.workflow.runtime_forms import (
    approval_graph,
    human_input_node_data,
)
from repositories.workflow.runtime_pins import (
    load_publication,
    resolve_text_inputs,
    resolve_tool_graph,
)
from services.app_runtime import (
    KnowledgeSearch,
    MissingPublicationError,
    Publication,
    Revision,
    Run,
    RunConflictError,
    RuntimePolicy,
    SecretHandleFn,
    TextTool,
    UnsupportedWorkflowError,
    intent_executor_tool_spec,
    is_standalone_pausable_graph,
    knowledge_graph,
    knowledge_node_spec,
    parse_llm_env_vars,
    published_dsl,
    text_tool,
    tool_node_spec,
)

from .scope import (
    _draft_publication,
    _evaluation_publication,
    _internal_publication,
    _publication,
    _reject_secret,
    _require_actor,
    _require_run_actor,
    _trigger_publication,
    active_snapshot,
    run_owner,
)


@dataclass
class SQLWorkflowPublicationStore:
    _sessions: sessionmaker[Session]
    _policy: RuntimePolicy
    _forms_enabled: bool

    def _verify_datasets(self, session: Session, tenant: str, app_id: str, dataset_ids: set[str]) -> None:
        if not dataset_ids:
            return
        bound = session.scalars(
            select(Dataset.id)
            .join(AppDatasetJoin, AppDatasetJoin.dataset_id == Dataset.id)
            .join(App, App.id == AppDatasetJoin.app_id)
            .where(
                App.id == app_id,
                App.tenant_id == tenant,
                App.mode.in_((AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)),
                App.status == AppStatus.NORMAL,
                Dataset.tenant_id == tenant,
                Dataset.provider == "vendor",
                Dataset.id.in_(dataset_ids),
            )
        )
        if set(bound) != dataset_ids:
            raise MissingPublicationError("Knowledge binding unavailable")

    def _check_search(self, session: Session, tenant: str, app_id: str, graph: str) -> tuple[KnowledgeSearch, bytes]:
        """Require every published dataset to remain internal, tenant-owned and bound to the application."""
        if not self._policy.allow_knowledge:
            raise UnsupportedWorkflowError("Knowledge retrieval disabled")
        spec, dsl = knowledge_graph(graph)
        self._verify_datasets(session, tenant, app_id, {str(uid) for uid in spec.dataset_ids})
        return spec, dsl

    def _check_knowledge_node(
        self, session: Session, tenant: str, app_id: str, graph: str, node_id: str
    ) -> KnowledgeSearch:
        if not self._policy.allow_knowledge:
            raise UnsupportedWorkflowError("Knowledge retrieval disabled")
        spec = knowledge_node_spec(graph, node_id)
        self._verify_datasets(session, tenant, app_id, {str(uid) for uid in spec.dataset_ids})
        return spec

    def verify_dataset_binding(self, run: Run, dataset_id: str) -> None:
        with self._sessions() as session:
            row = active_snapshot(session, run)
            if not self._policy.allow_knowledge:
                raise UnsupportedWorkflowError("Knowledge retrieval disabled")
            self._verify_datasets(session, row.tenant_id, row.app_id, {dataset_id})

    def project(self, session: Session, workflow: Workflow, inputs: str | None = None) -> Publication:
        """Project an owned publication under the same policy at fetch and admission."""
        llm_env_vars = parse_llm_env_vars(workflow._environment_variables)
        nodes = [
            n
            for n in json.loads(workflow.graph).get("nodes", [])
            if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE
        ]
        hi_nodes = [n for n in nodes if n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT]
        if workflow.type == WorkflowType.RAG_PIPELINE:
            if hi_nodes:
                raise UnsupportedWorkflowError("Pipeline runs cannot pause")
            if any(
                n["data"].get("type") == BuiltinNodeTypes.TOOL
                and n["data"].get("provider_type") == ToolProviderKind.WORKFLOW
                for n in nodes
            ):
                return load_publication(session, workflow, policy=self._policy)
            return Publication(
                published_dsl(workflow.graph, policy=self._policy, llm_env_vars=llm_env_vars, pipeline=True), {}
            )
        if hi_nodes:
            if (
                not self._forms_enabled
                or workflow.type not in (WorkflowType.WORKFLOW, WorkflowType.CHAT)
                or workflow.resolved_kind != WorkflowKind.STANDARD
                or not is_standalone_pausable_graph(
                    workflow.graph,
                    env_vars_json=workflow._environment_variables or "",
                    allow_human_input=True,
                )
            ):
                raise UnsupportedWorkflowError("Human input unsupported for standalone publication")
            if workflow.version != Workflow.VERSION_DRAFT:
                try:
                    if not json.loads(inputs or "{}"):
                        return approval_graph(workflow.graph)[0]
                except UnsupportedWorkflowError:
                    pass
            for hi in hi_nodes:
                human_input_node_data(workflow.graph, str(hi["id"]))
        if any(n.get("data", {}).get("type") == KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE for n in nodes):
            if not self._policy.allow_knowledge:
                raise UnsupportedWorkflowError("Knowledge retrieval disabled")
        kr_nodes = [n for n in nodes if n.get("data", {}).get("type") == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL]
        if kr_nodes:
            if not self._policy.allow_knowledge:
                raise UnsupportedWorkflowError("Knowledge retrieval disabled")
            if len(nodes) == 3 and len(kr_nodes) == 1 and workflow.type == WorkflowType.WORKFLOW:
                try:
                    if workflow.resolved_kind != WorkflowKind.STANDARD or json.loads(
                        workflow._environment_variables or "{}"
                    ):
                        raise UnsupportedWorkflowError("Knowledge environment unsupported")
                    spec, dsl = self._check_search(session, workflow.tenant_id, workflow.app_id, workflow.graph)
                    if inputs is not None:
                        spec.query(inputs)
                    return Publication(dsl, {})
                except UnsupportedWorkflowError:
                    pass
            for kr in kr_nodes:
                self._check_knowledge_node(session, workflow.tenant_id, workflow.app_id, workflow.graph, str(kr["id"]))
        tool_nodes = [n for n in nodes if n.get("data", {}).get("type") == BuiltinNodeTypes.TOOL]
        if tool_nodes:
            if any(n.get("data", {}).get("provider_type") == ToolProviderKind.WORKFLOW for n in tool_nodes):
                return load_publication(session, workflow, policy=self._policy)
            if not self._policy.allow_tools:
                return load_publication(session, workflow, policy=self._policy)
            return Publication(published_dsl(workflow.graph, policy=self._policy, llm_env_vars=llm_env_vars), {})
        return Publication(published_dsl(workflow.graph, policy=self._policy, llm_env_vars=llm_env_vars), {})

    def scheduling_graph(self, session: Session, run: Run) -> Publication:
        """Require the original enabled owner and a self-contained root graph, even after republishing."""
        row = session.execute(
            select(
                Workflow,
                WorkflowRun.graph,
                WorkflowRun.created_by_role,
                WorkflowRun.version,
                WorkflowRun.triggered_from,
                App.enable_api,
                App.enable_site,
            )
            .select_from(Workflow)
            .join(App, App.id == Workflow.app_id)
            .join(WorkflowRun, WorkflowRun.workflow_id == Workflow.id)
            .where(
                *run_owner(run),
                WorkflowRun.stop_requested_at.is_(None),
                WorkflowRun.version == Workflow.version,
                WorkflowRun.type == Workflow.type,
                Workflow.tenant_id == WorkflowRun.tenant_id,
                Workflow.app_id == WorkflowRun.app_id,
                or_(
                    Workflow.version != Workflow.VERSION_DRAFT,
                    WorkflowRun.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING,
                ),
                or_(
                    (Workflow.type == WorkflowType.WORKFLOW) & (App.mode == AppMode.WORKFLOW),
                    (Workflow.type == WorkflowType.CHAT) & (App.mode == AppMode.ADVANCED_CHAT),
                ),
                App.tenant_id == WorkflowRun.tenant_id,
                App.status == AppStatus.NORMAL,
            )
        ).one_or_none()
        if row is None:
            raise MissingPublicationError("Scheduling run unavailable")
        workflow, graph, created_by_role, version, triggered_from, enable_api, enable_site = row
        actor = _require_run_actor(
            session,
            run.revision,
            run.end_user_id,
            internal_source=run.internal_source,
            created_by_role=created_by_role,
            version=version,
            triggered_from=triggered_from,
        )
        if isinstance(actor, EndUser):
            if actor.type == EndUserType.SERVICE_API and not enable_api:
                raise MissingPublicationError("Scheduling run unavailable")
            if actor.type == EndUserType.BROWSER and not enable_site:
                raise MissingPublicationError("Scheduling run unavailable")
        if not graph or graph != workflow.graph:
            raise RunConflictError("Published graph changed")
        if workflow.resolved_kind != WorkflowKind.STANDARD:
            raise UnsupportedWorkflowError("Unsupported scheduling context")
        nodes = [
            n
            for n in json.loads(graph).get("nodes", [])
            if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE
        ]
        if any(
            n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT
            or n.get("data", {}).get("agent_node_kind") == "external_a2a"
            or n.get("data", {}).get("provider_type") == ToolProviderKind.WORKFLOW
            for n in nodes
        ):
            return self.project(session, workflow)
        if workflow.version == Workflow.VERSION_DRAFT or json.loads(workflow._environment_variables or "{}"):
            raise UnsupportedWorkflowError("Unsupported scheduling context")
        if workflow.type == WorkflowType.CHAT:
            raise UnsupportedWorkflowError("Chatflow requires an approval checkpoint")
        dsl = published_dsl(graph, policy=self._policy)
        if len(dsl) > 1 << 20 or any(
            n["data"]["type"] == BuiltinNodeTypes.LLM for n in json.loads(dsl)["graph"]["nodes"]
        ):
            raise UnsupportedWorkflowError("Unsupported scheduling graph")
        return Publication(dsl, {})

    def active_search(self, run: Run, node_id: str = "") -> tuple[KnowledgeSearch, str | None]:
        """An active standalone root may search only against still-bound datasets."""
        with self._sessions() as session:
            row = active_snapshot(session, run)
            if node_id:
                spec = self._check_knowledge_node(session, row.tenant_id, row.app_id, row.graph, node_id)
                return spec, spec.query(row.inputs) if spec.strict_start_query else None
            spec, _ = self._check_search(session, row.tenant_id, row.app_id, row.graph)
            return spec, spec.query(row.inputs)

    def active_tool(
        self,
        run: Run,
        path: tuple[str, ...],
        node_id: str = "",
        *,
        tool_binding_id: str = "",
    ) -> tuple[TextTool, dict[str, JsonValue] | None]:
        """Recheck actor and running task before resolving tool metadata from its immutable snapshot."""
        with self._sessions() as session:
            row = active_snapshot(session, run)
            graph, app_id, inputs = row.graph, row.app_id, row.inputs
            if path:
                if not (self._policy.allow_tools or self._policy.allow_workflow_tools):
                    raise MissingPublicationError("Workflow Tool unavailable")
                try:
                    graph, app_id, inputs = resolve_text_inputs(session, run.revision, graph, inputs, path)
                except MissingPublicationError:
                    if not node_id:
                        raise
                    child_graph = resolve_tool_graph(session, run.revision, graph, path)
                    if tool_binding_id:
                        return intent_executor_tool_spec(child_graph, node_id, tool_binding_id, app_id)
                    return tool_node_spec(child_graph, node_id, app_id), None
                if node_id:
                    if tool_binding_id:
                        return intent_executor_tool_spec(graph, node_id, tool_binding_id, app_id)
                    try:
                        spec, _ = text_tool(graph, self._policy.read_only_tools, app_id)
                        return spec, dict(spec.arguments(inputs))
                    except (UnsupportedWorkflowError, ValueError):
                        return tool_node_spec(graph, node_id, app_id), None
            elif self._policy.allow_tools and node_id:
                if tool_binding_id:
                    return intent_executor_tool_spec(graph, node_id, tool_binding_id, app_id)
                return tool_node_spec(graph, node_id, app_id), None
            spec, _ = text_tool(graph, self._policy.read_only_tools, app_id)
            return spec, dict(spec.arguments(inputs))

    def publication(
        self, revision: Revision, *, evaluation_account_id: str = "", internal_source: str = ""
    ) -> Publication:
        """Return a scoped cacheable graph (published, trigger-pinned, or Studio draft) with validated children."""
        with self._sessions() as session:
            if internal_source == "free-node":
                from repositories.preview_runtime import free_graph

                return Publication(published_dsl(free_graph(revision), policy=self._policy), {})
            if internal_source == "preview":
                return self.project(session, _draft_publication(session, revision, lock=False))
            if internal_source:
                workflow = _internal_publication(session, revision, internal_source, lock=False)
                return self.project(session, workflow)
            if evaluation_account_id:
                workflow = _evaluation_publication(session, revision, evaluation_account_id, lock=False)
                return self.project(session, workflow)
            try:
                workflow = _publication(session, revision, lock=False)
            except MissingPublicationError:
                try:
                    workflow = _trigger_publication(session, revision, lock=False)
                except MissingPublicationError:
                    workflow = _draft_publication(session, revision, lock=False)
            return self.project(session, workflow)

    def graph(self, revision: Revision, end_user_id: str | None) -> str:
        """Read the owner's enabled publication for warmup or execution."""
        with self._sessions() as session:
            if end_user_id is not None:
                _require_actor(session, revision, end_user_id)
            return _publication(session, revision, lock=False, invoke_from=InvokeFrom.SERVICE_API).graph

    def active_graph(self, run: Run, *, tool_path: tuple[str, ...]) -> str:
        """Check live ownership before resolving child edges. Local tasks can only access the root."""
        with self._sessions() as session:
            if run.internal_source in ("preview", "free-node"):
                from repositories.preview_runtime import free_graph, preview_owner

                if tool_path or run.internal_actor_role != "account":
                    raise MissingPublicationError("Invalid preview scope")
                return (
                    free_graph(run.revision, run)
                    if run.internal_source == "free-node"
                    else preview_owner(session, run)[1]
                )
            graph = session.scalar(
                select(WorkflowRun.graph).where(
                    *run_owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.type.in_((WorkflowType.WORKFLOW, WorkflowType.CHAT, WorkflowType.RAG_PIPELINE)),
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not graph:
                raise MissingPublicationError("Active run unavailable")
            if tool_path:
                if not (self._policy.allow_tools or self._policy.allow_workflow_tools):
                    raise MissingPublicationError("Workflow Tool unavailable")
                return resolve_tool_graph(session, run.revision, graph, tool_path)
            return graph


def execution_environment(workflow: Workflow, secret_handle_fn: SecretHandleFn | None) -> bytes:
    variables = load_environment_variables(
        tenant_id=workflow.tenant_id,
        serialized_variables=workflow._environment_variables,
        decrypt_token=None if secret_handle_fn is not None else _reject_secret,
    )
    env_payload: dict[str, JsonValue] = {}
    for variable in variables:
        if isinstance(variable, LLMEnvironmentVariable):
            continue
        if isinstance(variable, SecretVariable):
            if secret_handle_fn is None:
                raise UnsupportedWorkflowError("Secret variables require opaque handle issuance")
            env_payload[variable.name] = secret_handle_fn(variable.name)
        else:
            env_payload[variable.name] = variable.value
    return json.dumps(env_payload, allow_nan=False).encode()
