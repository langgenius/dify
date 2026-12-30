"""Only publication may resolve mutable providers. Execution reads pinned child rows."""

import hashlib
import json
from collections.abc import Iterator, Sequence
from typing import Any
from uuid import UUID

from dify_runner_core.approval_frames import ApprovalFrame
from dify_runner_core.bundled_tools import Source
from dify_runner_core.constants import EnvVarValueType, ToolProviderKind
from dify_runner_core.tool_files import TextUpload, file_names
from dify_runner_core.workflow_tool_sources import discover_sources
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from enums import WorkflowKind
from graphon.enums import BuiltinNodeTypes
from graphon.nodes.start.entities import StartNodeData
from models.enums import AppStatus
from models.model import App, AppMode
from models.tools import WorkflowToolProvider
from models.workflow import Workflow, WorkflowToolPin, WorkflowType
from services.app_runtime import (
    MissingPublicationError,
    Publication,
    Revision,
    RuntimePolicy,
    ToolAllowlist,
    ToolTemplate,
    UnsupportedWorkflowError,
    chat_model,
    parse_llm_env_vars,
    published_dsl,
    text_tool,
)


def _tool_dsl(workflow: Workflow, allowed: ToolAllowlist) -> bytes:
    """Export standard graphs only; hosted tools must be reviewed linear leaves."""
    if workflow.resolved_kind != WorkflowKind.STANDARD or json.loads(workflow._environment_variables or "{}"):
        raise ValueError("Unsupported workflow context")
    graph = json.loads(workflow.graph)
    if any(
        n["data"]["type"] == BuiltinNodeTypes.TOOL
        and n["data"].get("provider_type") in (ToolProviderKind.BUILTIN, ToolProviderKind.PLUGIN)
        for n in graph["nodes"]
    ):
        return text_tool(workflow.graph, allowed, workflow.app_id)[1]
    nodes = []
    for node in graph["nodes"]:
        data = node["data"]
        kind = data["type"]
        fields = {
            BuiltinNodeTypes.START: {"variables"},
            BuiltinNodeTypes.END: {"outputs"},
            BuiltinNodeTypes.DOCUMENT_EXTRACTOR: {"variable_selector"},
            BuiltinNodeTypes.LLM: {"prompt_template", "context", "prompt_config"},
            BuiltinNodeTypes.TOOL: {
                "provider_id",
                "provider_type",
                "provider_name",
                "tool_name",
                "tool_label",
                "tool_configurations",
                "tool_parameters",
                "tool_node_version",
            },
        }
        if (
            kind not in fields
            or data.get("credential_id")
            or data.get("error_strategy")
            or data.get("retry_config", {}).get("retry_enabled")
        ):
            raise ValueError("Unsupported workflow node")
        exported_fields = fields[kind] | {"type", "title", "version"}
        projected = {k: v for k, v in data.items() if k in exported_fields}
        if kind == BuiltinNodeTypes.LLM:
            model = chat_model(data)
            projected["model"] = {"name": model.name, "provider": model.provider, "mode": model.mode}
        nodes.append({"id": node["id"], "data": projected})
    edges = [
        {k: v for k, v in edge.items() if k in {"id", "source", "target", "sourceHandle", "targetHandle"}}
        for edge in graph["edges"]
    ]
    dsl = json.dumps(
        {"kind": "graph", "graph": {"nodes": nodes, "edges": edges}}, sort_keys=True, allow_nan=False
    ).encode()
    Source.parse(workflow.app_id, workflow.id, workflow.version, dsl)
    return dsl


def _has_tool(workflow: Workflow) -> bool:
    """Identify tool graphs from persisted nodes before querying the optional pin table."""
    return any(n.get("data", {}).get("type") == "tool" for n in json.loads(workflow.graph)["nodes"])


def _has_workflow_tool(workflow: Workflow) -> bool:
    """Identify graphs containing at least one workflow tool node."""
    return any(
        n.get("data", {}).get("type") == BuiltinNodeTypes.TOOL
        and n.get("data", {}).get("provider_type") == ToolProviderKind.WORKFLOW
        for n in json.loads(workflow.graph)["nodes"]
    )


