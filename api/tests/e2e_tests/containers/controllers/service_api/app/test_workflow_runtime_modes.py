"""Service API integration tests running identical workflows through both Embedded and Dedicated runtimes.

Uses real PostgreSQL, real Redis, real Flask HTTP endpoints (`/v1/workflows/run`,
`/v1/workflows/run/<id>`, `/v1/workflows/logs`), real `RuntimeHost`, and the real
`dify-runner` Go + Graphon worker binary so both runtime implementations are
verified against the same HTTP, SSE, and database contracts.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import threading
from collections.abc import Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import cast
from uuid import uuid4

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app_pb
from dify_app_proto.application.v1 import application_pb2_grpc as app_rpc
from flask import Flask
from flask.testing import FlaskClient
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from constants import HEADER_NAME_APP_CODE, HEADER_NAME_PASSPORT
from core.helper.code_executor.code_executor import CodeExecutionError, CodeExecutor
from core.helper.ssrf_proxy import graphon_ssrf_proxy
from enums.creator import CreatorUserRole
from extensions.application_services.app_runtime import build_runtime_server
from extensions.ext_database import db
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.http.response import HttpResponse
from graphon.variables import IntegerVariable
from graphon.variables.variables import VariableBase
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import AppDatasetJoin, Dataset
from models.enums import (
    ApiTokenType,
    AppTriggerType,
    ConversationFromSource,
    CustomizeTokenStrategy,
    EndUserType,
    WorkflowRunTriggeredFrom,
    WorkflowTriggerStatus,
)
from models.enums import InvokeFrom as ModelInvokeFrom
from models.model import ApiToken, App, AppMode, Conversation, EndUser, InstalledApp, Message, Site
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    Workflow,
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowDraftVariable,
    WorkflowNodeExecutionModel,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from services.app_runtime import (
    ChatModel,
    CodeLanguageName,
    HttpProxyRequestData,
    HttpProxyResponseData,
    KnowledgeHit,
    KnowledgeSearch,
    MetadataFieldData,
    ModelChunkData,
    ModerateResult,
    Run,
    RuntimeExecutionError,
    StoredFileData,
    TextTool,
    ToolOutputEvent,
)
from services.app_runtime import (
    Message as RuntimeMessage,
)
from services.workflow.entities import (
    PluginTriggerData,
    ScheduleTriggerData,
    WebhookTriggerData,
    WorkflowTaskData,
)
from tasks.app_generate import workflow_execute_task as workflow_task_module
from tasks.async_workflow_tasks import _execute_workflow_common
from tests.e2e_tests.containers.controllers.console.helpers import (
    authenticate_console_client,
    create_console_account_and_tenant,
    create_console_app,
)
from tests.helpers.unit.config_override import config_overrides_context


class RuntimeMode(StrEnum):
    EMBEDDED = "embedded"
    DEDICATED = "dedicated"


@dataclass(frozen=True)
class _DedicatedRunnerHandle:
    endpoint: str
    key: str
    runner_id: str


@dataclass(frozen=True)
class _SeededWorkflow:
    tenant_id: str
    app_id: str
    workflow_id: str
    api_token: str


def _resolve_runner_binary() -> Path | None:
    if configured := os.environ.get("DIFY_RUNNER_TEST_BINARY"):
        path = Path(configured)
        if path.is_file():
            return path
    repo_root = Path(__file__).resolve().parents[7]
    default_bin = repo_root / "dify-runner" / "worker" / ".venv" / "bin" / "dify-runner"
    return default_bin if default_bin.is_file() else None


def _controlled_sandbox(*, language: object, code: str, inputs: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    lang = getattr(language, "value", str(language))
    if lang == "jinja2":
        if "x" in inputs:
            return {"result": f"item:{inputs['x']}"}
        if "topic" in inputs:
            return {"result": f"Proposal:{inputs['topic']}"}
        if "val" in inputs:
            return {"result": f"draft:{inputs['val']}"}
        if "who" in inputs:
            return {"result": f"hi:{inputs['who']}"}
        return {"result": f"Result: [{inputs['greeting']}] (len={inputs['length']})"}
    if "raise_boom" in code:
        raise CodeExecutionError("controlled retryable failure")
    if "seed" in inputs:
        seed = str(inputs["seed"])
        return {"items": [f"{seed}1", f"{seed}2"]}
    name = str(inputs["name"])
    if name == "boom":
        raise CodeExecutionError("controlled sandbox failure")
    return {"greeting": f"Hello {name} from sandbox", "length": len(name)}


def _controlled_http_get(
    url: str, max_retries: int = 0, headers: Mapping[str, str] | None = None, **kwargs: object
) -> HttpResponse:
    _ = max_retries, kwargs
    hdrs = {k.lower(): v for k, v in (headers or {}).items()}
    if url.startswith("https://auth.example.test/"):
        auth_val = hdrs.get("authorization", "")
        if auth_val == "Bearer super-secret-token-9876":
            return HttpResponse(
                status_code=200,
                headers={"content-type": "text/plain"},
                # Intentionally echo the secret back to verify Dedicated Host scrubs it before returning to Runner.
                content=b"auth-ok:super-secret-token-9876",
                url=url,
            )
        return HttpResponse(
            status_code=401,
            headers={"content-type": "text/plain"},
            content=f"unauthorized:{auth_val}".encode(),
            url=url,
        )
    return HttpResponse(
        status_code=200,
        headers={"content-type": "text/plain"},
        content=f"ok:{url}".encode(),
        url=url,
    )


def _workflow_graph() -> dict[str, object]:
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
                "id": "branch",
                "data": {
                    "type": "if-else",
                    "title": "CheckName",
                    "logical_operator": "and",
                    "cases": [
                        {
                            "case_id": "true",
                            "logical_operator": "and",
                            "conditions": [
                                {
                                    "id": "c1",
                                    "variable_selector": ["s", "name"],
                                    "comparison_operator": "not empty",
                                    "value": "",
                                }
                            ],
                        }
                    ],
                },
            },
            {
                "id": "c",
                "data": {
                    "type": "code",
                    "title": "Code",
                    "code_language": "python3",
                    "code": 'def main(name: str) -> dict:\n    return {"greeting": name, "length": len(name)}',
                    "variables": [{"variable": "name", "value_selector": ["s", "name"]}],
                    "outputs": {"greeting": {"type": "string"}, "length": {"type": "number"}},
                },
            },
            {
                "id": "t",
                "data": {
                    "type": "template-transform",
                    "title": "Template",
                    "template": "Result: [{{ greeting }}] (len={{ length }})",
                    "variables": [
                        {"variable": "greeting", "value_selector": ["c", "greeting"]},
                        {"variable": "length", "value_selector": ["c", "length"]},
                    ],
                },
            },
            {
                "id": "h",
                "data": {
                    "type": "http-request",
                    "title": "Fetch",
                    "method": "get",
                    "url": "https://example.test/echo?q={{#s.name#}}",
                    "authorization": {"type": "no-auth"},
                    "headers": "",
                    "params": "",
                    "body": {"type": "none"},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "text", "value_selector": ["t", "output"]},
                        {"variable": "length", "value_selector": ["c", "length"]},
                        {"variable": "http_status", "value_selector": ["h", "status_code"]},
                    ],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "branch", "sourceHandle": "source"},
            {"id": "e2", "source": "branch", "target": "c", "sourceHandle": "true"},
            {"id": "e3", "source": "c", "target": "t", "sourceHandle": "source"},
            {"id": "e4", "source": "t", "target": "h", "sourceHandle": "source"},
            {"id": "e5", "source": "h", "target": "e", "sourceHandle": "source"},
        ],
    }


def _seed_published_workflow(app: Flask) -> _SeededWorkflow:
    with app.app_context():
        session = db.session
        account = Account(
            email=f"runtime-itest-{uuid4().hex[:8]}@example.com",
            name="Runtime Integration",
            interface_language="en-US",
        )
        session.add(account)
        tenant = Tenant(name=f"Runtime Tenant {uuid4().hex[:6]}")
        session.add(tenant)
        session.flush()
        session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER))

        workflow_id = str(uuid4())
        app_model = App(
            tenant_id=tenant.id,
            name="Runtime Dual-Mode Integration",
            mode=AppMode.WORKFLOW,
            enable_site=True,
            enable_api=True,
            created_by=account.id,
            updated_by=account.id,
        )
        session.add(app_model)
        session.flush()

        workflow = Workflow.new(
            tenant_id=tenant.id,
            app_id=app_model.id,
            type=WorkflowType.WORKFLOW.value,
            version="2026-12-29 10:00:00",
            graph=json.dumps(_workflow_graph()),
            features=json.dumps({}),
            created_by=account.id,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        workflow.id = workflow_id
        session.add(workflow)
        app_model.workflow_id = workflow.id

        token_value = f"app-{secrets.token_urlsafe(18)}"
        session.add(
            ApiToken(
                app_id=app_model.id,
                tenant_id=tenant.id,
                type=ApiTokenType.APP,
                token=token_value,
            )
        )
        session.commit()
        return _SeededWorkflow(
            tenant_id=tenant.id,
            app_id=app_model.id,
            workflow_id=workflow.id,
            api_token=token_value,
        )


def _parse_sse(raw: bytes) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for line in raw.decode("utf-8").splitlines():
        if line.startswith("data: "):
            payload = line.removeprefix("data: ").strip()
            if payload:
                events.append(json.loads(payload))
    return events


@pytest.fixture(scope="module")
def dedicated_runner(flask_app_with_containers: Flask) -> Generator[_DedicatedRunnerHandle | None]:
    binary = _resolve_runner_binary()
    if binary is None:
        yield None
        return

    key = secrets.token_hex(24)
    runner_id = "itest-dedicated-runner"
    with flask_app_with_containers.app_context():
        sessions = sessionmaker(db.engine, expire_on_commit=False)

    def exec_code(_run: Run, lang: CodeLanguageName, code: str, inputs: dict[str, JsonValue]) -> dict[str, JsonValue]:
        try:
            return _controlled_sandbox(language=lang, code=code, inputs=inputs)
        except CodeExecutionError as exc:
            raise RuntimeExecutionError(str(exc)) from exc

    def render_tpl(_run: Run, template: str, inputs: dict[str, JsonValue]) -> str:
        return str(_controlled_sandbox(language="jinja2", code=template, inputs=inputs)["result"])

    def proxy_http(_run: Run, req: HttpProxyRequestData) -> HttpProxyResponseData:
        resp = _controlled_http_get(req.url, headers=dict(req.headers))
        return HttpProxyResponseData(
            status_code=resp.status_code,
            headers=tuple(resp.headers.items()),
            body=resp.content,
        )

    def stream_model(_run: Run, model: ChatModel, messages: list[RuntimeMessage]) -> Iterator[ModelChunkData]:
        prompt_text = " ".join(str(m.content) for m in messages)
        last_text = str(messages[-1].content) if messages else ""
        if model.runtime_options.get("json_schema"):
            text = '{"summary": "itest-ok", "score": 9}'
        elif "c_billing" in prompt_text or "category_id" in prompt_text:
            text = '{"keywords": ["invoice"], "category_id": "c_billing", "category_name": "Billing"}'
        elif "customer" in prompt_text and "amount" in prompt_text:
            text = '{"customer": "Alice", "amount": 42}'
        elif "trigger_output_mod" in last_text:
            text = "SECRET_LEAK_CONTENT"
        elif model.name == "env-model":
            text = f"ENV_LLM({model.provider}/{model.name}):{last_text}"
        else:
            text = f"LLM({len(messages)}):{last_text}"
        yield ModelChunkData(
            text=text,
            usage={
                "prompt_tokens": 12,
                "completion_tokens": 8,
                "total_tokens": 20,
                "total_price": "0.0020",
                "currency": "USD",
            },
        )

    def count_tokens(_run: Run, _model: ChatModel, messages: list[RuntimeMessage]) -> int:
        return max(1, len(messages) * 10)

    def moderate_input(_run: Run, text: str, _inputs: dict[str, JsonValue]) -> ModerateResult:
        if "FORBIDDEN_INPUT" in text:
            return ModerateResult(blocked=True, reason="direct_output", replacement="Blocked by input guard")
        return ModerateResult(blocked=False)

    def moderate_output(_run: Run, text: str) -> ModerateResult:
        if "SECRET_LEAK_CONTENT" in text:
            return ModerateResult(blocked=False, reason="overridden", replacement="Redacted by output guard")
        return ModerateResult(blocked=False)

    def retrieve_knowledge(_run: Run, spec: KnowledgeSearch, query: str) -> list[KnowledgeHit]:
        ds_id = str(spec.dataset_ids[0])
        rerank_tag = (
            "reranked"
            if spec.multiple_retrieval_config is not None and spec.multiple_retrieval_config.reranking_enable
            else "plain"
        )
        filter_tag = spec.metadata_filtering_mode
        return [
            KnowledgeHit(
                dataset_id=ds_id,
                document_id=str(uuid4()),
                segment_id="seg-1",
                content=f"hit:{query}:{rerank_tag}:{filter_tag}",
                score=0.95,
                title="Doc1",
                dataset_name="ITestKB",
                document_name="guide.txt",
                data_source_type="upload_file",
                summary=None,
                metadata={"category": "docs"},
            )
        ]

    def list_metadata_fields(_run: Run, _dataset_id: str) -> list[MetadataFieldData]:
        return [MetadataFieldData(id="mf-1", name="category", type="string")]

    def stream_tool(_run: Run, spec: TextTool, parameters: dict[str, JsonValue]) -> Iterator[str | ToolOutputEvent]:
        yield f"tool:{spec.provider_type}:{spec.tool_name}:{parameters.get('query', '')}:{parameters.get('mode', '')}"
        yield ToolOutputEvent(
            event_type="json",
            payload={"json_object": {"provider": spec.provider_id, "query": parameters.get("query", "")}},
        )

    def write_tool_file(_run: Run, name: str, mime_type: str, data: bytes) -> StoredFileData:
        return StoredFileData(file_id=str(uuid4()), name=name, mime_type=mime_type, size_bytes=len(data))

    with config_overrides_context(
        INNER_API_KEY=key,
    ):
        server = build_runtime_server(
            sessions,
            key,
            stream_model,
            stream_tool=stream_tool,
            retrieve=retrieve_knowledge,
            execute_code=exec_code,
            render_template=render_tpl,
            http_proxy=proxy_http,
            count_tokens=count_tokens,
            moderate_input=moderate_input,
            moderate_output=moderate_output,
            list_metadata_fields=list_metadata_fields,
            write_tool_file=write_tool_file,
        )
    host_port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()

    runner_dir = Path(__file__).resolve().parents[7] / "dify-runner"
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "INNER_API_KEY": key,
    }
    proc = subprocess.Popen(
        [
            str(binary),
            "-port",
            "0",
            "-runtime-port",
            str(host_port),
            "-runner-id",
            runner_id,
            "-workers",
            "2",
            "-timeout",
            "30s",
            "-python",
            str(runner_dir / "worker" / ".venv" / "bin" / "python"),
        ],
        cwd=runner_dir,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stderr is not None
        line = proc.stderr.readline()
        if "listening on " not in line:
            raise RuntimeError(f"dify-runner failed to start: {line!r}")
        endpoint = line.split("listening on ", 1)[1].strip()
        with grpc.secure_channel(endpoint, grpc.local_channel_credentials()) as ch:
            hc = app_rpc.ApplicationServiceStub(ch).HealthCheck(
                app_pb.HealthCheckRequest(),
                metadata=(("x-inner-api-key", key),),
                timeout=5,
            )
            assert hc.serving
        yield _DedicatedRunnerHandle(endpoint=endpoint, key=key, runner_id=runner_id)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        server.stop(2).wait()


def _install_inline_celery_stream_worker(app: Flask, monkeypatch: pytest.MonkeyPatch) -> list[threading.Thread]:
    """Run Celery streaming workflow task on a daemon thread using the real Redis PubSub stream."""
    threads: list[threading.Thread] = []

    def dispatch_in_thread(payload_json: str) -> None:
        def _target() -> None:
            with app.app_context():
                workflow_task_module.workflow_based_app_execution_task.apply(args=(payload_json,))

        thread = threading.Thread(target=_target, daemon=True)
        threads.append(thread)
        thread.start()

    monkeypatch.setattr(workflow_task_module.workflow_based_app_execution_task, "delay", dispatch_in_thread)
    return threads


def _assert_runtime_mode_end_to_end(
    app: Flask,
    client: FlaskClient,
    seeded: _SeededWorkflow,
    mode: RuntimeMode,
    runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[str, str]:
    """Execute blocking, streaming, detail, logs, and failure flows against Service API for one runtime mode."""
    headers = {"Authorization": f"Bearer {seeded.api_token}"}
    threads = _install_inline_celery_stream_worker(app, monkeypatch)

    overrides: dict[str, object] = {}
    if mode == "dedicated":
        assert runner is not None
        overrides.update(
            {
                "INNER_API_KEY": runner.key,
                "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                "APP_RUNNER_ENDPOINT": runner.endpoint,
            }
        )
    else:
        overrides.update(
            {
                "WORKFLOW_RUNTIME_BACKEND": "legacy",
            }
        )

    expected_node_types = ["start", "if-else", "code", "template-transform", "http-request", "end"]

    with config_overrides_context(**overrides):
        # 1. Blocking Service API run
        block_resp = client.post(
            "/v1/workflows/run",
            headers=headers,
            json={"inputs": {"name": "Blocking"}, "response_mode": "blocking", "user": f"itest-{mode}-block"},
        )
        assert block_resp.status_code == 200, block_resp.get_data(as_text=True)
        block_body = block_resp.get_json()
        assert isinstance(block_body, dict)
        block_run_id = str(block_body["workflow_run_id"])
        assert block_body["data"]["status"] == "succeeded"
        assert block_body["data"]["outputs"] == {
            "text": "Result: [Hello Blocking from sandbox] (len=8)",
            "length": 8,
            "http_status": 200,
        }

        # 2. Run detail endpoint
        detail_resp = client.get(f"/v1/workflows/run/{block_run_id}", headers=headers)
        assert detail_resp.status_code == 200, detail_resp.get_data(as_text=True)
        detail = detail_resp.get_json()
        assert isinstance(detail, dict)
        assert detail["id"] == block_run_id
        assert detail["status"] == "succeeded"
        assert detail["total_steps"] == len(expected_node_types)
        assert detail["outputs"] == block_body["data"]["outputs"]
        assert detail["finished_at"] >= detail["created_at"]
        assert detail["elapsed_time"] >= 0

        # 3. Streaming Service API run (real SSE)
        stream_resp = client.post(
            "/v1/workflows/run",
            headers=headers,
            json={"inputs": {"name": "Streaming"}, "response_mode": "streaming", "user": f"itest-{mode}-stream"},
        )
        assert stream_resp.status_code == 200
        assert stream_resp.mimetype == "text/event-stream"
        sse_events = _parse_sse(stream_resp.get_data())
        for thread in threads:
            thread.join(timeout=15)

        lifecycle = [e["event"] for e in sse_events if e.get("event") not in {"ping", "text_chunk"}]
        assert lifecycle[0] == "workflow_started"
        assert lifecycle[-1] == "workflow_finished"
        started_nodes = [
            cast(dict[str, object], e["data"])["node_type"] for e in sse_events if e.get("event") == "node_started"
        ]
        finished_nodes = [
            cast(dict[str, object], e["data"])["node_type"] for e in sse_events if e.get("event") == "node_finished"
        ]
        assert started_nodes == expected_node_types
        assert finished_nodes == expected_node_types
        terminal = cast(dict[str, object], sse_events[-1]["data"])
        stream_run_id = str(sse_events[-1]["workflow_run_id"])
        assert terminal["status"] == "succeeded"
        assert terminal["outputs"] == {
            "text": "Result: [Hello Streaming from sandbox] (len=9)",
            "length": 9,
            "http_status": 200,
        }

        # 4. Failure parity when sandbox rejects execution
        fail_resp = client.post(
            "/v1/workflows/run",
            headers=headers,
            json={"inputs": {"name": "boom"}, "response_mode": "blocking", "user": f"itest-{mode}-fail"},
        )
        assert fail_resp.status_code == 200, fail_resp.get_data(as_text=True)
        fail_body = fail_resp.get_json()
        assert isinstance(fail_body, dict)
        fail_run_id = str(fail_body["workflow_run_id"])
        assert fail_body["data"]["status"] == "failed"
        assert fail_body["data"]["error"]

        # 5. Service API logs endpoint includes all 3 runs (blocking, streaming, failed)
        logs_resp = client.get("/v1/workflows/logs", headers=headers)
        assert logs_resp.status_code == 200, logs_resp.get_data(as_text=True)
        logs_body = logs_resp.get_json()
        assert isinstance(logs_body, dict)
        logged_run_ids = {item["workflow_run"]["id"] for item in logs_body["data"]}
        assert {block_run_id, stream_run_id, fail_run_id} <= logged_run_ids

    # 6. PostgreSQL persistence invariants (WorkflowRun, WorkflowAppLog, WorkflowNodeExecutionModel, WorkflowRunRoute)
    with app.app_context():
        for run_id, expected_status in (
            (block_run_id, WorkflowExecutionStatus.SUCCEEDED),
            (stream_run_id, WorkflowExecutionStatus.SUCCEEDED),
            (fail_run_id, WorkflowExecutionStatus.FAILED),
        ):
            run = db.session.get(WorkflowRun, run_id)
            assert run is not None
            assert run.status == expected_status
            assert run.finished_at is not None
            assert run.finished_at >= run.created_at
            assert (run.elapsed_time or 0.0) >= 0.0

            app_log = db.session.scalar(select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == run_id))
            assert app_log is not None
            assert app_log.created_from == WorkflowAppLogCreatedFrom.SERVICE_API

            route = db.session.get(WorkflowRunRoute, run_id)
            if mode == "dedicated":
                assert runner is not None
                assert route is not None
                assert route.backend == "standalone"
                assert route.runner_id == runner.runner_id
                assert route.runner_endpoint == runner.endpoint
                assert route.runner_epoch > 0
            else:
                assert route is None

        node_rows = db.session.scalars(
            select(WorkflowNodeExecutionModel)
            .where(WorkflowNodeExecutionModel.workflow_run_id == block_run_id)
            .order_by(WorkflowNodeExecutionModel.index)
        ).all()
        assert [row.node_type for row in node_rows] == expected_node_types
        assert all(row.status == WorkflowNodeExecutionStatus.SUCCEEDED for row in node_rows)

    return block_run_id, stream_run_id


def test_service_api_workflow_runs_across_embedded_and_dedicated_runtimes(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify blocking, streaming, logs, failure, and rollback parity across Embedded and Dedicated runtimes."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(_controlled_sandbox))
    monkeypatch.setattr(graphon_ssrf_proxy, "get", _controlled_http_get)

    # Embedded runtime mode
    embedded_seed = _seed_published_workflow(flask_app_with_containers)
    _assert_runtime_mode_end_to_end(
        flask_app_with_containers,
        test_client_with_containers,
        embedded_seed,
        RuntimeMode.EMBEDDED,
        None,
        monkeypatch,
    )

    if dedicated_runner is None:
        pytest.skip("dify-runner binary not built; run `make -C dify-runner build` to exercise dedicated mode")

    # Dedicated runtime mode
    dedicated_seed = _seed_published_workflow(flask_app_with_containers)
    ded_block_id, _ = _assert_runtime_mode_end_to_end(
        flask_app_with_containers,
        test_client_with_containers,
        dedicated_seed,
        RuntimeMode.DEDICATED,
        dedicated_runner,
        monkeypatch,
    )

    # Rollback from dedicated back to embedded preserves read continuity and routes new runs locally
    headers = {"Authorization": f"Bearer {dedicated_seed.api_token}"}
    with config_overrides_context(
        WORKFLOW_RUNTIME_BACKEND="legacy",
    ):
        historical = test_client_with_containers.get(f"/v1/workflows/run/{ded_block_id}", headers=headers)
        assert historical.status_code == 200
        assert historical.get_json()["status"] == "succeeded"

        fallback = test_client_with_containers.post(
            "/v1/workflows/run",
            headers=headers,
            json={"inputs": {"name": "AfterRollback"}, "response_mode": "blocking", "user": "itest-rollback"},
        )
        assert fallback.status_code == 200, fallback.get_data(as_text=True)
        fallback_body = fallback.get_json()
        assert fallback_body["data"]["outputs"] == {
            "text": "Result: [Hello AfterRollback from sandbox] (len=13)",
            "length": 13,
            "http_status": 200,
        }
        with flask_app_with_containers.app_context():
            assert db.session.get(WorkflowRunRoute, fallback_body["workflow_run_id"]) is None
            assert db.session.get(WorkflowRunRoute, ded_block_id) is not None


def _seed_published_chatflow(app: Flask) -> _SeededWorkflow:
    graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "assign",
                "data": {
                    "type": "assigner",
                    "version": "2",
                    "title": "IncTurn",
                    "items": [
                        {
                            "variable_selector": ["conversation", "turn"],
                            "input_type": "constant",
                            "operation": "+=",
                            "value": 1,
                        }
                    ],
                },
            },
            {
                "id": "ans",
                "data": {
                    "type": "answer",
                    "title": "Answer",
                    "answer": "Turn {{#conversation.turn#}}: {{#sys.query#}}",
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "assign", "sourceHandle": "source"},
            {"id": "e2", "source": "assign", "target": "ans", "sourceHandle": "source"},
        ],
    }
    with app.app_context():
        session = db.session
        account = Account(
            email=f"chatflow-itest-{uuid4().hex[:8]}@example.com",
            name="Chatflow Integration",
            interface_language="en-US",
        )
        session.add(account)
        tenant = Tenant(name=f"Chatflow Tenant {uuid4().hex[:6]}")
        session.add(tenant)
        session.flush()
        session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER))

        workflow_id = str(uuid4())
        app_model = App(
            tenant_id=tenant.id,
            name="Chatflow Dual-Mode Integration",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=True,
            enable_api=True,
            created_by=account.id,
            updated_by=account.id,
        )
        session.add(app_model)
        session.flush()

        from graphon.variables import IntegerVariable

        workflow = Workflow.new(
            tenant_id=tenant.id,
            app_id=app_model.id,
            type=WorkflowType.CHAT.value,
            version="2026-12-29 10:00:00",
            graph=json.dumps(graph),
            features=json.dumps({}),
            created_by=account.id,
            environment_variables=[],
            conversation_variables=[IntegerVariable(id=str(uuid4()), name="turn", value=0)],
            rag_pipeline_variables=[],
        )
        workflow.id = workflow_id
        session.add(workflow)
        app_model.workflow_id = workflow.id

        token_value = f"app-{secrets.token_urlsafe(18)}"
        session.add(
            ApiToken(
                app_id=app_model.id,
                tenant_id=tenant.id,
                type=ApiTokenType.APP,
                token=token_value,
            )
        )
        session.commit()
        return _SeededWorkflow(
            tenant_id=tenant.id,
            app_id=app_model.id,
            workflow_id=workflow.id,
            api_token=token_value,
        )


def _assert_chatflow_runtime_mode(
    app: Flask,
    client: FlaskClient,
    seeded: _SeededWorkflow,
    mode: RuntimeMode,
    runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = {"Authorization": f"Bearer {seeded.api_token}"}
    threads = _install_inline_celery_stream_worker(app, monkeypatch)
    overrides: dict[str, object] = {}
    if mode == "dedicated":
        assert runner is not None
        overrides.update(
            {
                "INNER_API_KEY": runner.key,
                "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                "APP_RUNNER_ENDPOINT": runner.endpoint,
            }
        )
    else:
        overrides.update({"WORKFLOW_RUNTIME_BACKEND": "legacy"})

    with config_overrides_context(**overrides):
        # Turn 1: blocking
        r1 = client.post(
            "/v1/chat-messages",
            headers=headers,
            json={
                "inputs": {},
                "query": "first hello",
                "response_mode": "blocking",
                "user": f"chat-{mode}",
                "auto_generate_name": False,
            },
        )
        assert r1.status_code == 200, r1.get_data(as_text=True)
        b1 = r1.get_json()
        assert b1["answer"] == "Turn 1: first hello"
        conv_id = b1["conversation_id"]
        msg1_id = b1["message_id"]
        assert conv_id
        assert msg1_id

        # Turn 2: streaming in the same conversation (conversation variable increments to 2)
        r2 = client.post(
            "/v1/chat-messages",
            headers=headers,
            json={
                "inputs": {},
                "query": "second hello",
                "conversation_id": conv_id,
                "response_mode": "streaming",
                "user": f"chat-{mode}",
            },
        )
        assert r2.status_code == 200, r2.get_data(as_text=True)
        events = _parse_sse(r2.get_data())
        for t in threads:
            t.join(timeout=15)

        answer_chunks = "".join(str(e.get("answer", "")) for e in events if e.get("event") == "message")
        assert answer_chunks == "Turn 2: second hello"
        assert any(e.get("event") == "message_end" for e in events)
        assert any(e.get("event") == "workflow_finished" for e in events)

    with app.app_context():
        conv = db.session.get(Conversation, conv_id)
        assert conv is not None
        msgs = db.session.scalars(
            select(Message).where(Message.conversation_id == conv_id).order_by(Message.created_at)
        ).all()
        assert len(msgs) == 2
        assert [m.answer for m in msgs] == ["Turn 1: first hello", "Turn 2: second hello"]
        assert all(m.provider_response_latency > 0 for m in msgs)
        if mode == "dedicated":
            assert runner is not None
            route = db.session.get(WorkflowRunRoute, msgs[0].workflow_run_id)
            assert route is not None
            assert route.backend == "standalone"
            assert route.runner_id == runner.runner_id


def test_service_api_chatflow_runs_across_embedded_and_dedicated_runtimes(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify multi-turn Chatflow blocking, streaming, conversation variables, and DB persistence on both runtimes."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    embedded_seed = _seed_published_chatflow(flask_app_with_containers)
    _assert_chatflow_runtime_mode(
        flask_app_with_containers,
        test_client_with_containers,
        embedded_seed,
        RuntimeMode.EMBEDDED,
        None,
        monkeypatch,
    )

    if dedicated_runner is None:
        pytest.skip("dify-runner binary not built; run `make -C dify-runner build` to exercise dedicated mode")

    dedicated_seed = _seed_published_chatflow(flask_app_with_containers)
    _assert_chatflow_runtime_mode(
        flask_app_with_containers,
        test_client_with_containers,
        dedicated_seed,
        RuntimeMode.DEDICATED,
        dedicated_runner,
        monkeypatch,
    )


def _seed_custom_published_app(
    app: Flask,
    *,
    mode: AppMode,
    workflow_type: WorkflowType,
    graph: dict[str, object],
    conversation_variables: Sequence[VariableBase] | None = None,
    with_dataset: bool = False,
) -> tuple[_SeededWorkflow, str | None]:
    with app.app_context():
        session = db.session
        account = Account(
            email=f"custom-itest-{uuid4().hex[:8]}@example.com",
            name="Custom Integration",
            interface_language="en-US",
        )
        session.add(account)
        tenant = Tenant(name=f"Custom Tenant {uuid4().hex[:6]}")
        session.add(tenant)
        session.flush()
        session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER))

        workflow_id = str(uuid4())
        app_model = App(
            tenant_id=tenant.id,
            name="Custom Dual-Mode Integration",
            mode=mode,
            enable_site=True,
            enable_api=True,
            created_by=account.id,
            updated_by=account.id,
        )
        session.add(app_model)
        session.flush()

        dataset_id: str | None = None
        if with_dataset:
            dataset = Dataset(
                tenant_id=tenant.id,
                name="ITestKB",
                provider="vendor",
                created_by=account.id,
            )
            session.add(dataset)
            session.flush()
            dataset_id = dataset.id
            session.add(AppDatasetJoin(app_id=app_model.id, dataset_id=dataset.id))
            # Patch placeholder dataset ID in graph if present
            raw_graph = json.dumps(graph).replace("__DATASET_ID__", dataset.id)
        else:
            raw_graph = json.dumps(graph)

        workflow = Workflow.new(
            tenant_id=tenant.id,
            app_id=app_model.id,
            type=workflow_type.value,
            version="2026-12-29 10:00:00",
            graph=raw_graph,
            features=json.dumps({}),
            created_by=account.id,
            environment_variables=[],
            conversation_variables=conversation_variables or [],
            rag_pipeline_variables=[],
        )
        workflow.id = workflow_id
        session.add(workflow)
        app_model.workflow_id = workflow.id

        token_value = f"app-{secrets.token_urlsafe(18)}"
        session.add(
            ApiToken(
                app_id=app_model.id,
                tenant_id=tenant.id,
                type=ApiTokenType.APP,
                token=token_value,
            )
        )
        session.commit()
        return (
            _SeededWorkflow(
                tenant_id=tenant.id,
                app_id=app_model.id,
                workflow_id=workflow.id,
                api_token=token_value,
            ),
            dataset_id,
        )


def test_service_api_text_input_matches_original_workflow(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
) -> None:
    """The Service API accepts empty strings, unlike the WebApp required-field check."""
    if dedicated_runner is None:
        pytest.skip("requires local Go runner and Graphon worker")
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [
                        {
                            "variable": "value",
                            "label": "Value",
                            "type": "text-input",
                            "required": True,
                            "max_length": 12,
                        }
                    ],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "echo", "value_selector": ["s", "value"]}],
                },
            },
        ],
        "edges": [{"id": "e1", "source": "s", "target": "e", "sourceHandle": "source"}],
    }
    seeded, _ = _seed_custom_published_app(
        flask_app_with_containers, mode=AppMode.WORKFLOW, workflow_type=WorkflowType.WORKFLOW, graph=graph
    )
    type_error = "(type 'text-input') value in input form must be a string"
    cases: list[tuple[object, str | None]] = [
        (None, "value is required in input form"),
        ("", None),
        ("  ", None),
        ("名字 🐋", None),
        ("a" * 12, None),
        ("b" * 13, "value in input form must be less than 12 characters"),
        (123, type_error),
        (False, type_error),
        (["bad"], type_error),
    ]
    for backend in ("legacy", "apprunner"):
        with config_overrides_context(
            WORKFLOW_RUNTIME_BACKEND=backend,
            APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
            INNER_API_KEY=dedicated_runner.key,
        ):
            for value, error in cases:
                response = test_client_with_containers.post(
                    "/v1/workflows/run",
                    headers={"Authorization": f"Bearer {seeded.api_token}"},
                    json={
                        "user": "test",
                        "response_mode": "blocking",
                        "inputs": {} if value is None else {"value": value},
                    },
                )
                body = response.get_json()
                if error:
                    assert response.status_code == 400, (backend, value, body)
                    assert body["code"] == "invalid_param"
                    assert body["message"] == error
                    continue
                assert response.status_code == 200, (backend, value, body)
                assert body["data"]["outputs"] == {"echo": value}
                with flask_app_with_containers.app_context():
                    route = db.session.get(WorkflowRunRoute, body["workflow_run_id"])
                    assert (route is not None and route.backend == "standalone") == (backend == "apprunner")


def test_service_api_file_input_survives_runner_serialization(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
) -> None:
    """A local file admitted by the API must reach the extractor as an authorized upload."""
    from io import BytesIO

    if dedicated_runner is None:
        pytest.skip("requires local Go runner and Graphon worker")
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
                            "label": "Document",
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
                    "outputs": [{"variable": "text", "value_selector": ["x", "text"]}],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "x", "sourceHandle": "source"},
            {"id": "e2", "source": "x", "target": "e", "sourceHandle": "source"},
        ],
    }
    seeded, _ = _seed_custom_published_app(
        flask_app_with_containers, mode=AppMode.WORKFLOW, workflow_type=WorkflowType.WORKFLOW, graph=graph
    )
    headers = {"Authorization": f"Bearer {seeded.api_token}"}
    client = test_client_with_containers
    upload = client.post(
        "/v1/files/upload",
        headers=headers,
        data={"file": (BytesIO(b"runtime attachment"), "sample.txt"), "user": "reader"},
    )
    assert upload.status_code == 201, upload.get_data(as_text=True)
    doc = {"type": "document", "transfer_method": "local_file", "upload_file_id": upload.get_json()["id"]}
    with config_overrides_context(
        WORKFLOW_RUNTIME_BACKEND="apprunner",
        APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
        INNER_API_KEY=dedicated_runner.key,
    ):
        response = client.post(
            "/v1/workflows/run",
            headers=headers,
            json={"inputs": {"doc": doc}, "response_mode": "blocking", "user": "reader"},
        )
        assert response.status_code == 200, response.get_data(as_text=True)
        body = response.get_json()
        assert body["data"]["outputs"] == {"text": "runtime attachment"}, body
        with flask_app_with_containers.app_context():
            assert db.session.get_one(WorkflowRunRoute, body["workflow_run_id"]).backend == "standalone"


def _approval_graph() -> dict[str, object]:
    """Return a fresh graph with an editable initiator-only approval."""
    return {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "h",
                "data": {
                    "type": "human-input",
                    "version": "2",
                    "title": "Review",
                    "form_content": "Review: {{#$output.note#}}",
                    "inputs": [
                        {
                            "type": "paragraph",
                            "output_variable_name": "note",
                            "default": {"type": "constant", "value": "draft"},
                        }
                    ],
                    "recipients_spec": [{"type": "initiator"}],
                    "message_template": {"subject": "Review", "body": "Open {{#url#}}"},
                    "debug_mode": {"enabled": False, "channels": []},
                    "user_actions": [{"id": "approve", "title": "Approve"}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "note", "value_selector": ["h", "note"]}],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "h", "sourceHandle": "source"},
            {"id": "e2", "source": "h", "target": "e", "sourceHandle": "approve"},
        ],
    }


def test_chatflow_approval_history_and_resume(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
) -> None:
    """Restore the same pending message from history and resume it after backend rollback."""
    from libs.key_providers import generate_key_pair

    if dedicated_runner is None:
        pytest.skip("requires local Go runner and Graphon worker")
    graph = _approval_graph()
    nodes = cast(list[dict[str, object]], graph["nodes"])
    nodes.insert(1, {"id": "before", "data": {"type": "answer", "title": "Before", "answer": "Waiting. "}})
    edges = cast(list[dict[str, object]], graph["edges"])
    edges[0]["target"] = "before"
    edges.append({"id": "e3", "source": "before", "target": "h", "sourceHandle": "source"})
    nodes[-1]["data"] = {"type": "answer", "title": "Answer", "answer": "Approved: {{#h.note#}}"}
    seeded, _ = _seed_custom_published_app(
        flask_app_with_containers, mode=AppMode.ADVANCED_CHAT, workflow_type=WorkflowType.CHAT, graph=graph
    )
    with flask_app_with_containers.app_context():
        tenant = db.session.get_one(Tenant, seeded.tenant_id)
        tenant.encrypt_public_key = generate_key_pair(tenant.id)
        db.session.commit()
    headers = {"Authorization": f"Bearer {seeded.api_token}"}
    client = test_client_with_containers
    with config_overrides_context(
        WORKFLOW_RUNTIME_BACKEND="apprunner",
        APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
        APP_RUNNER_RESUME_ENDPOINT=dedicated_runner.endpoint,
        INNER_API_KEY=dedicated_runner.key,
    ):
        response = client.post(
            "/v1/chat-messages",
            headers=headers,
            json={
                "inputs": {},
                "query": "approve",
                "response_mode": "streaming",
                "user": "reviewer",
                "auto_generate_name": False,
            },
        )
        events = _parse_sse(response.get_data())
        assert events[-1]["event"] == "workflow_paused", events[-1]
        run_id = str(events[-1]["workflow_run_id"])
        message_id = events[-1]["message_id"]
        conversation_id = events[-1]["conversation_id"]
        assert events[-2]["message_id"] == message_id
        with flask_app_with_containers.app_context():
            assert db.session.get_one(WorkflowRunRoute, run_id).backend == "standalone"
        with config_overrides_context(WORKFLOW_RUNTIME_BACKEND="legacy"):
            history = client.get(
                "/v1/messages", headers=headers, query_string={"user": "reviewer", "conversation_id": conversation_id}
            ).get_json()
            turn = history["data"][0]
            assert turn["id"] == message_id
            prefix = "".join(str(e["answer"]) for e in events if e["event"] == "message")
            assert prefix.strip() == "Waiting."
            assert turn["answer"] == prefix
            assert len(turn["extra_contents"]) == 1
            path = f"/v1/workflow/{run_id}/events"
            snapshot = _parse_sse(client.get(path, headers=headers, query_string={"user": "reviewer"}).get_data())
            assert snapshot[-1]["event"] == "workflow_paused"
            started = [cast(dict[str, object], e["data"]) for e in snapshot if e["event"] == "node_started"]
            assert [node["node_id"] for node in started] == ["s", "before", "h"]
            form = cast(dict[str, object], snapshot[-2]["data"])
            assert turn["extra_contents"][0]["form_definition"]["form_id"] == form["form_id"]
            assert client.get(path, headers=headers, query_string={"user": "other"}).status_code == 404
            following = client.get(
                path, headers=headers, query_string={"user": "reviewer", "continue_on_pause": "true"}, buffered=False
            )
            # The Web App waits for the pause snapshot before enabling submission.
            frames = iter(following.iter_encoded())
            replayed: list[dict[str, object]] = []
            while not replayed or replayed[-1]["event"] != "workflow_paused":
                replayed.extend(_parse_sse(next(frames)))
            assert [e["event"] for e in replayed].count("human_input_required") == 1
            submitted = client.post(
                f"/v1/form/human_input/{form['form_token']}",
                headers=headers,
                json={"user": "reviewer", "action": "approve", "inputs": {"note": "同意"}},
            )
            assert submitted.status_code == 200, submitted.get_data(as_text=True)
            resumed = _parse_sse(b"".join(frames))
            assert resumed[-1]["event"] == "message_end", resumed[-1].get("data")
            assert resumed[-1]["message_id"] == message_id
            assert resumed[-1]["conversation_id"] == conversation_id
            assert [e["event"] for e in resumed].count("human_input_form_filled") == 1
            assert all(e["event"] != "human_input_required" for e in resumed)
            history = client.get(
                "/v1/messages", headers=headers, query_string={"user": "reviewer", "conversation_id": conversation_id}
            ).get_json()
            assert len(history["data"]) == 1
            answer = history["data"][0]["answer"]
            assert answer.startswith(prefix)
            assert answer.endswith("Approved: 同意")
            assert answer.count("Waiting.") == 1
            assert history["data"][0]["extra_contents"][0]["submitted"] is True

        another = client.post(
            "/v1/chat-messages",
            headers=headers,
            json={
                "inputs": {},
                "query": "cancel",
                "response_mode": "streaming",
                "user": "reviewer",
                "conversation_id": conversation_id,
            },
        )
        waiting = _parse_sse(another.get_data())[-1]
        assert waiting["event"] == "workflow_paused"
        with flask_app_with_containers.app_context():
            assert db.session.get_one(WorkflowRunRoute, str(waiting["workflow_run_id"])).backend == "standalone"
        stop_path = f"/v1/chat-messages/{waiting['task_id']}/stop"
        for _ in range(2):
            assert client.post(stop_path, headers=headers, json={"user": "reviewer"}).status_code == 200
        history = client.get(
            "/v1/messages", headers=headers, query_string={"user": "reviewer", "conversation_id": conversation_id}
        ).get_json()
        stopped = next(item for item in history["data"] if item["id"] == waiting["message_id"])
        assert stopped["extra_contents"] == []
        assert stopped["answer"] == prefix
        with flask_app_with_containers.app_context():
            assert db.session.get_one(WorkflowRun, str(waiting["workflow_run_id"])).status == "stopped"


def test_service_api_approval_reconnect_and_rollback(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
) -> None:
    """Both response modes expose a usable form. Rollback must preserve its standalone resume owner."""
    from libs.key_providers import generate_key_pair

    if dedicated_runner is None:
        pytest.skip("requires local Go runner and Graphon worker")
    graph = _approval_graph()
    seeded, _ = _seed_custom_published_app(
        flask_app_with_containers, mode=AppMode.WORKFLOW, workflow_type=WorkflowType.WORKFLOW, graph=graph
    )
    with flask_app_with_containers.app_context():
        tenant = db.session.get_one(Tenant, seeded.tenant_id)
        tenant.encrypt_public_key = generate_key_pair(tenant.id)
        db.session.commit()
    headers = {"Authorization": f"Bearer {seeded.api_token}"}
    client = test_client_with_containers
    with config_overrides_context(
        WORKFLOW_RUNTIME_BACKEND="apprunner",
        APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
        APP_RUNNER_RESUME_ENDPOINT=dedicated_runner.endpoint,
        INNER_API_KEY=dedicated_runner.key,
    ):
        for mode in ("blocking", "streaming"):
            response = client.post(
                "/v1/workflows/run", headers=headers, json={"inputs": {}, "response_mode": mode, "user": "reviewer"}
            )
            assert response.status_code == 200
            if mode == "blocking":
                result = response.get_json()
            else:
                events = _parse_sse(response.get_data())
                assert [event["event"] for event in events[-2:]] == ["human_input_required", "workflow_paused"]
                result = events[-1]
            data = result["data"]
            assert isinstance(data, dict)
            assert data["status"] == "paused", data.get("error")
            reason = data["reasons"][0]
            assert reason["inputs"]
            assert reason["actions"]
            assert reason["form_token"]
            assert reason["expiration_time"]
            assert reason["display_in_ui"]
            run_id = result["workflow_run_id"]
            with config_overrides_context(WORKFLOW_RUNTIME_BACKEND="legacy"):
                path = f"/v1/workflow/{run_id}/events"
                assert client.get(path, headers=headers, query_string={"user": "other"}).status_code == 404
                paused = client.get(path, headers=headers, query_string={"user": "reviewer"})
                assert _parse_sse(paused.get_data())[-1]["event"] == "workflow_paused"
                following = client.get(
                    path,
                    headers=headers,
                    query_string={"user": "reviewer", "continue_on_pause": "true"},
                    buffered=False,
                )
                assert following.status_code == 200
                submitted = client.post(
                    f"/v1/form/human_input/{reason['form_token']}",
                    headers=headers,
                    json={"user": "reviewer", "action": "approve", "inputs": {"note": "同意"}},
                )
                assert submitted.status_code == 200, submitted.get_data(as_text=True)
                assert _parse_sse(following.get_data())[-1]["event"] == "workflow_finished"
                resumed = client.get(path, headers=headers, query_string={"user": "reviewer"})
                finish = _parse_sse(resumed.get_data())[-1]
                assert finish["event"] == "workflow_finished"
                assert cast(dict[str, object], finish["data"])["outputs"] == {"note": "同意"}


def test_service_api_moderation_and_historical_revision_fall_back_before_dispatch(
    flask_app_with_containers: Flask, test_client_with_containers: FlaskClient
) -> None:
    """An unavailable runner cannot affect a moderated publication or a pinned historical request."""
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"variable": "value", "label": "Value", "type": "text-input", "required": True}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "echo", "value_selector": ["s", "value"]}],
                },
            },
        ],
        "edges": [{"id": "e1", "source": "s", "target": "e", "sourceHandle": "source"}],
    }
    seeded, _ = _seed_custom_published_app(
        flask_app_with_containers, mode=AppMode.WORKFLOW, workflow_type=WorkflowType.WORKFLOW, graph=graph
    )
    with flask_app_with_containers.app_context():
        original = db.session.get_one(Workflow, seeded.workflow_id)
        current = Workflow.new(
            tenant_id=seeded.tenant_id,
            app_id=seeded.app_id,
            type=WorkflowType.WORKFLOW.value,
            version="2026-12-29 11:00:00",
            graph=original.graph,
            features=json.dumps(
                {
                    "sensitive_word_avoidance": {
                        "enabled": True,
                        "type": "keywords",
                        "config": {
                            "keywords": "forbidden",
                            "inputs_config": {"enabled": True, "preset_response": "Blocked"},
                            "outputs_config": {"enabled": False, "preset_response": ""},
                        },
                    }
                }
            ),
            created_by=original.created_by,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        db.session.add(current)
        db.session.flush()
        current_id = current.id
        db.session.get_one(App, seeded.app_id).workflow_id = current_id
        db.session.commit()

    with config_overrides_context(WORKFLOW_RUNTIME_BACKEND="apprunner", APP_RUNNER_ENDPOINT="127.0.0.1:1"):
        for path, revision in [
            ("/v1/workflows/run", current_id),
            (f"/v1/workflows/{seeded.workflow_id}/run", seeded.workflow_id),
        ]:
            response = test_client_with_containers.post(
                path,
                headers={"Authorization": f"Bearer {seeded.api_token}"},
                json={"inputs": {"value": "hello 世界"}, "response_mode": "blocking", "user": "fallback"},
            )
            assert response.status_code == 200, response.get_data(as_text=True)
            body = response.get_json()
            assert body["data"]["outputs"] == {"echo": "hello 世界"}
            with flask_app_with_containers.app_context():
                run = db.session.get_one(WorkflowRun, body["workflow_run_id"])
                assert run.workflow_id == revision
                assert db.session.get(WorkflowRunRoute, run.id) is None


def test_service_api_control_flow_and_partial_succeeded_across_runtimes(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M2: Iteration + Loop + VariableAssigner + Parallel Retry/Default-Value (PARTIAL_SUCCEEDED) on both runtimes."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(_controlled_sandbox))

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
                "id": "mk_arr",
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
                    "iterator_selector": ["mk_arr", "items"],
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
                "id": "flaky",
                "data": {
                    "type": "code",
                    "title": "FlakyCode",
                    "code_language": "python3",
                    "code": "def main(): raise_boom()",
                    "variables": [],
                    "outputs": {"val": {"type": "string"}},
                    "retry_config": {"retry_enabled": True, "max_retries": 1, "retry_interval": 1},
                    "error_strategy": "default-value",
                    "default_value": [{"key": "val", "type": "string", "value": "fallback-ok"}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "items", "value_selector": ["iter", "output"]},
                        {"variable": "cnt", "value_selector": ["lp", "cnt"]},
                        {"variable": "fallback", "value_selector": ["flaky", "val"]},
                    ],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "mk_arr", "sourceHandle": "source"},
            {"id": "e2", "source": "mk_arr", "target": "iter", "sourceHandle": "source"},
            {
                "id": "e3",
                "source": "iter_start",
                "target": "iter_tpl",
                "sourceHandle": "source",
                "data": {"isInIteration": True, "iteration_id": "iter"},
            },
            {"id": "e4", "source": "iter", "target": "lp", "sourceHandle": "source"},
            {
                "id": "e5",
                "source": "lp_start",
                "target": "lp_assign",
                "sourceHandle": "source",
                "data": {"isInLoop": True, "loop_id": "lp"},
            },
            {"id": "e6", "source": "s", "target": "flaky", "sourceHandle": "source"},
            {"id": "e7", "source": "lp", "target": "e", "sourceHandle": "source"},
            {"id": "e8", "source": "flaky", "target": "e", "sourceHandle": "source"},
        ],
    }

    modes: list[RuntimeMode] = [RuntimeMode.EMBEDDED]
    if dedicated_runner is not None:
        modes.append(RuntimeMode.DEDICATED)

    expected_outputs = {"items": ["item:v1", "item:v2"], "cnt": 3, "fallback": "fallback-ok"}
    embedded_exceptions = None
    for mode in modes:
        seeded, _ = _seed_custom_published_app(
            flask_app_with_containers, mode=AppMode.WORKFLOW, workflow_type=WorkflowType.WORKFLOW, graph=graph
        )
        headers = {"Authorization": f"Bearer {seeded.api_token}"}
        threads = _install_inline_celery_stream_worker(flask_app_with_containers, monkeypatch)
        overrides: dict[str, object] = {}
        if mode == "dedicated":
            assert dedicated_runner is not None
            overrides.update(
                {
                    "INNER_API_KEY": dedicated_runner.key,
                    "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                    "APP_RUNNER_ENDPOINT": dedicated_runner.endpoint,
                }
            )
        else:
            overrides.update({"WORKFLOW_RUNTIME_BACKEND": "legacy"})

        with config_overrides_context(**overrides):
            # Blocking run
            resp = test_client_with_containers.post(
                "/v1/workflows/run",
                headers=headers,
                json={"inputs": {"seed": "v"}, "response_mode": "blocking", "user": f"m2-{mode}"},
            )
            assert resp.status_code == 200, resp.get_data(as_text=True)
            body = resp.get_json()
            assert body["data"]["status"] == "partial-succeeded"
            assert body["data"]["outputs"] == expected_outputs
            block_run_id = body["workflow_run_id"]

            # Streaming run
            sresp = test_client_with_containers.post(
                "/v1/workflows/run",
                headers=headers,
                json={"inputs": {"seed": "v"}, "response_mode": "streaming", "user": f"m2-stream-{mode}"},
            )
            assert sresp.status_code == 200, sresp.get_data(as_text=True)
            events = _parse_sse(sresp.get_data())
            for t in threads:
                t.join(timeout=15)

            ev_types = {e["event"] for e in events}
            assert {
                "iteration_started",
                "iteration_completed",
                "loop_started",
                "loop_completed",
                "node_retry",
            } <= ev_types
            finished = [e for e in events if e["event"] == "workflow_finished"]
            assert len(finished) == 1
            fin_data = cast(dict[str, object], finished[0]["data"])
            assert fin_data["status"] == "partial-succeeded"
            assert fin_data["outputs"] == expected_outputs
            for envelope in (body["data"], fin_data):
                for key in ("created_at", "finished_at", "elapsed_time", "total_tokens", "total_steps"):
                    assert envelope.get(key) is not None, key

        with flask_app_with_containers.app_context():
            run = db.session.get(WorkflowRun, block_run_id)
            assert run is not None
            assert run.status == WorkflowExecutionStatus.PARTIAL_SUCCEEDED
            if mode == RuntimeMode.EMBEDDED:
                assert run.exceptions_count > 0
                embedded_exceptions = run.exceptions_count
            else:
                assert run.exceptions_count == embedded_exceptions


def test_service_api_model_structured_output_moderation_and_billing_dedicated(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M4: Structured output, QuestionClassifier, ParameterExtractor, Chatflow Memory, Moderation & Billing via HTTP."""
    if dedicated_runner is None:
        pytest.skip("dify-runner binary not built")
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

    # 1. Workflow: QuestionClassifier -> ParameterExtractor -> Structured Output LLM + total_tokens in PG
    wf_graph: dict[str, object] = {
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
                    "classes": [{"id": "c_billing", "name": "Billing"}, {"id": "c_support", "name": "Support"}],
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
                        {"name": "customer", "type": "string", "description": "Customer", "required": True},
                        {"name": "amount", "type": "number", "description": "Amount", "required": True},
                    ],
                    "reasoning_mode": "prompt",
                },
            },
            {
                "id": "llm_s",
                "data": {
                    "type": "llm",
                    "title": "Structured",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "Summarize {{#pe.customer#}}"}],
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
                    "outputs": [
                        {"variable": "cls", "value_selector": ["qc", "class_name"]},
                        {"variable": "customer", "value_selector": ["pe", "customer"]},
                        {"variable": "amount", "value_selector": ["pe", "amount"]},
                        {"variable": "structured", "value_selector": ["llm_s", "structured_output"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "qc"},
            {"source": "qc", "sourceHandle": "c_billing", "target": "pe"},
            {"source": "pe", "target": "llm_s"},
            {"source": "llm_s", "target": "e"},
        ],
    }
    wf_seed, _ = _seed_custom_published_app(
        flask_app_with_containers, mode=AppMode.WORKFLOW, workflow_type=WorkflowType.WORKFLOW, graph=wf_graph
    )
    with config_overrides_context(
        INNER_API_KEY=dedicated_runner.key,
        WORKFLOW_RUNTIME_BACKEND="apprunner",
        APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
    ):
        resp = test_client_with_containers.post(
            "/v1/workflows/run",
            headers={"Authorization": f"Bearer {wf_seed.api_token}"},
            json={"inputs": {"q": "Invoice Alice 42"}, "response_mode": "blocking", "user": "m4-wf"},
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["data"]["outputs"] == {
            "cls": "Billing",
            "customer": "Alice",
            "amount": 42,
            "structured": {"summary": "itest-ok", "score": 9},
        }
        wf_run_id = body["workflow_run_id"]

    with flask_app_with_containers.app_context():
        wf_run = db.session.get(WorkflowRun, wf_run_id)
        assert wf_run is not None
        assert wf_run.total_tokens == 60  # 3 LLM calls x 20 tokens

    # 2. Chatflow: Memory + Input Moderation + Output Moderation (message_replace) + Message billing in PG
    chat_graph: dict[str, object] = {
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
    chat_seed, _ = _seed_custom_published_app(
        flask_app_with_containers, mode=AppMode.ADVANCED_CHAT, workflow_type=WorkflowType.CHAT, graph=chat_graph
    )
    chat_headers = {"Authorization": f"Bearer {chat_seed.api_token}"}
    with config_overrides_context(
        INNER_API_KEY=dedicated_runner.key,
        WORKFLOW_RUNTIME_BACKEND="apprunner",
        APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
    ):
        # Turn 1: normal blocking + billing
        t1 = test_client_with_containers.post(
            "/v1/chat-messages",
            headers=chat_headers,
            json={
                "inputs": {},
                "query": "hi-mem",
                "response_mode": "blocking",
                "user": "m4-chat",
                "auto_generate_name": False,
            },
        )
        assert t1.status_code == 200, t1.get_data(as_text=True)
        b1 = t1.get_json()
        conv_id = b1["conversation_id"]
        msg1_id = b1["message_id"]
        assert b1["answer"] == "LLM(2):hi-mem"
        assert b1["metadata"]["usage"]["total_tokens"] == 20

        # Turn 2: memory injects Turn 1 (message count grows from 2 -> 4)
        t2 = test_client_with_containers.post(
            "/v1/chat-messages",
            headers=chat_headers,
            json={
                "inputs": {},
                "query": "follow-up",
                "conversation_id": conv_id,
                "response_mode": "blocking",
                "user": "m4-chat",
            },
        )
        assert t2.status_code == 200, t2.get_data(as_text=True)
        assert t2.get_json()["answer"] == "LLM(4):follow-up"

        # Turn 3: input moderation blocks before LLM
        t3 = test_client_with_containers.post(
            "/v1/chat-messages",
            headers=chat_headers,
            json={
                "inputs": {},
                "query": "contains FORBIDDEN_INPUT",
                "conversation_id": conv_id,
                "response_mode": "blocking",
                "user": "m4-chat",
            },
        )
        assert t3.status_code == 200, t3.get_data(as_text=True)
        assert t3.get_json()["answer"] == "Blocked by input guard"

        # Turn 4: streaming output moderation emits message_replace
        t4 = test_client_with_containers.post(
            "/v1/chat-messages",
            headers=chat_headers,
            json={
                "inputs": {},
                "query": "trigger_output_mod",
                "conversation_id": conv_id,
                "response_mode": "streaming",
                "user": "m4-chat",
            },
        )
        assert t4.status_code == 200, t4.get_data(as_text=True)
        events4 = _parse_sse(t4.get_data())
        replaces = [e for e in events4 if e.get("event") == "message_replace"]
        assert replaces
        assert replaces[0]["answer"] == "Redacted by output guard"

    with flask_app_with_containers.app_context():
        msg1 = db.session.get(Message, msg1_id)
        assert msg1 is not None
        assert msg1.message_tokens == 12
        assert msg1.answer_tokens == 8
        assert msg1.total_price == Decimal("0.0020")
        assert msg1.currency == "USD"


def test_service_api_knowledge_rerank_and_generalized_tool_dedicated(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M5: Knowledge Retrieval (rerank + metadata filtering) + Generalized Plugin Tool in one graph via HTTP."""
    if dedicated_runner is None:
        pytest.skip("dify-runner binary not built")
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)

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
                "id": "kr",
                "data": {
                    "type": "knowledge-retrieval",
                    "title": "Retrieve",
                    "query_variable_selector": ["s", "q"],
                    "dataset_ids": ["__DATASET_ID__"],
                    "retrieval_mode": "multiple",
                    "multiple_retrieval_config": {
                        "top_k": 3,
                        "score_threshold": 0.5,
                        "reranking_enable": True,
                        "reranking_mode": "reranking_model",
                        "reranking_model": {"provider": "cohere", "model": "rerank-v3"},
                    },
                    "metadata_filtering_mode": "manual",
                    "metadata_filtering_conditions": {
                        "logical_operator": "and",
                        "conditions": [{"name": "category", "comparison_operator": "is", "value": "docs"}],
                    },
                },
            },
            {
                "id": "t",
                "data": {
                    "type": "tool",
                    "title": "PluginTool",
                    "provider_type": "plugin",
                    "provider_id": "acme/search",
                    "provider_name": "acme/search",
                    "tool_name": "web_search",
                    "tool_label": "WebSearch",
                    "credential_id": "cred-1",
                    "tool_configurations": {"region": "us"},
                    "tool_parameters": {
                        "query": {"type": "mixed", "value": "find:{{#s.q#}}"},
                        "mode": {"type": "constant", "value": "deep"},
                    },
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "kb", "value_selector": ["kr", "result"]},
                        {"variable": "tool_text", "value_selector": ["t", "text"]},
                        {"variable": "tool_json", "value_selector": ["t", "json"]},
                    ],
                },
            },
        ],
        "edges": [
            {"source": "s", "target": "kr"},
            {"source": "kr", "target": "t"},
            {"source": "t", "target": "e"},
        ],
    }
    seeded, _ = _seed_custom_published_app(
        flask_app_with_containers,
        mode=AppMode.WORKFLOW,
        workflow_type=WorkflowType.WORKFLOW,
        graph=graph,
        with_dataset=True,
    )
    with config_overrides_context(
        INNER_API_KEY=dedicated_runner.key,
        WORKFLOW_RUNTIME_BACKEND="apprunner",
        APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
    ):
        resp = test_client_with_containers.post(
            "/v1/workflows/run",
            headers={"Authorization": f"Bearer {seeded.api_token}"},
            json={"inputs": {"q": "runner-docs"}, "response_mode": "blocking", "user": "m5-user"},
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)
        out = resp.get_json()["data"]["outputs"]
        assert out["kb"][0]["content"] == "hit:runner-docs:reranked:manual"
        assert out["tool_text"] == "tool:plugin:web_search:find:runner-docs:deep"
        assert out["tool_json"] == [{"provider": "acme/search", "query": "find:runner-docs"}]


def test_console_studio_draft_debug_and_node_details_across_runtimes(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M6: Console /workflows/draft/run persists full node details & WorkflowDraftVariables across both runtimes."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(_controlled_sandbox))

    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "val", "label": "Val", "required": True}],
                },
            },
            {
                "id": "tpl",
                "data": {
                    "type": "template-transform",
                    "title": "FormatDraft",
                    "template": "draft:{{ val }}",
                    "variables": [{"variable": "val", "value_selector": ["s", "val"]}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "result", "value_selector": ["tpl", "output"]}],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "tpl", "sourceHandle": "source"},
            {"id": "e2", "source": "tpl", "target": "e", "sourceHandle": "source"},
        ],
    }

    modes: list[RuntimeMode] = [RuntimeMode.EMBEDDED]
    if dedicated_runner is not None:
        modes.append(RuntimeMode.DEDICATED)

    for mode in modes:
        with flask_app_with_containers.app_context():
            session = db.session()
            account, tenant = create_console_account_and_tenant(session)
            app_model = create_console_app(session, tenant.id, account.id, AppMode.WORKFLOW)
            draft_wf = Workflow.new(
                tenant_id=tenant.id,
                app_id=app_model.id,
                type=WorkflowType.WORKFLOW.value,
                version=Workflow.VERSION_DRAFT,
                graph=json.dumps(graph),
                features=json.dumps({}),
                created_by=account.id,
                environment_variables=[],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )
            db.session.add(draft_wf)
            db.session.commit()
            app_id, account_id = app_model.id, account.id
            headers = authenticate_console_client(test_client_with_containers, account)

        threads = _install_inline_celery_stream_worker(flask_app_with_containers, monkeypatch)
        overrides: dict[str, object] = {}
        if mode == "dedicated":
            assert dedicated_runner is not None
            overrides.update(
                {
                    "INNER_API_KEY": dedicated_runner.key,
                    "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                    "APP_RUNNER_ENDPOINT": dedicated_runner.endpoint,
                }
            )
        else:
            overrides.update({"WORKFLOW_RUNTIME_BACKEND": "legacy"})

        with config_overrides_context(**overrides):
            resp = test_client_with_containers.post(
                f"/console/api/apps/{app_id}/workflows/draft/run",
                headers=headers,
                json={"inputs": {"val": f"studio-{mode}"}},
            )
            assert resp.status_code == 200, resp.get_data(as_text=True)
            events = _parse_sse(resp.get_data())
            for t in threads:
                t.join(timeout=15)

            finished = [e for e in events if e.get("event") == "workflow_finished"]
            assert len(finished) == 1
            fin_data = cast(dict[str, object], finished[0]["data"])
            assert fin_data["status"] == "succeeded"
            assert fin_data["outputs"] == {"result": f"draft:studio-{mode}"}
            run_id = str(finished[0]["workflow_run_id"])

        with flask_app_with_containers.app_context():
            wf_run = db.session.get(WorkflowRun, run_id)
            assert wf_run is not None
            assert wf_run.version == Workflow.VERSION_DRAFT
            assert wf_run.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING
            node_rows = {
                r.node_id: r
                for r in db.session.scalars(
                    select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.workflow_run_id == run_id)
                ).all()
            }
            assert set(node_rows) == {"s", "tpl", "e"}
            assert json.loads(node_rows["tpl"].outputs or "{}") == {"output": f"draft:studio-{mode}"}
            draft_vars = db.session.scalars(
                select(WorkflowDraftVariable).where(
                    WorkflowDraftVariable.app_id == app_id,
                    WorkflowDraftVariable.user_id == account_id,
                    WorkflowDraftVariable.node_id == "tpl",
                )
            ).all()
            assert len(draft_vars) == 1
            assert draft_vars[0].get_value(session=db.session()).to_object() == f"draft:studio-{mode}"
            route = db.session.get(WorkflowRunRoute, run_id)
            if mode == "dedicated":
                assert route is not None
                assert route.backend == "standalone"
            else:
                assert route is None


def test_web_app_and_explore_workflow_and_chatflow_across_runtimes(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WEB_APP (enable_site only) and EXPLORE InstalledApp (neither API nor site) on both Workflow and Chatflow."""
    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(_controlled_sandbox))

    wf_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "who", "label": "Who", "required": True}],
                },
            },
            {
                "id": "tpl",
                "data": {
                    "type": "template-transform",
                    "title": "Greet",
                    "template": "hi:{{ who }}",
                    "variables": [{"variable": "who", "value_selector": ["s", "who"]}],
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "msg", "value_selector": ["tpl", "output"]}],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "tpl", "sourceHandle": "source"},
            {"id": "e2", "source": "tpl", "target": "e", "sourceHandle": "source"},
        ],
    }

    cf_graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "assign",
                "data": {
                    "type": "assigner",
                    "version": "2",
                    "title": "Inc",
                    "items": [
                        {
                            "variable_selector": ["conversation", "turns"],
                            "input_type": "constant",
                            "operation": "+=",
                            "value": 1,
                        }
                    ],
                },
            },
            {
                "id": "ans",
                "data": {
                    "type": "answer",
                    "title": "Reply",
                    "answer": "echo:{{#sys.query#}}#{{#conversation.turns#}}",
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "assign", "sourceHandle": "source"},
            {"id": "e2", "source": "assign", "target": "ans", "sourceHandle": "source"},
        ],
    }

    modes: list[RuntimeMode] = [RuntimeMode.EMBEDDED]
    if dedicated_runner is not None:
        modes.append(RuntimeMode.DEDICATED)

    for mode in modes:
        with flask_app_with_containers.app_context():
            session = db.session()
            account, tenant = create_console_account_and_tenant(session)
            console_headers = authenticate_console_client(test_client_with_containers, account)

            # 1. WebApp Workflow (enable_api=False, enable_site=True)
            web_wf_app = create_console_app(session, tenant.id, account.id, AppMode.WORKFLOW)
            web_wf_app.enable_api = False
            web_wf_app.enable_site = True
            web_wf = Workflow.new(
                tenant_id=tenant.id,
                app_id=web_wf_app.id,
                type=WorkflowType.WORKFLOW.value,
                version="2026-12-29 12:00:00",
                graph=json.dumps(wf_graph),
                features=json.dumps({}),
                created_by=account.id,
                environment_variables=[],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )
            db.session.add(web_wf)
            db.session.flush()
            web_wf_app.workflow_id = web_wf.id
            web_wf_code = f"wf{secrets.token_hex(6)}"
            web_wf_site = Site(
                app_id=web_wf_app.id,
                title="Web WF",
                code=web_wf_code,
                default_language="en-US",
                customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
            )
            db.session.add(web_wf_site)

            # 2. WebApp Chatflow (enable_api=False, enable_site=True)
            web_cf_app = create_console_app(session, tenant.id, account.id, AppMode.ADVANCED_CHAT)
            web_cf_app.enable_api = False
            web_cf_app.enable_site = True
            web_cf = Workflow.new(
                tenant_id=tenant.id,
                app_id=web_cf_app.id,
                type=WorkflowType.CHAT.value,
                version="2026-12-29 12:00:00",
                graph=json.dumps(cf_graph),
                features=json.dumps({}),
                created_by=account.id,
                environment_variables=[],
                conversation_variables=[IntegerVariable(id="turns-v", name="turns", value=0)],
                rag_pipeline_variables=[],
            )
            db.session.add(web_cf)
            db.session.flush()
            web_cf_app.workflow_id = web_cf.id
            web_cf_code = f"cf{secrets.token_hex(6)}"
            web_cf_site = Site(
                app_id=web_cf_app.id,
                title="Web CF",
                code=web_cf_code,
                default_language="en-US",
                customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
            )
            db.session.add(web_cf_site)

            # 3. Explore InstalledApp Workflow (enable_api=False, enable_site=False)
            exp_wf_app = create_console_app(session, tenant.id, account.id, AppMode.WORKFLOW)
            exp_wf_app.enable_api = False
            exp_wf_app.enable_site = False
            exp_wf = Workflow.new(
                tenant_id=tenant.id,
                app_id=exp_wf_app.id,
                type=WorkflowType.WORKFLOW.value,
                version="2026-12-29 12:00:00",
                graph=json.dumps(wf_graph),
                features=json.dumps({}),
                created_by=account.id,
                environment_variables=[],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )
            db.session.add(exp_wf)
            db.session.flush()
            exp_wf_app.workflow_id = exp_wf.id
            exp_wf_installed = InstalledApp(tenant_id=tenant.id, app_id=exp_wf_app.id, app_owner_tenant_id=tenant.id)
            db.session.add(exp_wf_installed)

            # 4. Explore InstalledApp Chatflow (enable_api=False, enable_site=False)
            exp_cf_app = create_console_app(session, tenant.id, account.id, AppMode.ADVANCED_CHAT)
            exp_cf_app.enable_api = False
            exp_cf_app.enable_site = False
            exp_cf = Workflow.new(
                tenant_id=tenant.id,
                app_id=exp_cf_app.id,
                type=WorkflowType.CHAT.value,
                version="2026-12-29 12:00:00",
                graph=json.dumps(cf_graph),
                features=json.dumps({}),
                created_by=account.id,
                environment_variables=[],
                conversation_variables=[IntegerVariable(id="turns-v", name="turns", value=0)],
                rag_pipeline_variables=[],
            )
            db.session.add(exp_cf)
            db.session.flush()
            exp_cf_app.workflow_id = exp_cf.id
            exp_cf_installed = InstalledApp(tenant_id=tenant.id, app_id=exp_cf_app.id, app_owner_tenant_id=tenant.id)
            db.session.add(exp_cf_installed)

            db.session.commit()
            account_id = account.id
            exp_wf_installed_id = exp_wf_installed.id
            exp_cf_installed_id = exp_cf_installed.id

        threads = _install_inline_celery_stream_worker(flask_app_with_containers, monkeypatch)
        overrides: dict[str, object] = {
            "WEBAPP_ACCOUNT_PASSPORT_ENABLED": False,
        }
        if mode == "dedicated":
            assert dedicated_runner is not None
            overrides.update(
                {
                    "INNER_API_KEY": dedicated_runner.key,
                    "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                    "APP_RUNNER_ENDPOINT": dedicated_runner.endpoint,
                }
            )
        else:
            overrides.update({"WORKFLOW_RUNTIME_BACKEND": "legacy"})

        with config_overrides_context(**overrides):
            # --- 1. WebApp Workflow ---
            p1 = test_client_with_containers.get("/api/passport", headers={HEADER_NAME_APP_CODE: web_wf_code})
            assert p1.status_code == 200, p1.get_data(as_text=True)
            web_wf_headers = {
                HEADER_NAME_APP_CODE: web_wf_code,
                HEADER_NAME_PASSPORT: str(p1.get_json()["access_token"]),
            }
            r1 = test_client_with_containers.post(
                "/api/workflows/run", headers=web_wf_headers, json={"inputs": {"who": f"web-{mode}"}}
            )
            assert r1.status_code == 200, r1.get_data(as_text=True)
            e1 = _parse_sse(r1.get_data())
            for t in threads:
                t.join(timeout=15)
            f1 = [e for e in e1 if e.get("event") == "workflow_finished"]
            assert len(f1) == 1
            assert cast(dict[str, object], f1[0]["data"])["outputs"] == {"msg": f"hi:web-{mode}"}
            web_wf_run_id = str(f1[0]["workflow_run_id"])

            # --- 2. WebApp Chatflow (2 turns) ---
            p2 = test_client_with_containers.get("/api/passport", headers={HEADER_NAME_APP_CODE: web_cf_code})
            assert p2.status_code == 200, p2.get_data(as_text=True)
            web_cf_headers = {
                HEADER_NAME_APP_CODE: web_cf_code,
                HEADER_NAME_PASSPORT: str(p2.get_json()["access_token"]),
            }
            r2a = test_client_with_containers.post(
                "/api/chat-messages",
                headers=web_cf_headers,
                json={"inputs": {}, "query": "first", "response_mode": "streaming"},
            )
            assert r2a.status_code == 200, r2a.get_data(as_text=True)
            e2a = _parse_sse(r2a.get_data())
            for t in threads:
                t.join(timeout=15)
            ans2a = "".join(str(e.get("answer", "")) for e in e2a if e.get("event") == "message")
            assert ans2a == "echo:first#1"
            web_conv_id = str(e2a[0]["conversation_id"])

            r2b = test_client_with_containers.post(
                "/api/chat-messages",
                headers=web_cf_headers,
                json={"inputs": {}, "query": "second", "conversation_id": web_conv_id, "response_mode": "streaming"},
            )
            assert r2b.status_code == 200, r2b.get_data(as_text=True)
            e2b = _parse_sse(r2b.get_data())
            for t in threads:
                t.join(timeout=15)
            ans2b = "".join(str(e.get("answer", "")) for e in e2b if e.get("event") == "message")
            assert ans2b == "echo:second#2"
            web_cf_run_id = str([e for e in e2b if e.get("event") == "workflow_finished"][0]["workflow_run_id"])

            # --- 3. Explore InstalledApp Workflow ---
            r3 = test_client_with_containers.post(
                f"/console/api/installed-apps/{exp_wf_installed_id}/workflows/run",
                headers=console_headers,
                json={"inputs": {"who": f"exp-{mode}"}},
            )
            assert r3.status_code == 200, r3.get_data(as_text=True)
            e3 = _parse_sse(r3.get_data())
            for public_stream in (e1, e3):
                nodes = [
                    cast(dict[str, object], event["data"])
                    for event in public_stream
                    if event.get("event") == "node_finished"
                ]
                assert nodes
                for node in nodes:
                    for field in ("inputs", "outputs", "process_data", "execution_metadata", "error"):
                        assert node.get(field) is None, field
            for t in threads:
                t.join(timeout=15)
            f3 = [e for e in e3 if e.get("event") == "workflow_finished"]
            assert len(f3) == 1
            assert cast(dict[str, object], f3[0]["data"])["outputs"] == {"msg": f"hi:exp-{mode}"}
            exp_wf_run_id = str(f3[0]["workflow_run_id"])

            # --- 4. Explore InstalledApp Chatflow (2 turns) ---
            r4a = test_client_with_containers.post(
                f"/console/api/installed-apps/{exp_cf_installed_id}/chat-messages",
                headers=console_headers,
                json={"inputs": {}, "query": "hello", "response_mode": "streaming"},
            )
            assert r4a.status_code == 200, r4a.get_data(as_text=True)
            e4a = _parse_sse(r4a.get_data())
            for t in threads:
                t.join(timeout=15)
            ans4a = "".join(str(e.get("answer", "")) for e in e4a if e.get("event") == "message")
            assert ans4a == "echo:hello#1"
            exp_conv_id = str(e4a[0]["conversation_id"])

            r4b = test_client_with_containers.post(
                f"/console/api/installed-apps/{exp_cf_installed_id}/chat-messages",
                headers=console_headers,
                json={"inputs": {}, "query": "again", "conversation_id": exp_conv_id, "response_mode": "streaming"},
            )
            assert r4b.status_code == 200, r4b.get_data(as_text=True)
            e4b = _parse_sse(r4b.get_data())
            for t in threads:
                t.join(timeout=15)
            ans4b = "".join(str(e.get("answer", "")) for e in e4b if e.get("event") == "message")
            assert ans4b == "echo:again#2"
            exp_cf_run_id = str([e for e in e4b if e.get("event") == "workflow_finished"][0]["workflow_run_id"])

        with flask_app_with_containers.app_context():
            # Verify WebApp Workflow & Chatflow persistence parity
            log1 = db.session.scalar(select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == web_wf_run_id))
            assert log1 is not None
            assert log1.created_from == WorkflowAppLogCreatedFrom.WEB_APP
            assert log1.created_by_role == CreatorUserRole.END_USER

            web_conv = db.session.get(Conversation, web_conv_id)
            assert web_conv is not None
            assert web_conv.from_source == ConversationFromSource.API
            assert web_conv.invoke_from == ModelInvokeFrom.WEB_APP

            # Verify Explore InstalledApp Workflow & Chatflow persistence parity
            log3 = db.session.scalar(select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == exp_wf_run_id))
            assert log3 is not None
            assert log3.created_from == WorkflowAppLogCreatedFrom.INSTALLED_APP
            assert log3.created_by_role == CreatorUserRole.ACCOUNT
            assert log3.created_by == account_id

            exp_conv = db.session.get(Conversation, exp_conv_id)
            assert exp_conv is not None
            assert exp_conv.from_source == ConversationFromSource.CONSOLE
            assert exp_conv.invoke_from == ModelInvokeFrom.EXPLORE
            assert exp_conv.from_account_id == account_id

            for run_id in (web_wf_run_id, web_cf_run_id, exp_wf_run_id, exp_cf_run_id):
                route = db.session.get(WorkflowRunRoute, run_id)
                if mode == "dedicated":
                    assert route is not None
                    assert route.backend == "standalone"
                else:
                    assert route is None


