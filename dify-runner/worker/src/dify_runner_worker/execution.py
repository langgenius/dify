"""Graphon execution without any host transport or credential dependency."""

import json
import time
from collections.abc import Callable

from dify_app_proto.application.v1.application_pb2 import (
    ApplicationEvent,
    InvokeRequest,
    MessageEvent,
    MessageFile,
)
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_app_proto.runtime.v1.runtime_pb2 import StartRunContext
from dify_runner_core.capabilities import LOCAL_NODES, HostCapabilities
from dify_runner_core.constants import (
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    SINGLE_CONTAINER_EXECUTION_MODES,
    RuntimeExecutionMode,
    WorkflowEventName,
)
from dify_runner_core.file_runtime import (
    HostFileReferenceFactory,
    HostWorkflowFileRuntime,
    hydrate_runtime_value,
)
from dify_runner_core.graphon_events import graphon_event_to_application_event
from dify_runner_core.triggers import TRIGGER_NODE_TYPES
from graphon import dsl
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.filter.chain import filter_engine_events
from graphon.engine.filter.protocol import EngineEventFilterContext
from graphon.engine_events import (
    GraphRunFailedEvent,
    GraphRunPartialSucceededEvent,
    GraphRunPausedEvent,
    GraphRunStartedEvent,
    GraphRunSucceededEvent,
    NodeRunFailedEvent,
    NodeRunRetrieverResourceEvent,
    NodeRunStartedEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
    NodeRunVariableUpdatedEvent,
)
from graphon.enums import BuiltinNodeTypes
from graphon.file import File
from graphon.file.runtime import use_workflow_file_runtime
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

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


def _extract_retriever_resources(
    raw_items: object, start_position: int
) -> list[dict[str, object]]:
    """Normalize citation dicts from HostKnowledgeNode outputs or NodeRunRetrieverResourceEvent."""
    if not isinstance(raw_items, list):
        return []
    extracted: list[dict[str, object]] = []
    pos = start_position
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else item
        if not isinstance(meta, dict):
            continue
        dataset_id = meta.get("dataset_id")
        document_id = meta.get("document_id")
        if not dataset_id and not document_id and "content" not in item:
            continue
        pos += 1
        entry: dict[str, object] = {
            "position": meta.get("position") or pos,
            "dataset_id": dataset_id,
            "dataset_name": meta.get("dataset_name") or "",
            "document_id": document_id,
            "document_name": meta.get("document_name") or item.get("title") or "",
            "data_source_type": meta.get("data_source_type") or "",
            "segment_id": meta.get("segment_id") or "",
            "retriever_from": meta.get("retriever_from") or "workflow",
            "score": meta.get("score") if meta.get("score") is not None else 0.0,
            "content": item.get("content")
            if "content" in item
            else meta.get("content", ""),
        }
        if item.get("title") or meta.get("title"):
            entry["title"] = item.get("title") or meta.get("title")
        if item.get("summary") is not None or meta.get("summary") is not None:
            entry["summary"] = (
                item.get("summary")
                if item.get("summary") is not None
                else meta.get("summary")
            )
        if meta.get("doc_metadata") is not None:
            entry["doc_metadata"] = meta.get("doc_metadata")
        extracted.append(entry)
    return extracted


def execute(
    request: InvokeRequest,
    context: StartRunContext,
    emit: Callable[..., None],
    capabilities: HostCapabilities | None = None,
    bundle=None,
    checkpoint: bytes = b"",
    previous_answer: str = "",
    response_stream_filter_state: str = "",
) -> None:
    from dataclasses import replace as dc_replace

    base_caps = capabilities if capabilities is not None else HostCapabilities()
    host_file_runtime = HostWorkflowFileRuntime.from_capabilities(base_caps)
    caps = dc_replace(base_caps, file_runtime=host_file_runtime)
    with use_workflow_file_runtime(host_file_runtime):
        _execute_with_file_runtime(
            request=request,
            context=context,
            emit=emit,
            caps=caps,
            host_file_runtime=host_file_runtime,
            bundle=bundle,
            checkpoint=checkpoint,
            previous_answer=previous_answer,
            response_stream_filter_state=response_stream_filter_state,
        )


