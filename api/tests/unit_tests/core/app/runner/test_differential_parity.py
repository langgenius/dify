"""Differential parity tests running identical workflow DSL and inputs through
EmbeddedApplication and GrpcApplication (standalone Go runner + RuntimeHost).

Every fixture uses controlled dependencies on a shared SQLite schema, normalizes
generated IDs and timestamps, and compares:
- blocking and streaming outputs
- public event kinds, ordering, and streamed text chunks
- persisted WorkflowRun state, outputs, error presence, total_steps, and usage
- persisted WorkflowNodeExecutionModel rows (ordered by index)
- pause/resume (Human Input v2 submit and timeout), failure, cancellation,
  reconnect/replay, and rollback behavior

Intentional differences between EmbeddedApplication and GrpcApplication are
explicitly catalogued in ``INTENTIONAL_DIFFERENCES`` and mirrored in
``dify-runner/README.md``.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import threading
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import cast
from uuid import uuid4

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from flask import Flask
from pydantic import JsonValue
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from adapters.app_runner.grpc_client import GrpcApplication
from adapters.app_runner.local_router import LocalRouter
from adapters.app_runner.local_scheduler import LocalScheduler
from adapters.app_runner.remote_application import get_run_status
from app_runtime_server import build_search, build_tool_stream
from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.features.rate_limiting import RateLimit
from core.helper import encrypter
from core.helper.code_executor.code_executor import CodeExecutionError, CodeExecutor
from core.helper.ssrf_proxy import graphon_ssrf_proxy
from core.human_input_v2.shared.values import TenantId
from core.workflow.human_input_policy import HumanInputSurface
from enums.creator import CreatorUserRole
from extensions.application_services.app_runtime import build_runtime_server
from extensions.ext_storage import storage
from graphon.enums import WorkflowExecutionStatus
from graphon.http.response import HttpResponse
from graphon.nodes.code.entities import CodeLanguage
from libs.datetime_utils import naive_utc_now
from models.dataset import AppDatasetJoin
from models.enums import EndUserType
from models.human_input_v2 import HumanInputForm
from models.model import App, AppMode, EndUser
from models.model import Message as StoredMessage
from models.tools import WorkflowToolProvider
from models.workflow import (
    Workflow,
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from repositories.sqlalchemy_api_workflow_run_repository import DifyAPISQLAlchemyWorkflowRunRepository
from repositories.workflow.runtime_pins import pin_workflow_tools
from services import app_task_service
from services.app_generate_service import AppGenerateService
from services.app_runtime import (
    ChatModel,
    CodeLanguageName,
    CountTokensFn,
    ExecuteCode,
    HttpProxy,
    HttpProxyRequestData,
    HttpProxyResponseData,
    ListMetadataFieldsFn,
    LoadAttachmentsFn,
    Message,
    MetadataFieldData,
    ModelChunkData,
    ModerateInputFn,
    ModerateOutputFn,
    ModerateResult,
    OnNewConversationFn,
    OnRunFinishedFn,
    ReadRemoteUrlFn,
    RenderTemplate,
    RetrieveKnowledge,
    RetrieveKnowledgeV2Fn,
    Run,
    StoredFileData,
    StreamAgentNodeFn,
    StreamModel,
    StreamTool,
    TextTool,
    ToolOutputEvent,
    WriteToolFileFn,
)
from services.app_runtime.events import blocking_response, stream_response
from services.human_input_v2.form_service import handle_form_timeouts
from services.human_input_v2.submission_service import HumanInputSubmissionService, ServiceAPIFormActor
from services.knowledge.entities.retrieval import Source, SourceMetadata
from services.workflow_event_snapshot_service import build_workflow_event_stream
from services.workflow_pause_service import load_workflow_pause_snapshot
from tests.helpers import resume_reference as execution
from tests.helpers.pause_context import PauseStateLayerConfig
from tests.helpers.unit.model_factories import make_dataset, make_upload_file
from tests.helpers.workflow_generator import WorkflowAppGenerator
from tests.helpers.workflow_reference import EmbeddedApplication
from tests.helpers.workflow_run_agg import WorkflowRunAgg
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import (
    RecordingKnowledgeRetriever,
    make_knowledge_retriever,
)

# Intentional differences between EmbeddedApplication and GrpcApplication (standalone).
# Every divergence tolerated by the normalizer must be listed and explained here.
INTENTIONAL_DIFFERENCES: dict[str, str] = {
    "task_id_scheme": (
        "Embedded allocates random UUID4 task IDs; standalone derives deterministic UUID5 task IDs "
        "from (run_id, generation, attempt_id) so callbacks stay isolated from Celery."
    ),
    "node_event_detail": (
        "Embedded populates full NodeEvent detail payloads and persists node inputs/outputs; "
        "standalone emits lightweight NodeEvent (id, node_id, node_type, status) and persists "
        "terminal node metadata (index, node_id, node_type, title, status, parent links) only."
    ),
    "usage_accounting": (
        "Standalone usage settlement is pending (total_tokens remains 0 and omitted on wire responses); "
        "embedded reports 0 for non-LLM runs and HostChat-delegated runs."
    ),
    "failure_error_sanitization": (
        "Standalone sanitizes Python worker exception details to avoid leaking user inputs or env values; "
        "both backends match on FAILED state/status and non-empty error."
    ),
    "knowledge_retrieval_metadata": (
        "Standalone projects bounded public text and citation fields and omits custom doc_metadata/attachments."
    ),
    "human_input_pause_events": (
        "Embedded emits human_input_required before workflow_paused, resumes via Celery in a new segment (seq=1), "
        "and counts the paused+resumed Human Input node twice in WorkflowRun.total_steps (4 vs 3 distinct node rows); "
        "standalone keeps delivery tokens out of runner events/checkpoints, continues monotonic seq on ResumeRun, "
        "and counts each terminal node execution once (matching persisted node row count)."
    ),
    "workflow_tool_event_scope": (
        "Both keep public streams scoped to outer nodes (suppressing child text_chunk) while persisting "
        "root and child node executions with matching start-index ordering and parent/source links."
    ),
    "text_chunk_scope": (
        "Embedded emits text_chunk for End-projected string outputs across all node types (with node_id=''); "
        "standalone emits text_chunk only for root LLM streams (with node_id set). On LLM fixtures both "
        "backends match on exact streamed text per from_variable_selector."
    ),
    "failed_blocking_outputs": (
        "On failed blocking invocations, embedded returns outputs={} while standalone omits outputs_json (None)."
    ),
}

_KEY = secrets.token_hex(32)


@dataclass(frozen=True)
class _Ids:
    tenant: str
    app: str
    user: str
    rev: str

    @classmethod
    def fresh(cls) -> _Ids:
        return cls(str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4()))


@dataclass(frozen=True)
class NormalizedBlocking:
    state: app.RunState.ValueType
    status: str
    workflow_id: str
    outputs: object
    has_error: bool
    total_tokens: int


@dataclass(frozen=True)
class NormalizedStream:
    lifecycle: tuple[tuple[object, ...], ...]
    streamed_text: dict[tuple[str, ...], str]
    terminal_status: str
    terminal_outputs: object
    terminal_has_error: bool


@dataclass(frozen=True)
class NormalizedNodeRow:
    index: int
    node_id: str
    node_type: str
    status: str
    triggered_from: str
    workflow_id: str
    has_parent: bool


@dataclass(frozen=True)
class NormalizedPersistedRun:
    status: WorkflowExecutionStatus
    outputs: object
    has_error: bool
    total_steps: int
    total_tokens: int
    nodes: tuple[NormalizedNodeRow, ...]


def _normalize_blocking(result: app.InvokeResponse) -> NormalizedBlocking:
    rendered = blocking_response(result)
    assert rendered["workflow_run_id"] == result.run_id
    assert rendered["task_id"] == result.task_id
    assert result.task_id
    outputs = json.loads(result.outputs_json) if result.outputs_json else None
    return NormalizedBlocking(
        state=result.state,
        status=result.status,
        workflow_id=result.workflow_id,
        outputs=outputs,
        has_error=bool(result.error),
        total_tokens=result.total_tokens if result.HasField("total_tokens") else 0,
    )


def _normalize_events(events: list[app.ApplicationEvent], *, expected_run_id: str) -> NormalizedStream:
    assert events, "expected at least one application event"
    # Host-only presentation events carry no runner replay cursor.
    cursors = [event.seq for event in events if event.seq or not event.HasField("human_input_required")]
    assert cursors == list(range(1, len(cursors) + 1))
    task_ids = {event.task_id for event in events if event.task_id}
    assert len(task_ids) == 1
    lifecycle: list[tuple[object, ...]] = []
    streamed_text: dict[tuple[str, ...], str] = {}
    terminal_status = ""
    terminal_outputs: object = None
    terminal_has_error = False

    for event in events:
        assert event.run_id == expected_run_id
        assert event.timestamp_ms > 0
        rendered = stream_response(event, chat=False)
        assert isinstance(rendered, dict)
        kind = event.WhichOneof("event")
        if kind == "workflow_started":
            ws = event.workflow_started
            lifecycle.append(("workflow_started", ws.workflow_id, ws.reason))
        elif kind == "node_started":
            ns = event.node_started
            lifecycle.append(("node_started", ns.node_id, ns.node_type))
        elif kind == "node_finished":
            nf = event.node_finished
            lifecycle.append(("node_finished", nf.node_id, nf.node_type, nf.status))
        elif kind == "text_chunk":
            tc = event.text_chunk
            key = tuple(tc.from_variable_selector)
            streamed_text[key] = streamed_text.get(key, "") + tc.text
        elif kind == "workflow_finished":
            wf = event.workflow_finished
            outputs = json.loads(wf.outputs_json) if wf.outputs_json else None
            terminal_status = wf.status
            terminal_outputs = outputs
            terminal_has_error = bool(wf.error)
            lifecycle.append(("workflow_finished", wf.workflow_id, wf.status, bool(wf.error)))
        elif kind == "workflow_paused":
            wp = event.workflow_paused
            lifecycle.append(("workflow_paused", tuple(wp.paused_nodes), wp.status))
        else:
            lifecycle.append((kind,))

    return NormalizedStream(
        lifecycle=tuple(lifecycle),
        streamed_text=streamed_text,
        terminal_status=terminal_status,
        terminal_outputs=terminal_outputs,
        terminal_has_error=terminal_has_error,
    )


def _normalize_persisted_run(sessions: sessionmaker[Session], run_id: str) -> NormalizedPersistedRun:
    with sessions() as db:
        run = db.get_one(WorkflowRun, run_id)
        if run.finished_at is not None:
            assert run.finished_at >= run.created_at
            assert (run.elapsed_time or 0.0) >= 0.0
        app_log = db.scalar(select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == run_id))
        assert app_log is not None, f"Expected WorkflowAppLog for run {run_id}"
        assert app_log.created_from == WorkflowAppLogCreatedFrom.SERVICE_API
        rows = db.scalars(
            select(WorkflowNodeExecutionModel)
            .where(WorkflowNodeExecutionModel.workflow_run_id == run_id)
            .order_by(WorkflowNodeExecutionModel.index)
        ).all()
        outputs = json.loads(run.outputs) if run.outputs else None
        return NormalizedPersistedRun(
            status=run.status,
            outputs=outputs,
            has_error=bool(run.error),
            total_steps=run.total_steps or 0,
            total_tokens=run.total_tokens or 0,
            nodes=tuple(
                NormalizedNodeRow(
                    index=row.index,
                    node_id=row.node_id,
                    node_type=row.node_type,
                    status=row.status.value,
                    triggered_from=row.triggered_from.value,
                    workflow_id=row.workflow_id,
                    has_parent=bool(row.triggered_from_node_execution_id),
                )
                for row in rows
            ),
        )


pytestmark = pytest.mark.usefixtures("runner_redis")


def _seed_graph(sessions: sessionmaker[Session], ids: _Ids, graph: Mapping[str, object]) -> None:
    with sessions.begin() as db:
        db.add_all(
            [
                App(
                    id=ids.app,
                    tenant_id=ids.tenant,
                    name="DiffParity",
                    mode=AppMode.WORKFLOW,
                    enable_api=True,
                    enable_site=False,
                    workflow_id=ids.rev,
                ),
                Workflow(
                    id=ids.rev,
                    tenant_id=ids.tenant,
                    app_id=ids.app,
                    type=WorkflowType.WORKFLOW,
                    version="1",
                    graph=json.dumps(graph),
                    _features="{}",
                    created_by=str(uuid4()),
                ),
                EndUser(
                    id=ids.user,
                    tenant_id=ids.tenant,
                    app_id=ids.app,
                    type=EndUserType.SERVICE_API,
                    session_id="diff-parity",
                ),
            ]
        )


def _embedded(
    sessions: sessionmaker[Session],
    ids: _Ids,
    run_id: str,
    inputs: Mapping[str, object],
    *,
    retriever: RecordingKnowledgeRetriever | None = None,
) -> EmbeddedApplication:
    with sessions() as db:
        workflow = db.get_one(Workflow, ids.rev)
        return EmbeddedApplication(
            generator=WorkflowAppGenerator(
                execution_driver=WorkflowRunAgg.run,
                knowledge_retrieval=retriever or make_knowledge_retriever(),
                repository_session_factory=sessions,
                trace_scope_factory=lambda **_kwargs: None,
            ),
            app=db.get_one(App, ids.app),
            workflow=workflow,
            user=db.get_one(EndUser, ids.user),
            pause=PauseStateLayerConfig(session_factory=sessions, state_owner_user_id=workflow.created_by),
            args={"inputs": dict(inputs)},
            run_id=run_id,
            root_node_id=None,
            call_depth=0,
        )


def _default_chat(_run: Run, _model: ChatModel, messages: list[Message]) -> Iterator[str]:
    yield "Hello "
    assert isinstance(messages[0].content, str)
    yield messages[0].content


@contextmanager
def _standalone_runner(
    sessions: sessionmaker[Session],
    *,
    stream_model: StreamModel = _default_chat,
    stream_tool: StreamTool | None = None,
    retrieve: RetrieveKnowledge | None = None,
    execute_code: ExecuteCode | None = None,
    render_template: RenderTemplate | None = None,
    http_proxy: HttpProxy | None = None,
    count_tokens: CountTokensFn | None = None,
    moderate_input: ModerateInputFn | None = None,
    moderate_output: ModerateOutputFn | None = None,
    list_metadata_fields: ListMetadataFieldsFn | None = None,
    load_attachments: LoadAttachmentsFn | None = None,
    write_tool_file: WriteToolFileFn | None = None,
    read_remote_url: ReadRemoteUrlFn | None = None,
    query_annotation_reply: Callable[[Session, str, str, StoredMessage, str, str, str], dict[str, JsonValue] | None]
    | None = None,
    on_new_conversation: OnNewConversationFn | None = None,
    on_run_finished: OnRunFinishedFn | None = None,
    retrieve_v2: RetrieveKnowledgeV2Fn | None = None,
    stream_agent_node: StreamAgentNodeFn | None = None,
    monkeypatch: pytest.MonkeyPatch | None = None,
    delegate_embedded_model: bool = False,
) -> Generator[tuple[GrpcApplication, str, int]]:
    runner_dir = Path(__file__).resolve().parents[6] / "dify-runner"
    server = build_runtime_server(
        sessions,
        _KEY,
        stream_model,
        stream_tool,
        retrieve,
        execute_code=execute_code,
        render_template=render_template,
        http_proxy=http_proxy,
        count_tokens=count_tokens,
        moderate_input=moderate_input,
        moderate_output=moderate_output,
        list_metadata_fields=list_metadata_fields,
        load_attachments=load_attachments,
        write_tool_file=write_tool_file,
        read_remote_url=read_remote_url,
        query_annotation_reply=query_annotation_reply,
        on_new_conversation=on_new_conversation,
        on_run_finished=on_run_finished,
        retrieve_v2=retrieve_v2,
        stream_agent_node=stream_agent_node,
    )
    host_port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()
    process = subprocess.Popen(
        [
            os.environ["DIFY_RUNNER_TEST_BINARY"],
            "-port",
            "0",
            "-runner-id",
            "diff-runner",
            f"-shared-state={str(bool(os.getenv('DIFY_RUNNER_TEST_REDIS_SOCKET'))).lower()}",
            "-runtime-port",
            str(host_port),
        ],
        cwd=runner_dir,
        env={**os.environ, "INNER_API_KEY": _KEY},
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stderr is not None
        ready = process.stderr.readline()
        assert "local runner listening on" in ready, ready
        addr = ready.split()[-1]
        if monkeypatch is not None:
            monkeypatch.setattr(dify_config, "INNER_API_KEY", _KEY)
            monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", addr)
            monkeypatch.setattr(dify_config, "APP_RUNNER_RESUME_ENDPOINT", addr)
            if delegate_embedded_model:
                monkeypatch.setattr("tests.helpers.local_runtime.model_provider", stream_model)
        with grpc.insecure_channel(addr) as channel:
            yield GrpcApplication(channel, key=_KEY, timeout=15), addr, host_port
    finally:
        process.terminate()
        process.wait(timeout=10)
        server.stop(0).wait()


def _assert_blocking_and_streaming_parity(
    sessions: sessionmaker[Session],
    ids: _Ids,
    remote: GrpcApplication,
    inputs: Mapping[str, object],
    *,
    retriever: RecordingKnowledgeRetriever | None = None,
    normalize_outputs: Callable[[object], object] = lambda value: value,
    compare_persisted_nodes: bool = True,
    expect_llm_text_chunks: bool = False,
) -> None:
    """Run the same inputs through EmbeddedApplication and GrpcApplication in blocking and streaming modes."""
    # Blocking parity
    emb_block_id, rem_block_id = str(uuid4()), str(uuid4())
    emb_block = _embedded(sessions, ids, emb_block_id, inputs, retriever=retriever)
    rem_block_req = _embedded(sessions, ids, rem_block_id, inputs, retriever=retriever).request()

    emb_res = _normalize_blocking(emb_block.invoke(emb_block.request()))
    rem_res = _normalize_blocking(remote.invoke(rem_block_req))
    assert (emb_res.state, emb_res.status, emb_res.workflow_id, emb_res.has_error) == (
        rem_res.state,
        rem_res.status,
        rem_res.workflow_id,
        rem_res.has_error,
    )
    assert normalize_outputs(emb_res.outputs) == normalize_outputs(rem_res.outputs)
    assert emb_res.total_tokens == rem_res.total_tokens

    emb_db_block = _normalize_persisted_run(sessions, emb_block_id)
    rem_db_block = _normalize_persisted_run(sessions, rem_block_id)
    assert (emb_db_block.status, emb_db_block.has_error, emb_db_block.total_steps, emb_db_block.total_tokens) == (
        rem_db_block.status,
        rem_db_block.has_error,
        rem_db_block.total_steps,
        rem_db_block.total_tokens,
    )
    assert normalize_outputs(emb_db_block.outputs) == normalize_outputs(rem_db_block.outputs)
    if compare_persisted_nodes:
        assert emb_db_block.nodes == rem_db_block.nodes

    # Streaming parity
    emb_stream_id, rem_stream_id = str(uuid4()), str(uuid4())
    emb_stream = _embedded(sessions, ids, emb_stream_id, inputs, retriever=retriever)
    rem_stream_req = _embedded(sessions, ids, rem_stream_id, inputs, retriever=retriever).request()

    emb_events = list(emb_stream.invoke_stream(emb_stream.request()))
    rem_events = list(remote.invoke_stream(rem_stream_req))

    emb_norm = _normalize_events(emb_events, expected_run_id=emb_stream_id)
    rem_norm = _normalize_events(rem_events, expected_run_id=rem_stream_id)
    assert emb_norm.lifecycle == rem_norm.lifecycle
    if expect_llm_text_chunks:
        assert emb_norm.streamed_text == rem_norm.streamed_text
        assert emb_norm.streamed_text
    assert emb_norm.terminal_status == rem_norm.terminal_status
    assert emb_norm.terminal_has_error == rem_norm.terminal_has_error
    assert normalize_outputs(emb_norm.terminal_outputs) == normalize_outputs(rem_norm.terminal_outputs)

    # Reconnect / replay parity from seq=1 on both backends
    emb_replay = list(
        emb_stream.attach_event_stream(
            app.AttachStreamRequest(app_id=ids.app, run_id=emb_stream_id, after_seq=1, tenant_id=ids.tenant)
        )
    )
    rem_replay = list(
        remote.attach_event_stream(
            app.AttachStreamRequest(app_id=ids.app, run_id=rem_stream_id, after_seq=1, tenant_id=ids.tenant)
        )
    )
    assert [e.seq for e in emb_replay] == list(range(2, len(emb_events) + 1))
    assert [e.seq for e in rem_replay] == list(range(2, len(rem_events) + 1))
    assert [e.WhichOneof("event") for e in emb_replay if e.WhichOneof("event") != "text_chunk"] == [
        e.WhichOneof("event") for e in rem_replay if e.WhichOneof("event") != "text_chunk"
    ]

    # Run status parity
    emb_status = emb_stream.get_run_status(
        app.GetRunStatusRequest(app_id=ids.app, run_id=emb_stream_id, tenant_id=ids.tenant)
    )
    rem_status = remote.get_run_status(
        app.GetRunStatusRequest(app_id=ids.app, run_id=rem_stream_id, tenant_id=ids.tenant)
    )
    assert (emb_status.state, emb_status.status, emb_status.workflow_id) == (
        rem_status.state,
        rem_status.status,
        rem_status.workflow_id,
    )
    assert emb_status.last_seq == len(emb_events)
    assert rem_status.last_seq == len(rem_events)
    assert normalize_outputs(json.loads(emb_status.outputs_json)) == normalize_outputs(
        json.loads(rem_status.outputs_json)
    )


def _start_end_graph() -> dict[str, object]:
    return {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "name", "label": "Name", "required": True}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["s", "name"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "e"}],
    }


def _if_else_aggregator_graph() -> dict[str, object]:
    return {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {"type": "text-input", "variable": "flag", "label": "Flag", "required": True},
                        {"type": "text-input", "variable": "yes_val", "label": "Yes", "required": True},
                        {"type": "text-input", "variable": "no_val", "label": "No", "required": True},
                    ],
                },
            },
            {
                "id": "branch",
                "data": {
                    "type": "if-else",
                    "title": "Branch",
                    "cases": [
                        {
                            "case_id": "true",
                            "logical_operator": "and",
                            "conditions": [
                                {
                                    "id": "c1",
                                    "variable_selector": ["s", "flag"],
                                    "comparison_operator": "is",
                                    "value": "yes",
                                }
                            ],
                        }
                    ],
                },
            },
            {
                "id": "agg_yes",
                "data": {
                    "type": "variable-aggregator",
                    "title": "YesAgg",
                    "output_type": "string",
                    "variables": [["s", "yes_val"]],
                },
            },
            {
                "id": "agg_no",
                "data": {
                    "type": "variable-aggregator",
                    "title": "NoAgg",
                    "output_type": "string",
                    "variables": [["s", "no_val"]],
                },
            },
            {
                "id": "merge",
                "data": {
                    "type": "variable-aggregator",
                    "title": "Merge",
                    "output_type": "string",
                    "variables": [["agg_yes", "output"], ["agg_no", "output"]],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "picked", "value_selector": ["merge", "output"]}],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "branch"},
            {"source": "branch", "target": "agg_yes", "sourceHandle": "true"},
            {"source": "branch", "target": "agg_no", "sourceHandle": "false"},
            {"source": "agg_yes", "target": "merge"},
            {"source": "agg_no", "target": "merge"},
            {"source": "merge", "target": "e"},
        ],
    }


def _list_operator_graph() -> dict[str, object]:
    return {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [],
                },
            },
            {
                "id": "lo",
                "data": {
                    "type": "list-operator",
                    "title": "FilterList",
                    "variable": ["sys", "files"],
                    "filter_by": {"enabled": False, "conditions": []},
                    "order_by": {"enabled": False, "key": "", "value": "asc"},
                    "limit": {"enabled": True, "size": 5},
                    "extract_by": {"enabled": False, "serial": "1"},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "items", "value_selector": ["lo", "result"]},
                        {"variable": "first", "value_selector": ["lo", "first_record"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "lo"},
            {"source": "lo", "target": "e"},
        ],
    }


def _llm_chat_graph() -> dict[str, object]:
    return {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "name", "label": "Name", "required": True}],
                },
            },
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "Chat",
                    "model": {
                        "provider": "test",
                        "name": "demo",
                        "mode": "chat",
                        "completion_params": {"temperature": 0.2},
                    },
                    "prompt_template": [{"role": "user", "text": "{{#s.name#}}"}],
                    "context": {"enabled": False},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["m", "text"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "m"}, {"source": "m", "target": "e"}],
    }


def _builtin_time_tool_graph() -> dict[str, object]:
    return {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {"type": "text-input", "variable": "localtime", "label": "Time", "required": True},
                        {"type": "text-input", "variable": "zone", "label": "Zone", "required": True},
                    ],
                },
            },
            {
                "id": "m",
                "data": {
                    "type": "tool",
                    "title": "Time",
                    "provider_type": "builtin",
                    "provider_id": "time",
                    "provider_name": "time",
                    "tool_name": "localtime_to_timestamp",
                    "tool_label": "Timestamp",
                    "tool_configurations": {},
                    "tool_parameters": {
                        "localtime": {"type": "variable", "value": ["s", "localtime"]},
                        "timezone": {"type": "variable", "value": ["s", "zone"]},
                    },
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["m", "text"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "m"}, {"source": "m", "target": "e"}],
    }


def _human_input_graph() -> dict[str, object]:
    return {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "h",
                "data": {
                    "type": "human-input",
                    "version": "2",
                    "title": "Review",
                    "form_content": "Approve this?",
                    "recipients_spec": [{"type": "initiator"}],
                    "message_template": {"subject": "Review", "body": "Review {{#url#}}"},
                    "debug_mode": {"enabled": False, "channels": []},
                    "user_actions": [{"id": "approve", "title": "Approve"}],
                },
            },
            *[
                {
                    "id": end_id,
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": "answer", "value_selector": ["h", "__action_id"]}],
                    },
                }
                for end_id in ("yes", "timeout")
            ],
        ],
        "edges": [
            {"source": "s", "target": "h"},
            {"source": "h", "target": "yes", "sourceHandle": "approve"},
            {"source": "h", "target": "timeout", "sourceHandle": "__timeout"},
        ],
    }


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
@pytest.mark.parametrize(
    ("_name", "graph_factory", "inputs"),
    [
        ("start_end", _start_end_graph, {"name": "parity"}),
        ("if_else_true", _if_else_aggregator_graph, {"flag": "yes", "yes_val": "left", "no_val": "right"}),
        ("if_else_false", _if_else_aggregator_graph, {"flag": "no", "yes_val": "left", "no_val": "right"}),
        ("list_operator", _list_operator_graph, {}),
    ],
)
def test_differential_local_nodes(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    _name: str,
    graph_factory: Callable[[], dict[str, object]],
    inputs: dict[str, object],
) -> None:
    """Self-contained migrated nodes (start, end, if-else, variable-aggregator, list-operator) match across backends."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    ids = _Ids.fresh()
    _seed_graph(sqlite_session_factory, ids, graph_factory())
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (remote, _, _):
        _assert_blocking_and_streaming_parity(sqlite_session_factory, ids, remote, inputs)


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_llm_chat_streaming_and_usage(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Static text LLM node matches on outputs, streamed text_chunk events, persisted nodes, and usage."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    ids = _Ids.fresh()
    _seed_graph(sqlite_session_factory, ids, _llm_chat_graph())
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch, delegate_embedded_model=True) as (
        remote,
        _,
        _,
    ):
        _assert_blocking_and_streaming_parity(
            sqlite_session_factory, ids, remote, {"name": "dify"}, expect_llm_text_chunks=True
        )


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_builtin_text_tool(
    app: Flask, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reviewed builtin read-only text tool matches across EmbeddedApplication and GrpcApplication."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    ids = _Ids.fresh()
    _seed_graph(sqlite_session_factory, ids, _builtin_time_tool_graph())
    adapter = build_tool_stream(app, sqlite_session_factory)
    with _standalone_runner(sqlite_session_factory, stream_tool=adapter, monkeypatch=monkeypatch) as (remote, _, _):
        with app.app_context():
            _assert_blocking_and_streaming_parity(
                sqlite_session_factory,
                ids,
                remote,
                {"localtime": "1970-01-01 00:01:00", "zone": "UTC"},
            )


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_knowledge_retrieval(
    app: Flask, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Knowledge Retrieval v1 matches on public citation fields, events, and persisted nodes."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    ids = _Ids.fresh()
    dataset_id = str(uuid4())
    graph = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "query", "label": "Query", "required": True}],
                },
            },
            {
                "id": "k",
                "data": {
                    "type": "knowledge-retrieval",
                    "title": "Search",
                    "dataset_ids": [dataset_id],
                    "retrieval_mode": "multiple",
                    "query_variable_selector": ["s", "query"],
                    "multiple_retrieval_config": {"top_k": 3, "reranking_enable": False, "score_threshold": 0.4},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "hits", "value_selector": ["k", "result"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "k"}, {"source": "k", "target": "e"}],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with sqlite_session_factory.begin() as db:
        wf = db.get_one(Workflow, ids.rev)
        db.add_all(
            [
                AppDatasetJoin(app_id=ids.app, dataset_id=dataset_id),
                make_dataset(dataset_id=dataset_id, tenant_id=ids.tenant, provider="vendor", created_by=wf.created_by),
            ]
        )

    retriever = RecordingKnowledgeRetriever()
    retriever.result.sources.append(
        Source(
            title="Guide",
            content="Runner parity guide",
            summary="Summary",
            metadata=SourceMetadata(
                dataset_id=dataset_id,
                dataset_name="Docs",
                document_id="doc-1",
                document_name="Guide",
                segment_id="seg-1",
                score=0.9,
                data_source_type="upload_file",
                doc_metadata={"private": "hidden"},
            ),
        )
    )
    adapter = build_search(app, retriever)

    def _project_hits(raw: object) -> object:
        # Intentional difference (knowledge_retrieval_metadata): standalone omits custom doc_metadata.
        assert isinstance(raw, dict)
        hits = raw["hits"]
        assert isinstance(hits, list)
        return [
            {
                "content": hit["content"],
                "title": hit["title"],
                "dataset_id": hit["metadata"]["dataset_id"],
                "document_id": hit["metadata"]["document_id"],
                "segment_id": hit["metadata"]["segment_id"],
                "score": hit["metadata"]["score"],
            }
            for hit in hits
        ]

    with _standalone_runner(sqlite_session_factory, retrieve=adapter, monkeypatch=monkeypatch) as (remote, _, _):
        with app.app_context():
            _assert_blocking_and_streaming_parity(
                sqlite_session_factory,
                ids,
                remote,
                {"query": "parity"},
                retriever=retriever,
                normalize_outputs=_project_hits,
            )


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_workflow_tool_and_document_extractor(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pinned Workflow Tool with Document Extractor matches outputs, outer events, and persisted child nodes."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    ids = _Ids.fresh()
    child_app, child_rev = str(uuid4()), str(uuid4())
    doc_text = "parity document payload"
    monkeypatch.setattr(storage, "load_stream", lambda _key: iter([doc_text.encode()]))

    provider = WorkflowToolProvider(
        tenant_id=ids.tenant,
        app_id=child_app,
        user_id=str(uuid4()),
        name="doc_tool",
        label="DocTool",
        icon="{}",
        description="Extract doc",
        parameter_configuration=json.dumps([{"name": "doc", "form": "llm", "description": "Doc"}]),
        version="1",
    )
    provider_id = provider.id

    child_graph = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {
                            "type": "file",
                            "variable": "doc",
                            "label": "Doc",
                            "required": True,
                            "allowed_file_types": ["document"],
                            "allowed_file_extensions": [".txt"],
                            "allowed_file_upload_methods": ["local_file"],
                        }
                    ],
                },
            },
            {
                "id": "x",
                "data": {
                    "type": "document-extractor",
                    "title": "Extract",
                    "variable_selector": ["s", "doc"],
                    "is_array_file": False,
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "extracted", "value_selector": ["x", "text"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "x"}, {"source": "x", "target": "e"}],
    }
    root_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {
                            "type": "file",
                            "variable": "doc",
                            "label": "Doc",
                            "required": True,
                            "allowed_file_types": ["document"],
                            "allowed_file_extensions": [".txt"],
                            "allowed_file_upload_methods": ["local_file"],
                        }
                    ],
                },
            },
            {
                "id": "t",
                "data": {
                    "type": "tool",
                    "title": "DocTool",
                    "provider_type": "workflow",
                    "provider_id": provider_id,
                    "provider_name": "doc_tool",
                    "tool_name": "doc_tool",
                    "tool_label": "DocTool",
                    "tool_configurations": {},
                    "tool_parameters": {"doc": {"type": "variable", "value": ["s", "doc"]}},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["t", "extracted"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "t"}, {"source": "t", "target": "e"}],
    }
    _seed_graph(sqlite_session_factory, ids, root_graph)
    upload = make_upload_file(
        tenant_id=ids.tenant,
        created_by=ids.user,
        created_by_role=CreatorUserRole.END_USER,
        size=len(doc_text.encode()),
    )
    upload_id = upload.id
    with sqlite_session_factory.begin() as db:
        db.add_all(
            [
                upload,
                App(
                    id=child_app,
                    tenant_id=ids.tenant,
                    name="ChildDoc",
                    mode=AppMode.WORKFLOW,
                    enable_api=True,
                    enable_site=False,
                    workflow_id=child_rev,
                ),
                Workflow(
                    id=child_rev,
                    tenant_id=ids.tenant,
                    app_id=child_app,
                    type=WorkflowType.WORKFLOW,
                    version="1",
                    graph=json.dumps(child_graph),
                    _features="{}",
                    created_by=str(uuid4()),
                ),
                provider,
            ]
        )
        db.flush()
        pin_workflow_tools(db, db.get_one(Workflow, ids.rev), allowed=frozenset())

    inputs = {"doc": {"type": "document", "transfer_method": "local_file", "upload_file_id": upload_id}}
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (remote, _, _):
        rem_run_id = str(uuid4())
        rem_req = _embedded(sqlite_session_factory, ids, rem_run_id, inputs).request()
        rem_events = list(remote.invoke_stream(rem_req))
        rem_norm = _normalize_events(rem_events, expected_run_id=rem_run_id)
        assert rem_norm.terminal_status == "succeeded"
        assert rem_norm.terminal_outputs == {"answer": doc_text}
        # Public events show only outer nodes (s, t, e); persisted nodes include pinned child (s, x, e).
        assert [step for step in rem_norm.lifecycle if step[0] == "node_started"] == [
            ("node_started", "s", "start"),
            ("node_started", "t", "tool"),
            ("node_started", "e", "end"),
        ]
        rem_db = _normalize_persisted_run(sqlite_session_factory, rem_run_id)
        assert rem_db.total_steps == 6
        assert [row.node_id for row in rem_db.nodes] == ["s", "t", "s", "x", "e", "e"]
        assert all(
            row.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL.value
            and row.workflow_id == child_rev
            and row.has_parent
            for row in rem_db.nodes[2:5]
        )


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_failure_and_cancellation(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure and mid-flight cancellation reach matching terminal states and events on both backends."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(app_task_service, "get_session_maker", lambda: sqlite_session_factory)
    ids = _Ids.fresh()
    _seed_graph(sqlite_session_factory, ids, _llm_chat_graph())

    # 1. Failure parity (controlled model error)
    def failing_chat(_run: Run, _model: ChatModel, _messages: list[Message]) -> Iterator[str]:
        raise RuntimeError("provider exploded")
        yield ""  # pragma: no cover

    with _standalone_runner(
        sqlite_session_factory, stream_model=failing_chat, monkeypatch=monkeypatch, delegate_embedded_model=True
    ) as (remote, _, _):
        emb_id, rem_id = str(uuid4()), str(uuid4())
        emb = _embedded(sqlite_session_factory, ids, emb_id, {"name": "fail"})
        rem_req = _embedded(sqlite_session_factory, ids, rem_id, {"name": "fail"}).request()

        emb_norm = _normalize_events(list(emb.invoke_stream(emb.request())), expected_run_id=emb_id)
        rem_norm = _normalize_events(list(remote.invoke_stream(rem_req)), expected_run_id=rem_id)
        assert emb_norm.lifecycle == rem_norm.lifecycle
        assert emb_norm.terminal_status == rem_norm.terminal_status == "failed"
        assert emb_norm.terminal_has_error
        assert rem_norm.terminal_has_error

        emb_db = _normalize_persisted_run(sqlite_session_factory, emb_id)
        rem_db = _normalize_persisted_run(sqlite_session_factory, rem_id)
        assert emb_db.status == rem_db.status == WorkflowExecutionStatus.FAILED
        assert emb_db.has_error
        assert rem_db.has_error

    # 2. Cancellation parity (mid-flight Stop on blocked model call)
    entered, release = threading.Event(), threading.Event()

    def blocking_chat(_run: Run, _model: ChatModel, _messages: list[Message]) -> Iterator[str]:
        entered.set()
        if release.wait(15):
            yield "late"

    with _standalone_runner(
        sqlite_session_factory, stream_model=blocking_chat, monkeypatch=monkeypatch, delegate_embedded_model=True
    ) as (remote, _, _):
        try:
            rem_id = str(uuid4())
            rem_req = _embedded(sqlite_session_factory, ids, rem_id, {"name": "cancel"}).request()
            rem_stream = remote.invoke_stream(rem_req)
            first = next(rem_stream)
            assert first.WhichOneof("event") == "workflow_started"
            assert entered.wait(10)
            with sqlite_session_factory() as db:
                rem_run = db.get_one(WorkflowRun, rem_id)
                assert rem_run.task_id
            assert app_task_service.AppTaskService.stop_workflow_task(
                tenant_id=ids.tenant,
                app_id=ids.app,
                task_id=rem_run.task_id,
                app_mode=AppMode.WORKFLOW,
                owner=(CreatorUserRole.END_USER, ids.user),
            )
            release.set()
            rem_events = [first, *list(rem_stream)]
            rem_norm = _normalize_events(rem_events, expected_run_id=rem_id)
            assert rem_norm.terminal_status == "stopped"
            assert _normalize_persisted_run(sqlite_session_factory, rem_id).status == WorkflowExecutionStatus.STOPPED
        finally:
            release.set()


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
@pytest.mark.parametrize("mode", ["submit", "timeout"])
def test_differential_human_input_v2_pause_and_resume(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    """Human Input v2 pause -> submit/timeout -> resume produces identical final state and outputs on both backends."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(type(execution.db), "engine", property(lambda _: sqlite_engine))

    ids = _Ids.fresh()
    _seed_graph(sqlite_session_factory, ids, _human_input_graph())
    tenant = TenantId(ids.tenant)
    repo = DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory)
    monkeypatch.setattr(
        execution.WorkflowRepositoryFactory, "create_api_workflow_run_repository", lambda *_a, **_k: repo
    )

    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (remote, _, _):
        # 1. Pause both backends
        emb_id, rem_id = str(uuid4()), str(uuid4())
        emb = _embedded(sqlite_session_factory, ids, emb_id, {})
        emb_pause_events = list(emb.invoke_stream(emb.request()))
        rem_req = _embedded(sqlite_session_factory, ids, rem_id, {}).request()
        rem_req.allow_pause = True
        from adapters.app_runner.remote_application import RemoteApplication

        host = RemoteApplication(session_factory=sqlite_session_factory)
        rem_pause_events = list(
            host._enrich_stream_events(
                remote.invoke_stream(rem_req),
                tenant_id=rem_req.actor.tenant_id,
                app_id=rem_req.app_id,
                run_id=rem_req.run_id,
            )
        )
        assert rem_pause_events[-2].human_input_required.form_token
        reason = json.loads(rem_pause_events[-1].workflow_paused.reasons_json)[0]
        assert reason["form_token"] == rem_pause_events[-2].human_input_required.form_token
        assert reason["actions"]
        assert reason["expiration_time"]

        emb_paused_norm = _normalize_events(emb_pause_events, expected_run_id=emb_id)
        rem_paused_norm = _normalize_events(rem_pause_events, expected_run_id=rem_id)
        assert emb_paused_norm.lifecycle == rem_paused_norm.lifecycle
        assert _normalize_persisted_run(sqlite_session_factory, emb_id).status == WorkflowExecutionStatus.PAUSED
        assert _normalize_persisted_run(sqlite_session_factory, rem_id).status == WorkflowExecutionStatus.PAUSED

        # 2. Settle approval (submit or timeout) and resume both backends
        for run_id, is_remote in ((emb_id, False), (rem_id, True)):
            pause_entity = repo.get_workflow_pause(run_id)
            assert pause_entity is not None
            snapshot = load_workflow_pause_snapshot(pause_entity, session_factory=sqlite_session_factory)
            (form_id, prepared) = next(iter(snapshot.v2_forms.items()))
            assert prepared.form_token is not None
            token = prepared.form_token.get_secret_value()
            if mode == "timeout":
                with sqlite_session_factory.begin() as db:
                    db.get_one(HumanInputForm, form_id).expiration_time = naive_utc_now() - timedelta(seconds=10)
                handle_form_timeouts(
                    session_factory=sqlite_session_factory, tenant_id=tenant, app_id=ids.app, workflow_run_id=run_id
                )
            else:
                HumanInputSubmissionService(session_factory=sqlite_session_factory).submit_service_api_form(
                    actor=ServiceAPIFormActor(tenant, ids.app),
                    end_user_id=ids.user,
                    form_token=token,
                    action="approve",
                    inputs={},
                )
            if is_remote:
                resumed = list(
                    remote.attach_event_stream(
                        app.AttachStreamRequest(app_id=ids.app, run_id=run_id, after_seq=5, tenant_id=ids.tenant)
                    )
                )
                assert resumed[-1].workflow_finished.status == "succeeded"
            else:
                published: list[bytes] = []
                topic = type("_Topic", (), {"publish": staticmethod(published.append)})()
                monkeypatch.setattr(
                    execution.MessageBasedAppGenerator,
                    "get_response_topic",
                    staticmethod(lambda _mode, _id, _topic=topic: _topic),
                )
                execution._resume_app_execution(
                    {"workflow_run_id": run_id}, knowledge_retrieval=make_knowledge_retriever()
                )

        # 3. Compare final persisted state, outputs, and distinct persisted node rows
        emb_final = _normalize_persisted_run(sqlite_session_factory, emb_id)
        rem_final = _normalize_persisted_run(sqlite_session_factory, rem_id)
        assert emb_final.status == rem_final.status == WorkflowExecutionStatus.SUCCEEDED
        assert emb_final.outputs == rem_final.outputs == {"answer": "" if mode == "timeout" else "approve"}
        # Intentional difference (human_input_pause_events): embedded counts paused+resumed node twice in total_steps.
        assert (emb_final.total_steps, rem_final.total_steps) == (4, 3)
        assert emb_final.nodes == rem_final.nodes


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_rollback_preserves_owner_and_matches_new_embedded_run(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After rollback, standalone runs stay on their owner while new runs match on EmbeddedApplication."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(type(execution.db), "engine", property(lambda _: sqlite_engine))
    monkeypatch.setattr(AppGenerateService, "get_max_active_requests", staticmethod(lambda _app: 0))
    monkeypatch.setattr(RateLimit, "enter", lambda _self, key: key)
    monkeypatch.setattr(RateLimit, "flush_cache", lambda _self, **_kwargs: None)
    monkeypatch.setattr(RateLimit, "exit", lambda _self, _key: None)

    ids = _Ids.fresh()
    _seed_graph(sqlite_session_factory, ids, _start_end_graph())

    router = LocalRouter(session_factory=sqlite_session_factory)
    scheduler = LocalScheduler(router=router)
    service = AppGenerateService(knowledge_retrieval=make_knowledge_retriever(), scheduler=scheduler, router=router)

    with (
        _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (_, addr, _),
        sqlite_session_factory() as db,
    ):
        model = db.get_one(App, ids.app)
        user = db.get_one(EndUser, ids.user)
        remote_result = service.generate(
            app_model=model,
            user=user,
            args={"inputs": {"name": "rollback-check"}},
            invoke_from=InvokeFrom.SERVICE_API,
            streaming=False,
            session=db,
        )
        assert isinstance(remote_result, dict)
        remote_run_id = cast(str, remote_result["workflow_run_id"])

        # Roll back rollout policy AND clear global APP_RUNNER_ENDPOINT.
        monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", None)

        # Persisted ownership still resolves status for the earlier standalone run.
        with sqlite_session_factory() as check_db:
            route = check_db.get_one(WorkflowRunRoute, remote_run_id)
            assert route.runner_endpoint == addr
            rem_run = check_db.get_one(WorkflowRun, remote_run_id)
        rem_status = get_run_status(rem_run, scheduler=scheduler, router=router, session_factory=sqlite_session_factory)
        assert rem_status.status == "SUCCEEDED"
        assert json.loads(rem_status.outputs_json) == {"answer": "rollback-check"}

        # Replaying completed/active standalone run does not depend on rollout flag.
        stream = build_workflow_event_stream(
            app_mode=AppMode.WORKFLOW,
            workflow_run=rem_run,
            tenant_id=ids.tenant,
            app_id=ids.app,
            session_maker=sqlite_session_factory,
            human_input_surface=HumanInputSurface.SERVICE_API,
        )
        assert stream is not None

        # A new request after rollback executes via EmbeddedApplication and produces matching outputs & persisted state.
        emb_id = str(uuid4())
        emb = _embedded(sqlite_session_factory, ids, emb_id, {"name": "rollback-check"})
        emb_result = blocking_response(emb.invoke(emb.request()))
        assert emb_result["data"]["outputs"] == remote_result["data"]["outputs"] == {"answer": "rollback-check"}
        assert _normalize_persisted_run(sqlite_session_factory, emb_id) == _normalize_persisted_run(
            sqlite_session_factory, remote_run_id
        )


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_code_and_template_transform(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code (python3) and Template Transform nodes match across EmbeddedApplication and GrpcApplication."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    def controlled_sandbox(*, language: object, code: str, inputs: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        _ = code
        lang = getattr(language, "value", str(language))
        if lang == "jinja2":
            return {"result": f"Rendered: {inputs['summary']}"}
        if inputs.get("value") == "boom":
            raise CodeExecutionError("sandbox error")
        return {"summary": f"{inputs['value']}-computed", "count": len(str(inputs["value"]))}

    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(controlled_sandbox))

    def host_code(_run: Run, lang: CodeLanguageName, code: str, inputs: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return controlled_sandbox(language=lang, code=code, inputs=inputs)

    def host_template(_run: Run, template: str, inputs: dict[str, JsonValue]) -> str:
        return str(controlled_sandbox(language="jinja2", code=template, inputs=inputs)["result"])

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "value", "label": "Value", "required": True}],
                },
            },
            {
                "id": "c",
                "data": {
                    "type": "code",
                    "title": "Compute",
                    "code_language": "python3",
                    "code": "def main(value): return {'summary': value, 'count': len(value)}",
                    "variables": [{"variable": "value", "value_selector": ["s", "value"]}],
                    "outputs": {"summary": {"type": "string"}, "count": {"type": "number"}},
                },
            },
            {
                "id": "t",
                "data": {
                    "type": "template-transform",
                    "title": "Format",
                    "template": "Rendered: {{ summary }}",
                    "variables": [{"variable": "summary", "value_selector": ["c", "summary"]}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "text", "value_selector": ["t", "output"]},
                        {"variable": "count", "value_selector": ["c", "count"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "c"},
            {"source": "c", "target": "t"},
            {"source": "t", "target": "e"},
        ],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(
        sqlite_session_factory,
        execute_code=host_code,
        render_template=host_template,
        monkeypatch=monkeypatch,
    ) as (remote, _, _):
        _assert_blocking_and_streaming_parity(sqlite_session_factory, ids, remote, {"value": "parity"})

        # Failure parity when sandbox rejects execution
        emb_fail_id, rem_fail_id = str(uuid4()), str(uuid4())
        emb_fail = _embedded(sqlite_session_factory, ids, emb_fail_id, {"value": "boom"})
        rem_fail_req = _embedded(sqlite_session_factory, ids, rem_fail_id, {"value": "boom"}).request()
        emb_norm = _normalize_events(list(emb_fail.invoke_stream(emb_fail.request())), expected_run_id=emb_fail_id)
        rem_norm = _normalize_events(list(remote.invoke_stream(rem_fail_req)), expected_run_id=rem_fail_id)
        assert emb_norm.lifecycle == rem_norm.lifecycle
        assert emb_norm.terminal_status == rem_norm.terminal_status == "failed"


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
@pytest.mark.parametrize("method", ["get", "post"])
def test_differential_http_request(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    """No-auth HTTP Request (GET and POST JSON) matches across EmbeddedApplication and GrpcApplication."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    def handle_http(
        req_method: str, url: str, headers: Mapping[str, str], body: bytes
    ) -> tuple[int, dict[str, str], bytes]:
        payload = json.dumps(
            {
                "method": req_method.lower(),
                "url": url,
                "x_trace": headers.get("X-Trace", headers.get("x-trace", "")),
                "body": body.decode("utf-8"),
            },
            sort_keys=True,
        ).encode()
        return 200, {"content-type": "application/json"}, payload

    def fake_get(url: str, max_retries: int = 0, **kwargs: object) -> HttpResponse:
        _ = max_retries
        headers = cast(Mapping[str, str], kwargs.get("headers") or {})
        status, resp_headers, content = handle_http("get", url, headers, b"")
        return HttpResponse(status_code=status, headers=resp_headers, content=content, url=url)

    def fake_post(url: str, max_retries: int = 0, **kwargs: object) -> HttpResponse:
        _ = max_retries
        raw_content = kwargs.get("content")
        raw_json = kwargs.get("json")
        if raw_json is not None:
            body = json.dumps(raw_json, ensure_ascii=False).encode()
        elif isinstance(raw_content, (bytes, bytearray)):
            body = bytes(raw_content)
        elif isinstance(raw_content, str):
            body = raw_content.encode("utf-8")
        else:
            body = b""
        status, resp_headers, content = handle_http(
            "post", url, cast(Mapping[str, str], kwargs.get("headers") or {}), body
        )
        return HttpResponse(status_code=status, headers=resp_headers, content=content, url=url)

    monkeypatch.setattr(graphon_ssrf_proxy, "get", fake_get)
    monkeypatch.setattr(graphon_ssrf_proxy, "post", fake_post)

    def host_proxy(_run: Run, request: HttpProxyRequestData) -> HttpProxyResponseData:
        status, resp_headers, content = handle_http(request.method, request.url, dict(request.headers), request.body)
        return HttpProxyResponseData(status_code=status, headers=tuple(resp_headers.items()), body=content)

    ids = _Ids.fresh()
    body_cfg: dict[str, object] = (
        {"type": "json", "data": [{"type": "text", "value": '{"msg":"{{#s.msg#}}"}'}]}
        if method == "post"
        else {"type": "none"}
    )
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "msg", "label": "Msg", "required": True}],
                },
            },
            {
                "id": "h",
                "data": {
                    "type": "http-request",
                    "title": "CallAPI",
                    "method": method,
                    "url": "https://example.test/api",
                    "authorization": {"type": "no-auth"},
                    "headers": "X-Trace:{{#s.msg#}}",
                    "params": "",
                    "body": body_cfg,
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "status", "value_selector": ["h", "status_code"]},
                        {"variable": "body", "value_selector": ["h", "body"]},
                    ],
                },
            },
        ],
        "edges": [{"source": "s", "target": "h"}, {"source": "h", "target": "e"}],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(sqlite_session_factory, http_proxy=host_proxy, monkeypatch=monkeypatch) as (remote, _, _):
        _assert_blocking_and_streaming_parity(sqlite_session_factory, ids, remote, {"msg": "hello"})


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_iteration_with_template(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Iteration node with inner Template Transform matches across EmbeddedApplication and GrpcApplication."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    def host_template(_run: Run, _template: str, inputs: dict[str, JsonValue]) -> str:
        return f"item:{inputs['x']}"

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "seed", "label": "Seed", "required": True}],
                },
            },
            {
                "id": "c_arr",
                "data": {
                    "type": "code",
                    "title": "MakeArray",
                    "code_language": "python3",
                    "code": "def main(seed): return {'items': [seed + '1', seed + '2']}",
                    "variables": [{"variable": "seed", "value_selector": ["s", "seed"]}],
                    "outputs": {"items": {"type": "array[string]"}},
                },
            },
            {
                "id": "iter",
                "data": {
                    "type": "iteration",
                    "title": "Iter",
                    "start_node_id": "iter_start",
                    "iterator_selector": ["c_arr", "items"],
                    "output_selector": ["iter_tpl", "output"],
                    "is_parallel": False,
                },
            },
            {
                "id": "iter_start",
                "parentId": "iter",
                "data": {"type": "iteration-start", "title": "IterStart", "isInIteration": True},
            },
            {
                "id": "iter_tpl",
                "parentId": "iter",
                "data": {
                    "type": "template-transform",
                    "title": "IterTpl",
                    "isInIteration": True,
                    "iteration_id": "iter",
                    "template": "item:{{ x }}",
                    "variables": [{"variable": "x", "value_selector": ["iter", "item"]}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "out", "value_selector": ["iter", "output"]}],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "c_arr"},
            {"source": "c_arr", "target": "iter"},
            {"source": "iter_start", "target": "iter_tpl", "data": {"isInIteration": True, "iteration_id": "iter"}},
            {"source": "iter", "target": "e"},
        ],
    }

    def fake_code_or_tpl(*, language: CodeLanguage, code: str, inputs: Mapping[str, object]) -> dict[str, object]:
        _ = code
        if language == CodeLanguage.PYTHON3:
            seed = str(inputs["seed"])
            return {"items": [f"{seed}1", f"{seed}2"]}
        return {"result": f"item:{inputs['x']}"}

    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(fake_code_or_tpl))

    def host_code(_run: Run, _lang: str, _code: str, inputs: dict[str, JsonValue]) -> dict[str, JsonValue]:
        seed = str(inputs["seed"])
        return {"items": [f"{seed}1", f"{seed}2"]}

    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(
        sqlite_session_factory, execute_code=host_code, render_template=host_template, monkeypatch=monkeypatch
    ) as (remote, _, _):
        emb = _embedded(sqlite_session_factory, ids, str(uuid4()), {"seed": "v"})
        emb_res = emb.invoke(emb.request())
        rem_res = remote.invoke(_embedded(sqlite_session_factory, ids, str(uuid4()), {"seed": "v"}).request())
        assert emb_res.status == rem_res.status == "SUCCEEDED", (emb_res.error, rem_res.error)
        assert json.loads(emb_res.outputs_json) == json.loads(rem_res.outputs_json) == {"out": ["item:v1", "item:v2"]}

        rem_stream_events = list(
            remote.invoke_stream(_embedded(sqlite_session_factory, ids, str(uuid4()), {"seed": "v"}).request())
        )
        rem_types = [e.WhichOneof("event") for e in rem_stream_events]
        assert "iteration_started" in rem_types
        assert "iteration_next" in rem_types
        assert "iteration_completed" in rem_types
        assert json.loads(rem_stream_events[-1].workflow_finished.outputs_json) == {"out": ["item:v1", "item:v2"]}


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_loop_with_variable_assigner(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Loop node + VariableAssigner v2 matches across EmbeddedApplication and GrpcApplication."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "lp",
                "data": {
                    "type": "loop",
                    "title": "Loop",
                    "start_node_id": "lp_start",
                    "loop_count": 3,
                    "logical_operator": "and",
                    "break_conditions": [
                        {
                            "id": "bc1",
                            "varType": "number",
                            "variable_selector": ["lp", "cnt"],
                            "comparison_operator": "≥",
                            "value": "3",
                        }
                    ],
                    "loop_variables": [{"label": "cnt", "var_type": "number", "value_type": "constant", "value": 0}],
                },
            },
            {
                "id": "lp_start",
                "parentId": "lp",
                "data": {"type": "loop-start", "title": "LoopStart", "isInLoop": True},
            },
            {
                "id": "lp_assign",
                "parentId": "lp",
                "data": {
                    "type": "assigner",
                    "version": "2",
                    "title": "Inc",
                    "isInLoop": True,
                    "loop_id": "lp",
                    "items": [
                        {
                            "variable_selector": ["lp", "cnt"],
                            "input_type": "constant",
                            "operation": "+=",
                            "value": 1,
                        }
                    ],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "cnt", "value_selector": ["lp", "cnt"]}],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "lp"},
            {"source": "lp_start", "target": "lp_assign", "data": {"isInLoop": True, "loop_id": "lp"}},
            {"source": "lp", "target": "e"},
        ],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (remote, _, _):
        emb = _embedded(sqlite_session_factory, ids, str(uuid4()), {})
        emb_res = emb.invoke(emb.request())
        rem_res = remote.invoke(_embedded(sqlite_session_factory, ids, str(uuid4()), {}).request())
        assert emb_res.status == rem_res.status == "SUCCEEDED", (emb_res.error, rem_res.error)
        assert json.loads(emb_res.outputs_json) == json.loads(rem_res.outputs_json) == {"cnt": 3}

        rem_events = list(remote.invoke_stream(_embedded(sqlite_session_factory, ids, str(uuid4()), {}).request()))
        rem_types = [e.WhichOneof("event") for e in rem_events]
        assert "loop_started" in rem_types
        assert "loop_next" in rem_types
        assert "loop_completed" in rem_types


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_differential_parallel_branches_and_partial_succeeded_retry(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Parallel branches + retry + default-value error strategy (PARTIAL_SUCCEEDED) match across runtimes."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    from core.helper.code_executor.code_executor import CodeExecutionError
    from services.app_runtime import RuntimeExecutionError

    def fake_exec(*, language: CodeLanguage, code: str, inputs: Mapping[str, object]) -> dict[str, object]:
        _ = code
        if language == CodeLanguage.PYTHON3:
            raise CodeExecutionError("boom")
        return {"result": f"sys:{inputs['a']}:{inputs['u']}"}

    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(fake_exec))

    def host_code(_run: Run, _lang: str, _code: str, _inputs: dict[str, JsonValue]) -> dict[str, JsonValue]:
        raise RuntimeExecutionError("boom")

    def host_tpl(_run: Run, _tpl: str, inputs: dict[str, JsonValue]) -> str:
        return f"sys:{inputs['a']}:{inputs['u']}"

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "b1",
                "data": {
                    "type": "template-transform",
                    "title": "SysTpl",
                    "template": "sys:{{ a }}:{{ u }}",
                    "variables": [
                        {"variable": "a", "value_selector": ["sys", "app_id"]},
                        {"variable": "u", "value_selector": ["sys", "user_id"]},
                    ],
                },
            },
            {
                "id": "b2",
                "data": {
                    "type": "code",
                    "title": "FlakyCode",
                    "code_language": "python3",
                    "code": "def main(): return {'val': 'ok'}",
                    "variables": [],
                    "outputs": {"val": {"type": "string"}},
                    "retry_config": {"retry_enabled": True, "max_retries": 1, "retry_interval": 1},
                    "error_strategy": "default-value",
                    "default_value": [{"key": "val", "type": "string", "value": "fallback"}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "sys_out", "value_selector": ["b1", "output"]},
                        {"variable": "code_out", "value_selector": ["b2", "val"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "b1"},
            {"source": "s", "target": "b2"},
            {"source": "b1", "target": "e"},
            {"source": "b2", "target": "e"},
        ],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(
        sqlite_session_factory, execute_code=host_code, render_template=host_tpl, monkeypatch=monkeypatch
    ) as (remote, _, _):
        emb_id, rem_id = str(uuid4()), str(uuid4())
        emb_res = _embedded(sqlite_session_factory, ids, emb_id, {}).invoke(
            _embedded(sqlite_session_factory, ids, emb_id, {}).request()
        )
        rem_res = remote.invoke(_embedded(sqlite_session_factory, ids, rem_id, {}).request())
        assert emb_res.status == rem_res.status == "PARTIAL_SUCCEEDED"
        assert emb_res.state == rem_res.state == app.RUN_STATE_PARTIAL_SUCCEEDED
        expected_out = {"sys_out": f"sys:{ids.app}:diff-parity", "code_out": "fallback"}
        assert json.loads(emb_res.outputs_json) == json.loads(rem_res.outputs_json) == expected_out

        with sqlite_session_factory() as db:
            assert db.get_one(WorkflowRun, emb_id).status == WorkflowExecutionStatus.PARTIAL_SUCCEEDED
            assert db.get_one(WorkflowRun, rem_id).status == WorkflowExecutionStatus.PARTIAL_SUCCEEDED

        rem_stream_id = str(uuid4())
        rem_events = list(remote.invoke_stream(_embedded(sqlite_session_factory, ids, rem_stream_id, {}).request()))
        rem_types = [e.WhichOneof("event") for e in rem_events]
        assert "node_retry" in rem_types
        assert rem_events[-1].workflow_finished.status == "partial-succeeded"
        assert rem_events[-1].workflow_finished.exceptions_count >= 1
        assert json.loads(rem_events[-1].workflow_finished.outputs_json) == expected_out


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_chatflow_multiturn_answer_and_conversation_variables(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Published Chatflow runs multi-turn streaming/blocking with Answer, LLM, and persisted conversation variables."""
    from adapters.app_runner.requests import chatflow_request
    from models.model import Conversation, Message
    from models.workflow import ConversationVariable
    from services.app_runtime.events import chat_blocking_response, stream_response

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "ChatLLM",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [
                        {
                            "role": "user",
                            "text": "q={{#sys.query#}};d={{#sys.dialogue_count#}};prev={{#conversation.last_q#}}",
                        }
                    ],
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                },
            },
            {
                "id": "a",
                "data": {
                    "type": "assigner",
                    "version": "2",
                    "title": "SaveVars",
                    "items": [
                        {
                            "variable_selector": ["conversation", "last_q"],
                            "input_type": "variable",
                            "operation": "over-write",
                            "value": ["sys", "query"],
                        },
                        {
                            "variable_selector": ["conversation", "turns"],
                            "input_type": "constant",
                            "operation": "+=",
                            "value": 1,
                        },
                    ],
                },
            },
            {
                "id": "ans",
                "data": {
                    "type": "answer",
                    "title": "Answer",
                    "answer": "[t={{#conversation.turns#}}] {{#m.text#}}",
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "m"},
            {"source": "m", "target": "a"},
            {"source": "a", "target": "ans"},
        ],
    }
    from graphon.variables.variables import IntegerVariable, StringVariable

    with sqlite_session_factory.begin() as db:
        app_row = App(
            tenant_id=ids.tenant,
            name="Chatflow App",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=True,
            enable_api=True,
            workflow_id=ids.rev,
        )
        app_row.id = ids.app
        workflow = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version="2026-12-29 12:00:00",
            graph=json.dumps(graph),
            features="{}",
            created_by=ids.user,
            environment_variables=[],
            conversation_variables=[
                StringVariable(id=str(uuid4()), name="last_q", value="none", selector=["conversation", "last_q"]),
                IntegerVariable(id=str(uuid4()), name="turns", value=0, selector=["conversation", "turns"]),
            ],
            rag_pipeline_variables=[],
        )
        workflow.id = ids.rev
        end_user = EndUser(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=EndUserType.SERVICE_API,
            session_id="chat-user-1",
        )
        end_user.id = ids.user
        db.add_all([app_row, workflow, end_user])

    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (remote, _, _):
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            workflow = db.get_one(Workflow, ids.rev)
            end_user = db.get_one(EndUser, ids.user)

        # Turn 1: streaming chatflow
        run1 = str(uuid4())
        req1 = chatflow_request(
            app=app_row,
            workflow=workflow,
            user=end_user,
            args={"inputs": {}, "query": "hello"},
            run_id=run1,
        )
        events1 = list(remote.invoke_stream(req1))
        types1 = [e.WhichOneof("event") for e in events1]
        assert types1[0] == "workflow_started", events1
        assert "message" in types1
        assert types1[-2:] == ["workflow_finished", "message_end"], (types1, events1[-1])
        conv_id = events1[-1].conversation_id
        msg1_id = events1[-1].message_id
        assert conv_id
        assert msg1_id
        streamed1 = "".join(e.message.answer for e in events1 if e.WhichOneof("event") == "message")
        assert streamed1 == "[t=1] Hello q=hello;d=0;prev=none"
        rendered_end = stream_response(events1[-1], chat=True)
        assert isinstance(rendered_end, dict)
        assert rendered_end["event"] == "message_end"
        assert rendered_end["conversation_id"] == conv_id
        assert rendered_end["message_id"] == msg1_id

        with sqlite_session_factory() as db:
            assert db.get_one(Conversation, conv_id).mode == AppMode.ADVANCED_CHAT
            msg1 = db.get_one(Message, msg1_id)
            assert msg1.answer == streamed1
            assert msg1.workflow_run_id == run1
            cv_rows = {
                cv.to_variable().name: cv.to_variable().value
                for cv in db.scalars(
                    select(ConversationVariable).where(ConversationVariable.conversation_id == conv_id)
                ).all()
            }
            assert cv_rows == {"last_q": "hello", "turns": 1}

        # Turn 2: blocking chatflow reusing the same conversation_id
        run2 = str(uuid4())
        req2 = chatflow_request(
            app=app_row,
            workflow=workflow,
            user=end_user,
            args={"inputs": {}, "query": "again", "conversation_id": conv_id},
            run_id=run2,
        )
        resp2 = remote.invoke(req2)
        assert resp2.status == "SUCCEEDED", resp2.error
        assert resp2.conversation_id == conv_id
        assert resp2.message_id
        assert resp2.message_id != msg1_id
        assert resp2.answer == "[t=2] Hello q=again;d=1;prev=hello"
        rest_payload = chat_blocking_response(resp2)
        assert rest_payload["event"] == "message"
        assert rest_payload["mode"] == "advanced-chat"
        assert rest_payload["conversation_id"] == conv_id
        assert rest_payload["answer"] == "[t=2] Hello q=again;d=1;prev=hello"


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m4_structured_output_and_token_usage_settlement(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Structured output LLM propagates json_schema and settles token usage on WorkflowRun and InvokeResponse."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    seen_schemas: list[object] = []

    def structured_chat(_run: Run, model: ChatModel, _messages: list[Message]) -> Iterator[ModelChunkData]:
        seen_schemas.append(model.runtime_options.get("json_schema"))
        yield ModelChunkData(
            text='{"summary": "parsed ok", "score": 9}',
            usage={
                "prompt_tokens": 12,
                "completion_tokens": 8,
                "total_tokens": 20,
                "total_price": "0.0025",
                "currency": "USD",
            },
        )

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "topic", "label": "Topic", "required": True}],
                },
            },
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "StructuredLLM",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "Analyze {{#s.topic#}}"}],
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                    "structured_output_enabled": True,
                    "structured_output": {
                        "schema": {
                            "type": "object",
                            "properties": {"summary": {"type": "string"}, "score": {"type": "number"}},
                            "required": ["summary", "score"],
                        }
                    },
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "out", "value_selector": ["m", "structured_output"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "m"}, {"source": "m", "target": "e"}],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(sqlite_session_factory, stream_model=structured_chat, monkeypatch=monkeypatch) as (
        remote,
        _,
        _,
    ):
        run_id = str(uuid4())
        resp = remote.invoke(_embedded(sqlite_session_factory, ids, run_id, {"topic": "runner"}).request())
        assert resp.status == "SUCCEEDED", resp.error
        assert json.loads(resp.outputs_json) == {"out": {"summary": "parsed ok", "score": 9}}
        assert resp.total_tokens == 20
        assert seen_schemas
        assert isinstance(seen_schemas[0], dict)
        assert "properties" in seen_schemas[0]
        with sqlite_session_factory() as db:
            wf_run = db.get_one(WorkflowRun, run_id)
            assert wf_run.total_tokens == 20


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m4_chatflow_memory_count_tokens_moderation_and_billing(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chatflow LLM uses HostMemory + CountTokens, settles Message billing, and enforces input/output moderation."""
    from decimal import Decimal

    from adapters.app_runner.requests import chatflow_request
    from models.model import Message as DbMessage

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    seen_histories: list[list[tuple[str, object]]] = []
    counted_calls: list[int] = []

    def memory_chat(_run: Run, _model: ChatModel, messages: list[Message]) -> Iterator[ModelChunkData]:
        seen_histories.append([(m.role.value, m.content) for m in messages])
        last_content = str(messages[-1].content)
        reply = "SECRET_LEAK" if "trigger_out" in last_content else f"reply({len(messages)}):{last_content}"
        yield ModelChunkData(
            text=reply,
            usage={
                "prompt_tokens": 15,
                "completion_tokens": 5,
                "total_tokens": 20,
                "total_price": "0.0040",
                "currency": "USD",
            },
        )

    def host_count_tokens(_run: Run, _model: ChatModel, messages: list[Message]) -> int:
        counted_calls.append(len(messages))
        return len(messages) * 10

    def host_moderate_input(_run: Run, text: str, _inputs: dict[str, JsonValue]) -> ModerateResult:
        if "BAD_WORD" in text:
            return ModerateResult(blocked=True, reason="direct_output", replacement="Blocked by input guard")
        return ModerateResult(blocked=False)

    def host_moderate_output(_run: Run, text: str) -> ModerateResult:
        if "SECRET_LEAK" in text:
            return ModerateResult(blocked=False, reason="overridden", replacement="Redacted answer")
        return ModerateResult(blocked=False)

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "MemoryLLM",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "{{#sys.query#}}"}],
                    "memory": {"window": {"enabled": True, "size": 5}, "query_prompt_template": "{{#sys.query#}}"},
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                },
            },
            {"id": "ans", "data": {"type": "answer", "title": "Answer", "answer": "{{#m.text#}}"}},
        ],
        "edges": [{"source": "s", "target": "m"}, {"source": "m", "target": "ans"}],
    }
    with sqlite_session_factory.begin() as db:
        app_row = App(
            tenant_id=ids.tenant,
            name="MemoryChat",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=True,
            enable_api=True,
            workflow_id=ids.rev,
        )
        app_row.id = ids.app
        workflow = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version="2026-12-29 12:00:00",
            graph=json.dumps(graph),
            features="{}",
            created_by=ids.user,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        workflow.id = ids.rev
        end_user = EndUser(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=EndUserType.SERVICE_API,
            session_id="mem-user",
        )
        end_user.id = ids.user
        db.add_all([app_row, workflow, end_user])

    with _standalone_runner(
        sqlite_session_factory,
        stream_model=memory_chat,
        count_tokens=host_count_tokens,
        moderate_input=host_moderate_input,
        moderate_output=host_moderate_output,
        monkeypatch=monkeypatch,
    ) as (remote, _, _):
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            workflow = db.get_one(Workflow, ids.rev)
            end_user = db.get_one(EndUser, ids.user)

        # Turn 1: persists billing usage on Message & WorkflowRun
        run1 = str(uuid4())
        resp1 = remote.invoke(
            chatflow_request(
                app=app_row, workflow=workflow, user=end_user, args={"inputs": {}, "query": "first"}, run_id=run1
            )
        )
        assert resp1.status == "SUCCEEDED", resp1.error
        assert resp1.total_tokens == 20
        conv_id = resp1.conversation_id
        with sqlite_session_factory() as db:
            msg1 = db.get_one(DbMessage, resp1.message_id)
            assert msg1.message_tokens == 15
            assert msg1.answer_tokens == 5
            assert msg1.total_price == Decimal("0.0040")
            assert msg1.currency == "USD"

        # Turn 2: HostMemory injects Turn 1 history & calls CountTokens
        run2 = str(uuid4())
        resp2 = remote.invoke(
            chatflow_request(
                app=app_row,
                workflow=workflow,
                user=end_user,
                args={"inputs": {}, "query": "second", "conversation_id": conv_id},
                run_id=run2,
            )
        )
        assert resp2.status == "SUCCEEDED", resp2.error
        assert len(seen_histories) == 2
        assert len(seen_histories[1]) > len(seen_histories[0])
        assert any("first" in str(content) for _, content in seen_histories[1])
        assert counted_calls, "Expected HostMemory / LLMNode to call CountTokens RPC"

        # Turn 3: Input moderation blocks before LLM invocation
        run3 = str(uuid4())
        resp3 = remote.invoke(
            chatflow_request(
                app=app_row,
                workflow=workflow,
                user=end_user,
                args={"inputs": {}, "query": "contains BAD_WORD", "conversation_id": conv_id},
                run_id=run3,
            )
        )
        assert resp3.status == "SUCCEEDED", resp3.error
        assert resp3.answer == "Blocked by input guard"
        assert len(seen_histories) == 2  # LLM was NOT invoked

        # Turn 4: Output moderation replaces leaked answer and emits message_replace
        run4 = str(uuid4())
        events4 = list(
            remote.invoke_stream(
                chatflow_request(
                    app=app_row,
                    workflow=workflow,
                    user=end_user,
                    args={"inputs": {}, "query": "trigger_out", "conversation_id": conv_id},
                    run_id=run4,
                )
            )
        )
        replace_events = [e for e in events4 if e.WhichOneof("event") == "message_replace"]
        assert replace_events
        assert replace_events[0].message_replace.answer == "Redacted answer"
        with sqlite_session_factory() as db:
            msg4 = db.get_one(DbMessage, events4[-1].message_id)
            assert msg4.answer == "Redacted answer"


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m4_question_classifier_and_parameter_extractor(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """QuestionClassifier routes by LLM classification and ParameterExtractor extracts typed fields."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    def classifier_and_extractor(_run: Run, _model: ChatModel, messages: list[Message]) -> Iterator[ModelChunkData]:
        prompt_text = " ".join(str(m.content) for m in messages)
        if "category_id" in prompt_text or "c_billing" in prompt_text:
            text = '{"keywords": ["invoice"], "category_id": "c_billing", "category_name": "Billing"}'
        else:
            text = '{"customer": "Alice", "amount": 42}'
        yield ModelChunkData(
            text=text,
            usage={
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "total_price": "0.001",
                "currency": "USD",
            },
        )

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "q", "label": "Q", "required": True}],
                },
            },
            {
                "id": "qc",
                "data": {
                    "type": "question-classifier",
                    "title": "Classify",
                    "query_variable_selector": ["s", "q"],
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "classes": [
                        {"id": "c_billing", "name": "Billing"},
                        {"id": "c_support", "name": "Support"},
                    ],
                },
            },
            {
                "id": "pe",
                "data": {
                    "type": "parameter-extractor",
                    "title": "Extract",
                    "query": ["s", "q"],
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "parameters": [
                        {"name": "customer", "type": "string", "description": "Customer name", "required": True},
                        {"name": "amount", "type": "number", "description": "Invoice amount", "required": True},
                    ],
                    "reasoning_mode": "prompt",
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "cls", "value_selector": ["qc", "class_name"]},
                        {"variable": "customer", "value_selector": ["pe", "customer"]},
                        {"variable": "amount", "value_selector": ["pe", "amount"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "qc"},
            {"source": "qc", "sourceHandle": "c_billing", "target": "pe"},
            {"source": "pe", "target": "e"},
        ],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(sqlite_session_factory, stream_model=classifier_and_extractor, monkeypatch=monkeypatch) as (
        remote,
        _,
        _,
    ):
        run_id = str(uuid4())
        resp = remote.invoke(_embedded(sqlite_session_factory, ids, run_id, {"q": "Invoice for Alice $42"}).request())
        assert resp.status == "SUCCEEDED", resp.error
        assert json.loads(resp.outputs_json) == {"cls": "Billing", "customer": "Alice", "amount": 42}
        from collections import UserDict

        from adapters.app_runner.preview import run_free_node
        from extensions import ext_redis

        class Cache(UserDict):
            def set(self, key, value, *, ex, nx):
                assert ex > 0
                assert nx
                assert key not in self
                self[key] = value
                return True

            delete = UserDict.pop

        cache = Cache()
        monkeypatch.setattr(ext_redis, "redis_client", cache)
        for node in graph["nodes"][1:3]:
            nid = node["id"]
            selector = "query" if nid == "pe" else "query_variable_selector"
            result = run_free_node(
                ids.tenant,
                ids.user,
                nid,
                {**node["data"], selector: [nid, "query"]},
                {f"{nid}.query": "Invoice for Alice $42"},
            )
            assert result.status == "succeeded", result.error
            assert result.outputs["customer" if nid == "pe" else "class_name"] == (
                "Alice" if nid == "pe" else "Billing"
            )
            assert not cache.keys()
        assert resp.total_tokens == 30


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m5_generalized_plugin_tool_credentials_structured_outputs_and_file_write(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Generalized plugin/api/mcp tools run in multi-node graphs with host creds, mixed params, and JSON outputs."""
    from dify_app_proto.runtime.v1 import runtime_pb2 as rt
    from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    seen_specs: list[tuple[str, str | None, dict[str, JsonValue], dict[str, JsonValue]]] = []

    def plugin_tool_stream(
        _run: Run, spec: TextTool, parameters: dict[str, JsonValue]
    ) -> Iterator[str | ToolOutputEvent]:
        seen_specs.append((spec.provider_type, spec.credential_id, dict(spec.tool_configurations), dict(parameters)))
        yield f"ok:{parameters['query']}:{parameters['mode']}"
        yield ToolOutputEvent(event_type="json", payload={"json_object": {"found": True, "query": parameters["query"]}})

    written_files: list[tuple[str, str, bytes]] = []

    def write_file(_run: Run, name: str, mime_type: str, data: bytes) -> StoredFileData:
        written_files.append((name, mime_type, data))
        return StoredFileData(file_id="tf-123", name=name, mime_type=mime_type, size_bytes=len(data))

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "q", "label": "Q", "required": True}],
                },
            },
            {
                "id": "t",
                "data": {
                    "type": "tool",
                    "title": "PluginSearch",
                    "provider_type": "plugin",
                    "provider_id": "acme/search",
                    "provider_name": "acme/search",
                    "tool_name": "web_search",
                    "tool_label": "WebSearch",
                    "credential_id": "cred-secret-1",
                    "tool_configurations": {"region": "us-east"},
                    "tool_parameters": {
                        "query": {"type": "mixed", "value": "search:{{#s.q#}}"},
                        "mode": {"type": "constant", "value": "fast"},
                    },
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "text", "value_selector": ["t", "text"]},
                        {"variable": "data", "value_selector": ["t", "json"]},
                    ],
                },
            },
        ],
        "edges": [{"source": "s", "target": "t"}, {"source": "t", "target": "e"}],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(
        sqlite_session_factory,
        stream_tool=plugin_tool_stream,
        write_tool_file=write_file,
        monkeypatch=monkeypatch,
    ) as (remote, _, host_port):
        # Verify credential_id is never exported in FetchRevisionBundle
        with grpc.secure_channel(f"127.0.0.1:{host_port}", grpc.local_channel_credentials()) as host:
            headers = (("x-inner-api-key", _KEY),)
            bundle = b"".join(
                c.data
                for c in rpc.RevisionServiceStub(host).FetchRevisionBundle(
                    rt.FetchRevisionBundleRequest(
                        tenant_id=ids.tenant,
                        app_id=ids.app,
                        revision_id=ids.rev,
                        environment_id="default",
                        generation=1,
                    ),
                    metadata=headers,
                    timeout=5,
                )
            )
            assert b"cred-secret-1" not in bundle
            assert b"us-east" not in bundle

        run_id = str(uuid4())
        resp = remote.invoke(_embedded(sqlite_session_factory, ids, run_id, {"q": "dify"}).request())
        assert resp.status == "SUCCEEDED", resp.error
        assert json.loads(resp.outputs_json) == {
            "text": "ok:search:dify:fast",
            "data": [{"found": True, "query": "search:dify"}],
        }
        assert seen_specs == [
            ("plugin", "cred-secret-1", {"region": "us-east"}, {"query": "search:dify", "mode": "fast"})
        ]

        # Verify WriteToolFileStream RPC on an active run
        with grpc.secure_channel(f"127.0.0.1:{host_port}", grpc.local_channel_credentials()) as host:
            headers = (("x-inner-api-key", _KEY),)
            active_run = str(uuid4())
            ident = rt.RunIdentity(
                scope=rt.RuntimeScope(
                    tenant_id=ids.tenant, app_id=ids.app, revision_id=ids.rev, environment_id="default", generation=1
                ),
                end_user_id=ids.user,
            )
            rpc.ExecutionStateServiceStub(host).StartRun(
                rt.StartRunRequest(run_id=active_run, identity=ident, inputs_json=b'{"q":"x"}'),
                metadata=headers,
                timeout=5,
            )
            stored = rpc.ToolAndComputeServiceStub(host).WriteToolFileStream(
                iter(
                    [
                        rt.WriteToolFileChunk(
                            header=rt.ToolFileHeader(
                                name="report.bin",
                                mime_type="application/octet-stream",
                                run_id=active_run,
                                identity=ident,
                            )
                        ),
                        rt.WriteToolFileChunk(data=b"hello "),
                        rt.WriteToolFileChunk(data=b"bytes"),
                    ]
                ),
                metadata=headers,
                timeout=5,
            )
            assert stored.file_id == "tf-123"
            assert stored.size_bytes == 11
            assert written_files == [("report.bin", "application/octet-stream", b"hello bytes")]


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m5_knowledge_chatflow_rerank_metadata_filter_and_list_fields(
    app: Flask, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chatflow mixes KnowledgeRetrieval (rerank + manual metadata filter) with LLM & Answer + ListMetadataFields."""
    from dify_app_proto.runtime.v1 import runtime_pb2 as rt
    from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc

    from adapters.app_runner.requests import chatflow_request

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    ids = _Ids.fresh()
    dataset_id = str(uuid4())
    graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "k",
                "data": {
                    "type": "knowledge-retrieval",
                    "title": "Search",
                    "dataset_ids": [dataset_id],
                    "retrieval_mode": "multiple",
                    "query_variable_selector": ["sys", "query"],
                    "multiple_retrieval_config": {
                        "top_k": 5,
                        "reranking_enable": True,
                        "reranking_mode": "reranking_model",
                        "reranking_model": {"provider": "cohere", "model": "rerank-v3"},
                        "score_threshold": 0.2,
                    },
                    "metadata_filtering_mode": "manual",
                    "metadata_filtering_conditions": {
                        "logical_operator": "and",
                        "conditions": [
                            {"name": "category", "comparison_operator": "is", "value": "guide"},
                        ],
                    },
                },
            },
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "AnswerLLM",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "ctx={{#context#}};q={{#sys.query#}}"}],
                    "context": {"enabled": True, "variable_selector": ["k", "result"]},
                    "vision": {"enabled": False},
                },
            },
            {"id": "ans", "data": {"type": "answer", "title": "Answer", "answer": "{{#m.text#}}"}},
        ],
        "edges": [{"source": "s", "target": "k"}, {"source": "k", "target": "m"}, {"source": "m", "target": "ans"}],
    }
    with sqlite_session_factory.begin() as db:
        app_row = App(
            tenant_id=ids.tenant,
            name="RAGChat",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=True,
            enable_api=True,
            workflow_id=ids.rev,
        )
        app_row.id = ids.app
        workflow = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version="2026-12-29 12:00:00",
            graph=json.dumps(graph),
            features="{}",
            created_by=ids.user,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        workflow.id = ids.rev
        end_user = EndUser(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=EndUserType.SERVICE_API,
            session_id="rag-user",
        )
        end_user.id = ids.user
        db.add_all(
            [
                app_row,
                workflow,
                end_user,
                AppDatasetJoin(app_id=ids.app, dataset_id=dataset_id),
                make_dataset(dataset_id=dataset_id, tenant_id=ids.tenant, provider="vendor", created_by=ids.user),
            ]
        )

    retriever = RecordingKnowledgeRetriever()
    retriever.result.sources.append(
        Source(
            title="RerankedDoc",
            content="Reranked knowledge content",
            summary=None,
            metadata=SourceMetadata(
                dataset_id=dataset_id,
                dataset_name="KB",
                document_id="doc-9",
                document_name="RerankedDoc",
                segment_id="seg-9",
                score=0.95,
                data_source_type="upload_file",
                doc_metadata={"category": "guide"},
            ),
        )
    )

    def list_fields(_run: Run, ds_id: str) -> list[MetadataFieldData]:
        assert ds_id == dataset_id
        return [MetadataFieldData(id="mf-1", name="category", type="string")]

    with _standalone_runner(
        sqlite_session_factory,
        retrieve=build_search(app, retriever),
        list_metadata_fields=list_fields,
        monkeypatch=monkeypatch,
    ) as (remote, _, host_port):
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            workflow = db.get_one(Workflow, ids.rev)
            end_user = db.get_one(EndUser, ids.user)

        run_id = str(uuid4())
        resp = remote.invoke(
            chatflow_request(
                app=app_row,
                workflow=workflow,
                user=end_user,
                args={"inputs": {}, "query": "how to deploy"},
                run_id=run_id,
            )
        )
        assert resp.status == "SUCCEEDED", resp.error
        assert "Reranked knowledge content" in resp.answer
        assert "how to deploy" in resp.answer
        ((search_req, _),) = retriever.requests
        assert search_req.reranking_enable is True
        assert search_req.reranking_model == {"reranking_provider_name": "cohere", "reranking_model_name": "rerank-v3"}
        assert search_req.metadata_filtering_mode == "manual"
        assert search_req.metadata_filtering_conditions is not None
        assert search_req.query == "how to deploy"

        # Verify ListMetadataFields RPC scoped to active run & bound dataset
        with grpc.secure_channel(f"127.0.0.1:{host_port}", grpc.local_channel_credentials()) as host:
            headers = (("x-inner-api-key", _KEY),)
            active_run = str(uuid4())
            ident = rt.RunIdentity(
                scope=rt.RuntimeScope(
                    tenant_id=ids.tenant, app_id=ids.app, revision_id=ids.rev, environment_id="default", generation=1
                ),
                end_user_id=ids.user,
            )
            rpc.ExecutionStateServiceStub(host).StartRun(
                rt.StartRunRequest(run_id=active_run, identity=ident, inputs_json=b"{}", query="q"),
                metadata=headers,
                timeout=5,
            )
            fields_resp = rpc.KnowledgeServiceStub(host).ListMetadataFields(
                rt.ListMetadataRequest(dataset_id=dataset_id, run_id=active_run, identity=ident),
                metadata=headers,
                timeout=5,
            )
            assert [(f.id, f.name, f.type) for f in fields_resp.fields] == [("mf-1", "category", "string")]


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m5_root_document_extractor_rich_json_and_csv_uploads(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Root workflow DocumentExtractor extracts non-txt (.json and .csv) host-authorized uploads via ReadFileStream."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    json_payload = b'{"product": "Dify Runner", "status": "ready"}'
    monkeypatch.setattr(storage, "load_stream", lambda _key: iter([json_payload]))

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {
                            "type": "file",
                            "variable": "doc",
                            "label": "Doc",
                            "required": True,
                            "allowed_file_types": ["document"],
                            "allowed_file_extensions": [".json"],
                            "allowed_file_upload_methods": ["local_file"],
                        }
                    ],
                },
            },
            {
                "id": "x",
                "data": {
                    "type": "document-extractor",
                    "title": "Extract",
                    "variable_selector": ["s", "doc"],
                    "is_array_file": False,
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "extracted", "value_selector": ["x", "text"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "x"}, {"source": "x", "target": "e"}],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with sqlite_session_factory.begin() as db:
        upload = make_upload_file(
            tenant_id=ids.tenant,
            created_by=ids.user,
            created_by_role=CreatorUserRole.END_USER,
            name="config.json",
            extension="json",
            mime_type="application/json",
            size=len(json_payload),
        )
        db.add(upload)
        upload_id = upload.id

    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (remote, _, _):
        run_id = str(uuid4())
        req = _embedded(sqlite_session_factory, ids, run_id, {}).request()
        req.inputs_json = json.dumps(
            {"doc": {"type": "document", "transfer_method": "local_file", "upload_file_id": upload_id}}
        ).encode()
        resp = remote.invoke(req)
        assert resp.status == "SUCCEEDED", resp.error
        extracted = json.loads(resp.outputs_json)["extracted"]
        assert "Dify Runner" in extracted
        assert "ready" in extracted


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_pipeline_datasource_uses_host_and_persists_node_outputs(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from dify_runner_core.constants import RuntimeExecutionMode

    from adapters.app_runner.pipeline import pipeline_request
    from adapters.app_runner.remote_application import dispatch_remote
    from core.datasource.datasource_manager import DatasourceManager
    from models.account import Account, TenantAccountJoin, TenantAccountRole
    from models.dataset import Dataset, Pipeline

    ids = _Ids.fresh()
    monkeypatch.setattr(DatasourceManager, "get_icon_url", lambda *_: "icon")
    with sqlite_session_factory.begin() as db:
        account = Account(name="Dev", email=f"{ids.app}@example.test")
        pipeline = Pipeline(tenant_id=ids.tenant, name="Ingest", description="")
        db.add_all([account, pipeline])
        db.flush()
        dataset = Dataset(tenant_id=ids.tenant, name="Pages", pipeline_id=pipeline.id, created_by=account.id)
        workflow = Workflow(
            id=ids.rev,
            tenant_id=ids.tenant,
            app_id=pipeline.id,
            type=WorkflowType.RAG_PIPELINE,
            version=Workflow.VERSION_DRAFT,
            _features="{}",
            created_by=account.id,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "source",
                            "data": {
                                "type": "datasource",
                                "title": "Page",
                                "provider_type": "website_crawl",
                                "plugin_id": "test",
                                "provider_name": "page",
                                "datasource_name": "page",
                            },
                        },
                        {
                            "id": "end",
                            "data": {
                                "type": "end",
                                "title": "End",
                                "outputs": [{"variable": "text", "value_selector": ["source", "content"]}],
                            },
                        },
                    ],
                    "edges": [{"source": "source", "target": "end"}],
                }
            ),
        )
        db.add_all(
            [
                dataset,
                workflow,
                TenantAccountJoin(
                    tenant_id=ids.tenant,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                ),
            ]
        )
        db.flush()
        request = pipeline_request(
            workflow,
            user_id=account.id,
            node_id="source",
            inputs={},
            mode=RuntimeExecutionMode.DRAFT,
            context={
                "dataset_id": dataset.id,
                "datasource_type": "website_crawl",
                "datasource_info": {"content": "page"},
            },
        )
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch):
        response = dispatch_remote(request, streaming=False)
        assert isinstance(response, Mapping)
        assert response["data"]["outputs"] == {"text": "page"}, response
        request.run_id = str(uuid4())
        request.execution_mode = RuntimeExecutionMode.SINGLE_STEP
        request.target_node_id = "source"
        request.root_node_id = ""
        step = dispatch_remote(request, streaming=False)
        assert isinstance(step, Mapping)
        assert step["data"]["status"] == "succeeded", step
    with sqlite_session_factory() as db:
        assert db.get_one(WorkflowRun, request.run_id).type == WorkflowType.RAG_PIPELINE


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_published_pipeline_preview_and_index_are_separate(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from dify_runner_core.constants import RuntimeExecutionMode

    from adapters.app_runner.pipeline import pipeline_request
    from adapters.app_runner.remote_application import dispatch_remote
    from core.datasource.datasource_manager import DatasourceManager
    from core.rag.index_processor.index_processor import IndexProcessor
    from enums.knowledge import DocumentCreatedFrom
    from models.account import Account, TenantAccountJoin, TenantAccountRole
    from models.dataset import Dataset, Document, Pipeline
    from models.enums import DataSourceType
    from repositories.pipeline_runtime import pipeline_inputs
    from services.app_runtime import MissingPublicationError
    from services.knowledge.indexing.adapters.execution import PipelineSummaryIndexDispatcher

    ids = _Ids.fresh()
    monkeypatch.setattr(DatasourceManager, "get_icon_url", lambda *_: "icon")
    preview = Mock()
    preview.return_value.model_dump.return_value = {"chunks": ["preview"]}
    index = Mock(return_value={"display_status": "completed"})
    summaries = Mock()
    monkeypatch.setattr(IndexProcessor, "get_preview_output", preview)
    monkeypatch.setattr(IndexProcessor, "index_and_clean", index)
    monkeypatch.setattr(PipelineSummaryIndexDispatcher, "generate_and_vectorize_summary", summaries)
    with sqlite_session_factory.begin() as db:
        account = Account(name="Dev", email=f"{ids.app}@example.test")
        pipeline = Pipeline(tenant_id=ids.tenant, name="Ingest", description="", workflow_id=ids.rev)
        db.add_all([account, pipeline])
        db.flush()
        dataset = Dataset(tenant_id=ids.tenant, name="Pages", pipeline_id=pipeline.id, created_by=account.id)
        workflow = Workflow(
            id=ids.rev,
            tenant_id=ids.tenant,
            app_id=pipeline.id,
            type=WorkflowType.RAG_PIPELINE,
            version="2026-12-30 10:00:00",
            _features="{}",
            created_by=account.id,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "source",
                            "data": {
                                "type": "datasource",
                                "title": "Page",
                                "provider_type": "website_crawl",
                                "plugin_id": "test",
                                "provider_name": "page",
                                "datasource_name": "page",
                            },
                        },
                        {
                            "id": "index",
                            "data": {
                                "type": "knowledge-index",
                                "title": "Index",
                                "chunk_structure": "text_model",
                                "index_chunk_variable_selector": ["source", "chunks"],
                            },
                        },
                    ],
                    "edges": [{"source": "source", "target": "index"}],
                }
            ),
        )
        db.add_all(
            [
                dataset,
                workflow,
                TenantAccountJoin(
                    tenant_id=ids.tenant,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                ),
            ]
        )
        db.flush()
        doc = Document(
            tenant_id=ids.tenant,
            dataset_id=dataset.id,
            position=1,
            data_source_type=DataSourceType.WEBSITE_CRAWL,
            batch="batch",
            name="Page",
            created_from=DocumentCreatedFrom.RAG_PIPELINE,
            created_by=account.id,
        )
        db.add(doc)
        db.flush()
        context = {
            "dataset_id": dataset.id,
            "document_id": doc.id,
            "batch": "batch",
            "datasource_type": "website_crawl",
            "datasource_info": {"chunks": {"content": "hello"}},
        }
        for key in ("dataset_id", "document_id", "original_document_id"):
            with pytest.raises(MissingPublicationError):
                pipeline_inputs(db, workflow, "source", {**context, key: str(uuid4())}, False)
        requests = [
            pipeline_request(
                workflow,
                user_id=account.id,
                node_id="source",
                inputs={},
                mode=RuntimeExecutionMode.NORMAL,
                context={**context, "preview": flag},
            )
            for flag in (True, False)
        ]
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch):
        result = dispatch_remote(requests[0], streaming=False)
        assert result["data"]["status"] == "succeeded", result
        preview.assert_called_once()
        index.assert_not_called()
        summaries.assert_not_called()
        result = dispatch_remote(requests[1], streaming=False)
        assert result["data"]["status"] == "succeeded", result
        index.assert_called_once()
        assert index.call_args.args[:4] == (context["dataset_id"], context["document_id"], "", {"content": "hello"})
        summaries.assert_called_once()


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_snippet_draft_runs_without_app_and_preserves_start_alias(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from dify_runner_core.constants import RuntimeExecutionMode

    from enums import WorkflowKind
    from models.account import Account, TenantAccountJoin, TenantAccountRole
    from models.snippet import CustomizedSnippet
    from services.snippet_generate_service import SnippetGenerateService

    ids = _Ids.fresh()
    account_id = str(uuid4())
    graph = json.dumps(
        {
            "nodes": [
                {
                    "id": "end",
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": "result", "value_selector": ["start", "name"]}],
                    },
                }
            ],
            "edges": [],
        }
    )
    with sqlite_session_factory.begin() as db:
        account = Account(name="Dev", email=f"{account_id}@example.test")
        account.id = account_id
        db.add_all(
            [
                account,
                TenantAccountJoin(tenant_id=ids.tenant, account_id=account_id, role=TenantAccountRole.OWNER),
                CustomizedSnippet(
                    id=ids.app,
                    tenant_id=ids.tenant,
                    name="Draft",
                    type="node",
                    created_by=account_id,
                    input_fields=json.dumps([{"variable": "name", "type": "text-input"}]),
                ),
                Workflow(
                    id=ids.rev,
                    tenant_id=ids.tenant,
                    app_id=ids.app,
                    type=WorkflowType.WORKFLOW,
                    kind=WorkflowKind.SNIPPET,
                    version=Workflow.VERSION_DRAFT,
                    graph=graph,
                    _features="{}",
                    created_by=account_id,
                ),
            ]
        )
    with sqlite_session_factory() as db:
        snippet = db.get_one(CustomizedSnippet, ids.app)
        draft = db.get_one(Workflow, ids.rev)
        account = db.get_one(Account, account_id)
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch):
        result = SnippetGenerateService._dispatch_draft(
            snippet, draft, account, {"inputs": {"name": "studio"}}, False, RuntimeExecutionMode.DRAFT
        )
        assert isinstance(result, Mapping)
        assert result["data"]["outputs"] == {"result": "studio"}, result
    with sqlite_session_factory() as db:
        assert db.get_one(Workflow, ids.rev).graph == graph
        assert db.get_one(WorkflowRun, result["workflow_run_id"]).created_by == account_id


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
@pytest.mark.parametrize("snippet_target", [False, True])
def test_evaluation_uses_pinned_revision_and_stable_task_id(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, snippet_target: bool
) -> None:
    from adapters.app_runner.evaluation import invoke_evaluation
    from enums import WorkflowKind
    from models.account import Account, TenantAccountJoin, TenantAccountRole
    from models.snippet import CustomizedSnippet
    from services.snippet_generate_service import _SnippetAsApp

    ids = _Ids.fresh()
    account_id, task_id = str(uuid4()), str(uuid4())
    fields = [{"variable": "name", "label": "Name", "type": "text-input", "required": True}]
    graph = {
        "nodes": [
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "result", "value_selector": ["start", "name"]}],
                },
            }
        ],
        "edges": [],
    }
    if not snippet_target:
        graph["nodes"].insert(0, {"id": "start", "data": {"type": "start", "title": "Start", "variables": fields}})
        graph["edges"].append({"source": "start", "target": "end"})
    with sqlite_session_factory.begin() as db:
        account = Account(name="Creator", email=f"{account_id}@example.test")
        account.id = account_id
        db.add_all(
            [
                account,
                TenantAccountJoin(tenant_id=ids.tenant, account_id=account_id, role=TenantAccountRole.OWNER),
                Workflow(
                    id=ids.rev,
                    tenant_id=ids.tenant,
                    app_id=ids.app,
                    type=WorkflowType.WORKFLOW,
                    kind=WorkflowKind.SNIPPET if snippet_target else WorkflowKind.EVALUATION,
                    version="pinned",
                    graph=json.dumps(graph),
                    _features="{}",
                    created_by=account_id,
                ),
            ]
        )
        if snippet_target:
            db.add(
                CustomizedSnippet(
                    id=ids.app,
                    tenant_id=ids.tenant,
                    name="Target",
                    type="node",
                    created_by=account_id,
                    input_fields=json.dumps(fields),
                    workflow_id=str(uuid4()),
                )
            )
        else:
            app = App(
                tenant_id=ids.tenant,
                name="Evaluator",
                mode=AppMode.WORKFLOW,
                enable_api=False,
                enable_site=False,
                created_by=account_id,
                workflow_id=str(uuid4()),
            )
            app.id = ids.app
            db.add(app)
    with sqlite_session_factory() as db:
        owner = (
            cast(App, _SnippetAsApp(db.get_one(CustomizedSnippet, ids.app)))
            if snippet_target
            else db.get_one(App, ids.app)
        )
        workflow = db.get_one(Workflow, ids.rev)
        account = db.get_one(Account, account_id)
    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch):
        result = invoke_evaluation(
            app_model=owner,
            workflow=workflow,
            user=account,
            args={"inputs": {"name": "row"}},
            task_id=task_id,
            capture_agent_evaluation_trace=snippet_target,
        )
        assert result["data"]["outputs"] == {"result": "row"}, result
        assert result["task_id"] == task_id
    with sqlite_session_factory() as db:
        record = db.get_one(WorkflowRun, result["workflow_run_id"])
        assert (record.task_id, record.workflow_id, record.created_by) == (task_id, ids.rev, account_id)


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m6_studio_draft_debugging_single_node_and_node_tracing(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Studio draft debugging persists node traces & draft vars, and runs single-node subgraphs via root_node_id."""
    from adapters.app_runner.requests import draft_workflow_request
    from graphon.variables import SecretSegment
    from models.account import Account, TenantAccountJoin, TenantAccountRole
    from models.enums import WorkflowRunTriggeredFrom
    from models.workflow import WorkflowDraftVariable
    from services.workflow_service import WorkflowService

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    def render_tpl(_run: Run, _tpl: str, inputs: dict[str, JsonValue]) -> str:
        return f"prep:{inputs['name']}"

    ids = _Ids.fresh()
    account_id = str(uuid4())
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "name", "label": "Name", "required": True}],
                },
            },
            {
                "id": "t1",
                "data": {
                    "type": "template-transform",
                    "title": "Prepare",
                    "template": "prep:{{ name }}",
                    "variables": [{"variable": "name", "value_selector": ["s", "name"]}],
                },
            },
            {
                "id": "m1",
                "data": {
                    "type": "llm",
                    "title": "DraftLLM",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "echo:{{#t1.output#}}"}],
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "answer", "value_selector": ["m1", "text"]}],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "t1"},
            {"source": "t1", "target": "m1"},
            {"source": "m1", "target": "e"},
        ],
    }
    with sqlite_session_factory.begin() as db:
        account = Account(name="Studio Dev", email=f"{account_id}@example.test")
        account.id = account_id
        join = TenantAccountJoin(
            tenant_id=ids.tenant, account_id=account_id, role=TenantAccountRole.OWNER, current=True
        )
        app_row = App(
            tenant_id=ids.tenant,
            name="DraftApp",
            mode=AppMode.WORKFLOW,
            enable_site=False,
            enable_api=False,
            workflow_id=None,
        )
        app_row.id = ids.app
        draft_wf = Workflow(
            id=ids.rev,
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.WORKFLOW,
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(graph),
            _features="{}",
            created_by=account_id,
        )
        db.add_all([account, join, app_row, draft_wf])

    with _standalone_runner(sqlite_session_factory, render_template=render_tpl, monkeypatch=monkeypatch) as (
        remote,
        _,
        _,
    ):
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            draft_wf = db.get_one(Workflow, ids.rev)
            account = db.get_one(Account, account_id)

        # 1. Full Studio Draft debug run
        run1 = str(uuid4())
        req1 = draft_workflow_request(
            app=app_row, workflow=draft_wf, account=account, args={"inputs": {"name": "studio"}}, run_id=run1
        )
        resp1 = remote.invoke(req1)
        assert resp1.status == "SUCCEEDED", resp1.error
        assert json.loads(resp1.outputs_json) == {"answer": "Hello echo:prep:studio"}

        with sqlite_session_factory() as db:
            wf_run = db.get_one(WorkflowRun, run1)
            assert wf_run.version == Workflow.VERSION_DRAFT
            assert wf_run.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING
            assert wf_run.created_by_role == CreatorUserRole.ACCOUNT
            assert wf_run.created_by == account_id
            # Verify full node tracing payloads (inputs & outputs) persisted on NodeRow
            node_rows = {
                r.node_id: r
                for r in db.scalars(
                    select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.workflow_run_id == run1)
                ).all()
            }
            assert set(node_rows) == {"s", "t1", "m1", "e"}
            assert json.loads(node_rows["t1"].outputs or "{}") == {"output": "prep:studio"}
            assert json.loads(node_rows["m1"].outputs or "{}")["text"] == "Hello echo:prep:studio"
            # Verify WorkflowDraftVariable persisted for upstream node t1
            draft_vars = db.scalars(
                select(WorkflowDraftVariable).where(
                    WorkflowDraftVariable.app_id == ids.app,
                    WorkflowDraftVariable.user_id == account_id,
                    WorkflowDraftVariable.node_id == "t1",
                )
            ).all()
            assert len(draft_vars) == 1
            assert draft_vars[0].name == "output"
            assert draft_vars[0].get_value(session=db).to_object() == "prep:studio"

        # 2. Subgraph / single-node run starting from m1 (hydrating t1.output via LoadDraftVariables!)
        run2 = str(uuid4())
        req2 = draft_workflow_request(
            app=app_row,
            workflow=draft_wf,
            account=account,
            args={"inputs": {}},
            run_id=run2,
            root_node_id="m1",
        )
        resp2 = remote.invoke(req2)
        assert resp2.status == "SUCCEEDED", resp2.error
        assert json.loads(resp2.outputs_json) == {"answer": "Hello echo:prep:studio"}

        # A single step consumes the upstream draft but must never traverse the edge to End.
        step = draft_workflow_request(
            app=app_row,
            workflow=draft_wf,
            account=account,
            args={"inputs": {}},
            run_id=str(uuid4()),
            execution_mode="single_step",
            target_node_id="m1",
            allow_pause=False,
        )
        result = remote.invoke(step)
        assert result.status == "SUCCEEDED", result.error
        assert json.loads(result.outputs_json)["text"] == "Hello echo:prep:studio"
        with sqlite_session_factory() as db:
            row = db.scalars(
                select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.workflow_run_id == step.run_id)
            ).one()
            assert row.node_id == "m1"
            assert row.triggered_from == WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP

        secret = "draft-credential-value-12345"
        with sqlite_session_factory.begin() as db:
            upstream = db.scalars(
                select(WorkflowDraftVariable).where(
                    WorkflowDraftVariable.app_id == ids.app,
                    WorkflowDraftVariable.user_id == account_id,
                    WorkflowDraftVariable.node_id == "t1",
                    WorkflowDraftVariable.name == "output",
                )
            ).one()
            upstream.set_value(SecretSegment(value=secret))
        step.run_id = str(uuid4())
        protected = remote.invoke(step)
        assert protected.status == "SUCCEEDED", protected.error
        assert json.loads(protected.outputs_json)["text"] == "Hello echo:***"
        assert secret.encode() not in protected.SerializeToString()

        execution = WorkflowService(sqlite_session_factory).run_draft_workflow_node(
            app_model=app_row,
            draft_workflow=draft_wf,
            account=account,
            node_id="m1",
            user_inputs={},
        )
        assert execution.node_id == "m1"
        assert execution.workflow_run_id not in (run1, run2, step.run_id)
        assert json.loads(execution.outputs or "{}")["text"] == "Hello echo:***"

        with sqlite_session_factory.begin() as db:
            draft = db.get_one(Workflow, ids.rev)
            draft.graph = json.dumps(
                {
                    "nodes": [
                        {
                            "id": "aggregate",
                            "data": {
                                "type": "variable-aggregator",
                                "title": "Credential",
                                "output_type": "string",
                                "variables": [["t1", "output"]],
                            },
                        }
                    ],
                    "edges": [],
                }
            )
        with sqlite_session_factory() as db:
            draft = db.get_one(Workflow, ids.rev)
        aggregate = WorkflowService(sqlite_session_factory).run_draft_workflow_node(
            app_model=app_row,
            draft_workflow=draft,
            account=account,
            node_id="aggregate",
            user_inputs={},
        )
        assert aggregate.outputs_dict == {"output": "*" * 20}
        with sqlite_session_factory() as db:
            saved = db.scalars(
                select(WorkflowDraftVariable).where(
                    WorkflowDraftVariable.app_id == ids.app,
                    WorkflowDraftVariable.node_id == "aggregate",
                )
            ).one()
            assert saved.get_value(session=db) == SecretSegment(value=secret)
            assert saved.node_execution_id == aggregate.id


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_m6_human_input_v2_multinode_template_and_editable_inputs(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Human Input v2 runs inside multi-node graphs with templated form_content, editable inputs, and downstream LLM."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant_id, token: token)

    def render_tpl(_run: Run, _tpl: str, inputs: dict[str, JsonValue]) -> str:
        return f"Proposal:{inputs['topic']}"

    ids = _Ids.fresh()
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "topic", "label": "Topic", "required": True}],
                },
            },
            {
                "id": "prep",
                "data": {
                    "type": "template-transform",
                    "title": "Prepare",
                    "template": "Proposal:{{ topic }}",
                    "variables": [{"variable": "topic", "value_selector": ["s", "topic"]}],
                },
            },
            {
                "id": "h",
                "data": {
                    "type": "human-input",
                    "version": "2",
                    "title": "Review",
                    "form_content": "Please review {{#prep.output#}}\n\nNote: {{#$output.reviewer_note#}}",
                    "inputs": [
                        {
                            "type": "paragraph",
                            "output_variable_name": "reviewer_note",
                            "default": {"type": "constant", "value": "default"},
                        }
                    ],
                    "recipients_spec": [{"type": "initiator"}],
                    "message_template": {"subject": "Review", "body": "Open {{#url#}}"},
                    "debug_mode": {"enabled": False, "channels": []},
                    "user_actions": [{"id": "approve", "title": "Approve"}],
                },
            },
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "Finalize",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "note={{#h.reviewer_note#}}"}],
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "note", "value_selector": ["h", "reviewer_note"]},
                        {"variable": "reply", "value_selector": ["m", "text"]},
                        {"variable": "rendered", "value_selector": ["h", "__rendered_content"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "prep"},
            {"source": "prep", "target": "h"},
            {"source": "h", "sourceHandle": "approve", "target": "m"},
            {"source": "m", "target": "e"},
        ],
    }
    _seed_graph(sqlite_session_factory, ids, graph)
    with _standalone_runner(sqlite_session_factory, render_template=render_tpl, monkeypatch=monkeypatch) as (
        remote,
        _,
        _,
    ):
        run_id = str(uuid4())
        req = _embedded(sqlite_session_factory, ids, run_id, {"topic": "M6-Release"}).request()
        req.allow_pause = True
        paused_events = list(remote.invoke_stream(req))
        assert paused_events[-1].event_type == "workflow_paused", paused_events
        paused = paused_events[-1].workflow_paused
        assert paused.form_id

        repo = DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory)
        entity = repo.get_workflow_pause(run_id)
        assert entity is not None
        prepared = load_workflow_pause_snapshot(entity, session_factory=sqlite_session_factory).v2_forms[paused.form_id]
        assert prepared.form_token is not None
        token = prepared.form_token.get_secret_value()

        # Submit editable form input + action, which resumes the multi-node run on the standalone runner!
        service = HumanInputSubmissionService(session_factory=sqlite_session_factory)
        service.submit_service_api_form(
            actor=ServiceAPIFormActor(TenantId(ids.tenant), ids.app),
            end_user_id=ids.user,
            form_token=token,
            action="approve",
            inputs={"reviewer_note": "Ship it!"},
        )
        resumed = list(
            remote.attach_event_stream(
                app.AttachStreamRequest(
                    app_id=ids.app, run_id=run_id, after_seq=paused_events[-1].seq, tenant_id=ids.tenant
                )
            )
        )
        assert resumed[-1].event_type == "workflow_finished", resumed
        final_outputs = json.loads(resumed[-1].workflow_finished.outputs_json)
        assert final_outputs["note"] == "Ship it!"
        assert final_outputs["reply"] == "Hello note=Ship it!"
        assert "Proposal:M6-Release" in final_outputs["rendered"]


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_phase1_app_features_surfaces_pinned_version_and_single_container_runner_parity(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify chat features, tracing, OpenAPI, pinned versions, and single iteration."""
    from dify_runner_core.constants import RuntimeExecutionMode

    from adapters.app_runner.requests import chatflow_request, draft_workflow_request
    from models.account import Account, TenantAccountJoin
    from models.workflow import WorkflowNodeExecutionModel as NodeRow
    from models.workflow import WorkflowNodeExecutionTriggeredFrom

    monkeypatch.setattr(dify_config, "MODERATION_BUFFER_SIZE", 8)

    llm_calls: list[str] = []
    named_convs: list[tuple[str, str]] = []
    finished_traces: list[tuple[str, str, str]] = []

    def streaming_llm(_run: Run, _model: ChatModel, messages: list[Message]) -> Iterator[str | ModelChunkData]:
        prompt = str(messages[-1].content)
        llm_calls.append(prompt)
        if "LEAK" in prompt:
            yield from ("SEC", "RET_", "LEAK", "_END")
        else:
            yield f"Echo:{prompt}"

    def moderate_out(_run: Run, text: str) -> ModerateResult:
        if "SECRET_LEAK" in text or "SEC" in text and "LEAK" in text:
            return ModerateResult(blocked=True, reason="direct_output", replacement="[REDACTED_BY_GUARD]")
        return ModerateResult(blocked=False)

    def annotation_lookup(
        _session: Session,
        _tenant_id: str,
        _app_id: str,
        _message: object,
        query: str,
        _user_id: str,
        _invoke_from: str,
    ) -> dict[str, JsonValue] | None:
        if query == "faq:pricing":
            return {
                "answer": "Cached FAQ Answer",
                "chat_metadata": {
                    "annotation_reply": {
                        "id": "ann-1",
                        "account": {"id": "acc-1", "name": "Support Bot"},
                    }
                },
            }
        return None

    def on_new_conv(_run: Run, conv_id: str, _msg_id: str, query: str, _extras: dict[str, JsonValue]) -> None:
        named_convs.append((conv_id, query))

    def on_finished(run: Run, conv_id: str, msg_id: str, _tokens: int, _extras: dict[str, JsonValue]) -> None:
        finished_traces.append((run.run_id, conv_id, msg_id))

    ids = _Ids.fresh()
    pinned_rev = str(uuid4())
    draft_rev = str(uuid4())
    account_id = str(uuid4())

    chat_graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "ChatLLM",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "{{#sys.query#}}"}],
                    "context": {"enabled": False},
                    "vision": {"enabled": False},
                },
            },
            {"id": "ans", "data": {"type": "answer", "title": "Answer", "answer": "{{#m.text#}}"}},
        ],
        "edges": [{"source": "s", "target": "m"}, {"source": "m", "target": "ans"}],
    }
    pinned_chat_graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {"id": "ans", "data": {"type": "answer", "title": "Answer", "answer": "PINNED_V1:{{#sys.query#}}"}},
        ],
        "edges": [{"source": "s", "target": "ans"}],
    }
    iter_draft_graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "iter1",
                "data": {
                    "type": "iteration",
                    "title": "Iter",
                    "iterator_selector": ["upstream_node", "items"],
                    "output_selector": ["sub_tpl", "output"],
                    "output_type": "array[string]",
                    "start_node_id": "iter_start",
                },
            },
            {
                "id": "iter_start",
                "parentId": "iter1",
                "data": {"type": "iteration-start", "title": "IterStart", "isInIteration": True},
            },
            {
                "id": "sub_tpl",
                "parentId": "iter1",
                "data": {
                    "type": "template-transform",
                    "title": "SubTpl",
                    "isInIteration": True,
                    "iteration_id": "iter1",
                    "template": "item={{ x }}",
                    "variables": [{"variable": "x", "value_selector": ["iter1", "item"]}],
                },
            },
            {"id": "ans", "data": {"type": "answer", "title": "Answer", "answer": "done"}},
        ],
        "edges": [
            {"source": "s", "target": "iter1"},
            {"source": "iter_start", "target": "sub_tpl"},
            {"source": "iter1", "target": "ans"},
        ],
    }

    features_json = json.dumps(
        {
            "annotation_reply": {"enabled": True},
            "sensitive_word_avoidance": {"enabled": True, "type": "keywords", "config": {"keywords": "SECRET_LEAK"}},
        }
    )

    with sqlite_session_factory.begin() as db:
        app_row = App(
            tenant_id=ids.tenant,
            name="FullFeatureChat",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=True,
            enable_api=True,
            workflow_id=ids.rev,
        )
        app_row.id = ids.app
        wf_current = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version="2026-12-30 10:00:00",
            graph=json.dumps(chat_graph),
            features=features_json,
            created_by=account_id,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        wf_current.id = ids.rev
        wf_pinned = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version="2026-12-29 10:00:00",
            graph=json.dumps(pinned_chat_graph),
            features="{}",
            created_by=account_id,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        wf_pinned.id = pinned_rev
        wf_draft = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(iter_draft_graph),
            features="{}",
            created_by=account_id,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        wf_draft.id = draft_rev
        end_user = EndUser(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=EndUserType.SERVICE_API,
            session_id="feat-user",
        )
        end_user.id = ids.user
        acc = Account(name="Dev", email="dev@example.test")
        acc.id = account_id
        join = TenantAccountJoin(tenant_id=ids.tenant, account_id=account_id, role="owner")
        db.add_all([app_row, wf_current, wf_pinned, wf_draft, end_user, acc, join])

    def render_tpl(_run: Run, _tpl: str, inputs: dict[str, JsonValue]) -> str:
        return f"item={inputs['x']}"

    with _standalone_runner(
        sqlite_session_factory,
        stream_model=streaming_llm,
        render_template=render_tpl,
        moderate_output=moderate_out,
        query_annotation_reply=annotation_lookup,
        on_new_conversation=on_new_conv,
        on_run_finished=on_finished,
        monkeypatch=monkeypatch,
    ) as (remote, _, _):
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            wf_current = db.get_one(Workflow, ids.rev)
            wf_pinned = db.get_one(Workflow, pinned_rev)
            wf_draft = db.get_one(Workflow, draft_rev)
            end_user = db.get_one(EndUser, ids.user)
            acc = db.get_one(Account, account_id)

        # 1. Annotation reply short-circuits without calling LLM, fires auto_generate_name & trace finisher
        run_ann = str(uuid4())
        req_ann = chatflow_request(
            app=app_row,
            workflow=wf_current,
            user=end_user,
            args={"inputs": {}, "query": "faq:pricing"},
            run_id=run_ann,
            extras_json=b'{"auto_generate_name":true}',
        )
        res_ann = remote.invoke(req_ann)
        assert res_ann.status == "SUCCEEDED"
        assert res_ann.answer == "Cached FAQ Answer"
        assert llm_calls == []
        assert len(named_convs) == 1
        assert named_convs[0][1] == "faq:pricing"
        assert json.loads(res_ann.metadata_json)["annotation_reply"]["id"] == "ann-1"
        assert any(r[0] == run_ann for r in finished_traces)

        # 2. Buffered streaming output moderation never leaks raw SECRET_LEAK tokens on SSE
        run_mod = str(uuid4())
        req_mod = chatflow_request(
            app=app_row,
            workflow=wf_current,
            user=end_user,
            args={"inputs": {}, "query": "trigger LEAK", "conversation_id": res_ann.conversation_id},
            run_id=run_mod,
            extras_json=b'{"auto_generate_name":true}',
        )
        stream_evs = list(remote.invoke_stream(req_mod))
        # Turn 2 on existing conversation must NOT trigger auto_generate_name again
        assert len(named_convs) == 1
        emitted_chunks = [ev.message.answer for ev in stream_evs if ev.WhichOneof("event") == "message"] + [
            ev.message_replace.answer for ev in stream_evs if ev.WhichOneof("event") == "message_replace"
        ]
        assert not any("LEAK" in c or "SEC" in c for c in emitted_chunks), emitted_chunks
        assert "[REDACTED_BY_GUARD]" in emitted_chunks

        # 3. Pinned historical version via InvokeFrom.OPENAPI with Account caller
        run_pin = str(uuid4())
        req_pin = chatflow_request(
            app=app_row,
            workflow=wf_pinned,
            user=acc,
            args={"inputs": {}, "query": "hello-v1"},
            run_id=run_pin,
            invoke_from=InvokeFrom.OPENAPI,
        )
        res_pin = remote.invoke(req_pin)
        assert res_pin.status == "SUCCEEDED"
        assert res_pin.answer == "PINNED_V1:hello-v1"

        # 4. Studio single_iteration execution on Chatflow draft (creates no Conversation/Message, marks SINGLE_STEP)
        run_iter = str(uuid4())
        req_iter = draft_workflow_request(
            app=app_row,
            workflow=wf_draft,
            account=acc,
            args={"inputs": {"iter1.input_selector": ["a", "b"]}},
            run_id=run_iter,
            root_node_id="iter1",
            execution_mode=RuntimeExecutionMode.SINGLE_ITERATION,
            allow_pause=False,
        )
        res_iter = remote.invoke(req_iter)
        assert res_iter.status == "SUCCEEDED", res_iter.error
        assert res_iter.conversation_id == ""
        assert json.loads(res_iter.outputs_json) == {}
        with sqlite_session_factory() as db:
            node_rows = list(db.scalars(select(NodeRow).where(NodeRow.workflow_run_id == run_iter)).all())
            assert node_rows
            assert all(r.triggered_from == WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP for r in node_rows)
            iter_row = next(r for r in node_rows if r.node_id == "iter1")
            assert json.loads(iter_row.outputs or "{}") == {"output": ["item=a", "item=b"]}


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_phase2_sys_files_remote_url_multimodal_vision_http_upload_and_tool_files(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify local and remote files, vision prompts, HTTP binary output, and tool files."""
    import base64

    from adapters.app_runner.requests import chatflow_request
    from extensions.ext_storage import storage
    from libs.datetime_utils import naive_utc_now
    from models.enums import CreatorUserRole, MessageFileBelongsTo
    from models.model import MessageFile, UploadFile
    from models.tools import ToolFile
    from services.app_runtime import (
        HttpProxyResponseData,
        StoredFileData,
        ToolOutputEvent,
    )

    monkeypatch.setattr(dify_config, "FILES_URL", "https://files.example.test")

    local_png = b"\x89PNG\r\n\x1a\nLOCAL_VISION_BYTES"
    remote_png = b"\x89PNG\r\n\x1a\nREMOTE_VISION_BYTES"
    http_out_png = b"\x89PNG\r\n\x1a\nHTTP_GENERATED_PNG"
    mem_storage: dict[str, bytes] = {"uploads/local-vision.png": local_png}

    def fake_load_stream(key: str) -> Iterator[bytes]:
        yield mem_storage[key]

    monkeypatch.setattr(storage, "load_stream", fake_load_stream)

    def fake_read_remote_url(_run: Run, url: str) -> Iterator[bytes]:
        assert url == "https://cdn.example.test/chart.png"
        yield remote_png

    written_tool_files: list[tuple[str, str, bytes]] = []

    def fake_write_tool_file(_run: Run, name: str, mime_type: str, data: bytes) -> StoredFileData:
        written_tool_files.append((name, mime_type, data))
        with sqlite_session_factory.begin() as db:
            tool_file = ToolFile(
                tenant_id=_run.revision.tenant_id,
                user_id=_run.end_user_id,
                conversation_id=None,
                file_key="tools/http.png",
                mimetype=mime_type,
                name=name,
                size=len(data),
            )
            db.add(tool_file)
            db.flush()
            tf_id = tool_file.id
        return StoredFileData(
            file_id=tf_id,
            name=name,
            mime_type=mime_type,
            size_bytes=len(data),
            extension=".png",
            url=f"https://files.example.test/files/tools/{tf_id}.png?sign=http-ok",
            transfer_method="tool_file",
            file_type="image",
        )

    def fake_http_proxy(_run: Run, req: HttpProxyRequestData) -> HttpProxyResponseData:
        # HTTP node uploads the local_file as binary body and receives a binary PNG back!
        assert req.body == local_png
        return HttpProxyResponseData(
            status_code=200,
            headers=(("Content-Type", "image/png"),),
            body=http_out_png,
        )

    tool_file_id = str(uuid4())

    def fake_tool_stream(_run: Run, spec: TextTool, params: dict[str, JsonValue]) -> Iterator[str | ToolOutputEvent]:
        assert spec.node_id == "img_tool"
        # Tool parameter receives serialized file dict!
        assert isinstance(params.get("src"), dict)
        yield ToolOutputEvent(
            event_type="image_link",
            text=f"/files/tools/{tool_file_id}.png",
            payload={
                "tool_file_id": tool_file_id,
                "file_info": {
                    "tool_file_id": tool_file_id,
                    "filename": "rendered.png",
                    "mime_type": "image/png",
                    "extension": ".png",
                    "size": 42,
                    "signed_url": f"https://files.example.test/files/tools/{tool_file_id}.png?sign=tool-ok",
                    "type": "image",
                },
            },
        )

    captured_vision_b64: list[str] = []

    def vision_llm(_run: Run, _model: ChatModel, messages: list[Message]) -> Iterator[str]:
        for msg in messages:
            if isinstance(msg.content, list):
                for part in msg.content:
                    if part.get("type") == "image" and isinstance(part.get("base64_data"), str):
                        captured_vision_b64.append(part["base64_data"])
        yield f"Saw {len(captured_vision_b64)} images"

    ids = _Ids.fresh()
    upload_id = str(uuid4())
    chat_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {
                            "type": "file",
                            "variable": "doc_img",
                            "label": "Image",
                            "required": True,
                            "allowed_file_types": ["image"],
                            "allowed_file_upload_methods": ["local_file", "remote_url"],
                        }
                    ],
                },
            },
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "VisionLLM",
                    "model": {"provider": "test", "name": "vision-model", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "Inspect {{#sys.query#}}"}],
                    "context": {"enabled": False},
                    "vision": {
                        "enabled": True,
                        "configs": {"variable_selector": ["sys", "files"], "detail": "high"},
                    },
                },
            },
            {
                "id": "http_dl",
                "data": {
                    "type": "http-request",
                    "title": "UploadAndRender",
                    "method": "post",
                    "url": "https://api.example.test/render.png",
                    "authorization": {"type": "no-auth", "config": None},
                    "headers": "",
                    "params": "",
                    "body": {
                        "type": "binary",
                        "data": [{"key": "", "type": "file", "value": "", "file": ["s", "doc_img"]}],
                    },
                },
            },
            {
                "id": "img_tool",
                "data": {
                    "type": "tool",
                    "title": "BadgeTool",
                    "provider_type": "builtin",
                    "provider_id": "painter",
                    "provider_name": "painter",
                    "tool_name": "make_badge",
                    "tool_label": "Badge",
                    "tool_configurations": {},
                    "tool_parameters": {"src": {"type": "variable", "value": ["s", "doc_img"]}},
                },
            },
            {
                "id": "ans",
                "data": {
                    "type": "answer",
                    "title": "Answer",
                    "answer": "{{#m.text#}} | {{#http_dl.files#}} | {{#img_tool.files#}}",
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "m"},
            {"source": "m", "target": "http_dl"},
            {"source": "http_dl", "target": "img_tool"},
            {"source": "img_tool", "target": "ans"},
        ],
    }

    with sqlite_session_factory.begin() as db:
        app_row = App(
            tenant_id=ids.tenant,
            name="VisionChat",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=True,
            enable_api=True,
            workflow_id=ids.rev,
        )
        app_row.id = ids.app
        wf = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version="2026-12-30 11:00:00",
            graph=json.dumps(chat_graph),
            features=json.dumps({"file_upload": {"enabled": True, "allowed_file_types": ["image"]}}),
            created_by=str(uuid4()),
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        wf.id = ids.rev
        eu = EndUser(tenant_id=ids.tenant, app_id=ids.app, type=EndUserType.SERVICE_API, session_id="vision-eu")
        eu.id = ids.user
        uf = UploadFile(
            tenant_id=ids.tenant,
            storage_type="local",
            key="uploads/local-vision.png",
            name="local-vision.png",
            size=len(local_png),
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.END_USER,
            created_by=ids.user,
            created_at=naive_utc_now(),
            used=False,
        )
        uf.id = upload_id
        generated = ToolFile(
            tenant_id=ids.tenant,
            user_id=ids.user,
            conversation_id=None,
            file_key="tools/generated.png",
            mimetype="image/png",
            name="generated.png",
        )
        generated.id = tool_file_id
        db.add_all([app_row, wf, eu, uf, generated])

    with _standalone_runner(
        sqlite_session_factory,
        stream_model=vision_llm,
        stream_tool=fake_tool_stream,
        http_proxy=fake_http_proxy,
        write_tool_file=fake_write_tool_file,
        read_remote_url=fake_read_remote_url,
        monkeypatch=monkeypatch,
    ) as (remote, _, _):
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            wf = db.get_one(Workflow, ids.rev)
            eu = db.get_one(EndUser, ids.user)

        run_id = str(uuid4())
        top_files = [
            {
                "type": "image",
                "transfer_method": "local_file",
                "upload_file_id": upload_id,
                "filename": "local-vision.png",
                "extension": ".png",
                "mime_type": "image/png",
                "size": len(local_png),
            },
            {
                "type": "image",
                "transfer_method": "remote_url",
                "url": "https://cdn.example.test/chart.png",
                "filename": "chart.png",
                "extension": ".png",
                "mime_type": "image/png",
            },
        ]
        req = chatflow_request(
            app=app_row,
            workflow=wf,
            user=eu,
            args={
                "inputs": {
                    "doc_img": {
                        "type": "image",
                        "transfer_method": "local_file",
                        "upload_file_id": upload_id,
                    }
                },
                "query": "analyze charts",
                "files": top_files,
            },
            run_id=run_id,
        )
        evs = list(remote.invoke_stream(req))
        assert evs[-1].WhichOneof("event") == "message_end", evs
        wf_evs = [e for e in evs if e.WhichOneof("event") == "workflow_finished"]
        assert len(wf_evs) == 1
        assert wf_evs[0].workflow_finished.status == "succeeded", wf_evs[0].workflow_finished.error

        # 1. Both sys.files images (local_file + remote_url) reached Vision LLM as base64 content!
        assert captured_vision_b64 == [
            base64.b64encode(local_png).decode("ascii"),
            base64.b64encode(remote_png).decode("ascii"),
        ]

        # 2. HTTP binary response was saved via WriteToolFileStream
        assert len(written_tool_files) == 1
        assert written_tool_files[0][2] == http_out_png

        # 3. Two MESSAGE_FILE SSE events emitted for assistant files (HTTP output + Tool output) with signed URLs
        mf_events = [e.message_file for e in evs if e.WhichOneof("event") == "message_file"]
        assert len(mf_events) == 2
        assert mf_events[0].belongs_to == "assistant"
        assert "sign=http-ok" in mf_events[0].url
        assert "sign=tool-ok" in mf_events[1].url

        # 4. Both USER (2 sys.files) and ASSISTANT (2 generated tool files) MessageFile rows persisted in DB!
        with sqlite_session_factory() as db:
            persisted_mfs = list(db.scalars(select(MessageFile)).all())
            user_mfs = [m for m in persisted_mfs if m.belongs_to == MessageFileBelongsTo.USER]
            asst_mfs = [m for m in persisted_mfs if m.belongs_to == MessageFileBelongsTo.ASSISTANT]
            assert len(user_mfs) == 2
            assert len(asst_mfs) == 2


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_plugin_agent_uses_host_strategy_and_runner_variables(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from flask import Flask

    from adapters.app_runner.selector import RunnerInputs, selected_request
    from app_runtime_server import build_agent_node_stream
    from core.agent.plugin_entities import AgentStrategyParameter
    from core.tools.entities.tool_entities import ToolInvokeMessage
    from core.workflow.nodes.agent.plugin_strategy_adapter import (
        PluginAgentStrategyPresentationProvider,
        PluginAgentStrategyResolver,
    )

    data: dict[str, object] = {
        "type": "agent",
        "title": "Agent",
        "agent_strategy_provider_name": "test/provider",
        "agent_strategy_name": "react",
        "error_strategy": "default-value",
        "default_value": [{"key": "text", "type": "string", "value": "unavailable"}],
        "agent_parameters": {
            "query": {"type": "variable", "value": ["s", "name"]},
            "prompt": {"type": "mixed", "value": "Hello {{#s.name#}}"},
        },
    }
    graph = {
        "nodes": [
            cast(list[object], _start_end_graph()["nodes"])[0],
            {"id": "strategy", "data": data},
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "answer", "value_selector": ["strategy", "text"]},
                    ],
                },
            },
        ],
        "edges": [{"source": "s", "target": "strategy"}, {"source": "strategy", "target": "e"}],
    }
    calls = []

    class Strategy:
        def get_parameters(self):
            return [AgentStrategyParameter.model_construct(name=name, type="string") for name in ("query", "prompt")]

        def invoke(self, *, params, user_id, app_id, conversation_id, credentials):
            calls.append((params, user_id, app_id, conversation_id, credentials.tool_credentials))
            if params["query"] == "fail":
                raise RuntimeError("Strategy unavailable")
            return iter(
                [
                    ToolInvokeMessage(
                        type=ToolInvokeMessage.MessageType.TEXT,
                        message=ToolInvokeMessage.TextMessage(text=params["prompt"]),
                    )
                ]
            )

    def resolve(_self, *, tenant_id, agent_strategy_provider_name, agent_strategy_name):
        assert (tenant_id, agent_strategy_provider_name, agent_strategy_name) == (ids.tenant, "test/provider", "react")
        return Strategy()

    monkeypatch.setattr(PluginAgentStrategyResolver, "resolve", resolve)
    monkeypatch.setattr(PluginAgentStrategyPresentationProvider, "get_icon", lambda *_args, **_kwargs: "icon")
    with _standalone_runner(
        sqlite_session_factory,
        monkeypatch=monkeypatch,
        stream_agent_node=build_agent_node_stream(Flask(__name__), sqlite_session_factory),
    ) as (remote, _, _):
        for version in ("1", "2", None):
            ids = _Ids.fresh()
            if version:
                data["version"] = version
            else:
                data.pop("version")
            _seed_graph(sqlite_session_factory, ids, graph)
            run_id = str(uuid4())
            with sqlite_session_factory() as db:
                request = selected_request(
                    app=db.get_one(App, ids.app),
                    workflow=db.get_one(Workflow, ids.rev),
                    user=db.get_one(EndUser, ids.user),
                    args={"inputs": {"name": "Runner"}},
                    run_id=run_id,
                    generator_factory=RunnerInputs,
                    session_factory=sqlite_session_factory,
                )
            assert request is not None
            result = remote.invoke(request)
            assert json.loads(result.outputs_json or "{}") == {"answer": "Hello Runner"}, result
            assert calls.pop() == ({"query": "Runner", "prompt": "Hello Runner"}, ids.user, ids.app, None, {})
            with sqlite_session_factory() as db:
                assert db.get_one(WorkflowRun, run_id).status == "succeeded"
        request.run_id = str(uuid4())
        request.inputs_json = b'{"name":"fail"}'
        result = remote.invoke(request)
        assert json.loads(result.outputs_json or "{}") == {"answer": "unavailable"}, result
        assert calls.pop()[0]["query"] == "fail"
        with sqlite_session_factory() as db:
            assert db.get_one(WorkflowRun, request.run_id).status == "partial-succeeded"
    assert not calls


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_standalone_agent_preview_has_caller_without_workflow_run(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from adapters.app_runner.preview import run_preview
    from adapters.app_runner.requests import draft_workflow_request
    from enums.creator import CreatorUserRole
    from graphon.entities import WorkflowNodeExecution
    from models.account import Account, TenantAccountJoin, TenantAccountRole
    from models.workflow import WorkflowNodeExecutionModel as NodeRow
    from models.workflow import WorkflowNodeExecutionTriggeredFrom
    from services.app_runtime import AgentNodeEventData

    ids = _Ids.fresh()
    _seed_graph(
        sqlite_session_factory,
        ids,
        {
            "nodes": [
                {
                    "id": "agent",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "title": "Agent",
                        "agent_node_kind": "dify_agent",
                        "agent_task": "Confirm",
                    },
                }
            ],
            "edges": [],
        },
    )
    uid = str(uuid4())
    with sqlite_session_factory.begin() as db:
        account = Account(name="Dev", email=f"{uid}@example.test")
        db.add(account)
        db.flush()
        db.add(TenantAccountJoin(tenant_id=ids.tenant, account_id=account.id, role=TenantAccountRole.OWNER))
        workflow = db.get_one(Workflow, ids.rev)
        workflow.version = Workflow.VERSION_DRAFT
        request = draft_workflow_request(
            app=db.get_one(App, ids.app),
            workflow=workflow,
            account=account,
            args={"inputs": {}},
            run_id=uid,
            execution_mode="single_step",
            target_node_id="agent",
            allow_pause=False,
        )
        request.actor.invoke_from = "preview"
        db.add(
            NodeRow(
                id=uid,
                node_execution_id=uid,
                workflow_id=ids.rev,
                tenant_id=ids.tenant,
                app_id=ids.app,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
                node_id="agent",
                node_type="agent",
                index=1,
                title="Agent",
                created_by=account.id,
                created_by_role=CreatorUserRole.ACCOUNT,
                status="running",
            )
        )

    def agent(run, *_args):
        assert run.run_id == uid
        yield AgentNodeEventData(
            event_type="completed",
            payload={
                "status": "succeeded",
                "inputs": {},
                "outputs": {"text": "done"},
            },
        )

    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch, stream_agent_node=agent):
        result = run_preview(
            request,
            WorkflowNodeExecution(
                id=uid,
                workflow_id=ids.rev,
                index=1,
                node_id="agent",
                node_type="agent",
                title="Agent",
                created_at=naive_utc_now(),
            ),
        )
        assert result.outputs == {"text": "done"}, result
    with sqlite_session_factory() as db:
        assert db.get(WorkflowRun, uid) is None


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
@pytest.mark.parametrize("order", ["external_only", "external_first", "approval_first"])
def test_external_agent_resumes_same_execution(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    account_application_services,
    monkeypatch: pytest.MonkeyPatch,
    order: str,
) -> None:
    """A parallel approval and external result must both settle before reentering the original execution."""
    from dataclasses import replace
    from datetime import UTC, datetime

    import httpx
    from celery.contrib.testing.app import TestApp, setup_default_app

    from adapters.app_runner.remote_application import RemoteApplication
    from adapters.app_runner.selector import RunnerInputs, selected_request
    from adapters.external_agents.transport import SSRFRequester
    from app_runtime_server import build_agent_node_stream
    from extensions.application_services.app_runner import dispatch_external_wait
    from extensions.application_services.external_agents import build_external_agent_services
    from models.agent import (
        Agent,
        AgentKind,
        AgentScope,
        AgentSource,
        WorkflowAgentBindingType,
        WorkflowAgentNodeBinding,
    )
    from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead, ExternalAgentInvocation
    from repositories.workspace.workspace_repository import WorkspaceRepository
    from tests.helpers.unit.config_override import apply_config_overrides

    apply_config_overrides(monkeypatch, EXTERNAL_AGENTS_ENABLED=True, EXTERNAL_AGENTS_QUEUE=f"runner-{uuid4()}")
    base = account_application_services
    external = build_external_agent_services(
        sessions=sqlite_session_factory,
        workspaces=WorkspaceRepository(sqlite_session_factory),
        rbac=base.rbac,
        tracing=base.tracing,
        files=base.files,
    )
    host_app = Flask(__name__)
    host_app.extensions["application_services"] = replace(base, external_agents=external)
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(type(execution.db), "engine", property(lambda _: sqlite_engine))
    repo = DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory)
    monkeypatch.setattr(
        execution.WorkflowRepositoryFactory, "create_api_workflow_run_repository", lambda *_a, **_k: repo
    )
    mixed = order != "external_only"
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    monkeypatch.setattr(storage, "delete", lambda key: objects.pop(key, None))
    ids = _Ids.fresh()
    _seed_graph(
        sqlite_session_factory,
        ids,
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
                {
                    "id": "a",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "title": "Agent",
                        "agent_node_kind": "external_a2a",
                        "agent_task": "Confirm",
                    },
                },
                *([cast(list[object], _human_input_graph()["nodes"])[1]] if mixed else []),
                {
                    "id": "e",
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [
                            {"variable": "result", "value_selector": ["a", "text"]},
                            *([{"variable": "decision", "value_selector": ["h", "__action_id"]}] if mixed else []),
                        ],
                    },
                },
            ],
            "edges": [
                {"source": "s", "target": "a"},
                {"source": "a", "target": "e"},
                *(
                    [{"source": "s", "target": "h"}, {"source": "h", "target": "e", "sourceHandle": "approve"}]
                    if mixed
                    else []
                ),
            ],
        },
    )
    with sqlite_session_factory.begin() as db:
        agent = Agent(
            tenant_id=ids.tenant,
            name="Remote",
            scope=AgentScope.ROSTER,
            source=AgentSource.ROSTER,
            agent_kind=AgentKind.EXTERNAL_A2A,
        )
        db.add(agent)
        db.flush()
        revision_id = str(uuid4())
        db.add(
            ExternalAgentConnectionRevision(
                id=revision_id,
                tenant_id=ids.tenant,
                agent_id=agent.id,
                endpoint="https://example.test",
                interface_url="https://example.test/a2a",
                auth_type="none",
                credential_ciphertext=None,
                agent_card={"defaultInputModes": ["text/plain"]},
                capabilities={"streaming": False},
                fingerprint="a" * 64,
                auth_check="not_exercised",
                created_by=db.get_one(Workflow, ids.rev).created_by,
                verified_at=naive_utc_now(),
            )
        )
        db.add(ExternalAgentHead(agent_id=agent.id, tenant_id=ids.tenant, active_connection_revision_id=revision_id))
        db.add(
            WorkflowAgentNodeBinding(
                tenant_id=ids.tenant,
                app_id=ids.app,
                workflow_id=ids.rev,
                workflow_version="1",
                node_id="a",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                agent_id=agent.id,
                node_job_config={},
                binding_epoch="epoch",
                external_job_config={"agent_task": "Confirm"},
            )
        )
    calls = []

    def respond(_self, method, url, **kwargs):
        calls.append((method, url, json.loads(kwargs["content"])))
        return httpx.Response(
            200,
            json={"message": {"messageId": "m", "contextId": "ctx", "role": "ROLE_AGENT", "parts": [{"text": "done"}]}},
        )

    monkeypatch.setattr(SSRFRequester, "request", respond)
    run_id = str(uuid4())
    with (
        TestApp(broker="memory://", backend="cache+memory://") as broker,
        setup_default_app(broker),
        _standalone_runner(
            sqlite_session_factory,
            monkeypatch=monkeypatch,
            stream_agent_node=build_agent_node_stream(host_app, sqlite_session_factory),
        ) as (remote, _, _),
    ):
        broker.set_default()
        with sqlite_session_factory() as db:
            request = selected_request(
                app=db.get_one(App, ids.app),
                workflow=db.get_one(Workflow, ids.rev),
                user=db.get_one(EndUser, ids.user),
                args={"inputs": {}},
                run_id=run_id,
                generator_factory=RunnerInputs,
                session_factory=sqlite_session_factory,
            )
        assert request is not None
        assert request.allow_pause
        host = RemoteApplication(session_factory=sqlite_session_factory)
        events = list(
            host._enrich_stream_events(
                remote.invoke_stream(request),
                tenant_id=request.actor.tenant_id,
                app_id=request.app_id,
                run_id=request.run_id,
            )
        )
        assert events[-1].HasField("workflow_paused"), events[-2:]
        with sqlite_session_factory() as db:
            invocation = db.scalars(
                select(ExternalAgentInvocation).where(ExternalAgentInvocation.workflow_run_id == run_id)
            ).one()
            wait_id = invocation.id
            execution_id = invocation.runtime_snapshot["identity"]["execution_id"]
            assert invocation.local_state == "waiting"

        def settle_external():
            for _ in range(2):
                commands = external.repository.claim_publishable_commands(now=datetime.now(UTC), limit=10)
                assert commands, "Expected a durable dispatch followed by a workflow wake"
                for scope, command in commands:
                    external.runtime.run_command(scope, command)
            with sqlite_session_factory() as db:
                row = db.get_one(ExternalAgentInvocation, wait_id)
                assert row.local_state == "succeeded", (row.error_code, row.error_message, calls)

        def approve():
            token = next(e.human_input_required.form_token for e in events if e.HasField("human_input_required"))
            HumanInputSubmissionService(session_factory=sqlite_session_factory).submit_service_api_form(
                actor=ServiceAPIFormActor(TenantId(ids.tenant), ids.app),
                end_user_id=ids.user,
                form_token=token,
                action="approve",
                inputs={},
            )

        if mixed:
            from services.app_runtime import UnsupportedWorkflowError

            with sqlite_session_factory.begin() as db:
                db.get_one(ExternalAgentInvocation, wait_id).workflow_run_id = str(uuid4())
            with pytest.raises(UnsupportedWorkflowError, match="does not belong"):
                dispatch_external_wait(run_id, sessions=sqlite_session_factory)
            with sqlite_session_factory.begin() as db:
                db.get_one(ExternalAgentInvocation, wait_id).workflow_run_id = run_id
            first, last = (approve, settle_external) if order == "approval_first" else (settle_external, approve)
            first()
            with sqlite_session_factory() as db:
                assert db.get_one(WorkflowRun, run_id).status == "paused"
            assert len(calls) == int(order == "external_first")
            last()
        else:
            settle_external()
        resumed = list(
            remote.attach_event_stream(
                app.AttachStreamRequest(app_id=ids.app, run_id=run_id, after_seq=events[-1].seq, tenant_id=ids.tenant)
            )
        )
        assert resumed[-1].workflow_finished.status == "succeeded", resumed[-1]
        if mixed:
            assert json.loads(resumed[-1].workflow_finished.outputs_json) == {"result": "done", "decision": "approve"}
        assert len(calls) == 1
        assert calls[0][0] == "POST"
        assert calls[0][2]["message"]["parts"] == [{"text": "Confirm", "mediaType": "text/plain"}]
        with sqlite_session_factory() as db:
            node = db.scalars(
                select(WorkflowNodeExecutionModel).where(
                    WorkflowNodeExecutionModel.workflow_run_id == run_id, WorkflowNodeExecutionModel.node_id == "a"
                )
            ).one()
            assert node.node_execution_id == execution_id
            assert node.status == "succeeded"


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_phase3_agent_v2_knowledge_v2_legacy_aggregator_and_unpinned_chatflow_workflow_tool(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Agent V2, Knowledge V2, legacy aggregation, and unpinned Chatflow tools."""
    from dify_app_proto.runtime.v1 import runtime_pb2 as rt
    from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc

    from adapters.app_runner.requests import chatflow_request
    from core.helper import encrypter
    from models.tools import WorkflowToolProvider
    from models.workflow import WorkflowNodeExecutionModel as NodeRow
    from models.workflow import WorkflowNodeExecutionTriggeredFrom
    from services.app_runtime import AgentNodeEventData, KnowledgeV2ResultData

    def passthrough(tenant_id: str, token: str) -> str:
        assert tenant_id
        return token

    monkeypatch.setattr(encrypter, "encrypt_token", passthrough)
    monkeypatch.setattr(encrypter, "decrypt_token", passthrough)

    ids = _Ids.fresh()
    child_app_id, child_wf_id, provider_id = str(uuid4()), str(uuid4()), str(uuid4())
    secret_plain = "TOP_SECRET_AGENT_TOKEN_99"
    seen_agent_secrets: dict[str, str] = {}
    seen_kr2_queries: list[str] = []

    def fake_retrieve_v2(
        _run: Run,
        _graph: str,
        node_id: str,
        _path: tuple[str, ...],
        query: str,
        _qfiles: list[JsonValue],
        manual_vars: dict[str, JsonValue],
    ) -> KnowledgeV2ResultData:
        assert node_id == "kr2"
        seen_kr2_queries.append(query)
        assert manual_vars.get("s.topic") == "architecture"
        return KnowledgeV2ResultData(
            inputs={"query": query},
            result_items=[
                {
                    "content": "KnowledgeFS v2 chunk body",
                    "title": "Architecture Spec",
                    "score": 0.94,
                    "dataset_id": "space-alpha",
                    "document_id": "doc-alpha",
                    "segment_id": "seg-alpha",
                }
            ],
            metrics={"total_items": 1, "spaces_queried": 1},
        )

    def fake_stream_agent_node(
        _run: Run,
        _graph: str,
        node_id: str,
        _exec_id: str,
        frame_id: str,
        _branch_path: list[JsonValue],
        _path: tuple[str, ...],
        entries: list[JsonValue],
        _upload_ids: tuple[str, ...],
        _tool_ids: tuple[str, ...],
    ) -> Iterator[AgentNodeEventData]:
        assert frame_id == "root"
        var_map: dict[tuple[str, str], JsonValue] = {}
        for item in entries:
            if isinstance(item, list) and len(item) >= 2 and isinstance(item[0], list) and len(item[0]) >= 2:
                var_map[(str(item[0][0]), str(item[0][1]))] = item[1]
        if node_id == "ag_dify":
            # Secret handle from LEGACY_VARIABLE_AGGREGATOR ('agg') MUST be expanded to plaintext in host!
            seen_agent_secrets["dify"] = str(var_map.get(("agg", "output")) or "")
            yield AgentNodeEventData(
                event_type="agent_log",
                payload={
                    "message_id": "log-1",
                    "label": "Agent Step 1",
                    "status": "succeeded",
                    "data": {"tool": "search"},
                },
            )
            yield AgentNodeEventData(
                event_type="text_chunk",
                text="DifyAgentHello ",
                payload={"selector": ["ag_dify", "text"], "is_final": False},
            )
            yield AgentNodeEventData(
                event_type="completed",
                payload={
                    "status": "succeeded",
                    "inputs": {"task": "route test"},
                    "outputs": {"text": "DifyAgentHello ", "structured_output": {"routed": True}},
                    "edge_source_handle": "route_ok",
                },
            )
        elif node_id == "ag_ext":
            yield AgentNodeEventData(
                event_type="completed",
                payload={
                    "status": "succeeded",
                    "inputs": {},
                    "outputs": {"text": "ExternalA2ADone"},
                },
            )
        else:
            raise AssertionError(f"Unexpected agent node {node_id}")

    def dummy_tool_stream(_run: Run, _spec: TextTool, _params: dict[str, JsonValue]) -> Iterator[str]:
        yield "unused"

    # Unpinned child Workflow-as-Tool (called from a root Chatflow, with form='form' default tool_configurations!)
    child_workflow_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "cs",
                "data": {
                    "type": "start",
                    "title": "ChildStart",
                    "variables": [
                        {"type": "text-input", "variable": "msg", "label": "Msg", "required": True},
                        {"type": "text-input", "variable": "prefix", "label": "Prefix", "required": True},
                    ],
                },
            },
            {
                "id": "ctpl",
                "data": {
                    "type": "variable-aggregator",
                    "title": "ChildJoin",
                    "output_type": "string",
                    "variables": [["cs", "msg"]],
                },
            },
            {
                "id": "cend",
                "data": {
                    "type": "end",
                    "title": "ChildEnd",
                    "outputs": [
                        {"variable": "pref", "value_selector": ["cs", "prefix"]},
                        {"variable": "body", "value_selector": ["ctpl", "output"]},
                    ],
                },
            },
        ],
        "edges": [{"source": "cs", "target": "ctpl"}, {"source": "ctpl", "target": "cend"}],
    }

    root_chat_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {"type": "text-input", "variable": "topic", "label": "Topic", "required": True},
                        {"type": "json_object", "variable": "meta", "label": "Meta", "required": False},
                    ],
                },
            },
            {
                "id": "agg",
                "data": {
                    "type": "variable-assigner",
                    "title": "LegacySecretPassThrough",
                    "output_type": "string",
                    "variables": [["env", "API_SECRET"]],
                },
            },
            {
                "id": "kr2",
                "data": {
                    "type": "knowledge-retrieval-v2",
                    "title": "KnowledgeFS",
                    "version": "1",
                    "control_space_ids": ["space-alpha"],
                    "query_variable_selector": ["sys", "query"],
                    "metadata_filtering_mode": "manual",
                    "metadata_filtering_conditions": {
                        "logical_operator": "and",
                        "conditions": [{"name": "domain", "comparison_operator": "is", "value": "{{#s.topic#}}"}],
                    },
                },
            },
            {
                "id": "ag_dify",
                "data": {
                    "type": "agent-v2",
                    "title": "DifyAgentV2",
                    "version": "2",
                    "agent_node_kind": "dify_agent",
                    "agent_task": "Use {{#agg.output#}}",
                    "agent_output_routes": {
                        "enabled": True,
                        "routes": [
                            {"id": "route_ok", "name": "OK"},
                            {"id": "route_skip", "name": "Skip"},
                        ],
                    },
                },
            },
            {
                "id": "ag_ext",
                "data": {
                    "type": "agent",
                    "title": "ExternalA2A",
                    "version": "2",
                    "agent_node_kind": "external_a2a",
                    "agent_task": "Confirm {{#ag_dify.text#}}",
                },
            },
            {
                "id": "wf_tool",
                "data": {
                    "type": "tool",
                    "title": "UnpinnedChatflowTool",
                    "provider_type": "workflow",
                    "provider_id": provider_id,
                    "provider_name": "sub_chat",
                    "tool_name": "sub_chat",
                    "tool_label": "SubChat",
                    "tool_configurations": {"prefix": "CFG"},
                    "tool_parameters": {"msg": {"type": "variable", "value": ["ag_ext", "text"]}},
                },
            },
            {
                "id": "skipped_ans",
                "data": {"type": "answer", "title": "Skipped", "answer": "SHOULD_NOT_RUN"},
            },
            {
                "id": "ans",
                "data": {
                    "type": "answer",
                    "title": "FinalAnswer",
                    "answer": "{{#ag_dify.text#}}|{{#wf_tool.pref#}}:{{#wf_tool.body#}}",
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "agg"},
            {"source": "agg", "target": "kr2"},
            {"source": "kr2", "target": "ag_dify"},
            {"source": "ag_dify", "sourceHandle": "route_ok", "target": "ag_ext"},
            {"source": "ag_dify", "sourceHandle": "route_skip", "target": "skipped_ans"},
            {"source": "ag_ext", "target": "wf_tool"},
            {"source": "wf_tool", "target": "ans"},
        ],
    }

    sec_var_id = str(uuid4())
    env_vars_map = {
        sec_var_id: {
            "id": sec_var_id,
            "name": "API_SECRET",
            "value_type": "secret",
            "value": secret_plain,
            "description": "",
        }
    }

    with sqlite_session_factory.begin() as db:
        child_app = App(
            tenant_id=ids.tenant,
            name="ChildWfTool",
            mode=AppMode.WORKFLOW,
            enable_site=False,
            enable_api=True,
            workflow_id=child_wf_id,
        )
        child_app.id = child_app_id
        child_wf = Workflow.new(
            tenant_id=ids.tenant,
            app_id=child_app_id,
            type=WorkflowType.WORKFLOW,
            version="2026-12-30 12:00:00",
            graph=json.dumps(child_workflow_graph),
            features="{}",
            created_by=str(uuid4()),
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        child_wf.id = child_wf_id
        wtp = WorkflowToolProvider(
            name="sub_chat",
            label="SubChat",
            icon="{}",
            app_id=child_app_id,
            tenant_id=ids.tenant,
            user_id=str(uuid4()),
            description="chatflow tool",
            parameter_configuration=json.dumps(
                [
                    {"name": "msg", "description": "m", "form": "llm"},
                    {"name": "prefix", "description": "p", "form": "form"},
                ]
            ),
            version="2026-12-30 12:00:00",
        )
        wtp.id = provider_id

        root_app = App(
            tenant_id=ids.tenant,
            name="Phase3Chat",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=True,
            enable_api=True,
            workflow_id=ids.rev,
        )
        root_app.id = ids.app
        root_wf = Workflow.new(
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.CHAT,
            version="2026-12-30 12:05:00",
            graph=json.dumps(root_chat_graph),
            features="{}",
            created_by=str(uuid4()),
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        root_wf.id = ids.rev
        root_wf._environment_variables = json.dumps(env_vars_map)
        eu = EndUser(tenant_id=ids.tenant, app_id=ids.app, type=EndUserType.SERVICE_API, session_id="p3-eu")
        eu.id = ids.user
        db.add_all([child_app, child_wf, wtp, root_app, root_wf, eu])

    with _standalone_runner(
        sqlite_session_factory,
        stream_tool=dummy_tool_stream,
        retrieve_v2=fake_retrieve_v2,
        stream_agent_node=fake_stream_agent_node,
        monkeypatch=monkeypatch,
    ) as (remote, _, host_port):
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            wf = db.get_one(Workflow, ids.rev)
            eu = db.get_one(EndUser, ids.user)

        run_id = str(uuid4())
        req = chatflow_request(
            app=app_row,
            workflow=wf,
            user=eu,
            args={"inputs": {"topic": "architecture", "meta": {"tier": 1}}, "query": "explain KnowledgeFS"},
            run_id=run_id,
        )
        evs = list(remote.invoke_stream(req))
        assert evs[-1].WhichOneof("event") == "message_end", evs
        wf_evs = [e for e in evs if e.WhichOneof("event") == "workflow_finished"]
        assert len(wf_evs) == 1
        assert wf_evs[0].workflow_finished.status == "succeeded", wf_evs[0].workflow_finished.error

        # 1. AgentLog SSE event was streamed!
        agent_logs = [e.agent_log for e in evs if e.WhichOneof("event") == "agent_log"]
        assert len(agent_logs) == 1
        assert agent_logs[0].label == "Agent Step 1"

        # 2. Secret handle passed through LEGACY_VARIABLE_AGGREGATOR ('variable-assigner') & expanded in host!
        assert seen_agent_secrets["dify"] == secret_plain
        assert seen_kr2_queries == ["explain KnowledgeFS"]

        # 3. Branch routing skipped 'skipped_ans'; the unpinned Chatflow tool returned Answer.
        full_answer = "".join(e.message.answer for e in evs if e.WhichOneof("event") == "message")
        assert "SHOULD_NOT_RUN" not in full_answer
        assert full_answer == "DifyAgentHello |CFG:ExternalA2ADone"

        # 4. Knowledge V2 citations attached to message_end metadata!
        end_meta = json.loads(evs[-1].message_end.metadata_json or b"{}")
        assert end_meta.get("retriever_resources")
        assert end_meta["retriever_resources"][0]["dataset_id"] == "space-alpha"

        # 5. Persisted NodeRows record original 'variable-assigner' type AND child WORKFLOW_TOOL executions!
        with sqlite_session_factory() as db:
            rows = list(db.scalars(select(NodeRow).where(NodeRow.workflow_run_id == run_id)).all())
            agg_row = next(r for r in rows if r.node_id == "agg")
            assert agg_row.node_type == "variable-assigner"
            child_rows = [r for r in rows if r.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL]
            assert len(child_rows) == 3

        # Direct RPCs cannot reinterpret an unknown discriminator as a plugin strategy.
        v1_run_id = str(uuid4())
        with grpc.secure_channel(f"127.0.0.1:{host_port}", grpc.local_channel_credentials()) as host_ch:
            state_stub = rpc.ExecutionStateServiceStub(host_ch)
            compute_stub = rpc.ToolAndComputeServiceStub(host_ch)
            ident = rt.RunIdentity(
                scope=rt.RuntimeScope(
                    tenant_id=ids.tenant,
                    app_id=ids.app,
                    environment_id="default",
                    revision_id=ids.rev,
                    generation=0,
                ),
                end_user_id=ids.user,
            )
            hdrs = (("x-inner-api-key", _KEY),)
            state_stub.StartRun(
                rt.StartRunRequest(
                    run_id=v1_run_id,
                    identity=ident,
                    inputs_json=b'{"topic":"architecture"}',
                    query="v1 check",
                ),
                metadata=hdrs,
                timeout=5,
            )
            with sqlite_session_factory.begin() as db:
                tampered = json.loads(db.get_one(WorkflowRun, v1_run_id).graph)
                for n in tampered["nodes"]:
                    if n["id"] == "ag_dify":
                        n["data"] = {
                            "type": "agent",
                            "version": "2",
                            "agent_node_kind": "unknown",
                            "agent_strategy_name": "react",
                        }
                db.get_one(WorkflowRun, v1_run_id).graph = json.dumps(tampered)
            with pytest.raises(grpc.RpcError) as v1_err:
                list(
                    compute_stub.InvokeAgentNode(
                        rt.InvokeAgentNodeRequest(
                            run_id=v1_run_id,
                            identity=ident,
                            node_id="ag_dify",
                            node_execution_id="exec-v1",
                        ),
                        metadata=hdrs,
                        timeout=5,
                    )
                )
            assert v1_err.value.code() == grpc.StatusCode.FAILED_PRECONDITION


@pytest.mark.skipif("DIFY_RUNNER_TEST_BINARY" not in os.environ, reason="requires local Go runner and Graphon worker")
def test_phase3_parallel_and_sequential_hitl_with_env_vars_and_studio_draft(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Parallel fan-out HITL barrier + sequential 2nd HITL + environment variables + Studio Draft HITL run on runner."""
    from adapters.app_runner.remote_application import RemoteApplication
    from adapters.app_runner.requests import draft_workflow_request
    from core.human_input_v2.shared.values import AccountId
    from models.account import Account, Tenant, TenantAccountJoin
    from models.human_input_v2 import ContactSubjectType, HumanInputContactIdentity

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "save", objects.__setitem__)
    monkeypatch.setattr(storage, "load", objects.__getitem__)
    monkeypatch.setattr(storage, "delete", lambda k: objects.pop(k, None))
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant_id, token: token)
    monkeypatch.setattr(type(execution.db), "engine", property(lambda _: sqlite_engine))

    ids = _Ids.fresh()
    draft_wf_id, acc_id = str(uuid4()), str(uuid4())
    tenant = TenantId(ids.tenant)
    repo = DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory)
    monkeypatch.setattr(
        execution.WorkflowRepositoryFactory, "create_api_workflow_run_repository", lambda *_a, **_k: repo
    )

    def _hitl_node(nid: str, title: str) -> dict[str, object]:
        return {
            "id": nid,
            "data": {
                "type": "human-input",
                "version": "2",
                "title": title,
                "form_content": f"Approve {title}",
                "inputs": [],
                "recipients_spec": [{"type": "initiator"}],
                "message_template": {"subject": title, "body": "Review {{#url#}}"},
                "debug_mode": {"enabled": False, "channels": []},
                "user_actions": [
                    {"id": "yes", "title": "Yes"},
                    {"id": "no", "title": "No"},
                ],
                "timeout": 3,
                "timeout_unit": "day",
            },
        }

    # Graph: Start -> (parallel hitl_1 AND hitl_2) -> sequential hitl_3 -> End (referencing env.STAGE)
    parallel_then_seq_graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            _hitl_node("hitl_1", "GateOne"),
            _hitl_node("hitl_2", "GateTwo"),
            _hitl_node("hitl_3", "FinalGate"),
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "g1", "value_selector": ["hitl_1", "__action_id"]},
                        {"variable": "g2", "value_selector": ["hitl_2", "__action_id"]},
                        {"variable": "g3", "value_selector": ["hitl_3", "__action_id"]},
                        {"variable": "stage", "value_selector": ["env", "STAGE"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "hitl_1"},
            {"source": "s", "target": "hitl_2"},
            {"source": "hitl_1", "sourceHandle": "yes", "target": "hitl_3"},
            {"source": "hitl_1", "sourceHandle": "no", "target": "hitl_3"},
            {"source": "hitl_2", "sourceHandle": "yes", "target": "hitl_3"},
            {"source": "hitl_2", "sourceHandle": "no", "target": "hitl_3"},
            {"source": "hitl_3", "sourceHandle": "yes", "target": "e"},
            {"source": "hitl_3", "sourceHandle": "no", "target": "e"},
        ],
    }

    draft_hitl_graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "dh",
                "data": {
                    "type": "human-input",
                    "version": "2",
                    "title": "DraftGate",
                    "form_content": "Draft check",
                    "inputs": [],
                    "recipients_spec": [{"type": "initiator"}],
                    "message_template": {"subject": "Draft", "body": "Draft {{#url#}}"},
                    "debug_mode": {"enabled": False, "channels": []},
                    "user_actions": [{"id": "ship", "title": "Ship"}],
                    "timeout": 3,
                    "timeout_unit": "day",
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "decision", "value_selector": ["dh", "__action_id"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "dh"}, {"source": "dh", "sourceHandle": "ship", "target": "e"}],
    }

    stage_var_id = str(uuid4())
    env_json = json.dumps(
        {
            stage_var_id: {
                "id": stage_var_id,
                "name": "STAGE",
                "value_type": "string",
                "value": "prod-eu",
                "description": "",
            }
        }
    )

    with sqlite_session_factory.begin() as db:
        t_row = Tenant(name="HitlTenant")
        t_row.id = ids.tenant
        acc = Account(name="Debugger", email="dbg@example.com")
        acc.id = acc_id
        contact = HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=acc_id)
        contact.id = str(uuid4())
        join = TenantAccountJoin(tenant_id=ids.tenant, account_id=acc_id, role="owner", current=True)
        app_row = App(
            id=ids.app,
            tenant_id=ids.tenant,
            name="MultiHitlApp",
            mode=AppMode.WORKFLOW,
            enable_api=True,
            enable_site=False,
            workflow_id=ids.rev,
        )
        pub_wf = Workflow(
            id=ids.rev,
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.WORKFLOW,
            version="2026-12-30 12:30:00",
            graph=json.dumps(parallel_then_seq_graph),
            _features="{}",
            _environment_variables=env_json,
            created_by=acc_id,
        )
        draft_wf = Workflow(
            id=draft_wf_id,
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=WorkflowType.WORKFLOW,
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(draft_hitl_graph),
            _features="{}",
            _environment_variables="{}",
            created_by=acc_id,
        )
        eu = EndUser(
            id=ids.user,
            tenant_id=ids.tenant,
            app_id=ids.app,
            type=EndUserType.SERVICE_API,
            session_id="multi-hitl",
        )
        db.add_all([t_row, acc, contact, join, app_row, pub_wf, draft_wf, eu])

    with _standalone_runner(sqlite_session_factory, monkeypatch=monkeypatch) as (remote, _, _):
        host = RemoteApplication(session_factory=sqlite_session_factory)
        run_id = str(uuid4())
        req = _embedded(sqlite_session_factory, ids, run_id, {}).request()
        req.allow_pause = True

        # 1. Parallel barrier pause creates TWO forms and emits TWO human_input_required SSE events!
        pause1_evs = list(
            host._enrich_stream_events(remote.invoke_stream(req), tenant_id=ids.tenant, app_id=ids.app, run_id=run_id)
        )
        hi_req_evs = [e.human_input_required for e in pause1_evs if e.WhichOneof("event") == "human_input_required"]
        assert len(hi_req_evs) == 2, pause1_evs
        tokens_by_node = {e.node_id: e.form_token for e in hi_req_evs}
        assert set(tokens_by_node.keys()) == {"hitl_1", "hitl_2"}

        # 2. Submitting hitl_1 alone MUST keep the run PAUSED (waiting for sibling hitl_2!)
        sub_svc = HumanInputSubmissionService(session_factory=sqlite_session_factory)
        sub_svc.submit_service_api_form(
            actor=ServiceAPIFormActor(tenant, ids.app),
            end_user_id=ids.user,
            form_token=tokens_by_node["hitl_1"],
            action="yes",
            inputs={},
        )
        with sqlite_session_factory() as db:
            assert db.get_one(WorkflowRun, run_id).status == WorkflowExecutionStatus.PAUSED

        # 3. Submitting hitl_2 completes the parallel barrier, resumes, and pauses on sequential hitl_3!
        last_seq_1 = pause1_evs[-1].seq
        sub_svc.submit_service_api_form(
            actor=ServiceAPIFormActor(tenant, ids.app),
            end_user_id=ids.user,
            form_token=tokens_by_node["hitl_2"],
            action="no",
            inputs={},
        )
        pause2_evs = list(
            host._enrich_stream_events(
                remote.attach_event_stream(
                    app.AttachStreamRequest(app_id=ids.app, run_id=run_id, after_seq=last_seq_1, tenant_id=ids.tenant)
                ),
                tenant_id=ids.tenant,
                app_id=ids.app,
                run_id=run_id,
            )
        )
        assert pause2_evs[-1].WhichOneof("event") == "workflow_paused", pause2_evs
        hi_req_2 = [e.human_input_required for e in pause2_evs if e.WhichOneof("event") == "human_input_required"]
        assert len(hi_req_2) == 1
        assert hi_req_2[0].node_id == "hitl_3"

        # 4. Submitting sequential hitl_3 resumes a 2nd time and finishes with all 3 actions + env.STAGE!
        last_seq_2 = pause2_evs[-1].seq
        sub_svc.submit_service_api_form(
            actor=ServiceAPIFormActor(tenant, ids.app),
            end_user_id=ids.user,
            form_token=hi_req_2[0].form_token,
            action="yes",
            inputs={},
        )
        final_evs = list(
            remote.attach_event_stream(
                app.AttachStreamRequest(app_id=ids.app, run_id=run_id, after_seq=last_seq_2, tenant_id=ids.tenant)
            )
        )
        assert final_evs[-1].workflow_finished.status == "succeeded"
        assert json.loads(final_evs[-1].workflow_finished.outputs_json) == {
            "g1": "yes",
            "g2": "no",
            "g3": "yes",
            "stage": "prod-eu",
        }

        # 5. Studio Draft HITL pause & Console Account submission resume!
        with sqlite_session_factory() as db:
            app_row = db.get_one(App, ids.app)
            draft_wf_row = db.get_one(Workflow, draft_wf_id)
            acc_row = db.get_one(Account, acc_id)
        draft_run_id = str(uuid4())
        draft_req = draft_workflow_request(
            app=app_row,
            workflow=draft_wf_row,
            account=acc_row,
            args={"inputs": {}},
            run_id=draft_run_id,
        )
        draft_pause_evs = list(
            host._enrich_stream_events(
                remote.invoke_stream(draft_req),
                tenant_id=draft_req.actor.tenant_id,
                app_id=draft_req.app_id,
                run_id=draft_req.run_id,
            )
        )
        assert draft_pause_evs[-1].WhichOneof("event") == "workflow_paused", draft_pause_evs
        draft_pause_entity = repo.get_workflow_pause(draft_run_id)
        assert draft_pause_entity is not None
        draft_snap = load_workflow_pause_snapshot(draft_pause_entity, session_factory=sqlite_session_factory)
        (_, draft_prepared) = next(iter(draft_snap.v2_forms.items()))
        assert draft_prepared.form_token is not None
        sub_svc.submit_console_form(
            account_id=AccountId(acc_id),
            form_token=draft_prepared.form_token.get_secret_value(),
            action="ship",
            inputs={},
        )
        draft_resumed = list(
            remote.attach_event_stream(
                app.AttachStreamRequest(
                    app_id=ids.app,
                    run_id=draft_run_id,
                    after_seq=draft_pause_evs[-1].seq,
                    tenant_id=ids.tenant,
                )
            )
        )
        assert draft_resumed[-1].workflow_finished.status == "succeeded"
        assert json.loads(draft_resumed[-1].workflow_finished.outputs_json) == {"decision": "ship"}
