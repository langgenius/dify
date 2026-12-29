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
from collections.abc import Generator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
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

from core.helper.code_executor.code_executor import CodeExecutionError, CodeExecutor
from core.helper.ssrf_proxy import graphon_ssrf_proxy
from extensions.application_services.app_runtime import build_runtime_server
from extensions.ext_database import db
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.http.response import HttpResponse
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.enums import ApiTokenType
from models.model import ApiToken, App, AppMode, Conversation, Message
from models.workflow import (
    Workflow,
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowNodeExecutionModel,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from services.app_runtime import HttpProxyRequestData, HttpProxyResponseData, Run
from tasks.app_generate import workflow_execute_task as workflow_task_module
from tests.helpers.unit.config_override import config_overrides_context

type RuntimeMode = Literal["embedded", "dedicated"]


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
    _ = code
    lang = getattr(language, "value", str(language))
    if lang == "jinja2":
        return {"result": f"Result: [{inputs['greeting']}] (len={inputs['length']})"}
    name = str(inputs["name"])
    if name == "boom":
        raise CodeExecutionError("controlled sandbox failure")
    return {"greeting": f"Hello {name} from sandbox", "length": len(name)}


def _controlled_http_get(url: str, max_retries: int = 0, **kwargs: object) -> HttpResponse:
    _ = max_retries, kwargs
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

    def exec_code(
        _run: Run, lang: Literal["python3", "javascript"], code: str, inputs: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        return _controlled_sandbox(language=lang, code=code, inputs=inputs)

    def render_tpl(_run: Run, template: str, inputs: dict[str, JsonValue]) -> str:
        return str(_controlled_sandbox(language="jinja2", code=template, inputs=inputs)["result"])

    def proxy_http(_run: Run, req: HttpProxyRequestData) -> HttpProxyResponseData:
        resp = _controlled_http_get(req.url)
        return HttpProxyResponseData(
            status_code=resp.status_code,
            headers=tuple(resp.headers.items()),
            body=resp.content,
        )

    with config_overrides_context(
        INNER_API_KEY=key,
        APP_RUNTIME_SANDBOX_ENABLED=True,
        APP_RUNTIME_HTTP_ENABLED=True,
    ):
        server = build_runtime_server(
            sessions,
            key,
            lambda *_a: iter(()),
            execute_code=exec_code,
            render_template=render_tpl,
            http_proxy=proxy_http,
        )
    host_port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
    server.start()

    runner_dir = binary.parents[3]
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

    overrides: dict[str, object] = {
        "APP_RUNTIME_SANDBOX_ENABLED": True,
        "APP_RUNTIME_HTTP_ENABLED": True,
    }
    if mode == "dedicated":
        assert runner is not None
        overrides.update(
            {
                "INNER_API_KEY": runner.key,
                "WORKFLOW_RUNTIME_BACKEND": "apprunner",
                "APP_RUNNER_ENDPOINT": runner.endpoint,
                "APP_RUNNER_ROUTES": frozenset({(seeded.tenant_id, seeded.app_id, seeded.workflow_id)}),
            }
        )
    else:
        overrides.update(
            {
                "WORKFLOW_RUNTIME_BACKEND": "legacy",
                "APP_RUNNER_ROUTES": frozenset(),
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
        "embedded",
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
        "dedicated",
        dedicated_runner,
        monkeypatch,
    )

    # Rollback from dedicated back to embedded preserves read continuity and routes new runs locally
    headers = {"Authorization": f"Bearer {dedicated_seed.api_token}"}
    with config_overrides_context(
        WORKFLOW_RUNTIME_BACKEND="legacy",
        APP_RUNNER_ROUTES=frozenset(),
        APP_RUNTIME_SANDBOX_ENABLED=True,
        APP_RUNTIME_HTTP_ENABLED=True,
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
    graph = {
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
                "APP_RUNNER_ROUTES": frozenset({(seeded.tenant_id, seeded.app_id, seeded.workflow_id)}),
            }
        )
    else:
        overrides.update({"WORKFLOW_RUNTIME_BACKEND": "legacy", "APP_RUNNER_ROUTES": frozenset()})

    with config_overrides_context(**overrides):
        # Turn 1: blocking
        r1 = client.post(
            "/v1/chat-messages",
            headers=headers,
            json={"inputs": {}, "query": "first hello", "response_mode": "blocking", "user": f"chat-{mode}"},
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
        "embedded",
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
        "dedicated",
        dedicated_runner,
        monkeypatch,
    )