def _export_workflow_dsl(
    workflow: Workflow, *, allowed: ToolAllowlist, policy: RuntimePolicy | None
) -> tuple[bytes, bool]:
    """Export workflow DSL strictly first, falling back to full published_dsl for mixed/rich tool graphs."""
    try:
        return _tool_dsl(workflow, allowed), True
    except (ValueError, UnsupportedWorkflowError):
        if policy is None or not policy.allow_tools:
            raise
        llm_env_vars = parse_llm_env_vars(workflow._environment_variables)
        return published_dsl(workflow.graph, policy=policy, llm_env_vars=llm_env_vars), False


def pin_workflow_tools(
    session: Session,
    root: Workflow,
    *,
    allowed: ToolAllowlist = frozenset(),
    policy: RuntimePolicy | None = None,
) -> None:
    """Stage a complete closure in the publication transaction, or leave unsupported roots local-only.

    Caller supplies a new published workflow. Database errors abort publication;
    unsupported graphs never leave a partially usable set of pins.
    """
    pins: list[WorkflowToolPin] = []
    tenant = root.tenant_id

    def resolve(ids: tuple[str, ...]) -> Sequence[Source]:
        """Resolve one batch against active tenant-owned providers, rejecting ambiguous versions."""
        if len(pins) + len(ids) > 128 or any(str(UUID(i)) != i for i in ids):
            raise ValueError("Invalid workflow dependencies")
        rows = session.execute(
            select(WorkflowToolProvider, Workflow)
            .join_from(
                WorkflowToolProvider,
                Workflow,
                (WorkflowToolProvider.app_id == Workflow.app_id) & (WorkflowToolProvider.version == Workflow.version),
            )
            .join(App, App.id == Workflow.app_id)
            .where(
                WorkflowToolProvider.tenant_id == tenant,
                WorkflowToolProvider.id.in_(ids),
                Workflow.tenant_id == tenant,
                Workflow.version != Workflow.VERSION_DRAFT,
                or_(
                    (Workflow.type == WorkflowType.WORKFLOW) & (App.mode == AppMode.WORKFLOW),
                    (Workflow.type == WorkflowType.CHAT) & (App.mode == AppMode.ADVANCED_CHAT),
                ),
                App.tenant_id == tenant,
                App.status == AppStatus.NORMAL,
            )
        ).all()
        if len(rows) != len(ids) or {row[0].id for row in rows} != set(ids):
            raise ValueError("Missing or ambiguous workflow provider")
        sources = []
        for provider, child in rows:
            dsl, is_strict = _export_workflow_dsl(child, allowed=allowed, policy=policy)
            source = Source.parse(child.app_id, child.id, child.version, dsl, strict=is_strict)
            parameters = provider.parameter_configurations
            if is_strict and (
                any(p.form != EnvVarValueType.LLM for p in parameters)
                or sorted(p.name for p in parameters) != sorted(v.variable for v in source.start.variables)
            ):
                raise ValueError("Unsupported provider parameters")
            if not is_strict and not ({p.name for p in parameters} <= {v.variable for v in source.start.variables}):
                raise ValueError("Unsupported provider parameters")
            sources.append(source)
            pins.append(
                WorkflowToolPin(
                    tenant_id=tenant,
                    root_id=root.id,
                    provider_id=provider.id,
                    source_id=child.id,
                    source_app_id=child.app_id,
                    source_version=child.version,
                    graph_sha256=hashlib.sha256(child.graph.encode()).hexdigest(),
                )
            )
        return sources

    try:
        if (
            root.type not in (WorkflowType.WORKFLOW, WorkflowType.CHAT)
            or root.version == Workflow.VERSION_DRAFT
            or not _has_workflow_tool(root)
        ):
            return
        root_dsl, _ = _export_workflow_dsl(root, allowed=allowed, policy=policy)
        graph = json.loads(root_dsl)["graph"]
        list(discover_sources(graph, pinned=(), resolve=resolve, allow_human_input=True))
    except (ValueError, KeyError, TypeError, AttributeError, UnsupportedWorkflowError):
        return
    session.add_all(pins)