def test_async_trigger_webhook_schedule_and_plugin_across_runtimes(
    flask_app_with_containers: Flask,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Async Trigger execution (webhook, schedule, plugin) + delivery idempotency on both Embedded and Dedicated."""
    from extensions.ext_application_services import application_services

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(CodeExecutor, "execute_workflow_code_template", staticmethod(_controlled_sandbox))

    # Multi-trigger workflow graph with NO start node (3 trigger entrypoints sharing downstream nodes).
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "trig_wh",
                "data": {
                    "type": "trigger-webhook",
                    "title": "WebhookTrigger",
                    "webhook_id": "wh-secret-id",
                    "method": "POST",
                    "content_type": "application/json",
                    "headers": [],
                    "params": [],
                    "body": [{"name": "who", "type": "string", "required": True}],
                    "async_mode": True,
                    "status_code": 200,
                    "response_body": "",
                    "timeout": 30,
                },
            },
            {
                "id": "tpl_wh",
                "data": {
                    "type": "template-transform",
                    "title": "FormatWebhook",
                    "template": "hi:{{ who }}",
                    "variables": [{"variable": "who", "value_selector": ["trig_wh", "who"]}],
                },
            },
            {
                "id": "end_wh",
                "data": {
                    "type": "end",
                    "title": "EndWebhook",
                    "outputs": [{"variable": "msg", "value_selector": ["tpl_wh", "output"]}],
                },
            },
            {
                "id": "trig_sched",
                "data": {
                    "type": "trigger-schedule",
                    "title": "ScheduleTrigger",
                    "mode": "cron",
                    "cron_expression": "0 * * * *",
                    "timezone": "UTC",
                },
            },
            {
                "id": "end_sched",
                "data": {
                    "type": "end",
                    "title": "EndSchedule",
                    "outputs": [{"variable": "run_id", "value_selector": ["sys", "workflow_run_id"]}],
                },
            },
            {
                "id": "trig_plug",
                "data": {
                    "type": "trigger-plugin",
                    "title": "PluginTrigger",
                    "plugin_id": "acme/events",
                    "provider_id": "acme/events/hook",
                    "event_name": "issue_opened",
                    "subscription_id": "sub-1",
                    "plugin_unique_identifier": "acme/events:1.0.0",
                    "event_parameters": {},
                },
            },
            {
                "id": "tpl_plug",
                "data": {
                    "type": "template-transform",
                    "title": "FormatPlugin",
                    "template": "hi:{{ who }}",
                    "variables": [{"variable": "who", "value_selector": ["trig_plug", "who"]}],
                },
            },
            {
                "id": "end_plug",
                "data": {
                    "type": "end",
                    "title": "EndPlugin",
                    "outputs": [{"variable": "msg", "value_selector": ["tpl_plug", "output"]}],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "trig_wh", "target": "tpl_wh", "sourceHandle": "source"},
            {"id": "e2", "source": "tpl_wh", "target": "end_wh", "sourceHandle": "source"},
            {"id": "e3", "source": "trig_sched", "target": "end_sched", "sourceHandle": "source"},
            {"id": "e4", "source": "trig_plug", "target": "tpl_plug", "sourceHandle": "source"},
            {"id": "e5", "source": "tpl_plug", "target": "end_plug", "sourceHandle": "source"},
        ],
    }

    modes: list[RuntimeMode] = [RuntimeMode.EMBEDDED]
    if dedicated_runner is not None:
        modes.append(RuntimeMode.DEDICATED)

    for mode in modes:
        with flask_app_with_containers.app_context():
            session = db.session()
            account, tenant = create_console_account_and_tenant(session)
            app_model = create_console_app(session, tenant.id, account.id, AppMode.WORKFLOW)
            app_model.enable_api = False
            app_model.enable_site = False
            wf = Workflow.new(
                tenant_id=tenant.id,
                app_id=app_model.id,
                type=WorkflowType.WORKFLOW.value,
                version="2026-12-29 14:00:00",
                graph=json.dumps(graph),
                features=json.dumps({}),
                created_by=account.id,
                environment_variables=[],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )
            db.session.add(wf)
            db.session.flush()
            app_model.workflow_id = wf.id

            trig_user = EndUser(
                tenant_id=tenant.id,
                app_id=app_model.id,
                type=EndUserType.TRIGGER,
                session_id=f"trigger-{uuid4().hex[:8]}",
                name="Trigger User",
            )
            db.session.add(trig_user)
            db.session.flush()

            wh_data = WebhookTriggerData(
                app_id=app_model.id,
                tenant_id=tenant.id,
                workflow_id=wf.id,
                root_node_id="trig_wh",
                inputs={"webhook_data": {"body": {"who": f"wh-{mode}"}, "headers": {}, "query_params": {}}},
            )
            wh_log = WorkflowTriggerLog(
                tenant_id=tenant.id,
                app_id=app_model.id,
                workflow_id=wf.id,
                workflow_run_id=None,
                root_node_id="trig_wh",
                trigger_metadata="{}",
                trigger_type=AppTriggerType.TRIGGER_WEBHOOK,
                trigger_data=wh_data.model_dump_json(),
                inputs=json.dumps(dict(wh_data.inputs)),
                outputs=None,
                status=WorkflowTriggerStatus.QUEUED,
                error=None,
                queue_name="workflow",
                celery_task_id=None,
                created_by_role=CreatorUserRole.END_USER,
                created_by=trig_user.id,
            )

            sched_data = ScheduleTriggerData(
                app_id=app_model.id,
                tenant_id=tenant.id,
                workflow_id=wf.id,
                root_node_id="trig_sched",
                inputs={},
            )
            sched_log = WorkflowTriggerLog(
                tenant_id=tenant.id,
                app_id=app_model.id,
                workflow_id=wf.id,
                workflow_run_id=None,
                root_node_id="trig_sched",
                trigger_metadata="{}",
                trigger_type=AppTriggerType.TRIGGER_SCHEDULE,
                trigger_data=sched_data.model_dump_json(),
                inputs="{}",
                outputs=None,
                status=WorkflowTriggerStatus.QUEUED,
                error=None,
                queue_name="workflow",
                celery_task_id=None,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=account.id,
            )

            plug_data = PluginTriggerData(
                app_id=app_model.id,
                tenant_id=tenant.id,
                workflow_id=wf.id,
                root_node_id="trig_plug",
                plugin_id="acme/events",
                endpoint_id="ep-1",
                inputs={"who": f"plug-{mode}"},
            )
            plug_log = WorkflowTriggerLog(
                tenant_id=tenant.id,
                app_id=app_model.id,
                workflow_id=wf.id,
                workflow_run_id=None,
                root_node_id="trig_plug",
                trigger_metadata="{}",
                trigger_type=AppTriggerType.TRIGGER_PLUGIN,
                trigger_data=plug_data.model_dump_json(),
                inputs=json.dumps(dict(plug_data.inputs)),
                outputs=None,
                status=WorkflowTriggerStatus.QUEUED,
                error=None,
                queue_name="workflow",
                celery_task_id=None,
                created_by_role=CreatorUserRole.END_USER,
                created_by=trig_user.id,
            )

            db.session.add_all([wh_log, sched_log, plug_log])
            db.session.commit()
            app_id = app_model.id
            wh_log_id, sched_log_id, plug_log_id = wh_log.id, sched_log.id, plug_log.id

        overrides: dict[str, object] = {}
        if mode == "dedicated":
            assert dedicated_runner is not None
            overrides.update(
                {
                    "INNER_API_KEY": dedicated_runner.key,
                    "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                    "APP_RUNNER_ENDPOINT": dedicated_runner.endpoint,
                }
            )
        else:
            overrides.update({"WORKFLOW_RUNTIME_BACKEND": "legacy"})

        with flask_app_with_containers.app_context(), config_overrides_context(**overrides):
            retriever = application_services().knowledge.retrieval
            for log_id in (wh_log_id, sched_log_id, plug_log_id):
                _execute_workflow_common(
                    WorkflowTaskData(workflow_trigger_log_id=log_id),
                    knowledge_retrieval=retriever,
                )
            # Redelivering an already-settled trigger delivery is a safe no-op.
            _execute_workflow_common(
                WorkflowTaskData(workflow_trigger_log_id=wh_log_id),
                knowledge_retrieval=retriever,
            )

        with flask_app_with_containers.app_context():
            wh_done = db.session.get(WorkflowTriggerLog, wh_log_id)
            sched_done = db.session.get(WorkflowTriggerLog, sched_log_id)
            plug_done = db.session.get(WorkflowTriggerLog, plug_log_id)
            assert wh_done is not None
            assert sched_done is not None
            assert plug_done is not None

            assert wh_done.status == WorkflowTriggerStatus.SUCCEEDED
            assert json.loads(wh_done.outputs or "{}") == {"msg": f"hi:wh-{mode}"}
            assert wh_done.workflow_run_id is not None

            assert sched_done.status == WorkflowTriggerStatus.SUCCEEDED
            assert sched_done.workflow_run_id is not None
            assert json.loads(sched_done.outputs or "{}") == {"run_id": sched_done.workflow_run_id}

            assert plug_done.status == WorkflowTriggerStatus.SUCCEEDED
            assert json.loads(plug_done.outputs or "{}") == {"msg": f"hi:plug-{mode}"}
            assert plug_done.workflow_run_id is not None

            wh_run = db.session.get(WorkflowRun, wh_done.workflow_run_id)
            sched_run = db.session.get(WorkflowRun, sched_done.workflow_run_id)
            plug_run = db.session.get(WorkflowRun, plug_done.workflow_run_id)
            assert wh_run is not None
            assert sched_run is not None
            assert plug_run is not None
            assert wh_run.triggered_from == WorkflowRunTriggeredFrom.WEBHOOK
            assert sched_run.triggered_from == WorkflowRunTriggeredFrom.SCHEDULE
            assert sched_run.created_by_role == CreatorUserRole.ACCOUNT
            assert plug_run.triggered_from == WorkflowRunTriggeredFrom.PLUGIN

            # Redelivery created no extra runs, and WorkflowAppLog parity matches embedded.
            total_runs = db.session.scalars(select(WorkflowRun).where(WorkflowRun.app_id == app_id)).all()
            assert len(total_runs) == 3
            app_logs = db.session.scalars(select(WorkflowAppLog).where(WorkflowAppLog.app_id == app_id)).all()
            assert len(app_logs) == 3

            for run_id in (wh_run.id, sched_run.id, plug_run.id):
                route = db.session.get(WorkflowRunRoute, run_id)
                if mode == "dedicated":
                    assert route is not None
                    assert route.backend == "standalone"
                else:
                    assert route is None


def test_llm_env_secret_http_auth_and_mixed_workflow_tools_across_runtimes(
    flask_app_with_containers: Flask,
    test_client_with_containers: FlaskClient,
    dedicated_runner: _DedicatedRunnerHandle | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify zero-plaintext secret env + authenticated HTTP (dual-runtime), llm env var, and mixed tools."""
    from core.workflow.llm_environment_variable import LLMEnvironmentVariable
    from graphon.variables import SecretVariable
    from libs.rsa import generate_key_pair
    from models.tools import WorkflowToolProvider
    from repositories.workflow.runtime_pins import pin_workflow_tools
    from services.app_runtime import RuntimePolicy

    monkeypatch.setattr("core.telemetry.gateway.is_enterprise_telemetry_enabled", lambda: False)
    monkeypatch.setattr(graphon_ssrf_proxy, "get", _controlled_http_get)

    # --- Part A: Dual-runtime (Embedded + Dedicated) authenticated HTTP with encrypted secret env var ---
    auth_only_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "s",
                "data": {
                    "type": "start",
                    "title": "Start",
                    "variables": [{"type": "text-input", "variable": "tag", "label": "Tag", "required": True}],
                },
            },
            {
                "id": "h_auth",
                "data": {
                    "type": "http-request",
                    "title": "AuthHTTP",
                    "method": "get",
                    "url": "https://auth.example.test/check?tag={{#s.tag#}}",
                    "authorization": {
                        "type": "api-key",
                        "config": {"type": "bearer", "api_key": "{{#env.API_SECRET#}}"},
                    },
                    "headers": "",
                    "params": "",
                    "body": {"type": "none"},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "http_status", "value_selector": ["h_auth", "status_code"]},
                        {"variable": "http_body", "value_selector": ["h_auth", "body"]},
                    ],
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "h_auth", "sourceHandle": "source"},
            {"id": "e2", "source": "h_auth", "target": "e", "sourceHandle": "source"},
        ],
    }

    modes: list[RuntimeMode] = [RuntimeMode.EMBEDDED]
    if dedicated_runner is not None:
        modes.append(RuntimeMode.DEDICATED)

    for mode in modes:
        with flask_app_with_containers.app_context():
            session = db.session()
            account, tenant = create_console_account_and_tenant(session)
            tenant.encrypt_public_key = generate_key_pair(tenant.id)
            db.session.flush()
            app_row = create_console_app(session, tenant.id, account.id, AppMode.WORKFLOW)
            app_row.enable_api = True
            wf_row = Workflow.new(
                tenant_id=tenant.id,
                app_id=app_row.id,
                type=WorkflowType.WORKFLOW.value,
                version="2026-12-29 15:00:00",
                graph=json.dumps(auth_only_graph),
                features=json.dumps({}),
                created_by=account.id,
                environment_variables=[SecretVariable(id="v-sec", name="API_SECRET", value="super-secret-token-9876")],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )
            db.session.add(wf_row)
            db.session.flush()
            app_row.workflow_id = wf_row.id
            tok = f"app-{secrets.token_hex(12)}"
            db.session.add(ApiToken(app_id=app_row.id, tenant_id=tenant.id, type=ApiTokenType.APP, token=tok))
            db.session.commit()
        ov: dict[str, object] = {}
        if mode == "dedicated":
            assert dedicated_runner is not None
            ov.update(
                {
                    "INNER_API_KEY": dedicated_runner.key,
                    "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                    "APP_RUNNER_ENDPOINT": dedicated_runner.endpoint,
                }
            )
        else:
            ov.update({"WORKFLOW_RUNTIME_BACKEND": "legacy"})

        with config_overrides_context(**ov):
            resp = test_client_with_containers.post(
                "/v1/workflows/run",
                headers={"Authorization": f"Bearer {tok}"},
                json={"inputs": {"tag": mode}, "response_mode": "blocking", "user": f"auth-{mode}"},
            )
            assert resp.status_code == 200, resp.get_data(as_text=True)
            body = resp.get_json()
            assert body["data"]["status"] == "succeeded", body
            assert body["data"]["outputs"]["http_status"] == 200
            if mode == "dedicated":
                # Zero-plaintext guarantee: even if external HTTP echoed the secret, Runner never receives it.
                assert body["data"]["outputs"]["http_body"] == "auth-ok:***"
                assert "super-secret-token-9876" not in resp.get_data(as_text=True)
            else:
                assert body["data"]["outputs"]["http_body"] == "auth-ok:super-secret-token-9876"
            run_id_a = body["workflow_run_id"]

        with flask_app_with_containers.app_context():
            route_a = db.session.get(WorkflowRunRoute, run_id_a)
            if mode == "dedicated":
                assert route_a is not None
                assert route_a.backend == "standalone"
            else:
                assert route_a is None

    # --- Part B: Dedicated full integration (llm env var + auth HTTP + mixed workflow & plugin tools) ---
    if dedicated_runner is None:
        return

    child_graph: dict[str, object] = {
        "nodes": [
            {
                "id": "cs",
                "data": {
                    "type": "start",
                    "title": "ChildStart",
                    "variables": [{"type": "text-input", "variable": "topic", "label": "Topic", "required": True}],
                },
            },
            {
                "id": "cm",
                "data": {
                    "type": "llm",
                    "title": "ChildLLM",
                    "model": {"provider": "test", "name": "demo", "mode": "chat", "completion_params": {}},
                    "prompt_template": [{"role": "user", "text": "child:{{#cs.topic#}}"}],
                    "context": {"enabled": False, "variable_selector": []},
                    "vision": {"enabled": False},
                },
            },
            {
                "id": "ce",
                "data": {
                    "type": "end",
                    "title": "ChildEnd",
                    "outputs": [{"variable": "sub_out", "value_selector": ["cm", "text"]}],
                },
            },
        ],
        "edges": [
            {"id": "ce1", "source": "cs", "target": "cm", "sourceHandle": "source"},
            {"id": "ce2", "source": "cm", "target": "ce", "sourceHandle": "source"},
        ],
    }

    with flask_app_with_containers.app_context():
        session = db.session()
        account, tenant = create_console_account_and_tenant(session)
        tenant.encrypt_public_key = generate_key_pair(tenant.id)
        db.session.flush()

        child_app = create_console_app(session, tenant.id, account.id, AppMode.WORKFLOW)
        child_wf = Workflow.new(
            tenant_id=tenant.id,
            app_id=child_app.id,
            type=WorkflowType.WORKFLOW.value,
            version="2026-12-29 15:00:00",
            graph=json.dumps(child_graph),
            features=json.dumps({}),
            created_by=account.id,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        db.session.add(child_wf)
        db.session.flush()
        child_app.workflow_id = child_wf.id

        wf_tool_provider = WorkflowToolProvider(
            tenant_id=tenant.id,
            app_id=child_app.id,
            user_id=account.id,
            version=child_wf.version,
            name="child_helper",
            label="Child Helper",
            icon="{}",
            description="Sub workflow tool",
            parameter_configuration=json.dumps([{"name": "topic", "form": "llm", "description": "Topic"}]),
        )
        db.session.add(wf_tool_provider)
        db.session.flush()

        root_graph: dict[str, object] = {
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
                    "id": "m_env",
                    "data": {
                        "type": "llm",
                        "title": "EnvLLM",
                        "model": {
                            "provider": "fallback",
                            "name": "unused",
                            "mode": "chat",
                            "completion_params": {},
                        },
                        "model_selector": ["env", "SHARED_LLM"],
                        "prompt_template": [{"role": "user", "text": "{{#s.q#}}"}],
                        "context": {"enabled": False, "variable_selector": []},
                        "vision": {"enabled": False},
                    },
                },
                {
                    "id": "h_auth",
                    "data": {
                        "type": "http-request",
                        "title": "AuthHTTP",
                        "method": "get",
                        "url": "https://auth.example.test/check",
                        "authorization": {
                            "type": "api-key",
                            "config": {"type": "bearer", "api_key": "{{#env.API_SECRET#}}"},
                        },
                        "headers": "",
                        "params": "",
                        "body": {"type": "none"},
                    },
                },
                {
                    "id": "t_wf",
                    "data": {
                        "type": "tool",
                        "title": "CallSubWf",
                        "provider_type": "workflow",
                        "provider_id": wf_tool_provider.id,
                        "provider_name": "child_helper",
                        "tool_name": "child_helper",
                        "tool_label": "Child Helper",
                        "tool_configurations": {},
                        "tool_parameters": {"topic": {"type": "variable", "value": ["s", "q"]}},
                    },
                },
                {
                    "id": "t_plug",
                    "data": {
                        "type": "tool",
                        "title": "CallPlugin",
                        "provider_type": "plugin",
                        "provider_id": "acme/search",
                        "provider_name": "search",
                        "tool_name": "lookup",
                        "tool_label": "Lookup",
                        "tool_configurations": {},
                        "tool_parameters": {
                            "query": {"type": "variable", "value": ["s", "q"]},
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
                            {"variable": "llm_out", "value_selector": ["m_env", "text"]},
                            {"variable": "http_status", "value_selector": ["h_auth", "status_code"]},
                            {"variable": "http_body", "value_selector": ["h_auth", "body"]},
                            {"variable": "sub_out", "value_selector": ["t_wf", "text"]},
                            {"variable": "plug_out", "value_selector": ["t_plug", "text"]},
                        ],
                    },
                },
            ],
            "edges": [
                {"id": "e1", "source": "s", "target": "m_env", "sourceHandle": "source"},
                {"id": "e2", "source": "m_env", "target": "h_auth", "sourceHandle": "source"},
                {"id": "e3", "source": "h_auth", "target": "t_wf", "sourceHandle": "source"},
                {"id": "e4", "source": "t_wf", "target": "t_plug", "sourceHandle": "source"},
                {"id": "e5", "source": "t_plug", "target": "e", "sourceHandle": "source"},
            ],
        }

        root_app = create_console_app(session, tenant.id, account.id, AppMode.WORKFLOW)
        root_app.enable_api = True
        root_wf = Workflow.new(
            tenant_id=tenant.id,
            app_id=root_app.id,
            type=WorkflowType.WORKFLOW.value,
            version="2026-12-29 15:00:00",
            graph=json.dumps(root_graph),
            features=json.dumps({}),
            created_by=account.id,
            environment_variables=[
                SecretVariable(id="v-sec", name="API_SECRET", value="super-secret-token-9876"),
                LLMEnvironmentVariable(
                    id="v-llm",
                    name="SHARED_LLM",
                    value={"provider": "env-provider", "name": "env-model", "mode": "chat"},
                ),
            ],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        db.session.add(root_wf)
        db.session.flush()
        root_app.workflow_id = root_wf.id
        pin_workflow_tools(
            session,
            root_wf,
            allowed=frozenset(),
            policy=RuntimePolicy(allow_http=True, allow_tools=True),
        )
        token_val = f"app-{secrets.token_hex(12)}"
        db.session.add(ApiToken(app_id=root_app.id, tenant_id=tenant.id, type=ApiTokenType.APP, token=token_val))
        db.session.commit()

    with config_overrides_context(
        INNER_API_KEY=dedicated_runner.key,
        WORKFLOW_RUNTIME_BACKEND="apprunner",
        APP_RUNNER_ENDPOINT=dedicated_runner.endpoint,
    ):
        resp = test_client_with_containers.post(
            "/v1/workflows/run",
            headers={"Authorization": f"Bearer {token_val}"},
            json={"inputs": {"q": "mix-dedicated"}, "response_mode": "blocking", "user": "u-mix"},
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        data = body["data"]
        assert data["status"] == "succeeded", data.get("error")
        outputs = data["outputs"]
        assert outputs["llm_out"] == "ENV_LLM(env-provider/env-model):mix-dedicated"
        assert outputs["http_status"] == 200
        assert outputs["http_body"] == "auth-ok:***"
        assert "super-secret-token-9876" not in resp.get_data(as_text=True)
        assert "child:mix-dedicated" in str(outputs["sub_out"])
        assert outputs["plug_out"] == "tool:plugin:lookup:mix-dedicated:fast"
        run_id = body["workflow_run_id"]

    with flask_app_with_containers.app_context():
        route = db.session.get(WorkflowRunRoute, run_id)
        assert route is not None
        assert route.backend == "standalone"
