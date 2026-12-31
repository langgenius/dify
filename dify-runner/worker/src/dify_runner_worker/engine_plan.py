"""Select and bind one Graphon engine for an admitted invocation."""

import json
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from typing import Any

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.capabilities import LOCAL_NODES, HostCapabilities
from dify_runner_core.constants import (
    AGENT_LOOP_NODE_TYPE,
    INTENT_EXECUTOR_NODE_TYPE,
    SINGLE_CONTAINER_EXECUTION_MODES,
    RuntimeExecutionMode,
    WorkflowEventName,
)
from dify_runner_core.triggers import TRIGGER_NODE_TYPES
from graphon import dsl
from graphon.engine import Engine
from graphon.engine_events import (
    NodeRunFailedEvent,
    NodeRunStartedEvent,
    NodeRunSucceededEvent,
)
from graphon.enums import BuiltinNodeTypes

NODE_EVENTS = {
    NodeRunStartedEvent: WorkflowEventName.NODE_STARTED,
    NodeRunSucceededEvent: WorkflowEventName.NODE_FINISHED,
    NodeRunFailedEvent: WorkflowEventName.NODE_FAILED,
}


def _restore_raw_model_providers(source: str, graph: dict[str, object]) -> None:
    """Restore full plugin model provider IDs stripped by graphon.dsl.inspect().

    Graphon's DSL importer normalizes 3-segment plugin provider IDs such as
    ``langgenius/deepseek/deepseek`` down to their canonical vendor suffix
    (``deepseek``). RuntimeHost pins models against the raw workflow graph, so
    keep the original provider string on LLM / QuestionClassifier /
    ParameterExtractor nodes before building the engine.
    """
    raw_doc: object = None
    stripped = source.lstrip()
    if stripped.startswith("{"):
        try:
            raw_doc = json.loads(source)
        except json.JSONDecodeError:
            return
    else:
        try:
            import yaml

            raw_doc = yaml.safe_load(source)
        except Exception:  # noqa: BLE001
            return
    if not isinstance(raw_doc, dict):
        return
    raw_graph = (
        raw_doc.get("graph")
        if isinstance(raw_doc.get("graph"), dict)
        else (raw_doc.get("workflow") or {}).get("graph")
        if isinstance(raw_doc.get("workflow"), dict)
        else None
    )
    raw_nodes = raw_graph.get("nodes") if isinstance(raw_graph, dict) else None
    if not isinstance(raw_nodes, list):
        return
    raw_providers: dict[str, str] = {}
    for node in raw_nodes:
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        data = node.get("data")
        model = data.get("model") if isinstance(data, dict) else None
        provider = model.get("provider") if isinstance(model, dict) else None
        if isinstance(node_id, str) and isinstance(provider, str) and provider:
            raw_providers[node_id] = provider
    if not raw_providers:
        return
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return
    for node in nodes:
        if not isinstance(node, dict):
            continue
        raw_provider = raw_providers.get(node.get("id", ""))
        data = node.get("data")
        model = data.get("model") if isinstance(data, dict) else None
        if raw_provider and isinstance(model, dict):
            model["provider"] = raw_provider


@dataclass(frozen=True)
class EnginePlan:
    engine: Engine
    graph: dict[str, Any]
    caps: HostCapabilities
    stream_text: bool
    is_chatflow: bool


def _child_listener(context, emit):
    from dify_runner_core.workflow_tool_container_types import (
        WORKFLOW_TOOL_INVOCATION_ID_KEY,
    )

    def _make_child_listener(source, _caller_workflow_id, parent_execution_id):
        """Forward private terminal metadata without exposing child outputs or chunks."""

        def on_event(event):
            if kind := NODE_EVENTS.get(type(event)):
                emit(
                    kind,
                    id=event.id,
                    node_id=event.node_id,
                    parent_execution_id=parent_execution_id,
                    source_workflow_id=source.workflow_id,
                    workflow_tool_invocation_id=event.node_run_result.process_data[
                        WORKFLOW_TOOL_INVOCATION_ID_KEY
                    ],
                )

        return on_event

    child_listener = (
        _make_child_listener
        if context.persist_node_executions and context.persist_workflow_tool_nodes
        else None
    )

    return child_listener


