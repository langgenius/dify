from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest

from configs.extra.agent_sandbox_config import AgentSandboxConfig
from services.app_runtime import Revision, Run
from services.app_runtime.agent_sandbox import AgentSandboxManager, MaterializedSkillBundle
from services.app_runtime.sandbox import (
    AgentSandboxBackend,
    EnterpriseGatewaySandboxBackend,
    HomeSnapshotCapableBackend,
    InMemorySandboxStateStore,
    LocalShellctlSandboxBackend,
    SandboxAcquireError,
    SandboxCreateError,
    SandboxDestroyError,
    SandboxExecResult,
    SandboxHandle,
    SandboxLayout,
    SandboxLostError,
    SandboxMode,
    SandboxScope,
    SandboxSnapshotTooLargeError,
    SandboxStatus,
    create_agent_sandbox_backend,
    register_sandbox_backend,
    unregister_sandbox_backend,
)


def _make_run(*, tenant_id: str = "tenant-1", app_id: str = "app-1", run_id: str = "run-1") -> Run:
    return Run(Revision(tenant_id, app_id, "rev-1", 1), run_id, "user-1")


def _make_scope(
    *,
    mode: SandboxMode = SandboxMode.EPHEMERAL,
    conversation_id: str | None = None,
    home_snapshot_ref: str | None = None,
) -> SandboxScope:
    return SandboxScope(
        tenant_id="tenant-1",
        app_id="app-1",
        run_id="run-1",
        conversation_id=conversation_id,
        context_id="default",
        mode=mode,
        home_snapshot_ref=home_snapshot_ref,
    )


def _job_response(
    *,
    exit_code: int = 0,
    output: str = "",
    done: bool = True,
    job_id: str = "job-1",
    offset: int = 0,
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "job_id": job_id,
            "done": done,
            "status": "exited" if done else "running",
            "exit_code": exit_code if done else None,
            "output": output,
            "offset": offset,
            "truncated": False,
        },
    )


def _make_enterprise_backend(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    state_store: InMemorySandboxStateStore | None = None,
    recreate_on_lost: bool = True,
) -> EnterpriseGatewaySandboxBackend:
    transport = httpx.MockTransport(handler)

    def client_factory(base_url: str, headers: dict[str, str], timeout: float) -> httpx.Client:
        return httpx.Client(
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            transport=transport,
        )

    return EnterpriseGatewaySandboxBackend(
        gateway_endpoint="https://gw.enterprise.example",
        auth_token="inner-secret",
        state_store=state_store if state_store is not None else InMemorySandboxStateStore(),
        recreate_on_lost=recreate_on_lost,
        http_client_factory=client_factory,
    )


def test_builtin_backends_satisfy_sandbox_protocols() -> None:
    local = LocalShellctlSandboxBackend(endpoint="http://local_sandbox:5004", auth_token="tok")
    enterprise = EnterpriseGatewaySandboxBackend(
        gateway_endpoint="https://gw.enterprise.example",
        auth_token="tok",
    )

    assert isinstance(local, AgentSandboxBackend)
    assert isinstance(enterprise, AgentSandboxBackend)
    assert isinstance(enterprise, HomeSnapshotCapableBackend)