def resolve_active_workflow_sources(
    session: Session,
    tenant: str,
    root_graph_json: str,
    *,
    policy: RuntimePolicy | None = None,
) -> dict[str, Workflow]:
    """Dynamically resolve the transitive closure of active WorkflowToolProviders for unpinned/draft/chatflow roots."""
    effective = policy if policy is not None else RuntimePolicy(allow_tools=True)
    resolved_workflows: dict[str, Workflow] = {}

    def resolve(ids: tuple[str, ...]) -> Sequence[Source]:
        if len(resolved_workflows) + len(ids) > 128:
            raise UnsupportedWorkflowError("Too many workflow tool dependencies")
        for i in ids:
            try:
                if str(UUID(i)) != i:
                    raise ValueError
            except ValueError:
                raise UnsupportedWorkflowError("Invalid workflow tool provider_id") from None
        rows = session.execute(
            select(WorkflowToolProvider, Workflow)
            .join_from(
                WorkflowToolProvider,
                Workflow,
                (WorkflowToolProvider.app_id == Workflow.app_id) & (WorkflowToolProvider.version == Workflow.version),
            )
            .join(App, App.id == Workflow.app_id)
            .where(
                WorkflowToolProvider.tenant_id == tenant,
                WorkflowToolProvider.id.in_(ids),
                Workflow.tenant_id == tenant,
                Workflow.version != Workflow.VERSION_DRAFT,
                or_(
                    (Workflow.type == WorkflowType.WORKFLOW) & (App.mode == AppMode.WORKFLOW),
                    (Workflow.type == WorkflowType.CHAT) & (App.mode == AppMode.ADVANCED_CHAT),
                ),
                App.tenant_id == tenant,
                App.status == AppStatus.NORMAL,
            )
        ).all()
        if len(rows) != len(ids) or {row[0].id for row in rows} != set(ids):
            raise UnsupportedWorkflowError("Workflow Tool unavailable")
        sources: list[Source] = []
        for provider, child in rows:
            try:
                dsl, is_strict = _export_workflow_dsl(
                    child,
                    allowed=effective.read_only_tools,
                    policy=effective,
                )
                source = Source.parse(child.app_id, child.id, child.version, dsl, strict=is_strict)
            except (ValueError, KeyError, TypeError, UnsupportedWorkflowError) as exc:
                raise UnsupportedWorkflowError("Unsupported child workflow tool") from exc
            resolved_workflows[provider.id] = child
            sources.append(source)
        return sources

    try:
        raw_graph = json.loads(root_graph_json)
    except (TypeError, ValueError) as exc:
        raise UnsupportedWorkflowError("Invalid root workflow graph") from exc
    list(discover_sources(raw_graph, pinned=(), resolve=resolve, allow_human_input=True))
    if not resolved_workflows:
        raise UnsupportedWorkflowError("Workflow Tool publication required")
    return resolved_workflows


def workflow_sources_for_root(
    session: Session,
    tenant: str,
    root_id: str,
    root_graph_json: str,
    *,
    policy: RuntimePolicy | None = None,
) -> dict[str, Workflow]:
    """Return pinned sources when WorkflowToolPin rows exist, else resolve active WorkflowToolProviders."""
    has_pins = session.scalar(
        select(WorkflowToolPin.root_id)
        .where(WorkflowToolPin.tenant_id == tenant, WorkflowToolPin.root_id == root_id)
        .limit(1)
    )
    if has_pins is not None:
        return pinned_sources(session, tenant, root_id)
    return resolve_active_workflow_sources(session, tenant, root_graph_json, policy=policy)


def pinned_sources(session: Session, tenant: str, root_id: str) -> dict[str, Workflow]:
    """Recheck provider ownership and the full graph, including model parameters omitted from DSL."""
    pins = session.scalars(
        select(WorkflowToolPin).where(WorkflowToolPin.tenant_id == tenant, WorkflowToolPin.root_id == root_id)
    ).all()
    if not 1 <= len(pins) <= 128:
        raise UnsupportedWorkflowError("Workflow Tool publication required")
    rows = session.execute(
        select(WorkflowToolProvider.id, Workflow)
        .join_from(WorkflowToolProvider, Workflow, WorkflowToolProvider.app_id == Workflow.app_id)
        .join(App, App.id == Workflow.app_id)
        .where(
            WorkflowToolProvider.tenant_id == tenant,
            WorkflowToolProvider.id.in_([p.provider_id for p in pins]),
            Workflow.tenant_id == tenant,
            Workflow.id.in_([p.source_id for p in pins]),
            Workflow.type == WorkflowType.WORKFLOW,
            Workflow.version != Workflow.VERSION_DRAFT,
            App.tenant_id == tenant,
            App.status == AppStatus.NORMAL,
            App.mode == AppMode.WORKFLOW,
        )
    )
    sources = {(provider, w.id): w for provider, w in rows}
    tools = {}
    for pin in pins:
        child = sources.get((pin.provider_id, pin.source_id))
        if not child or child.app_id != pin.source_app_id or child.version != pin.source_version:
            raise UnsupportedWorkflowError("Workflow Tool unavailable")
        if hashlib.sha256(child.graph.encode()).hexdigest() != pin.graph_sha256:
            raise UnsupportedWorkflowError("Workflow Tool changed")
        tools[pin.provider_id] = child
    return tools


