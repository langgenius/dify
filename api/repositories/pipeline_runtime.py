"""Resolve dataset and document ownership for Runner pipeline operations."""

import json
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.dataset import Dataset, Document
from models.workflow import Workflow, WorkflowRun
from services.app_runtime import MissingPublicationError, Run


def pipeline_inputs(
    session: Session, workflow: Workflow, root: str, extras: dict[str, JsonValue], isolated: bool
) -> dict[str, Any]:
    query = select(Dataset.id).where(Dataset.pipeline_id == workflow.app_id, Dataset.tenant_id == workflow.tenant_id)
    if extras.get("dataset_id"):
        query = query.where(Dataset.id == extras["dataset_id"])
    dataset = session.scalars(query).one_or_none()
    if not dataset:
        raise MissingPublicationError("Pipeline dataset unavailable")
    preview = workflow.version == Workflow.VERSION_DRAFT or extras.get("preview") is True
    if not isolated and not any(
        node["id"] == root and node["data"]["type"] == "datasource" for node in workflow.graph_dict["nodes"]
    ):
        raise ValueError("Invalid pipeline datasource")
    document = extras.get("document_id")
    original = extras.get("original_document_id")
    if not preview and (not document or not extras.get("batch")):
        raise ValueError("Missing pipeline document")
    for item in (document, original):
        if item and not session.scalar(
            select(Document.id).where(
                Document.id == item,
                Document.dataset_id == dataset,
                Document.tenant_id == workflow.tenant_id,
            )
        ):
            raise MissingPublicationError("Pipeline document unavailable")
    return {
        "dataset_id": dataset,
        "document_id": document or "",
        "original_document_id": original or "",
        "batch": extras.get("batch") or "",
        "datasource_type": extras.get("datasource_type") or "",
        "datasource_info": extras.get("datasource_info") or {},
        "credential_actor": extras.get("credential_actor") is True,
        "root": root,
        "invoke_from": "debugger" if preview else "published-pipeline",
    }


def pipeline_operation(session: Session, run: Run, node_id: str, kind: str) -> tuple[dict, dict]:
    from repositories.app_runtime.scope import _require_account, run_owner

    if run.internal_source != "pipeline" or run.internal_actor_role != "account":
        raise MissingPublicationError("Pipeline unavailable")
    _require_account(session, run.revision, run.end_user_id)
    row = session.scalar(
        select(WorkflowRun).where(
            *run_owner(run), WorkflowRun.status == "running", WorkflowRun.stop_requested_at.is_(None)
        )
    )
    if not row or not row.graph:
        raise MissingPublicationError("Pipeline execution unavailable")
    context = row.inputs_dict["__pipeline__"]
    nodes = [n["data"] for n in json.loads(row.graph)["nodes"] if n["id"] == node_id]
    if len(nodes) != 1 or nodes[0]["type"] != kind or (kind == "datasource" and node_id != context["root"]):
        raise MissingPublicationError("Pipeline node unavailable")
    if not session.scalar(
        select(Dataset.id).where(
            Dataset.id == context["dataset_id"],
            Dataset.pipeline_id == row.app_id,
            Dataset.tenant_id == row.tenant_id,
        )
    ):
        raise MissingPublicationError("Pipeline dataset unavailable")
    for field in ("document_id", "original_document_id"):
        if context.get(field) and not session.scalar(
            select(Document.id).where(
                Document.id == context[field],
                Document.dataset_id == context["dataset_id"],
                Document.tenant_id == row.tenant_id,
            )
        ):
            raise MissingPublicationError("Pipeline document unavailable")
    return context, nodes[0]
