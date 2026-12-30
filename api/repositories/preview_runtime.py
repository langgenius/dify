"""Owner checks for short-lived node previews."""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from models.workflow import Workflow, WorkflowNodeExecutionModel, WorkflowNodeExecutionTriggeredFrom
from services.app_runtime import MissingPublicationError, Revision, Run, is_supported_agent_v2_node


def free_key(tenant: str, uid: str) -> str:
    return f"runner:free-node:{tenant}:{uid}"


def free_graph(rev: Revision, run: Run | None = None) -> str:
    from extensions.ext_redis import redis_client

    raw = redis_client.get(free_key(rev.tenant_id, rev.revision_id))
    if not raw or rev.app_id != rev.revision_id or rev.generation:
        raise MissingPublicationError("Free node unavailable")
    record = json.loads(raw)
    if run and (run.run_id != rev.revision_id or record["actor"] != run.end_user_id):
        raise MissingPublicationError("Free node actor mismatch")
    node = record["node"]
    if node["data"]["type"] not in (BuiltinNodeTypes.QUESTION_CLASSIFIER, BuiltinNodeTypes.PARAMETER_EXTRACTOR):
        raise MissingPublicationError("Unsupported free node")
    return json.dumps({"nodes": [node], "edges": []})


def preview_owner(session: Session, run: Run, target: str = "") -> tuple[Workflow, str]:
    from repositories.app_runtime.scope import _draft_publication, _require_account

    rev = run.revision
    _require_account(session, rev, run.end_user_id)
    workflow = _draft_publication(session, rev, lock=False)
    row = WorkflowNodeExecutionModel
    node_id = session.scalar(
        select(row.node_id).where(
            row.tenant_id == rev.tenant_id,
            row.app_id == rev.app_id,
            row.workflow_id == rev.revision_id,
            row.node_execution_id == run.run_id,
            row.workflow_run_id.is_(None),
            row.created_by == run.end_user_id,
            row.triggered_from == WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
            row.status == WorkflowNodeExecutionStatus.RUNNING,
        )
    )
    if (
        not node_id
        or (target and target != node_id)
        or rev.generation != max(1, int(hashlib.sha256(workflow.graph.encode()).hexdigest()[:12], 16))
    ):
        raise MissingPublicationError("Agent preview unavailable")
    nodes = [n for n in workflow.graph_dict["nodes"] if n["id"] == node_id]
    if len(nodes) != 1 or not is_supported_agent_v2_node(nodes[0]["data"]):
        raise MissingPublicationError("Agent preview node unavailable")
    return workflow, json.dumps({"nodes": nodes, "edges": []})