def test_enterprise_ephemeral_workflow_lifecycle_with_managed_skills() -> None:
    requests: list[httpx.Request] = []
    scripts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST" and request.url.path == "/v1/sandboxes":
            assert request.headers["X-Inner-Api-Key"] == "inner-secret"
            assert json.loads(request.content) == {"tenantId": "tenant-1"}
            return httpx.Response(201, json={"sandboxId": "ent-sb-42", "status": "running"})
        if request.method == "GET" and request.url.path == "/proxy/healthz":
            assert request.headers["X-Sandbox-Id"] == "ent-sb-42"
            assert request.headers["X-Inner-Api-Key"] == "inner-secret"
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "POST" and request.url.path == "/proxy/v1/jobs/run":
            assert request.headers["X-Sandbox-Id"] == "ent-sb-42"
            assert request.headers["X-Inner-Api-Key"] == "inner-secret"
            assert request.headers["Authorization"] == "Bearer inner-secret"
            body = json.loads(request.content)
            assert body["cwd"] == "/workspace"
            scripts.append(body["script"])
            if "tax.py" in body["script"]:
                return _job_response(output="INVOICE_TOTAL=221.50\n")
            return _job_response(output="")
        if request.method == "DELETE" and request.url.path.startswith("/proxy/v1/jobs/"):
            return httpx.Response(200, json={"deleted": True})
        if request.method == "DELETE" and request.url.path == "/v1/sandboxes/ent-sb-42":
            assert request.headers["X-Inner-Api-Key"] == "inner-secret"
            return httpx.Response(204)
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    state_store = InMemorySandboxStateStore()
    backend = _make_enterprise_backend(handler, state_store=state_store)
    manager = AgentSandboxManager(
        backend=backend,
        skill_loader=lambda _run, ids: [
            MaterializedSkillBundle(
                skill_id=ids[0],
                name="invoice-math",
                display_name="Invoice Math",
                description="Official invoice calculator",
                files={"SKILL.md": b"# Invoice Math\n", "scripts/tax.py": b"print(221.50)\n"},
            )
        ],
    )
    run = _make_run()

    init_events = list(
        manager.invoke(
            run=run,
            tool_name="sandbox_lifecycle",
            parameters={
                "action": "init",
                "__sandbox_mode__": "ephemeral",
                "__sandbox_context_id__": "default",
                "__sandbox_skill_ids__": ["skill-1"],
            },
        )
    )
    assert len(init_events) == 1
    assert init_events[0].payload["json_object"]["skills"][0]["path"] == ".skills/invoice-math"

    exec_events = list(
        manager.invoke(
            run=run,
            tool_name="sandbox_exec",
            parameters={
                "script": "python3 .skills/invoice-math/scripts/tax.py 200",
                "__sandbox_mode__": "ephemeral",
                "__sandbox_context_id__": "default",
            },
        )
    )
    assert "INVOICE_TOTAL=221.50" in exec_events[0].text
    assert any("tar -xzf - -C /workspace" in s for s in scripts)

    cleanup_events = list(
        manager.invoke(
            run=run,
            tool_name="sandbox_lifecycle",
            parameters={
                "action": "cleanup",
                "__sandbox_mode__": "ephemeral",
                "__sandbox_context_id__": "default",
            },
        )
    )
    assert "destroyed" in cleanup_events[0].text
    assert any(r.method == "DELETE" and r.url.path == "/v1/sandboxes/ent-sb-42" for r in requests)
    assert state_store.load_state(_make_scope()) is None


def test_enterprise_persistent_chatflow_hibernates_and_wakes_without_recreating() -> None:
    create_calls = 0
    health_calls = 0
    delete_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal create_calls, health_calls, delete_calls
        if request.method == "POST" and request.url.path == "/v1/sandboxes":
            create_calls += 1
            return httpx.Response(201, json={"sandboxId": "ent-conv-1"})
        if request.method == "GET" and request.url.path == "/proxy/healthz":
            health_calls += 1
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "POST" and request.url.path == "/proxy/v1/jobs/run":
            return _job_response(output="ok\n")
        if request.method == "DELETE" and request.url.path.startswith("/proxy/v1/jobs/"):
            return httpx.Response(200, json={"deleted": True})
        if request.method == "DELETE" and request.url.path.startswith("/v1/sandboxes/"):
            delete_calls += 1
            return httpx.Response(204)
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    state_store = InMemorySandboxStateStore()
    backend = _make_enterprise_backend(handler, state_store=state_store)
    manager = AgentSandboxManager(backend=backend)
    run_turn1 = _make_run(run_id="run-turn-1")
    run_turn2 = _make_run(run_id="run-turn-2")

    list(
        manager.invoke(
            run=run_turn1,
            tool_name="sandbox_exec",
            parameters={
                "script": "echo turn1 > state.txt",
                "__sandbox_mode__": "persistent",
                "__sandbox_context_id__": "default",
            },
            conversation_id="conv-1",
        )
    )
    hib_events = list(
        manager.invoke(
            run=run_turn1,
            tool_name="sandbox_lifecycle",
            parameters={
                "action": "hibernate",
                "__sandbox_mode__": "persistent",
                "__sandbox_context_id__": "default",
            },
            conversation_id="conv-1",
        )
    )
    assert "hibernated" in hib_events[0].text
    persisted = state_store.load_state(_make_scope(mode=SandboxMode.PERSISTENT, conversation_id="conv-1"))
    assert persisted is not None
    assert persisted.state_key == "enterprise:ent-conv-1"
    assert persisted.status == SandboxStatus.HIBERNATED

    list(
        manager.invoke(
            run=run_turn2,
            tool_name="sandbox_exec",
            parameters={
                "script": "cat state.txt",
                "__sandbox_mode__": "persistent",
                "__sandbox_context_id__": "default",
            },
            conversation_id="conv-1",
        )
    )

    assert create_calls == 1
    assert health_calls == 1
    assert delete_calls == 0
    resumed = state_store.load_state(_make_scope(mode=SandboxMode.PERSISTENT, conversation_id="conv-1"))
    assert resumed is not None
    assert resumed.status == SandboxStatus.ACTIVE


