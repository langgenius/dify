from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import shlex
from typing import Mapping

import anyio
import pytest
from shellctl.shared import DeleteJobResponse, JobMode, JobResult, JobStatusName, JobStatusView

from dify_agent.runtime_backend import (
    BindingCreateError,
    BindingDestroyError,
    ExecutionBindingCreateSpec,
    ExecutionBindingDestroySpec,
    HomeSnapshotCreateError,
    HomeSnapshotCreateSpec,
)
from dify_agent.runtime_backend.local import LocalExecutionBindingBackend, LocalHomeSnapshotBackend


@dataclass(slots=True)
class _RunCall:
    commands: tuple[tuple[str, ...], ...]
    cwd: str | None
    env: Mapping[str, str] | None
    mode: JobMode


@dataclass(slots=True)
class _Client:
    runs: list[_RunCall]
    closed: bool = False
    exit_code: int = 0
    output: str = ""
    close_error: Exception | None = None
    exit_codes: list[int] = field(default_factory=list)
    execute_script: bool = False

    async def run(
        self,
        script: str,
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float = 10.0,
        mode: JobMode = JobMode.PTY,
        tunnel_id: str | None = None,
    ) -> JobResult:
        del tunnel_id
        if not self.execute_script:
            commands = tuple(
                tuple(shlex.split(line)) for line in script.splitlines() if line.strip() and line.strip() != "set -eu"
            )
        else:
            commands = ()
        self.runs.append(_RunCall(commands=commands, cwd=cwd, env=env, mode=mode))
        exit_code = self.exit_codes.pop(0) if self.exit_codes else self.exit_code
        output = self.output
        if self.execute_script:
            with anyio.fail_after(timeout):
                completed = await anyio.run_process(
                    ["/bin/sh", "-c", script], cwd=cwd, env={**os.environ, **(env or {})}, check=False
                )
            exit_code = completed.returncode
            output = completed.stdout.decode()
        return JobResult(
            job_id=f"job-{len(self.runs)}",
            status=JobStatusName.EXITED,
            done=True,
            exit_code=exit_code,
            output_path="/tmp/output.log",
            output=output,
            offset=0,
            truncated=False,
        )

    async def wait(self, job_id: str, *, offset: int, timeout: float = 10.0) -> JobResult:
        raise AssertionError((job_id, offset, timeout))

    async def input(self, job_id: str, text: str, *, offset: int, timeout: float = 10.0) -> JobResult:
        raise AssertionError((job_id, text, offset, timeout))

    async def tail(self, job_id: str) -> JobResult:
        raise AssertionError(job_id)

    async def terminate(self, job_id: str, grace_seconds: float = 2.0) -> JobStatusView:
        raise AssertionError((job_id, grace_seconds))

    async def delete(
        self,
        job_id: str,
        *,
        force: bool = False,
        grace_seconds: float | None = None,
    ) -> DeleteJobResponse:
        del force, grace_seconds
        return DeleteJobResponse(job_id=job_id)

    async def close(self) -> None:
        self.closed = True
        if self.close_error is not None:
            raise self.close_error


@dataclass(slots=True)
class _Factory:
    clients: list[_Client] = field(default_factory=list)
    runs: list[_RunCall] = field(default_factory=list)
    execute_script: bool = False

    def __call__(self) -> _Client:
        client = _Client(runs=self.runs, execute_script=self.execute_script)
        self.clients.append(client)
        return client

    @property
    def commands(self) -> tuple[tuple[str, ...], ...]:
        return tuple(command for run in self.runs for command in run.commands)


@dataclass(slots=True)
class _FailingFactory:
    clients: list[_Client] = field(default_factory=list)
    runs: list[_RunCall] = field(default_factory=list)
    exit_code: int = 1
    output: str = "primary shellctl failure"
    close_error: Exception | None = field(default_factory=lambda: RuntimeError("secondary close failure"))

    def __call__(self) -> _Client:
        client = _Client(
            runs=self.runs,
            exit_code=self.exit_code,
            output=self.output,
            close_error=self.close_error,
        )
        self.clients.append(client)
        return client


