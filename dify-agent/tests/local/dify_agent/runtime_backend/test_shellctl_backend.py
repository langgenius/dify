from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import cast, override

import anyio
import pytest

from dify_agent.adapters.shell.protocols import (
    CompleteShellCommandResult,
    ShellCommandResult,
    ShellCommandStatus,
    ShellExecutionMode,
)
from dify_agent.adapters.shell.shellctl import ShellctlClientProtocol
from dify_agent.runtime_backend.protocols import RuntimeLayout
from dify_agent.runtime_backend.shellctl import (
    create_owned_shellctl_lease,
    create_shellctl_lease,
    format_control_command_error,
    run_shellctl_control_command,
)


@dataclass(slots=True)
class _FakeClient:
    close_error: Exception | None = None
    close_calls: int = 0

    async def close(self) -> None:
        self.close_calls += 1
        if self.close_error is not None:
            raise self.close_error


@dataclass(slots=True)
class _FakeTransport:
    close_error: Exception | None = None
    close_calls: int = 0

    async def aclose(self) -> None:
        self.close_calls += 1
        if self.close_error is not None:
            raise self.close_error


@dataclass(slots=True)
class _FakeCommands:
    initial: ShellCommandResult
    wait_error: Exception | None = None
    delete_error: Exception | None = None
    delete_calls: list[tuple[str, bool]] = field(default_factory=list)
    run_modes: list[ShellExecutionMode] = field(default_factory=list)
    run_scripts: list[str] = field(default_factory=list)

    async def run(
        self,
        script: str,
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float,
        mode: ShellExecutionMode = "pty",
    ) -> ShellCommandResult:
        del cwd, env, timeout
        self.run_modes.append(mode)
        self.run_scripts.append(script)
        return self.initial

    async def wait(self, job_id: str, *, offset: int, timeout: float) -> ShellCommandResult:
        del job_id, offset, timeout
        if self.wait_error is not None:
            raise self.wait_error
        raise AssertionError("wait was not expected")

    async def read_output(self, job_id: str, *, offset: int) -> ShellCommandResult:
        raise AssertionError((job_id, offset))

    async def input(self, job_id: str, text: str, *, offset: int, timeout: float) -> ShellCommandResult:
        raise AssertionError((job_id, text, offset, timeout))

    async def interrupt(self, job_id: str, *, grace_seconds: float) -> ShellCommandStatus:
        raise AssertionError((job_id, grace_seconds))

    async def tail(self, job_id: str) -> ShellCommandResult:
        raise AssertionError(job_id)

    async def delete(
        self,
        job_id: str,
        *,
        force: bool = False,
        grace_seconds: float | None = None,
    ) -> None:
        del grace_seconds
        self.delete_calls.append((job_id, force))
        if self.delete_error is not None:
            raise self.delete_error


class _SubprocessCommands(_FakeCommands):
    @override
    async def run(
        self,
        script: str,
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float,
        mode: ShellExecutionMode = "pty",
    ) -> ShellCommandResult:
        assert mode == "stdio"
        self.run_modes.append(mode)
        self.run_scripts.append(script)
        with anyio.fail_after(timeout):
            completed = await anyio.run_process(["/bin/sh", "-c", script], cwd=cwd, env=env, check=False)
        return replace(
            self.initial, exit_code=completed.returncode, output=completed.stdout.decode(), offset=len(completed.stdout)
        )


def _result(*, done: bool = True) -> ShellCommandResult:
    return ShellCommandResult(
        job_id="job-1",
        status="exited" if done else "running",
        done=done,
        exit_code=0 if done else None,
        output="ok",
        offset=2,
        truncated=False,
    )


def _complete_result(
    *,
    output: str = "",
    exit_code: int | None = 1,
    status: str = "exited",
) -> CompleteShellCommandResult:
    return CompleteShellCommandResult(
        job_id="job-1",
        status=status,
        done=True,
        exit_code=exit_code,
        output=output,
        output_complete=True,
        incomplete_reason=None,
        offset=len(output.encode("utf-8")),
    )


def test_format_control_command_error_prefers_stripped_output() -> None:
    result = _complete_result(
        output="  shellctl: apply Landlock restrictions: missing kernel Landlock support\n",
        exit_code=125,
    )

    assert (
        format_control_command_error(result) == "shellctl: apply Landlock restrictions: missing kernel Landlock support"
    )