def _file_inputs(graph: str) -> tuple[str, set[str]]:
    """Resolve the unique Start and its local-only document input names from trusted graph data."""
    (start,) = (node for node in json.loads(graph)["nodes"] if node["data"]["type"] == "start")
    return start["id"], file_names(StartNodeData.model_validate(start["data"]))


def named_uploads(graph: str, inputs: str) -> dict[str, str]:
    """Parse only declared file inputs; opaque IDs in arbitrary strings grant no file access."""
    _, names = _file_inputs(graph)
    values = json.loads(inputs)
    return {
        name: str(TextUpload.model_validate(values[name]).upload_file_id)
        for name in names
        if values.get(name) is not None
    }


def extractor_upload(
    session: Session, revision: Revision, graph: str, inputs: str, path: tuple[str, ...], node_id: str
) -> str:
    """Follow direct Start-to-Tool bindings; only a pinned extractor may consume the resulting file."""
    bound = named_uploads(graph, inputs)
    root, _ = _file_inputs(graph)
    for tool, source in _tool_edges(session, revision, graph, path):
        graph = source.graph
        child, names = _file_inputs(graph)
        forwarded: dict[str, str] = {}
        for name in names:
            param = tool.get("tool_parameters", {}).get(name, {})
            selector = param.get("value")
            if (
                param.get("type") == "variable"
                and isinstance(selector, list)
                and len(selector) == 2
                and selector[0] == root
                and selector[1] in bound
            ):
                forwarded[name] = bound[selector[1]]
        root, bound = child, forwarded
    (extractor,) = (n["data"] for n in json.loads(graph)["nodes"] if n["id"] == node_id)
    selector = extractor.get("variable_selector")
    if (
        extractor.get("type") != BuiltinNodeTypes.DOCUMENT_EXTRACTOR
        or not isinstance(selector, list)
        or len(selector) != 2
        or selector[0] != root
        or selector[1] not in bound
    ):
        raise MissingPublicationError("Upload unavailable")
    return bound[selector[1]]


def _tool_edges(
    session: Session, revision: Revision, graph: str, path: tuple[str, ...]
) -> Iterator[tuple[dict[str, Any], Workflow]]:
    """Yield each verified caller and pinned/active child; reject ambiguous or non-workflow edges."""
    sources = workflow_sources_for_root(
        session,
        revision.tenant_id,
        revision.revision_id,
        graph,
        policy=RuntimePolicy(
            allow_tools=True,
            allow_uploads=True,
            allow_knowledge=True,
            allow_sandbox=True,
            allow_http=True,
            allow_human_input=True,
            allow_agents=True,
        ),
    )
    for node_id in path:
        matches = [n["data"] for n in json.loads(graph)["nodes"] if n["id"] == node_id]
        if (
            len(matches) != 1
            or matches[0].get("type") != BuiltinNodeTypes.TOOL
            or matches[0].get("provider_type") != ToolProviderKind.WORKFLOW
        ):
            raise MissingPublicationError("Workflow Tool unavailable")
        source = sources.get(matches[0].get("provider_id"))
        if source is None:
            raise MissingPublicationError("Workflow Tool unavailable")
        yield matches[0], source
        graph = source.graph


