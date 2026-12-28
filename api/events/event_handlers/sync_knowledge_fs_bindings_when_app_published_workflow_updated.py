from __future__ import annotations

from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db.session_factory import session_factory
from domain.workflow.agent_node import is_dify_agent_node_data
from events.app_event import app_published_workflow_was_updated
from models.knowledge_fs import AppKnowledgeFSSpaceJoin, KnowledgeFSAppSpaceJoinType
from models.model import App
from models.workflow import Workflow
from repositories.knowledge_fs_app_bindings import collect_workflow_agent_knowledge_space_ids
from services.knowledge_fs.app_binding_management import KnowledgeFSAppBindingManagementService
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.knowledge_retrieval_v2.validation import collect_control_space_ids
from services.knowledge_fs.runtime import get_knowledge_fs_runtime


@app_published_workflow_was_updated.connect
def handle(
    sender: object,
    *,
    session: Session,
    app_bindings: KnowledgeFSAppBindingManagementService | None = None,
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
    control_space_ids = get_control_space_ids_from_workflow(published_workflow)

    # Agent bindings are copied to the published Workflow before this signal.
    # Flush them so the union cannot silently omit an Agent node in this transaction.
    graph = published_workflow.graph_dict
    if isinstance(graph, dict) and any(
        isinstance(node, dict) and isinstance(node.get("data"), dict) and is_dify_agent_node_data(node["data"])
        for node in graph.get("nodes", [])
    ):
        session.flush()
        control_space_ids = tuple(
            dict.fromkeys(
                (
                    *control_space_ids,
                    *collect_workflow_agent_knowledge_space_ids(session=session, workflow=published_workflow),
                )
            )
        )

    if not control_space_ids:
        existing_binding = session.scalar(
            select(AppKnowledgeFSSpaceJoin.id)
            .where(
                AppKnowledgeFSSpaceJoin.tenant_id == app.tenant_id,
                AppKnowledgeFSSpaceJoin.app_id == app.id,
                AppKnowledgeFSSpaceJoin.join_type == KnowledgeFSAppSpaceJoinType.WORKFLOW,
            )
            .limit(1)
        )
        if existing_binding is None:
            return

    bindings_service = (
        app_bindings
        if app_bindings is not None
        else get_knowledge_fs_runtime(session_factory.get_session_maker()).app_bindings
    )
    bindings_service.sync_workflow_bindings(
        tenant_id=app.tenant_id,
        actor_account_id=published_workflow.created_by,
        app_id=app.id,
        control_space_ids=list(control_space_ids),
        session=session,
    )


def get_control_space_ids_from_workflow(published_workflow: Workflow) -> tuple[str, ...]:
    graph = published_workflow.graph_dict
    return collect_control_space_ids(graph) if isinstance(graph, dict) else ()


__all__ = ["get_control_space_ids_from_workflow", "handle"]