def _providers(bundle, limit):
    from dify_runner_core.bundled_tools import Source
    from dify_runner_core.workflow_tool_sources import discover_sources

    if not 1 <= limit <= 32 or len(bundle.workflow_tools) > 128:
        raise ValueError("Invalid workflow tool limits")
    root_doc = json.loads(bundle.dsl)
    root_graph = (
        root_doc["graph"]
        if isinstance(root_doc, dict) and isinstance(root_doc.get("graph"), dict)
        else {}
    )
    providers = {
        key: Source.parse(t.app_id, t.workflow_id, t.version, t.dsl, strict=False)
        for key, t in bundle.workflow_tools.items()
    }
    by_id: dict[str, Source] = {}
    for src in providers.values():
        if by_id.setdefault(src.workflow_id, src) != src:
            raise ValueError("Conflicting workflow templates")
    reachable = list(
        discover_sources(
            root_graph,
            pinned=(),
            resolve=lambda ids: [providers[i] for i in ids],
            allow_human_input=True,
        )
    )
    if len(reachable) != len(providers):
        raise ValueError("Unused workflow templates")

    return providers


def _bundle_engine(bundle, request, inputs, context, caps, child_listener):
    from dify_runner_core.bundled_tools import bundle_engine

    return bundle_engine(
        bundle,
        request.app_id,
        request.run_id,
        inputs,
        context.workflow_call_max_depth,
        caps.invoke,
        child_listener,
        {grant.file_id: grant.size_bytes for grant in context.files.grants},
        caps.read_text,
        caps.tool_stream,
    )


def _load_draft(request, caps, single_step):
    draft_vars: dict[str, dict[str, object]] = {}
    if (
        single_step
        or (
            request.execution_mode == RuntimeExecutionMode.DRAFT
            and request.root_node_id
        )
    ) and caps.load_draft_vars is not None:
        loaded_draft = caps.load_draft_vars(rt.LoadDraftVarsRequest())
        for nid, raw_bytes in loaded_draft.variables_json_by_node.items():
            parsed_node_vars = json.loads(raw_bytes or b"{}")
            if isinstance(parsed_node_vars, dict):
                draft_vars[nid] = parsed_node_vars

    return draft_vars


def _prepopulated(context):
    prepopulated_entries: list[tuple[tuple[str, ...], object]] = []
    if context.prepopulated_variables_json:
        raw_pre = json.loads(context.prepopulated_variables_json)
        if isinstance(raw_pre, dict) and isinstance(raw_pre.get("entries"), list):
            for entry in raw_pre["entries"]:
                if (
                    isinstance(entry, list)
                    and len(entry) == 2
                    and isinstance(entry[0], list)
                    and all(isinstance(s, str) for s in entry[0])
                ):
                    prepopulated_entries.append((tuple(entry[0]), entry[1]))

    return prepopulated_entries


def _inspect(request, context, caps, checkpoint, single_step):
    source = request.inline_dsl.decode()
    plan = dsl.inspect(source)
    graph = plan.document.graph_config
    if not graph:
        raise ValueError("invalid workflow")
    _restore_raw_model_providers(source, graph)
    if single_step:
        from dify_runner_core.node_factory import single_step_graph

        graph = single_step_graph(graph, request.target_node_id)
    kinds = {node["data"]["type"] for node in graph["nodes"]}
    if request.pause_before_start and kinds - LOCAL_NODES:
        raise ValueError("Scheduling requires a self-contained graph")
    # Allow Human Input v2 in any workflow or chatflow graph when pause/approval is enabled.
    form_graph = (
        BuiltinNodeTypes.HUMAN_INPUT in kinds
        and bool(request.revision_id)
        and bool(context.bundle_sha256)
        and (bool(checkpoint) or request.allow_pause)
    )
    hosted = caps.hosted_node_types(
        has_revision=bool(request.revision_id),
        has_bundle=bool(context.bundle_sha256),
        allow_form=form_graph,
    )
    if caps.workflow_tools:
        hosted.add(BuiltinNodeTypes.TOOL)
    has_trigger = bool(kinds & TRIGGER_NODE_TYPES)
    has_agent_workflow = bool(
        kinds & {AGENT_LOOP_NODE_TYPE, INTENT_EXECUTOR_NODE_TYPE}
    )
    if (
        not plan.loadable
        and not single_step
        and not form_graph
        and not (kinds & hosted)
        and not has_trigger
        and not has_agent_workflow
    ):
        raise ValueError("invalid workflow")

    return graph, kinds, hosted, has_trigger