def _execute_with_file_runtime(
    request: InvokeRequest,
    context: StartRunContext,
    emit: Callable[..., None],
    caps: HostCapabilities,
    host_file_runtime: HostWorkflowFileRuntime,
    bundle=None,
    checkpoint: bytes = b"",
    previous_answer: str = "",
    response_stream_filter_state: str = "",
) -> None:
    single_step = request.execution_mode == RuntimeExecutionMode.SINGLE_STEP
    if single_step and (
        not request.target_node_id
        or request.root_node_id
        or checkpoint
        or request.trigger_delivery_id
        or request.pause_before_start
        or context.short_circuit_response_json
    ):
        raise ValueError("Invalid single_step request")
    if context.short_circuit_response_json:
        short = json.loads(context.short_circuit_response_json)
        if isinstance(short, dict) and short.get("kind") == "annotation_reply":
            ans = str(short.get("answer") or "")
            emit("workflow_started", previous_steps=0)
            emit(
                "app_event",
                event_pb=ApplicationEvent(
                    event_type=WorkflowEventName.MESSAGE,
                    message=MessageEvent(id=context.message_id, answer=ans),
                ),
            )
            chat_meta = (
                short.get("chat_metadata")
                if isinstance(short.get("chat_metadata"), dict)
                else {}
            )
            finish_kw: dict[str, object] = {
                "outputs": {"answer": ans},
                "total_steps": 0,
            }
            if chat_meta:
                finish_kw["chat_metadata"] = chat_meta
            emit("workflow_finished", **finish_kw)
            return
    inputs = json.loads(request.inputs_json or b"{}")
    if not isinstance(inputs, dict):
        raise TypeError("expected input object")
    if request.pause_before_start and (
        not request.allow_pause or not bundle or bundle.workflow_tools or checkpoint
    ):
        raise ValueError("Unsupported scheduling handoff")
    engine = None
    kinds: set[str] = set()
    graph: dict[str, object] = {}
    stream_text = False
    child_listener = None
    if bundle and bundle.workflow_tools:
        from dify_runner_core.bundled_tools import Source, bundle_engine
        from dify_runner_core.workflow_tool_container_types import (
            WORKFLOW_TOOL_INVOCATION_ID_KEY,
        )
        from dify_runner_core.workflow_tool_sources import discover_sources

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
        try:
            if checkpoint or single_step:
                raise ValueError("Resumed workflow tool run requires chat_engine")
            stream_text = True
            engine = bundle_engine(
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
        except ValueError:
            # Mixed workflow + host tools, chatflows, resumable HITL, or richer graphs use the unified chat_engine path
            # while preserving the same closure, depth, and conflict invariants.
            from dataclasses import replace as dc_replace

            limit = context.workflow_call_max_depth or 5
            if not 1 <= limit <= 32 or len(bundle.workflow_tools) > 128:
                raise
            root_doc = json.loads(bundle.dsl)
            root_graph = (
                root_doc["graph"]
                if isinstance(root_doc, dict)
                and isinstance(root_doc.get("graph"), dict)
                else {}
            )
            providers = {
                key: Source.parse(
                    t.app_id, t.workflow_id, t.version, t.dsl, strict=False
                )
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
            caps = dc_replace(caps, workflow_tools=providers)
            engine = None

    if engine is None:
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
        if (
            not plan.loadable
            and not single_step
            and not form_graph
            and not (kinds & hosted)
            and not has_trigger
        ):
            raise ValueError("invalid workflow")
        if kinds - LOCAL_NODES - hosted:
            emit(WorkflowEventName.WORKFLOW_FAILED, error="unsupported node type")
            return
        stream_text = bool(kinds & {BuiltinNodeTypes.LLM, BuiltinNodeTypes.AGENT})
        is_single_container = request.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES
        is_draft = (
            request.execution_mode == RuntimeExecutionMode.DRAFT or is_single_container
        )
        root_container_id: str | None = None
        if is_single_container:
            from dify_runner_core.node_factory import prune_single_container_graph

            if not request.root_node_id:
                raise ValueError("Single container execution requires root_node_id")
            graph, root_container_id = prune_single_container_graph(
                graph, request.root_node_id
            )
            kinds = {node["data"]["type"] for node in graph["nodes"]}
            stream_text = BuiltinNodeTypes.LLM in kinds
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
        if checkpoint:
            from dify_runner_core.node_factory import restore_engine

            if kinds - LOCAL_NODES - hosted:
                raise ValueError("Unsupported resume graph")
            engine = restore_engine(
                graph,
                request.revision_id,
                request.run_id,
                checkpoint,
                caps.approval,
                capabilities=caps,
            )
        elif (
            (kinds & hosted)
            or has_trigger
            or single_step
            or bool(caps.file_grants)
            or bool(request.files_json)
            or bool(request.root_node_id)
            or bool(prepopulated_entries)
            or (is_draft and bool(draft_vars))
            or any(isinstance(v, (dict, list)) for v in inputs.values())
        ):
            from dify_runner_core.node_factory import chat_engine

            engine = chat_engine(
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
            engine = dsl.loads(
                source,
                workflow_id=request.revision_id or request.app_id,
                root_node_id=request.root_node_id or None,
                start_inputs=inputs,
            )
    pool = engine.runtime_state.variable_pool
    from graphon.variables import SecretVariable

    for namespace, raw in (
        ("env", context.environment_variables_json),
        ("conversation", context.conversation_variables_json),
    ):
        values = json.loads(raw or b"{}")
        if not isinstance(values, dict):
            raise TypeError("expected variable object")
        for name, value in values.items():
            if (
                namespace == "env"
                and isinstance(value, str)
                and value.startswith("__DIFY_SECRET_HANDLE__:")
            ):
                pool.add(
                    (namespace, name),
                    SecretVariable(id=name, name=name, value=value),
                )
            else:
                pool.add((namespace, name), value)
    pool.add(("sys", "workflow_run_id"), request.run_id)
    if request.app_id:
        pool.add(("sys", "app_id"), request.app_id)
    pool.add(("sys", "workflow_id"), request.revision_id or request.app_id)
    if request.actor.user_id:
        pool.add(("sys", "user_id"), request.actor.user_id)
    if pool.get(("sys", "timestamp")) is None:
        pool.add(("sys", "timestamp"), int(time.time()))
    file_ref_factory = HostFileReferenceFactory(host_file_runtime)
    if request.files_json:
        raw_req_files = json.loads(request.files_json)
        if isinstance(raw_req_files, list) and raw_req_files:
            pool.add(
                ("sys", "files"), hydrate_runtime_value(raw_req_files, file_ref_factory)
            )
    if pool.get(("sys", "files")) is None:
        pool.add(("sys", "files"), [])
    if context.conversation_id:
        pool.add(("sys", "conversation_id"), context.conversation_id)
    sys_overrides = json.loads(context.system_variables_json or b"{}")
    if not isinstance(sys_overrides, dict):
        raise TypeError("expected system variable object")
    for name, value in sys_overrides.items():
        pool.add(
            ("sys", name),
            hydrate_runtime_value(value, file_ref_factory)
            if name == "files"
            else value,
        )
    if request.pause_before_start:
        from graphon.entities.pause_reason import SchedulingPause
        from graphon.runtime.ready_queue import StartTask

        (root,) = [
            node["id"] for node in graph["nodes"] if node["data"]["type"] == "start"
        ]
        state = engine.runtime_state
        state.graph_execution.start()
        state.graph_execution.pause(SchedulingPause(message="Scheduling handoff"))
        state.enqueue_ready_task(StartTask(frame_id=ROOT_FRAME_ID, node_id=root))
        emit("workflow_started")
        emit("workflow_paused", checkpoint=state.dumps().encode())
        return
    previous_steps = engine.runtime_state.node_run_steps if checkpoint else 0
    if caps.approvals:
        # Reentry completes the same node execution(s) already counted before the wait.
        previous_steps = max(0, previous_steps - len(caps.approvals))
    elif caps.approval is not None:
        previous_steps = max(0, previous_steps - 1)
    is_chatflow = (
        "answer" in kinds
        and not single_step
        and request.execution_mode not in SINGLE_CONTAINER_EXECUTION_MODES
    )
    mod_policy = json.loads(context.moderation_policy_json or b"{}")
    mod_buffer_enabled = isinstance(mod_policy, dict) and bool(
        mod_policy.get("enabled")
    )
    mod_buffer_size = (
        max(1, int(mod_policy.get("buffer_size") or 300))
        if isinstance(mod_policy, dict)
        else 300
    )
    effective_query = request.query
    if (
        is_chatflow
        and caps.moderate_input is not None
        and not checkpoint
        and not request.pause_before_start
    ):
        mod = caps.moderate_input(
            rt.ModerateRequest(
                text=effective_query,
                inputs_json=json.dumps(inputs, ensure_ascii=False).encode(),
            )
        )
        if mod.blocked:
            if mod.replacement:
                emit("workflow_started", previous_steps=previous_steps)
                emit(
                    "app_event",
                    event_pb=ApplicationEvent(
                        event_type=WorkflowEventName.MESSAGE,
                        message=MessageEvent(
                            id=context.message_id,
                            answer=mod.replacement,
                        ),
                    ),
                )
                if (
                    caps.save_chat_message is not None
                    and context.conversation_id
                    and context.message_id
                ):
                    caps.save_chat_message(
                        rt.SaveChatMessageRequest(
                            conversation_id=context.conversation_id,
                            message=rt.ChatMessage(
                                message_id=context.message_id,
                                query=effective_query,
                                answer=mod.replacement,
                                metadata_json=b"{}",
                            ),
                        )
                    )
                emit("workflow_finished", outputs={"answer": mod.replacement})
                return
            emit(
                "workflow_failed",
                error=mod.replacement or mod.reason or "Input blocked by moderation",
            )
            return
        if mod.reason == "overridden":
            replacement_payload: object = None
            if mod.replacement and mod.replacement.startswith("{"):
                try:
                    replacement_payload = json.loads(mod.replacement)
                except ValueError:
                    replacement_payload = None
            if isinstance(replacement_payload, dict) and "query" in replacement_payload:
                effective_query = str(replacement_payload.get("query") or "")
                new_inputs = replacement_payload.get("inputs")
                if isinstance(new_inputs, dict):
                    start_nodes = [
                        n["id"] for n in graph["nodes"] if n["data"]["type"] == "start"
                    ]
                    owner_nid = start_nodes[0] if start_nodes else ""
                    if owner_nid:
                        for k, v in new_inputs.items():
                            pool.add((owner_nid, k), v)
            else:
                effective_query = mod.replacement
            pool.add(("sys", "query"), effective_query)

    retriever_resources: list[dict[str, object]] = []
    seen_retrieval_nodes: set[str] = set()
    assistant_files: list[dict[str, object]] = []

    def _usage_payload() -> dict[str, object] | None:
        u = engine.runtime_state.llm_usage
        if u.total_tokens <= 0:
            return None
        return {
            "prompt_tokens": u.prompt_tokens,
            "prompt_unit_price": str(u.prompt_unit_price),
            "prompt_price_unit": str(u.prompt_price_unit),
            "prompt_price": str(u.prompt_price),
            "completion_tokens": u.completion_tokens,
            "completion_unit_price": str(u.completion_unit_price),
            "completion_price_unit": str(u.completion_price_unit),
            "completion_price": str(u.completion_price),
            "total_tokens": u.total_tokens,
            "total_price": str(u.total_price),
            "currency": u.currency,
            "latency": u.latency,
        }

    def _chat_metadata() -> dict[str, object]:
        meta: dict[str, object] = {}
        if is_chatflow:
            if usage := _usage_payload():
                meta["usage"] = usage
            if retriever_resources:
                meta["retriever_resources"] = list(retriever_resources)
        return meta

    pending_mod_chunks: list[str] = []
    pending_mod_selector: list[str] = []
    mod_direct_halted = False
    emitted_any_answer = bool(previous_answer)

    def _flush_pending_mod_chunks(*, force: bool = False) -> None:
        nonlocal mod_direct_halted, emitted_any_answer
        if mod_direct_halted or not pending_mod_chunks:
            return
        buffered = "".join(pending_mod_chunks)
        if not force and len(buffered) < mod_buffer_size:
            return
        pending_mod_chunks.clear()
        if caps.moderate_output is not None:
            out_mod = caps.moderate_output(rt.ModerateRequest(text=buffered))
            if out_mod.blocked:
                mod_direct_halted = True
                replacement_text = out_mod.replacement or ""
                answer_parts[:] = [replacement_text]
                if emitted_any_answer:
                    emit(
                        "app_event",
                        event_pb=ApplicationEvent(
                            event_type=WorkflowEventName.MESSAGE_REPLACE,
                            message_replace=MessageEvent(
                                id=context.message_id,
                                answer=replacement_text,
                                reason="output_moderation",
                            ),
                        ),
                    )
                else:
                    emitted_any_answer = True
                    emit(
                        "app_event",
                        event_pb=ApplicationEvent(
                            event_type=WorkflowEventName.MESSAGE,
                            message=MessageEvent(
                                id=context.message_id,
                                answer=replacement_text,
                            ),
                        ),
                    )
                return
            if out_mod.reason == "overridden":
                buffered = out_mod.replacement or ""
        if buffered:
            answer_parts.append(buffered)
            emitted_any_answer = True
            emit(
                "app_event",
                event_pb=ApplicationEvent(
                    event_type=WorkflowEventName.MESSAGE,
                    message=MessageEvent(
                        id=context.message_id,
                        answer=buffered,
                        from_variable_selector=list(pending_mod_selector),
                    ),
                ),
            )

    def _finalize_chat_answer() -> str:
        if mod_buffer_enabled:
            _flush_pending_mod_chunks(force=True)
        final_answer = "".join(answer_parts)
        if (
            not mod_buffer_enabled
            and is_chatflow
            and caps.moderate_output is not None
            and final_answer
        ):
            out_mod = caps.moderate_output(rt.ModerateRequest(text=final_answer))
            if out_mod.blocked or out_mod.reason == "overridden":
                final_answer = out_mod.replacement
                emit(
                    "app_event",
                    event_pb=ApplicationEvent(
                        event_type=WorkflowEventName.MESSAGE_REPLACE,
                        message_replace=MessageEvent(
                            id=context.message_id,
                            answer=final_answer,
                        ),
                    ),
                )
        if (
            is_chatflow
            and caps.save_chat_message is not None
            and context.conversation_id
            and context.message_id
        ):
            save_meta = _chat_metadata()
            if assistant_files:
                save_meta["__assistant_files__"] = list(assistant_files)
            meta_bytes = json.dumps(
                save_meta, ensure_ascii=False, allow_nan=False
            ).encode()
            caps.save_chat_message(
                rt.SaveChatMessageRequest(
                    conversation_id=context.conversation_id,
                    message=rt.ChatMessage(
                        message_id=context.message_id,
                        query=effective_query,
                        answer=final_answer,
                        metadata_json=meta_bytes,
                    ),
                )
            )
        return final_answer

    # The client already restored this prefix from history. Only emit new chunks.
    answer_parts: list[str] = [previous_answer]
    response_filter = ResponseStreamFilter()
    if response_stream_filter_state:
        response_filter.loads(response_stream_filter_state)
    elif checkpoint and is_chatflow:
        response_filter = ResponseStreamFilter.for_legacy_resume()
    raw_stream = engine.run()
    event_stream = (
        filter_engine_events(
            raw_stream,
            context=EngineEventFilterContext.from_engine(engine),
            filters=[response_filter],
        )
        if is_chatflow
        else raw_stream
    )
    paused_node = None
    external_wait = False
    paused_node_ids: list[str] = []
    draft_outputs_by_node: dict[str, dict[str, object]] = {}
    is_draft_run = (
        single_step
        or request.execution_mode == RuntimeExecutionMode.DRAFT
        or request.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES
    )
    converter = WorkflowRuntimeTypeConverter()

    def _save_draft_outputs() -> None:
        if is_draft_run and caps.save_draft_vars is not None and draft_outputs_by_node:
            caps.save_draft_vars(
                rt.SaveDraftVarsRequest(
                    variables=rt.DraftVariables(
                        variables_json_by_node={
                            nid: json.dumps(
                                vals, ensure_ascii=False, allow_nan=False
                            ).encode()
                            for nid, vals in draft_outputs_by_node.items()
                        }
                    )
                )
            )

    try:
        for event in event_stream:
            if isinstance(event, GraphRunStartedEvent):
                emit("workflow_started", previous_steps=previous_steps)
            elif isinstance(event, NodeRunRetrieverResourceEvent):
                seen_retrieval_nodes.add(event.node_id)
                raw_res = converter.to_json_encodable(list(event.retriever_resources))
                retriever_resources.extend(
                    _extract_retriever_resources(raw_res, len(retriever_resources))
                )
            elif isinstance(event, GraphRunPausedEvent) and (
                request.allow_pause
                or bool(checkpoint)
                or request.actor.invoke_from == "preview"
            ):
                from graphon.entities.pause_reason import ExternalWait

                reasons = engine.runtime_state.graph_execution.pause_reasons
                if reasons and all(
                    isinstance(reason, ExternalWait) for reason in reasons
                ):
                    external_wait = True
                    continue
                hi_ids = {
                    n["id"]
                    for n in graph["nodes"]
                    if n["data"]["type"] == BuiltinNodeTypes.HUMAN_INPUT
                }
                deferred = engine.runtime_state.take_deferred_ready_tasks()
                for task in deferred:
                    engine.runtime_state.defer_ready_task(task)
                candidate_ids = [t.node_id for t in deferred if t.node_id in hi_ids]
                if not candidate_ids:
                    for frame in engine.runtime_state.container_frames():
                        for ftask in getattr(frame, "deferred_tasks", ()) or ():
                            fnid = getattr(ftask, "node_id", "")
                            if fnid in hi_ids:
                                candidate_ids.append(fnid)
                    if not candidate_ids:
                        for (
                            (_, nid),
                            exec_state,
                        ) in (
                            engine.runtime_state.graph_execution.node_executions.items()
                        ):
                            if nid in hi_ids and not getattr(
                                exec_state, "completed", False
                            ):
                                candidate_ids.append(nid)
                deduped = list(dict.fromkeys(candidate_ids))
                if deduped:
                    paused_node_ids = deduped
                    paused_node = deduped[0]
                elif len(hi_ids) == 1:
                    only_hi = next(iter(hi_ids))
                    paused_node_ids = [only_hi]
                    paused_node = only_hi
            elif (
                isinstance(event, NodeRunVariableUpdatedEvent)
                and is_chatflow
                and caps.update_conv_var is not None
                and context.conversation_id
                and len(event.variable.selector) >= 2
                and event.variable.selector[0] == "conversation"
            ):
                caps.update_conv_var(
                    rt.UpdateConvVarRequest(
                        conversation_id=context.conversation_id,
                        variable_id=event.variable.name,
                        value_json=json.dumps(
                            event.variable.value, ensure_ascii=False, allow_nan=False
                        ).encode(),
                    )
                )
            elif isinstance(event, NodeRunStreamChunkEvent) and is_chatflow:
                if event.chunk and not mod_direct_halted:
                    if mod_buffer_enabled:
                        pending_mod_selector[:] = list(event.selector)
                        pending_mod_chunks.append(event.chunk)
                        _flush_pending_mod_chunks(force=False)
                    else:
                        answer_parts.append(event.chunk)
                        emitted_any_answer = True
                        emit(
                            "app_event",
                            event_pb=ApplicationEvent(
                                event_type=WorkflowEventName.MESSAGE,
                                message=MessageEvent(
                                    id=context.message_id,
                                    answer=event.chunk,
                                    from_variable_selector=list(event.selector),
                                ),
                            ),
                        )
            elif isinstance(event, GraphRunSucceededEvent):
                _save_draft_outputs()
                _finalize_chat_answer()
                encoded_outputs = converter.to_json_encodable(event.outputs or {})
                if single_step:
                    encoded_outputs = draft_outputs_by_node.get(
                        request.target_node_id, {}
                    )
                finish_kwargs: dict[str, object] = {
                    "outputs": encoded_outputs,
                    "total_steps": engine.runtime_state.node_run_steps,
                }
                if usage := _usage_payload():
                    finish_kwargs["usage"] = usage
                if chat_meta := _chat_metadata():
                    finish_kwargs["chat_metadata"] = chat_meta
                emit("workflow_finished", **finish_kwargs)
                return
            elif isinstance(event, GraphRunPartialSucceededEvent):
                _save_draft_outputs()
                _finalize_chat_answer()
                encoded_outputs = converter.to_json_encodable(event.outputs or {})
                finish_kwargs = {
                    "outputs": encoded_outputs,
                    "status": "PARTIAL_SUCCEEDED",
                    "exceptions_count": event.exceptions_count,
                    "total_steps": engine.runtime_state.node_run_steps,
                }
                if usage := _usage_payload():
                    finish_kwargs["usage"] = usage
                if chat_meta := _chat_metadata():
                    finish_kwargs["chat_metadata"] = chat_meta
                emit("workflow_finished", **finish_kwargs)
                return
            elif isinstance(event, GraphRunFailedEvent):
                _save_draft_outputs()
                emit(
                    "workflow_failed",
                    error=event.error or "graph execution failed",
                    exceptions_count=event.exceptions_count,
                    total_steps=engine.runtime_state.node_run_steps,
                )
                return
            elif (
                app_event := graphon_event_to_application_event(
                    event, stream_text=stream_text, root_frame_id=ROOT_FRAME_ID
                )
            ) is not None:
                if (
                    isinstance(event, NodeRunSucceededEvent)
                    and event.node_type
                    in {
                        BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL,
                        KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
                    }
                    and event.node_id not in seen_retrieval_nodes
                    and event.node_run_result.outputs
                ):
                    seen_retrieval_nodes.add(event.node_id)
                    encoded_kr = converter.to_json_encodable(
                        event.node_run_result.outputs
                    )
                    if isinstance(encoded_kr, dict):
                        retriever_resources.extend(
                            _extract_retriever_resources(
                                encoded_kr.get("result"), len(retriever_resources)
                            )
                        )
                if (
                    is_chatflow
                    and isinstance(event, NodeRunSucceededEvent)
                    and event.node_type == BuiltinNodeTypes.ANSWER
                    and event.node_run_result.outputs
                ):
                    raw_ans_files = event.node_run_result.outputs.get("files")
                    ans_files = (
                        raw_ans_files.value
                        if hasattr(raw_ans_files, "value")
                        else raw_ans_files
                    )
                    if isinstance(ans_files, (list, tuple)):
                        for f in ans_files:
                            if not isinstance(f, File):
                                continue
                            f_url = f.generate_url() or f.remote_url or ""
                            f_type = (
                                f.type.value
                                if hasattr(f.type, "value")
                                else str(f.type)
                            )
                            f_tm = (
                                f.transfer_method.value
                                if hasattr(f.transfer_method, "value")
                                else str(f.transfer_method)
                            )
                            msg_fid = (
                                f.id
                                or f.related_id
                                or f"file-{len(assistant_files) + 1}"
                            )
                            assistant_files.append(
                                {
                                    "id": msg_fid,
                                    "type": f_type,
                                    "transfer_method": f_tm,
                                    "related_id": f.related_id,
                                    "remote_url": f.remote_url,
                                    "url": f_url,
                                }
                            )
                            emit(
                                "app_event",
                                event_pb=ApplicationEvent(
                                    event_type=WorkflowEventName.MESSAGE_FILE,
                                    message_file=MessageFile(
                                        id=msg_fid,
                                        type=f_type,
                                        belongs_to="assistant",
                                        url=f_url,
                                    ),
                                ),
                            )
                if (
                    is_draft_run
                    and isinstance(event, NodeRunSucceededEvent)
                    and event.node_run_result.outputs
                ):
                    encoded_node_out = converter.to_json_encodable(
                        event.node_run_result.outputs
                    )
                    if isinstance(encoded_node_out, dict):
                        draft_outputs_by_node[event.node_id] = encoded_node_out
                emit("app_event", event_pb=app_event)
    finally:
        if event_stream is not raw_stream and hasattr(event_stream, "close"):
            event_stream.close()
        raw_stream.close()
    if external_wait and request.actor.invoke_from == "preview":
        # Standalone A2A previews are completed by the invocation wake handler, without a run checkpoint.
        emit(
            "workflow_finished",
            outputs={
                "external_wait": True,
                "invocation_id": reasons[0].wait_id,
                "frame_id": reasons[0].frame_id,
            },
            total_steps=engine.runtime_state.node_run_steps,
        )
        return
    if paused_node or external_wait:
        if is_chatflow and mod_buffer_enabled:
            _flush_pending_mod_chunks(force=True)
        # Graphon releases its snapshot lock only after the engine iterator drains.
        emit(
            "workflow_paused",
            node_id=paused_node or "",
            paused_node_ids=paused_node_ids,
            checkpoint=engine.runtime_state.dumps().encode(),
            response_stream_filter_state=response_filter.dumps() if is_chatflow else "",
        )
        return
    emit("workflow_failed", error="graph execution failed")