def approval_source_graph(session: Session, revision: Revision, graph: str, frame: ApprovalFrame) -> str:
    """Resolve each caller through authorized sources; reject revoked or changed child versions before delivery."""
    if not frame.callers:
        return graph
    path = tuple(node_id for node_id, _ in frame.callers)
    for (_, source), (_, payload) in zip(_tool_edges(session, revision, graph, path), frame.callers, strict=True):
        if (source.app_id, source.id, source.version) != (
            payload.source_app_id,
            payload.source_workflow_id,
            payload.source_workflow_version,
        ):
            raise MissingPublicationError("Workflow Tool approval source changed")
        graph = source.graph
    return graph


def resolve_tool_graph(session: Session, revision: Revision, graph: str, path: tuple[str, ...]) -> str:
    """Return the graph reached through a bounded list of authorized caller IDs."""
    for _, source in _tool_edges(session, revision, graph, path):
        graph = source.graph
    return graph


def resolve_text_inputs(
    session: Session, revision: Revision, graph: str, inputs: str, path: tuple[str, ...]
) -> tuple[str, str, str]:
    """Follow direct Start text bindings from saved inputs. Never trust a child app ID or value from the worker."""
    app_id = revision.app_id
    values = json.loads(inputs)
    for caller, source in _tool_edges(session, revision, graph, path):
        (start,) = (n for n in json.loads(graph)["nodes"] if n["data"]["type"] == "start")
        names = {v["variable"] for v in start["data"]["variables"] if v["type"] in ("text-input", "paragraph")}
        forwarded: dict[str, str] = {}
        for key, param in caller["tool_parameters"].items():
            selector = param.get("value")
            if (
                param.get("type") != "variable"
                or not isinstance(selector, list)
                or len(selector) != 2
                or selector[0] != start["id"]
                or selector[1] not in names
                or not isinstance(values.get(selector[1]), str)
            ):
                raise MissingPublicationError("Tool input unavailable")
            forwarded[key] = values[selector[1]]
        values = forwarded
        graph, app_id = source.graph, source.app_id
    return graph, app_id, json.dumps(values)


def load_publication(
    session: Session,
    root: Workflow,
    *,
    policy: RuntimePolicy | None = None,
    allow_tools: bool = False,
    allowed: ToolAllowlist = frozenset(),
    allow_sandbox: bool = False,
    allow_http: bool = False,
) -> Publication:
    """Given an authorized root, recheck pinned sources and revocations without following new versions."""
    effective = (
        policy
        if policy is not None
        else RuntimePolicy(
            allow_tools=allow_tools,
            read_only_tools=allowed,
            allow_sandbox=allow_sandbox,
            allow_http=allow_http,
        )
    )
    if (effective.allow_tools or effective.allow_workflow_tools) and _has_workflow_tool(root):
        sources = workflow_sources_for_root(
            session,
            root.tenant_id,
            root.id,
            root.graph,
            policy=effective if effective.allow_tools else None,
        )
        try:
            return Publication(
                _tool_dsl(root, effective.read_only_tools),
                {
                    provider: ToolTemplate(
                        child.app_id, child.id, child.version, _tool_dsl(child, effective.read_only_tools)
                    )
                    for provider, child in sources.items()
                },
            )
        except (ValueError, UnsupportedWorkflowError):
            root_llm_vars = parse_llm_env_vars(root._environment_variables)
            return Publication(
                published_dsl(
                    root.graph,
                    policy=effective,
                    llm_env_vars=root_llm_vars,
                    pipeline=root.type == WorkflowType.RAG_PIPELINE,
                ),
                {
                    provider: ToolTemplate(
                        child.app_id,
                        child.id,
                        child.version,
                        published_dsl(
                            child.graph,
                            policy=effective,
                            llm_env_vars=parse_llm_env_vars(child._environment_variables),
                        ),
                    )
                    for provider, child in sources.items()
                },
            )
    if any(
        n["data"].get("type") == BuiltinNodeTypes.TOOL
        and n["data"].get("provider_type") in (ToolProviderKind.BUILTIN, ToolProviderKind.PLUGIN)
        for n in json.loads(root.graph)["nodes"]
    ):
        return Publication(_tool_dsl(root, effective.read_only_tools), {})
    llm_env_vars = parse_llm_env_vars(root._environment_variables)
    return Publication(published_dsl(root.graph, policy=effective, llm_env_vars=llm_env_vars), {})
