"""Discover member-visible knowledge and bind confirmed choices to native retrieval nodes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select

from core.db.session_factory import session_factory
from core.dify_builder.contract import KnowledgeChoiceDisabledReason
from models.knowledge_fs import KnowledgeFSExternalAccessPolicy
from services.dify_builder.errors import PreflightError
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.operations import KnowledgeFSProductPermission

if TYPE_CHECKING:
    from services.dify_builder.agent.resources import ResourceRef
    from services.knowledge_fs.product_dto import KnowledgeFSSpaceListItemResponse

RETRIEVAL_NODE_TYPE = "knowledge-retrieval-v2"
SPACE_PREFIX = "knowledge-fs:"
DATASET_PREFIX = "dataset:"
CLASSIC_NODE_TYPE = "knowledge-retrieval"


class KnowledgeSelectionError(PreflightError):
    """The current member must select an available space again."""


def selected_spaces(resource_ids: Sequence[str], prefix: str = SPACE_PREFIX) -> list[str]:
    """Extract distinct KnowledgeFS control-space IDs, retaining the user's order."""
    return list(dict.fromkeys(rid.removeprefix(prefix) for rid in resource_ids if rid.startswith(prefix)))


def _visible_spaces(
    tenant_id: str, account_id: str | None, ids: list[str] | None = None
) -> list[tuple[KnowledgeFSSpaceListItemResponse, KnowledgeChoiceDisabledReason | None]]:
    """List readable spaces and explain which of them cannot be bound to a workflow."""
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
        application = get_knowledge_fs_runtime(sessions).product
        page = application.list_spaces(
            tenant_id=tenant_id, account_id=account_id, page=1, limit=50, control_space_ids=ids
        )
        candidates = list(page.data)
        while ids is None and page.has_more:
            page = application.list_spaces(tenant_id=tenant_id, account_id=account_id, page=page.page + 1, limit=50)
            candidates.extend(page.data)
    except (RuntimeError, PermissionError) as exc:
        raise KnowledgeSelectionError("The Agent Knowledge Base catalogue could not be loaded.") from exc
    if not candidates:
        return []
    with sessions() as session:
        enabled_ids = set(
            session.scalars(
                select(KnowledgeFSExternalAccessPolicy.control_space_id).where(
                    KnowledgeFSExternalAccessPolicy.tenant_id == tenant_id,
                    KnowledgeFSExternalAccessPolicy.control_space_id.in_(
                        [space.control_space_id for space in candidates]
                    ),
                    KnowledgeFSExternalAccessPolicy.workflow_enabled.is_(True),
                )
            )
        )

    def reason(space: KnowledgeFSSpaceListItemResponse) -> KnowledgeChoiceDisabledReason | None:
        if KnowledgeFSProductPermission.QUERY not in space.permission_keys:
            return KnowledgeChoiceDisabledReason.PERMISSION
        if space.state != "active" or space.technical_status != "available":
            return KnowledgeChoiceDisabledReason.UNAVAILABLE
        return None if space.control_space_id in enabled_ids else KnowledgeChoiceDisabledReason.WORKFLOW_DISABLED

    return [
        (space, reason(space)) for space in candidates if KnowledgeFSProductPermission.READ in space.permission_keys
    ]


def list_spaces(
    tenant_id: str, account_id: str | None, ids: list[str] | None = None
) -> list[KnowledgeFSSpaceListItemResponse]:
    """Return only bindable spaces; reject the entire selection if any ID is no longer accessible."""
    available = [space for space, reason in _visible_spaces(tenant_id, account_id, ids) if reason is None]
    if ids is not None and set(ids) != {space.control_space_id for space in available}:
        raise KnowledgeSelectionError(
            "A selected Agent Knowledge Base is unavailable or no longer allows Workflow access."
        )
    return available


@dataclass(frozen=True)
class KnowledgeChoice:
    id: str
    label: str
    disabled_reason: KnowledgeChoiceDisabledReason | None


def dataset_disabled_reason(ref: ResourceRef) -> KnowledgeChoiceDisabledReason | None:
    if ref.availability.get("use") != "allowed":
        return KnowledgeChoiceDisabledReason.PERMISSION
    return None if ref.availability.get("scope") == "retrieval" else KnowledgeChoiceDisabledReason.UNAVAILABLE


def search_choices(
    tenant_id: str, account_id: str, query: str, page: int, limit: int
) -> tuple[list[KnowledgeChoice], bool]:
    """Search both member-visible catalogues before pagination; readability alone never authorizes binding."""
    from services.dify_builder.agent.resources import list_dataset_resources

    choices = [
        KnowledgeChoice(DATASET_PREFIX + ref.id, ref.label, dataset_disabled_reason(ref))
        for ref in list_dataset_resources(tenant_id, account_id, query=query.strip())
    ]
    choices.extend(
        KnowledgeChoice(
            SPACE_PREFIX + space.control_space_id,
            space.technical_summary.name if space.technical_summary else space.control_space_id,
            reason,
        )
        for space, reason in _visible_spaces(tenant_id, account_id)
    )
    term = query.strip().casefold()
    matches = sorted(
        (choice for choice in choices if term in choice.label.casefold()), key=lambda c: (c.label.casefold(), c.id)
    )
    offset = (page - 1) * limit
    return matches[offset : offset + limit], offset + limit < len(matches)