def test_enterprise_exec_polls_wait_endpoint_and_cleans_up_job() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(f"{request.method} {request.url.path}")
        if request.method == "POST" and request.url.path == "/proxy/v1/jobs/run":
            return _job_response(done=False, output="part1-", offset=6, job_id="job-slow")
        if request.method == "POST" and request.url.path == "/proxy/v1/jobs/job-slow/wait":
            wait_body = json.loads(request.content)
            assert wait_body["offset"] == 6
            return _job_response(done=True, output="part2", offset=11, exit_code=0, job_id="job-slow")
        if request.method == "DELETE" and request.url.path == "/proxy/v1/jobs/job-slow":
            return httpx.Response(200, json={"deleted": True})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    backend = _make_enterprise_backend(handler)
    handle = SandboxHandle(
        handle_id="ent-sb-9",
        layout=SandboxLayout(home_dir="/home/dify", workspace_dir="/workspace"),
        backend_kind="enterprise",
    )

    res = backend.exec_command(handle, script="sleep 1 && echo done")

    assert res.exit_code == 0
    assert res.output == "part1-part2"
    assert paths == [
        "POST /proxy/v1/jobs/run",
        "POST /proxy/v1/jobs/job-slow/wait",
        "DELETE /proxy/v1/jobs/job-slow",
    ]


@pytest.mark.parametrize(
    ("status_code", "body", "expected_error"),
    [
        (404, {"error": {"code": "sandbox_expired", "message": "expired"}}, SandboxLostError),
        (502, {"error": {"code": "upstream_failure", "message": "down"}}, SandboxAcquireError),
    ],
)
def test_enterprise_acquire_maps_gateway_errors(
    status_code: int,
    body: dict[str, object],
    expected_error: type[Exception],
) -> None:
    backend = _make_enterprise_backend(lambda _req: httpx.Response(status_code, json=body))

    with pytest.raises(expected_error):
        backend.acquire("ent-sb-1")