def test_format_control_command_error_falls_back_to_exit_code_when_output_empty() -> None:
    result = _complete_result(output="   \n", exit_code=125)

    assert format_control_command_error(result) == "control command failed with exit code 125 (no output)"


def test_format_control_command_error_falls_back_to_status_when_exit_code_missing() -> None:
    result = _complete_result(output="", exit_code=None, status="lost")

    assert format_control_command_error(result) == "control command failed with status 'lost' (no output)"


@pytest.mark.anyio
async def test_owned_transport_is_closed_exactly_once() -> None:
    client = _FakeClient()
    transport = _FakeTransport()
    lease = create_shellctl_lease(
        handle="sandbox-1",
        layout=RuntimeLayout(home_dir="/home/dify", workspace_dir="/home/dify/workspace"),
        entrypoint="http://shellctl",
        token="secret",
        client_factory=lambda: cast(ShellctlClientProtocol, cast(object, client)),
        owned_transport=transport,
    )

    await lease.close()
    await lease.close()

    assert client.close_calls == 1
    assert transport.close_calls == 1


@pytest.mark.anyio
async def test_owned_transport_closes_when_client_close_fails_without_double_close() -> None:
    client = _FakeClient(close_error=RuntimeError("client close failed"))
    transport = _FakeTransport()
    lease = create_shellctl_lease(
        handle="sandbox-1",
        layout=RuntimeLayout(home_dir="/home/dify", workspace_dir="/home/dify/workspace"),
        entrypoint="http://shellctl",
        token="secret",
        client_factory=lambda: cast(ShellctlClientProtocol, cast(object, client)),
        owned_transport=transport,
    )

    with pytest.raises(RuntimeError, match="client close failed"):
        await lease.close()
    await lease.close()

    assert client.close_calls == 1
    assert transport.close_calls == 1


@pytest.mark.anyio
async def test_owned_transport_closes_when_client_construction_fails() -> None:
    transport = _FakeTransport()

    def fail_factory() -> ShellctlClientProtocol:
        raise RuntimeError("client construction failed")

    with pytest.raises(RuntimeError, match="client construction failed"):
        _ = await create_owned_shellctl_lease(
            handle="sandbox-1",
            layout=RuntimeLayout(home_dir="/home/dify", workspace_dir="/home/dify/workspace"),
            entrypoint="http://shellctl",
            token="secret",
            client_factory=fail_factory,
            owned_transport=transport,
        )

    assert transport.close_calls == 1


@pytest.mark.anyio
async def test_control_command_captures_real_shell_stderr_and_deletes_failed_job() -> None:
    commands = _SubprocessCommands(initial=_result())
    script = "set -eu\nprintf 'control command failed\\n' >&2\nexit 7"

    result = await run_shellctl_control_command(commands, script)

    assert result.exit_code == 7
    assert result.output == "control command failed\n"
    assert result.output_complete
    assert commands.run_modes == ["stdio"]
    assert commands.delete_calls == [("job-1", True)]


@pytest.mark.anyio
async def test_control_command_success_is_preserved_when_delete_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    commands = _FakeCommands(initial=_result(), delete_error=RuntimeError("delete failed"))

    with caplog.at_level("WARNING", logger="dify_agent.runtime_backend.shellctl"):
        result = await run_shellctl_control_command(commands, "true")

    assert result.output == "ok"
    assert commands.run_scripts == ["exec 2>&1\ntrue"]
    assert commands.run_modes == ["stdio"]
    assert commands.delete_calls == [("job-1", True)]
    assert "delete failed" in caplog.text


@pytest.mark.anyio
async def test_control_command_error_is_preserved_when_delete_also_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    commands = _FakeCommands(
        initial=_result(done=False),
        wait_error=RuntimeError("command failed"),
        delete_error=RuntimeError("delete failed"),
    )

    with caplog.at_level("WARNING", logger="dify_agent.runtime_backend.shellctl"):
        with pytest.raises(RuntimeError, match="command failed"):
            _ = await run_shellctl_control_command(commands, "false")

    assert commands.delete_calls == [("job-1", True)]
    assert commands.run_scripts == ["exec 2>&1\nfalse"]
    assert commands.run_modes == ["stdio"]
    assert "delete failed" in caplog.text
