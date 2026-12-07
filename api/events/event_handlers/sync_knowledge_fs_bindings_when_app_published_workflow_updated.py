from __future__ import annotations

from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db.session_factory import session_factory
from domain.workflow.agent_node import is_dify_agent_node_data
from events.app_event import app_published_workflow_was_updated
from extensions.ext_database import db
from models.knowledge_fs import AppKnowledgeFSSpaceJoin, KnowledgeFSAppSpaceJoinType
from models.model import App
from models.workflow import Workflow
from repositories.knowledge_fs_app_bindings import collect_workflow_agent_knowledge_space_ids
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.knowledge_retrieval_v2.validation import collect_control_space_ids
from services.knowledge_fs.runtime import get_knowledge_fs_runtime


@app_published_workflow_was_updated.connect
def handle(sender: object, **kwargs: object) -> None:
    """Reconcile an admitted publication only when KnowledgeFS is available.

    Disabled deployments may not have KnowledgeFS tables. They leave binding
    state unchanged and perform no KnowledgeFS reads or remote operations.
    Enabled deployments retain exact synchronization in the publish transaction.
    """
    if not get_knowledge_fs_features().enabled:
        return
    app = cast(App, sender)
    published_workflow = cast(Workflow, kwargs["published_workflow"])
    publish_session = cast(Session | None, kwargs.get("session"))
    control_space_ids = get_control_space_ids_from_workflow(published_workflow)

    # Agent bindings are copied to the published Workflow before this signal.
    # Flush them so the union cannot silently omit an Agent node in this transaction.
    graph = published_workflow.graph_dict
    if isinstance(graph, dict) and any(
        isinstance(node, dict) and isinstance(node.get("data"), dict) and is_dify_agent_node_data(node["data"])
        for node in graph.get("nodes", [])
    ):
        lookup_session = publish_session if publish_session is not None else cast(Session, db.session)
        lookup_session.flush()
        control_space_ids = tuple(
            dict.fromkeys(
                (
                    *control_space_ids,
                    *collect_workflow_agent_knowledge_space_ids(session=lookup_session, workflow=published_workflow),
                )
            )
        )

    if not control_space_ids:
        lookup_session = publish_session if publish_session is not None else cast(Session, db.session)
        existing_binding = lookup_session.scalar(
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

    runtime = get_knowledge_fs_runtime(session_factory.get_session_maker())
    if publish_session is None:
        runtime.app_bindings.sync_workflow_bindings(
            tenant_id=app.tenant_id,
            actor_account_id=published_workflow.created_by,
            app_id=app.id,
            control_space_ids=list(control_space_ids),
        )
    else:
        runtime.app_bindings.sync_workflow_bindings(
            tenant_id=app.tenant_id,
            actor_account_id=published_workflow.created_by,
            app_id=app.id,
            control_space_ids=list(control_space_ids),
            session=publish_session,
        )


def get_control_space_ids_from_workflow(published_workflow: Workflow) -> tuple[str, ...]:
    graph = published_workflow.graph_dict
    return collect_control_space_ids(graph) if isinstance(graph, dict) else ()


__all__ = ["get_control_space_ids_from_workflow", "handle"]