def test_enterprise_acquire_treats_missing_canonical_dirs_as_lost_and_ensure_ready_recreates() -> None:
    created: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/proxy/healthz":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "POST" and request.url.path == "/proxy/v1/jobs/run":
            if request.headers["X-Sandbox-Id"] == "stale-sb":
                return _job_response(exit_code=1, output="missing dir")
            return _job_response(exit_code=0)
        if request.method == "DELETE" and request.url.path.startswith("/proxy/v1/jobs/"):
            return httpx.Response(200)
        if request.method == "POST" and request.url.path == "/v1/sandboxes":
            created.append("fresh-sb")
            return httpx.Response(201, json={"sandboxId": "fresh-sb"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    state_store = InMemorySandboxStateStore()
    scope = _make_scope(mode=SandboxMode.PERSISTENT, conversation_id="conv-expired")
    state_store.save_state(scope, state_key="enterprise:stale-sb", status=SandboxStatus.HIBERNATED)

    strict_backend = _make_enterprise_backend(handler, state_store=state_store, recreate_on_lost=False)
    with pytest.raises(SandboxLostError, match="Home or Workspace"):
        strict_backend.ensure_ready(scope)

    resilient_backend = _make_enterprise_backend(handler, state_store=state_store, recreate_on_lost=True)
    handle = resilient_backend.ensure_ready(scope)
    assert handle.handle_id == "fresh-sb"
    assert created == ["fresh-sb"]


def test_enterprise_destroy_quotes_path_segment_is_idempotent_and_propagates_502() -> None:
    raw_paths: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        raw_paths.append(request.url.raw_path)
        if b"fail-502" in request.url.raw_path:
            return httpx.Response(502, text="<html>bad gateway</html>")
        return httpx.Response(404)

    backend = _make_enterprise_backend(handler)
    scope = _make_scope()

    opaque_handle = SandboxHandle(
        handle_id="../admin?x=1",
        layout=SandboxLayout(home_dir="/home/dify", workspace_dir="/workspace"),
        backend_kind="enterprise",
    )
    backend.destroy(scope, opaque_handle)
    assert raw_paths == [b"/v1/sandboxes/..%2Fadmin%3Fx%3D1"]

    failing_handle = SandboxHandle(
        handle_id="fail-502",
        layout=SandboxLayout(home_dir="/home/dify", workspace_dir="/workspace"),
        backend_kind="enterprise",
    )
    with pytest.raises(SandboxDestroyError, match="502"):
        backend.destroy(scope, failing_handle)


def test_enterprise_create_rolls_back_sandbox_on_init_failure_and_surfaces_kratos_reason() -> None:
    deleted_ids: list[str] = []

    def init_fail_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/sandboxes":
            return httpx.Response(201, json={"sandboxId": "orphan-sb"})
        if request.method == "POST" and request.url.path == "/proxy/v1/jobs/run":
            return _job_response(exit_code=1, output="chmod failed")
        if request.method == "DELETE" and request.url.path.startswith("/proxy/v1/jobs/"):
            return httpx.Response(200)
        if request.method == "DELETE" and request.url.path == "/v1/sandboxes/orphan-sb":
            deleted_ids.append("orphan-sb")
            return httpx.Response(204)
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    backend = _make_enterprise_backend(init_fail_handler)
    with pytest.raises(SandboxCreateError, match="chmod failed"):
        backend.ensure_ready(_make_scope())
    assert deleted_ids == ["orphan-sb"]

    kratos_backend = _make_enterprise_backend(
        lambda _req: httpx.Response(
            404,
            json={"code": 404, "reason": "warm_pool_not_found", "message": "warm pool missing"},
        )
    )
    with pytest.raises(SandboxCreateError, match="warm_pool_not_found"):
        kratos_backend.ensure_ready(_make_scope())


def test_enterprise_home_snapshot_create_and_delete_contracts() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/sandboxes/sb-1/home-snapshots":
            body = json.loads(request.content)
            if body["homeSnapshotId"] == "snap-large":
                return httpx.Response(413, json={"reason": "too_large", "message": "exceeds 1GiB"})
            return httpx.Response(201, json={"snapshotRef": "snap/ref-1"})
        if request.method == "DELETE" and request.url.path == "/v1/home-snapshots/snap/missing":
            return httpx.Response(404, json={"reason": "snapshot_not_found", "message": "gone"})
        if request.method == "DELETE" and request.url.path == "/v1/home-snapshots/snap/bad-route":
            return httpx.Response(404, json={"reason": "route_not_found", "message": "bad route"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    backend = _make_enterprise_backend(handler)
    handle = SandboxHandle(
        handle_id="sb-1",
        layout=SandboxLayout(home_dir="/home/dify", workspace_dir="/workspace"),
        backend_kind="enterprise",
    )

    ref = backend.create_home_snapshot(
        handle=handle,
        tenant_id="tenant-1",
        agent_id="agent-1",
        home_snapshot_id="snap-ok",
    )
    assert ref == "snap/ref-1"

    with pytest.raises(SandboxSnapshotTooLargeError):
        backend.create_home_snapshot(
            handle=handle,
            tenant_id="tenant-1",
            agent_id="agent-1",
            home_snapshot_id="snap-large",
        )

    backend.delete_home_snapshot("snap/missing")
    with pytest.raises(SandboxDestroyError, match="route_not_found"):
        backend.delete_home_snapshot("snap/bad-route")


def test_factory_supports_legacy_enterprise_env_vars_and_custom_registered_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DIFY_AGENT_RUNTIME_BACKEND", "enterprise")
    monkeypatch.setenv("DIFY_AGENT_ENTERPRISE_SANDBOX_GATEWAY_ENDPOINT", "https://ent-gw.internal/")
    monkeypatch.setenv("DIFY_AGENT_ENTERPRISE_SANDBOX_GATEWAY_AUTH_TOKEN", "gw-token")

    cfg = AgentSandboxConfig()
    backend = create_agent_sandbox_backend(config=cfg)
    assert isinstance(backend, EnterpriseGatewaySandboxBackend)
    assert backend.gateway_endpoint == "https://ent-gw.internal"
    assert backend.auth_token == "gw-token"

    class _CustomSandboxBackend:
        backend_kind = "custom_e2b"

        def ensure_ready(self, scope: SandboxScope) -> SandboxHandle:
            return SandboxHandle(f"c-{scope.run_id}", SandboxLayout("/home/dify", "/workspace"), "custom_e2b")

        def exec_command(
            self,
            handle: SandboxHandle,
            *,
            script: str,
            cwd: str | None = None,
            timeout: float = 60.0,
        ) -> SandboxExecResult:
            del handle, cwd, timeout
            return SandboxExecResult(exit_code=0, output=script)

        def hibernate(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
            del scope, handle
            return "custom hibernated"

        def destroy(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
            del scope, handle
            return "custom destroyed"

    register_sandbox_backend("custom_e2b", lambda _cfg, _store, _storage: _CustomSandboxBackend())
    try:
        custom_cfg = AgentSandboxConfig(AGENT_SANDBOX_BACKEND="custom_e2b")
        custom_backend = create_agent_sandbox_backend(config=custom_cfg)
        assert isinstance(custom_backend, AgentSandboxBackend)
        assert custom_backend.backend_kind == "custom_e2b"
    finally:
        unregister_sandbox_backend("custom_e2b")


def test_local_shellctl_backend_hibernates_restores_and_cleans_up() -> None:
    scripts: list[str] = []
    fake_archive = b"fake-tar-gz-bytes"

    class _FakeStorage:
        def __init__(self) -> None:
            self.blobs: dict[str, bytes] = {}

        def save(self, filename: str, data: bytes) -> None:
            self.blobs[filename] = data

        def load_once(self, filename: str) -> bytes:
            return self.blobs[filename]

        def exists(self, filename: str) -> bool:
            return filename in self.blobs

    import base64

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/jobs/run":
            body = json.loads(request.content)
            script = str(body["script"])
            scripts.append(script)
            if "tar -czf -" in script:
                return _job_response(output=base64.b64encode(fake_archive).decode("ascii"))
            return _job_response(output="ok")
        if request.method == "DELETE" and request.url.path.startswith("/v1/jobs/"):
            return httpx.Response(200)
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    storage = _FakeStorage()
    state_store = InMemorySandboxStateStore()
    backend = LocalShellctlSandboxBackend(
        endpoint="http://local_sandbox:5004",
        auth_token="local-secret",
        state_store=state_store,
        storage=storage,
        http_client_factory=lambda timeout: httpx.Client(timeout=timeout, transport=transport),
    )

    conv_scope = _make_scope(mode=SandboxMode.PERSISTENT, conversation_id="conv-local-1")
    handle = backend.ensure_ready(conv_scope)
    assert handle.layout.workspace_dir.startswith("/workspace/conv_")

    hib_msg = backend.hibernate(conv_scope, handle)
    assert "Hibernated sandbox" in hib_msg
    state = state_store.load_state(conv_scope)
    assert state is not None
    assert state.status == SandboxStatus.HIBERNATED
    assert state.state_key in storage.blobs

    backend.ensure_ready(conv_scope)
    assert any("tar -xzf - -C" in s for s in scripts)
    restored_state = state_store.load_state(conv_scope)
    assert restored_state is not None
    assert restored_state.status == SandboxStatus.ACTIVE

    wf_scope = _make_scope(mode=SandboxMode.EPHEMERAL)
    destroy_msg = backend.destroy(wf_scope)
    assert "cleaned up" in destroy_msg
    assert any("rm -rf /workspace/wf_" in s for s in scripts)


def test_local_shellctl_backend_waits_across_multiple_flushed_chunks() -> None:
    calls: list[str] = []
    wait_idx = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal wait_idx
        calls.append(f"{request.method} {request.url.path}")
        if request.method == "POST" and request.url.path == "/v1/jobs/run":
            return _job_response(done=False, output="step1\n", offset=6, job_id="local-job-1")
        if request.method == "POST" and request.url.path == "/v1/jobs/local-job-1/wait":
            wait_idx += 1
            body = json.loads(request.content)
            if wait_idx == 1:
                assert body["offset"] == 6
                return _job_response(done=False, output="step2\n", offset=12, job_id="local-job-1")
            assert body["offset"] == 12
            return _job_response(done=True, output="step3\n", offset=18, exit_code=0, job_id="local-job-1")
        if request.method == "DELETE" and request.url.path == "/v1/jobs/local-job-1":
            return httpx.Response(200)
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    backend = LocalShellctlSandboxBackend(
        endpoint="http://local_sandbox:5004",
        auth_token="local-secret",
        http_client_factory=lambda timeout: httpx.Client(timeout=timeout, transport=transport),
    )
    handle = SandboxHandle(
        handle_id="/workspace/wf_1",
        layout=SandboxLayout(home_dir="/home/dify", workspace_dir="/workspace/wf_1"),
        backend_kind="local",
    )

    res = backend.exec_command(handle, script="echo step1; sleep 2; echo step2; sleep 2; echo step3")
    assert res.exit_code == 0
    assert res.output == "step1\nstep2\nstep3\n"
    assert calls == [
        "POST /v1/jobs/run",
        "POST /v1/jobs/local-job-1/wait",
        "POST /v1/jobs/local-job-1/wait",
        "DELETE /v1/jobs/local-job-1",
    ]