def classic_reranker(tenant_id: str, datasets: Sequence[ResourceRef]) -> dict[str, str] | None:
    """Return a reranker for selected classic datasets with different indexing methods.

    Matching methods need no reranker. Mixed methods require the tenant's default
    reranker and raise KnowledgeSelectionError when one is unavailable.
    """
    if not datasets:
        return None
    first_technique = datasets[0].binding.get("indexing_technique")
    if all(ref.binding.get("indexing_technique") == first_technique for ref in datasets[1:]):
        return None
    from graphon.model_runtime.entities.model_entities import ModelType
    from services.model_provider.service import ModelProviderService

    model = ModelProviderService().resolve_default_model_selection(
        tenant_id, ModelType.RERANK, session_factory=session_factory.get_session_maker()
    )
    if model is None:
        raise KnowledgeSelectionError(
            "These classic knowledge bases use different index methods. Configure a default rerank model "
            "or select libraries with the same index method."
        )
    provider, name = model
    return {"provider": provider, "model": name}


def bind_generated_retrieval(
    graph: dict[str, Any], ids: list[str], dataset_ids: Sequence[str] = (), *, reranker: dict[str, str] | None = None
) -> list[str]:
    """Bind one step per selected native retrieval type, replacing all model-supplied resource IDs."""
    nodes = [node for node in graph.get("nodes", []) if isinstance(node, dict)]
    retrieval = [
        node for node in nodes if (node.get("data") or {}).get("type") in {CLASSIC_NODE_TYPE, RETRIEVAL_NODE_TYPE}
    ]
    types = [kind for kind, selected in ((CLASSIC_NODE_TYPE, dataset_ids), (RETRIEVAL_NODE_TYPE, ids)) if selected]
    if len(types) != len(retrieval):
        return ["Generate exactly one connected retrieval step per confirmed knowledge base type."]

    errors = []
    for node in retrieval:
        data = node["data"]
        title = str(data.get("title") or "Knowledge Retrieval")
        kind = (
            types[0]
            if len(types) == 1
            else (
                RETRIEVAL_NODE_TYPE
                if data.get("type") == RETRIEVAL_NODE_TYPE or title.startswith("[Agent]")
                else CLASSIC_NODE_TYPE
            )
        )
        errors.extend(
            _bind_step(graph, nodes, node, kind, ids if kind == RETRIEVAL_NODE_TYPE else dataset_ids, reranker)
        )
    if {node["data"]["type"] for node in retrieval} != set(types):
        errors.append("Use a separate [Agent] and [Classic] retrieval step for mixed sources.")
    return errors


def _bind_step(
    graph: dict, nodes: list[dict], node: dict, kind: str, ids: Sequence[str], reranker: dict[str, str] | None
) -> list[str]:
    data = node["data"]
    node["data"] = {
        "type": kind,
        "title": str(data.get("title") or "Knowledge Retrieval")
        .removeprefix("[Agent]")
        .removeprefix("[Classic]")
        .strip(),
        "desc": data.get("desc") or "",
        "query_variable_selector": data.get("query_variable_selector"),
    }
    if kind == RETRIEVAL_NODE_TYPE:
        node["data"]["control_space_ids"] = list(ids)
    else:
        node["data"].update(
            dataset_ids=list(ids),
            retrieval_mode="multiple",
            multiple_retrieval_config={
                "top_k": 4,
                "reranking_enable": reranker is not None,
                **({"reranking_mode": "reranking_model", "reranking_model": reranker} if reranker else {}),
            },
        )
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
                edge["data"][side + "Type"] = kind
    return []


def validate_space_changes(
    before: dict, after: dict, *, tenant_id: str, account_id: str, confirmed_ids: Sequence[str] | None
) -> None:
    """Verify newly introduced space bindings at the write boundary, including manual picker choices."""

    def bindings(graph: dict) -> dict[str, set[str]]:
        result = {}
        for node in graph.get("nodes", []):
            data = node.get("data", {})
            if data.get("type") == RETRIEVAL_NODE_TYPE:
                result[node["id"]] = {SPACE_PREFIX + sid for sid in data.get("control_space_ids", [])}
            elif data.get("type") == CLASSIC_NODE_TYPE:
                result[node["id"]] = {DATASET_PREFIX + sid for sid in data.get("dataset_ids", [])}
        return result

    previous = bindings(before)
    added = {rid for node_id, refs in bindings(after).items() for rid in refs - previous.get(node_id, set())}
    if not added:
        return
    if not added.issubset(confirmed_ids or ()):
        raise KnowledgeSelectionError("A new knowledge binding requires a confirmed knowledge base.")
    spaces = selected_spaces(sorted(added))
    if spaces:
        list_spaces(tenant_id, account_id, spaces)
    datasets = selected_spaces(sorted(added), DATASET_PREFIX)
    if datasets:
        from services.dify_builder.agent.resources import list_dataset_resources

        allowed = {
            ref.id
            for ref in list_dataset_resources(tenant_id, account_id, ids=set(datasets))
            if dataset_disabled_reason(ref) is None
        }
        if not set(datasets).issubset(allowed):
            raise KnowledgeSelectionError("A selected classic knowledge base is unavailable or no longer usable.")