@dataclass(slots=True)
class _FailThenSucceedFactory:
    clients: list[_Client] = field(default_factory=list)
    runs: list[_RunCall] = field(default_factory=list)

    def __call__(self) -> _Client:
        client = _Client(
            runs=self.runs,
            output="primary shellctl failure",
            exit_codes=[1, 0],
        )
        self.clients.append(client)
        return client

    @property
    def commands(self) -> tuple[tuple[str, ...], ...]:
        return tuple(command for run in self.runs for command in run.commands)


@pytest.mark.anyio
@pytest.mark.parametrize("source", ["present", "missing-root", "missing-snapshot", "invalid", "dangling"])
async def test_local_binding_create_restores_only_existing_snapshot(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, source: str
) -> None:
    factory = _Factory(execute_script=True)
    homes = tmp_path / "homes"
    workspaces = tmp_path / "workspaces"
    snapshots = tmp_path / "snapshots"
    snapshot = snapshots / "home-home-1"
    home = homes / "binding-1"
    workspace = workspaces / "workspace-1"
    if source == "present":
        snapshot.mkdir(parents=True)
        (snapshot / "fixture.txt").write_text("restored", encoding="utf-8")
    elif source != "missing-root":
        snapshots.mkdir()
        if source == "invalid":
            snapshot.write_text("not a directory", encoding="utf-8")
        elif source == "dangling":
            snapshot.symlink_to(snapshots / "absent")

    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root=str(homes),
        workspace_root=str(workspaces),
        snapshot_root=str(snapshots),
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )
    spec = ExecutionBindingCreateSpec(
        tenant_id="tenant-1",
        agent_id="agent-1",
        binding_id="binding-1",
        workspace_id="workspace-1",
        existing_workspace_ref=None,
        home_snapshot_ref="home-home-1",
    )

    if source in {"invalid", "dangling"}:
        with pytest.raises(BindingCreateError):
            await backend.create_binding(spec)
        assert not home.exists()
        assert not workspace.exists()
    else:
        allocation = await backend.create_binding(spec)
        assert allocation.binding_ref == "binding-1:workspace-1"
        assert allocation.workspace_ref == "workspace-1"
        assert home.is_dir() and workspace.is_dir()
        if source == "present":
            assert (home / "fixture.txt").read_text(encoding="utf-8") == "restored"
        else:
            assert not list(home.iterdir())

    assert ("starting with an empty Home" in caplog.text) == (source in {"missing-root", "missing-snapshot"})
    assert all(run.mode is JobMode.STDIO for run in factory.runs)


@pytest.mark.anyio
async def test_local_binding_create_uses_empty_default_home_without_snapshot_access() -> None:
    factory = _Factory()
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/homes",
        workspace_root="/workspaces",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    allocation = await backend.create_binding(
        ExecutionBindingCreateSpec(
            tenant_id="tenant-1",
            agent_id="agent-1",
            binding_id="binding-1",
            workspace_id="workspace-1",
            existing_workspace_ref=None,
            home_snapshot_ref=None,
        )
    )

    assert allocation.binding_ref == "binding-1:workspace-1"
    assert ("mkdir", "-p", "/homes/binding-1") in factory.commands
    assert all("/snapshots" not in part for command in factory.commands for part in command)


@pytest.mark.anyio
async def test_local_binding_bootstraps_custom_roots_from_common_root() -> None:
    factory = _Factory()
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/tmp/dify-agent/homes",
        workspace_root="/tmp/dify-agent/workspaces",
        snapshot_root="/tmp/dify-agent/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    await backend.create_binding(
        ExecutionBindingCreateSpec(
            tenant_id="tenant-1",
            agent_id="agent-1",
            binding_id="binding-1",
            workspace_id="workspace-1",
            existing_workspace_ref=None,
            home_snapshot_ref=None,
        )
    )

    assert factory.runs[0].cwd == "/tmp/dify-agent"
    assert factory.runs[0].env == {"HOME": "/tmp/dify-agent"}


