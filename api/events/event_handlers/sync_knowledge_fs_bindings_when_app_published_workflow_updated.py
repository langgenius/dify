from __future__ import annotations

from typing import TypedDict, cast

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.db.session_factory import session_factory
from domain.workflow.agent_node import is_dify_agent_node_data
from events.app_event import app_published_workflow_was_updated
from models.knowledge_fs import KnowledgeFSAppSpaceJoinType
from models.model import App
from models.workflow import Workflow
from repositories.knowledge_fs.publication import (
    collect_workflow_agent_knowledge_space_ids,
    has_app_bindings,
    workflow_binding_roles,
)
from repositories.workflow.version_repository import find_draft_workflow
from services.knowledge_fs.app_bindings.contracts import normalize_binding_ids
from services.knowledge_fs.cutover_runtime_gate import require_published_workspace
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.knowledge_retrieval_v2.validation import collect_control_space_ids
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.runtime import get_knowledge_fs_runtime


class WorkflowBindingOptions(TypedDict, total=False):
    knowledge_grants: dict[str, frozenset[KnowledgeFSProductPermission]]


def prepare_workflow_grants(
    sessions: sessionmaker[Session],
    *,
    tenant_id: str,
    app_id: str,
    account_id: str,
    published_id: str | None = None,
) -> WorkflowBindingOptions:
    """Read candidate targets before locking a draft or changing a published version.

    The published version keeps its original creator. A concurrent change to the
    target set cannot grant access to a space absent from this snapshot.
    """
    if not dify_config.RBAC_ENABLED or not get_knowledge_fs_features().enabled:
        return {}
    with sessions() as reader:
        if published_id is None:
            source = find_draft_workflow(reader, tenant_id=tenant_id, app_id=app_id)
        else:
            source = reader.get(Workflow, published_id)
            if source is not None:
                if source.tenant_id != tenant_id or source.app_id != app_id:
                    return {}
                account_id = source.created_by
        if source is None:
            return {}
        targets = _binding_targets(reader, source)
        if not targets:
            return {}
        require_published_workspace(reader, tenant_id)
    grants = get_knowledge_fs_runtime(session_factory.get_session_maker()).product.workflow_binding_grants(
        tenant_id=tenant_id, account_id=account_id, control_space_ids=targets
    )
    return {"knowledge_grants": grants}


def _binding_targets(session: Session, workflow: Workflow) -> list[str]:
    """Combine direct and Agent targets. Flush published bindings before reading their frozen IDs."""
    ids = get_control_space_ids_from_workflow(workflow)
    graph = workflow.graph_dict
    if isinstance(graph, dict) and any(
        isinstance(node, dict) and isinstance(node.get("data"), dict) and is_dify_agent_node_data(node["data"])
        for node in graph.get("nodes", [])
    ):
        if workflow.version != Workflow.VERSION_DRAFT:
            session.flush()
        ids = (*ids, *collect_workflow_agent_knowledge_space_ids(session=session, workflow=workflow))
    return normalize_binding_ids(ids)


@app_published_workflow_was_updated.connect
def handle(
    sender: object,
    *,
    session: Session,
    knowledge_grants: dict[str, frozenset[KnowledgeFSProductPermission]] | None = None,
    **kwargs: object,
) -> None:
    """Reconcile an admitted publication in the caller's transaction when KnowledgeFS is available.

    Disabled deployments may not have KnowledgeFS tables. They leave binding
    state unchanged and perform no KnowledgeFS reads or remote operations.
    Enabled deployments run every read, flush, and binding sync through the
    caller's open publish ``session`` without committing; when the workflow
    references no control spaces and the app has no workflow binding, no sync
    is requested.
    """
    if not get_knowledge_fs_features().enabled:
        return
    app = cast(App, sender)
    published_workflow = cast(Workflow, kwargs["published_workflow"])
    targets = _binding_targets(session, published_workflow)
    if not targets and not has_app_bindings(
        session, tenant_id=app.tenant_id, app_id=app.id, caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW
    ):
        return
    runtime = get_knowledge_fs_runtime(session_factory.get_session_maker())
    if targets:
        # Agent targets are only authoritative once their frozen bindings have been flushed.
        require_published_workspace(session, app.tenant_id)
        roles = workflow_binding_roles(
            session, tenant_id=app.tenant_id, actor_account_id=published_workflow.created_by, control_space_ids=targets
        )
        if not dify_config.RBAC_ENABLED:
            # The community permission set is computed locally for the final targets.
            knowledge_grants = runtime.product.workflow_binding_grants(
                tenant_id=app.tenant_id, account_id=published_workflow.created_by, control_space_ids=targets
            )
        runtime.product.authorize_workflow_bindings(roles=roles, grants=knowledge_grants or {})
    runtime.binding_store.stage_authorized_bindings(
        session=session,
        tenant_id=app.tenant_id,
        actor_account_id=published_workflow.created_by,
        app_id=app.id,
        control_space_ids=targets,
        caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
    )


def get_control_space_ids_from_workflow(published_workflow: Workflow) -> tuple[str, ...]:
    graph = published_workflow.graph_dict
    return collect_control_space_ids(graph) if isinstance(graph, dict) else ()


__all__ = ["get_control_space_ids_from_workflow", "handle", "prepare_workflow_grants"]
