"""Bridge confirmed Builder resource choices to native Knowledge Retrieval v2 nodes."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select

from core.db.session_factory import session_factory
from models.knowledge_fs import KnowledgeFSExternalAccessPolicy
from services.dify_builder.errors import PreflightError
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.product_operations import KnowledgeFSProductPermission

if TYPE_CHECKING:
    from services.knowledge_fs.product_dto import KnowledgeFSSpaceListItemResponse

RETRIEVAL_NODE_TYPE = "knowledge-retrieval-v2"
SPACE_PREFIX = "knowledge-fs:"


class KnowledgeSelectionError(PreflightError):
    """The current member must select an available space again."""


def selected_spaces(resource_ids: Sequence[str]) -> list[str]:
    """Extract distinct KnowledgeFS control-space IDs, retaining the user's order."""
    return list(dict.fromkeys(rid.removeprefix(SPACE_PREFIX) for rid in resource_ids if rid.startswith(SPACE_PREFIX)))


def list_spaces(
    tenant_id: str, account_id: str | None, ids: list[str] | None = None
) -> list[KnowledgeFSSpaceListItemResponse]:
    """List selectable spaces for recommendations or verify every manually selected ID."""
    if ids is not None and (not ids or len(ids) > 10 or not all(ids)):
        raise KnowledgeSelectionError("Select between one and ten Agent Knowledge Bases.")
    if ids is not None:
        try:
            for space_id in ids:
                UUID(space_id)
        except ValueError as exc:
            raise KnowledgeSelectionError("Invalid Agent Knowledge Base selection.") from exc
    if not account_id or not get_knowledge_fs_features().enabled:
        if ids is not None:
            raise KnowledgeSelectionError("Agent Knowledge Base is unavailable in this workspace.")
        return []
    from services.knowledge_fs.runtime import get_knowledge_fs_runtime

    sessions = session_factory.get_session_maker()
    try:
        application = get_knowledge_fs_runtime(sessions).application
        page = application.list_spaces(
            tenant_id=tenant_id, account_id=account_id, page=1, limit=50, control_space_ids=ids
        )
        candidates = list(page.data)
        while ids is None and page.has_more:
            page = application.list_spaces(tenant_id=tenant_id, account_id=account_id, page=page.page + 1, limit=50)
            candidates.extend(page.data)
    except (RuntimeError, PermissionError) as exc:
        raise KnowledgeSelectionError("The Agent Knowledge Base catalogue could not be loaded.") from exc
    spaces = [
        space
        for space in candidates
        if space.state == "active"
        and space.technical_status == "available"
        and KnowledgeFSProductPermission.READ in space.permission_keys
        and KnowledgeFSProductPermission.QUERY in space.permission_keys
    ]
    if ids is not None and {s.control_space_id for s in spaces} != set(ids):
        raise KnowledgeSelectionError("A selected Agent Knowledge Base is unavailable or no longer queryable.")
    if spaces:
        with sessions() as session:
            enabled_ids = set(
                session.scalars(
                    select(KnowledgeFSExternalAccessPolicy.control_space_id).where(
                        KnowledgeFSExternalAccessPolicy.tenant_id == tenant_id,
                        KnowledgeFSExternalAccessPolicy.control_space_id.in_([s.control_space_id for s in spaces]),
                        KnowledgeFSExternalAccessPolicy.workflow_enabled.is_(True),
                    )
                )
            )
        if ids is not None and set(ids) - enabled_ids:
            raise KnowledgeSelectionError("Workflow access is disabled for the selected knowledge base.")
        spaces = [space for space in spaces if space.control_space_id in enabled_ids]
    return spaces


def bind_generated_retrieval(graph: dict[str, Any], ids: list[str]) -> list[str]:
    """Bind a single generated retrieval step to the approved spaces before native graph validation."""
    nodes = [node for node in graph.get("nodes", []) if isinstance(node, dict)]
    retrieval = [
        node for node in nodes if (node.get("data") or {}).get("type") in {"knowledge-retrieval", RETRIEVAL_NODE_TYPE}
    ]
    if not ids:
        return (
            ["Agent Knowledge Retrieval requires a confirmed space."]
            if any(node["data"]["type"] == RETRIEVAL_NODE_TYPE for node in retrieval)
            else []
        )
    if len(retrieval) != 1:
        return ["Generate one connected knowledge-retrieval step querying all confirmed spaces."]
    node = retrieval[0]
    data = node["data"]
    node["data"] = {
        "type": RETRIEVAL_NODE_TYPE,
        "title": data.get("title") or "Knowledge Retrieval",
        "desc": data.get("desc") or "",
        "control_space_ids": ids,
        "query_variable_selector": data.get("query_variable_selector"),
    }
    targets = {edge.get("target") for edge in graph.get("edges", []) if edge.get("source") == node.get("id")}
    for target in nodes:
        output = target.get("data") or {}
        if target.get("id") in targets and output.get("type") == "llm":
            context = output.get("context") or {}
            if context.get("enabled") is not True or context.get("variable_selector") != [node["id"], "result"]:
                return ["Bind the answering LLM's enabled context.variable_selector to [retrieval node id, result]."]
            messages = output.get("prompt_template") or []
            if isinstance(messages, dict):
                messages = [messages]
            if not any(
                "{{#context#}}" in str(message.get("text", "")) for message in messages if isinstance(message, dict)
            ):
                return ["Use {{#context#}} in the answering LLM prompt so the retrieved evidence is used."]
    for edge in graph.get("edges", []):
        for side in ("source", "target"):
            if edge.get(side) == node.get("id") and isinstance(edge.get("data"), dict):
                edge["data"][side + "Type"] = RETRIEVAL_NODE_TYPE
    return []


def validate_space_changes(
    before: dict, after: dict, *, tenant_id: str, account_id: str, confirmed_ids: Sequence[str] | None
) -> None:
    """Verify newly introduced space bindings at the write boundary, including manual picker choices."""

    def bindings(graph: dict) -> dict[str, set[str]]:
        return {
            node["id"]: set(node["data"].get("control_space_ids", []))
            for node in graph.get("nodes", [])
            if node.get("data", {}).get("type") == RETRIEVAL_NODE_TYPE
        }

    previous = bindings(before)
    added = {sid for node_id, spaces in bindings(after).items() for sid in spaces - previous.get(node_id, set())}
    if added:
        if not added.issubset(selected_spaces(confirmed_ids or ())):
            raise KnowledgeSelectionError("A new knowledge binding requires a confirmed space.")
        list_spaces(tenant_id, account_id, sorted(added))