def _container(request, graph):
    root_container_id: str | None = None
    if request.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES:
        from dify_runner_core.node_factory import prune_single_container_graph

        if not request.root_node_id:
            raise ValueError("Single container execution requires root_node_id")
        graph, root_container_id = prune_single_container_graph(
            graph, request.root_node_id
        )

    return graph, root_container_id


def _new_engine(
    request,
    context,
    caps,
    graph,
    inputs,
    child_listener,
    hosted,
    has_trigger,
    root_container_id,
):
    kinds = {node["data"]["type"] for node in graph["nodes"]}
    single_step = request.execution_mode == RuntimeExecutionMode.SINGLE_STEP
    is_single_container = request.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES
    is_draft = (
        request.execution_mode == RuntimeExecutionMode.DRAFT or is_single_container
    )

    draft_vars = _load_draft(request, caps, single_step)
    prepopulated_entries = _prepopulated(context)
    if (
        (kinds & hosted)
        or has_trigger
        or bool(kinds & {AGENT_LOOP_NODE_TYPE, INTENT_EXECUTOR_NODE_TYPE})
        or single_step
        or bool(caps.file_grants)
        or bool(request.files_json)
        or bool(request.root_node_id)
        or bool(prepopulated_entries)
        or (is_draft and bool(draft_vars))
        or any(isinstance(v, (dict, list)) for v in inputs.values())
    ):
        from dify_runner_core.node_factory import chat_engine

        return chat_engine(
            graph,
            request.revision_id or request.app_id,
            {} if is_single_container else inputs,
            caps,
            root_node_id=request.target_node_id
            if single_step
            else request.root_node_id or None,
            container_id=root_container_id,
            draft_vars=draft_vars or None,
            prepopulated_entries=prepopulated_entries or None,
            run_id=request.run_id,
            workflow_tool_limit=context.workflow_call_max_depth or 5,
            child_listener=child_listener,
        )
    else:
        return dsl.loads(
            request.inline_dsl.decode(),
            workflow_id=request.revision_id or request.app_id,
            root_node_id=request.root_node_id or None,
            start_inputs=inputs,
        )


def build_plan(
    request, context, caps, inputs, bundle, checkpoint, emit
) -> EnginePlan | None:
    """Validate the tool closure before binding a new graph or restoring a checkpoint."""
    single_step = request.execution_mode == RuntimeExecutionMode.SINGLE_STEP
    child_listener = None
    if bundle and bundle.workflow_tools:
        child_listener = _child_listener(context, emit)
        if not checkpoint and not single_step:
            try:
                engine = _bundle_engine(
                    bundle, request, inputs, context, caps, child_listener
                )
            except ValueError:
                # Rich graphs need the unified factory, which validates the same closure.
                pass
            else:
                return EnginePlan(engine, {}, caps, True, False)
        caps = dc_replace(
            caps,
            workflow_tools=_providers(bundle, context.workflow_call_max_depth or 5),
        )
    graph, kinds, hosted, has_trigger = _inspect(
        request, context, caps, checkpoint, single_step
    )
    if kinds - LOCAL_NODES - hosted:
        emit(WorkflowEventName.WORKFLOW_FAILED, error="unsupported node type")
        return
    stream_text = bool(kinds & {BuiltinNodeTypes.LLM, BuiltinNodeTypes.AGENT})

    graph, root_container_id = _container(request, graph)
    if root_container_id:
        kinds = {node["data"]["type"] for node in graph["nodes"]}
        stream_text = BuiltinNodeTypes.LLM in kinds
    if checkpoint:
        from dify_runner_core.node_factory import restore_engine

        engine = restore_engine(
            graph,
            request.revision_id,
            request.run_id,
            checkpoint,
            caps.approval,
            capabilities=caps,
        )

    else:
        engine = _new_engine(
            request,
            context,
            caps,
            graph,
            inputs,
            child_listener,
            hosted,
            has_trigger,
            root_container_id,
        )
    is_chatflow = (
        "answer" in kinds
        and not single_step
        and request.execution_mode not in SINGLE_CONTAINER_EXECUTION_MODES
    )

    return EnginePlan(engine, graph, caps, stream_text, is_chatflow)