@pytest.mark.anyio
async def test_local_binding_separates_root_workspace_from_home_control_scope() -> None:
    factory = _Factory()
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    await backend.create_binding(
        ExecutionBindingCreateSpec(
            tenant_id="tenant-1",
            agent_id="agent-1",
            binding_id="binding-1",
            workspace_id="workspace-1",
            existing_workspace_ref=None,
            home_snapshot_ref=None,
        )
    )

    assert factory.runs[0].cwd == "/workspace"
    assert factory.runs[0].env == {"HOME": "/home/dify"}


@pytest.mark.anyio
async def test_local_binding_create_failure_removes_partial_home_and_workspace() -> None:
    factory = _FailThenSucceedFactory()
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/homes",
        workspace_root="/workspaces",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    with pytest.raises(BindingCreateError, match="primary shellctl failure"):
        await backend.create_binding(
            ExecutionBindingCreateSpec(
                tenant_id="tenant-1",
                agent_id="agent-1",
                binding_id="binding-1",
                workspace_id="workspace-1",
                existing_workspace_ref=None,
                home_snapshot_ref=None,
            )
        )

    assert ("rm", "-rf", "--", "/homes/binding-1", "/workspaces/workspace-1") in factory.commands


@pytest.mark.anyio
async def test_local_binding_create_empty_output_failure_includes_exit_code_and_logs_partial_cleanup(
    caplog: pytest.LogCaptureFixture,
) -> None:
    factory = _FailingFactory(exit_code=125, output="", close_error=None)
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/homes",
        workspace_root="/workspaces",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    with caplog.at_level("WARNING", logger="dify_agent.runtime_backend.local"):
        with pytest.raises(BindingCreateError, match=r"control command failed with exit code 125 \(no output\)"):
            await backend.create_binding(
                ExecutionBindingCreateSpec(
                    tenant_id="tenant-1",
                    agent_id="agent-1",
                    binding_id="binding-1",
                    workspace_id="workspace-1",
                    existing_workspace_ref=None,
                    home_snapshot_ref=None,
                )
            )

    assert "failed to remove partial local resource binding-1:workspace-1" in caplog.text
    assert "control command failed with exit code 125 (no output)" in caplog.text


@pytest.mark.anyio
async def test_local_binding_acquire_scopes_commands_to_materialized_home_and_workspace() -> None:
    factory = _Factory()
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/homes",
        workspace_root="/workspaces",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    lease = await backend.acquire("binding-1:workspace-1")

    assert lease.layout.home_dir == "/homes/binding-1"
    assert lease.layout.workspace_dir == "/workspaces/workspace-1"
    assert ("test", "-d", "/homes/binding-1") in factory.commands
    assert ("test", "-d", "/workspaces/workspace-1") in factory.commands

    await lease.commands.run("pwd", cwd=None, env={"HOME": "/homes/other"}, timeout=10.0)
    pwd_run = next(run for run in factory.runs if run.commands == (("pwd",),))
    assert pwd_run.cwd == "/workspaces/workspace-1"
    assert pwd_run.env == {"HOME": "/homes/binding-1"}
    assert pwd_run.mode is JobMode.PTY
    with pytest.raises(ValueError, match="outside this RuntimeLease"):
        await lease.commands.run("cat secret", cwd="/homes/other", timeout=10.0)
    await backend.release(lease)


@pytest.mark.anyio
async def test_local_snapshot_checkpoint_copies_only_materialized_home() -> None:
    factory = _Factory()
    snapshots = LocalHomeSnapshotBackend(
        endpoint="http://shellctl",
        auth_token="",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )
    bindings = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/homes",
        workspace_root="/workspaces",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )
    lease = await bindings.acquire("binding-1:workspace-1")

    snapshot_ref = await snapshots.create_from_runtime(
        spec=HomeSnapshotCreateSpec(tenant_id="tenant-1", agent_id="agent-1", home_snapshot_id="home-2"),
        source=lease,
    )
    await bindings.release(lease)

    assert snapshot_ref == "home-home-2"
    assert ("test", "-d", "/homes/binding-1") in factory.commands
    assert ("mkdir", "-p", "/snapshots/home-home-2") in factory.commands
    assert ("cp", "-a", "/homes/binding-1/.", "/snapshots/home-home-2/") in factory.commands
    assert ("cp", "-a", "/workspaces/workspace-1/.", "/snapshots/home-home-2/") not in factory.commands


@pytest.mark.anyio
async def test_local_snapshot_empty_output_failures_include_exit_code(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ok_factory = _Factory()
    bindings = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/homes",
        workspace_root="/workspaces",
        snapshot_root="/snapshots",
        client_factory=ok_factory,  # pyright: ignore[reportArgumentType]
    )
    lease = await bindings.acquire("binding-1:workspace-1")

    failing_factory = _FailingFactory(exit_code=125, output="", close_error=None)
    snapshots = LocalHomeSnapshotBackend(
        endpoint="http://shellctl",
        auth_token="",
        snapshot_root="/snapshots",
        client_factory=failing_factory,  # pyright: ignore[reportArgumentType]
    )

    with caplog.at_level("WARNING", logger="dify_agent.runtime_backend.local"):
        with pytest.raises(HomeSnapshotCreateError, match=r"control command failed with exit code 125 \(no output\)"):
            await snapshots.create_from_runtime(
                spec=HomeSnapshotCreateSpec(tenant_id="tenant-1", agent_id="agent-1", home_snapshot_id="home-2"),
                source=lease,
            )
    await bindings.release(lease)

    assert "failed to remove partial local resource home-home-2" in caplog.text
    assert "control command failed with exit code 125 (no output)" in caplog.text

    with pytest.raises(BindingDestroyError, match=r"control command failed with exit code 125 \(no output\)"):
        await snapshots.delete("home-home-2")


@pytest.mark.anyio
async def test_local_binding_destroy_removes_home_and_requested_workspace() -> None:
    factory = _Factory()
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        materialized_home_root="/homes",
        workspace_root="/workspaces",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    await backend.destroy_binding(
        ExecutionBindingDestroySpec(
            binding_ref="binding-1:workspace-1",
            workspace_ref="workspace-1",
            destroy_workspace=True,
        )
    )

    assert ("rm", "-rf", "--", "/homes/binding-1", "/workspaces/workspace-1") in factory.commands


@pytest.mark.anyio
async def test_local_binding_destroy_empty_output_failure_includes_exit_code() -> None:
    factory = _FailingFactory(exit_code=125, output="", close_error=None)
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    with pytest.raises(BindingDestroyError, match=r"control command failed with exit code 125 \(no output\)"):
        await backend.destroy_binding(
            ExecutionBindingDestroySpec(
                binding_ref="binding-1:workspace-1",
                destroy_workspace=False,
            )
        )


@pytest.mark.anyio
async def test_local_snapshot_delete_removes_snapshot_directory() -> None:
    factory = _Factory()
    backend = LocalHomeSnapshotBackend(
        endpoint="http://shellctl",
        auth_token="",
        snapshot_root="/snapshots",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    await backend.delete("home-home-2")

    assert ("rm", "-rf", "--", "/snapshots/home-home-2") in factory.commands


@pytest.mark.anyio
async def test_local_snapshot_delete_preserves_shellctl_error_when_close_fails() -> None:
    factory = _FailingFactory()
    backend = LocalHomeSnapshotBackend(
        endpoint="http://shellctl",
        auth_token="",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    with pytest.raises(BindingDestroyError, match="primary shellctl failure"):
        await backend.delete("home-1")

    assert factory.clients and all(client.closed for client in factory.clients)


@pytest.mark.anyio
async def test_local_binding_destroy_preserves_shellctl_error_when_close_fails() -> None:
    factory = _FailingFactory()
    backend = LocalExecutionBindingBackend(
        endpoint="http://shellctl",
        auth_token="",
        client_factory=factory,  # pyright: ignore[reportArgumentType]
    )

    with pytest.raises(BindingDestroyError, match="primary shellctl failure"):
        await backend.destroy_binding(
            ExecutionBindingDestroySpec(
                binding_ref="binding-1:workspace-1",
                destroy_workspace=False,
            )
        )

    assert factory.clients and all(client.closed for client in factory.clients)
