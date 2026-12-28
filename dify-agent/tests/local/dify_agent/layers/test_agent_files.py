"""Sandbox upload uses the real shell runner and emits only a canonical locator."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

import pytest

from dify_agent.agent_stub.protocol import file_reference
from dify_agent.layers.agent_files import (
    file_authority_fields,
    file_execution_context,
    upload_call_artifact,
    upload_sandbox_path,
)
from tests.local.dify_agent.shell_support import (
    FakeCommands,
    completed_shell_command,
    stub_enabled_shell,
)


@pytest.mark.anyio
@pytest.mark.parametrize("path", ["./chart.png", "a file 'with quotes' $(secret).png", "-option.png"])
async def test_sandbox_upload_quotes_path_and_uses_stub_environment(path):
    mapping = {"transfer_method": "tool_file", "reference": file_reference("tool-record")}

    def run(script, cwd, env, timeout):
        assert shlex.split(script) == ["dify-agent", "file", "upload", "--no-download-link", "--", path]
        assert env["DIFY_AGENT_STUB_AUTH_JWE"] == "stub-token"
        output = json.dumps(mapping)
        return completed_shell_command(output)

    commands = FakeCommands(run_handler=run)
    async with stub_enabled_shell(commands) as shell:
        result = await upload_sandbox_path(shell, path)
        assert result.model_dump(exclude_none=True) == mapping
        assert len(commands.run_calls) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    "output,exit_code,match",
    [
        ("not a file", 1, "sandbox file upload failed: exited, exit_code=1: not a file"),
        ("not JSON", 0, "Expecting value: line 1 column 1"),
        (
            '{"transfer_method":"tool_file","reference":"raw-id"}',
            0,
            "reference must be a canonical Dify file reference",
        ),
    ],
)
async def test_sandbox_upload_rejects_failed_or_malformed_results(output, exit_code, match):
    def run(*_):
        return completed_shell_command(output, exit_code=exit_code)

    commands = FakeCommands(run_handler=run)
    async with stub_enabled_shell(commands) as shell:
        with pytest.raises(ValueError, match=match):
            await upload_sandbox_path(shell, "./missing.png")
        assert len(commands.run_calls) == 1


@pytest.mark.anyio
async def test_call_file_authority_comes_from_live_layers_and_actual_run():
    async with stub_enabled_shell(FakeCommands()) as shell:
        deps = shell.deps
        deps.layers["execution_context"]["config"]["agent_call_authority"] = {
            "run_id": "injected-run",
            "capability": "injected-capability",
        }
        ordinary = file_execution_context(deps, "execution_context")
        assert file_authority_fields(ordinary) == {}

        deps.layers["agent_call"] = {"config": {"capability": "live-capability"}, "state": {}}
        parent = file_execution_context(deps, "execution_context")
        assert file_authority_fields(parent) == {
            "agent_call_authority": {"run_id": deps.run_id, "capability": "live-capability"}
        }
        deps.layers["agent_call_child"] = {
            "config": {"call_id": "child-call", "dispatch_token": "live-dispatch-token"},
            "state": {},
        }
        delegated = file_execution_context(deps, "execution_context")
        outgoing = file_authority_fields(delegated)
        assert outgoing == {
            "agent_call_authority": {
                "run_id": deps.run_id,
                "capability": "live-capability",
                "call_id": "child-call",
                "dispatch_token": "live-dispatch-token",
            }
        }
        assert "live-dispatch-token" not in repr(delegated)
        assert "live-capability" not in repr(delegated)


@pytest.mark.anyio
async def test_call_artifact_stages_only_bounded_regular_files_and_never_requests_a_public_url(tmp_path):
    workspace = tmp_path / "workspace"
    output_path = Path("outputs/00000000-0000-0000-0000-000000000001")
    outputs = workspace / output_path
    outputs.mkdir(parents=True)
    (outputs / "proof file.txt").write_bytes(b"proof")
    (outputs / "large.txt").write_bytes(b"x" * 6)
    (outputs / "link.txt").symlink_to("proof file.txt")
    (outputs / "alias").symlink_to(outputs, target_is_directory=True)
    os.mkfifo(outputs / "pipe")
    (workspace / "unrelated.txt").write_text("Other branch")
    upload_record = tmp_path / "upload.json"
    mapping = {"transfer_method": "tool_file", "reference": file_reference("tool-record")}
    cli = tmp_path / "dify-agent"
    cli.write_text(
        f"""#!{sys.executable}
import json
from pathlib import Path
import sys
staged = Path(sys.argv[-1])
assert staged.parent.name.startswith("dify-call-artifact-")
Path({str(upload_record)!r}).write_text(json.dumps({{
    "argv": sys.argv[1:-1], "path": str(staged), "text": staged.read_text(),
}}))
print({json.dumps(mapping)!r})
"""
    )
    cli.chmod(0o700)

    def run(script, cwd, env, timeout):
        assert env["DIFY_AGENT_STUB_AUTH_JWE"] == "stub-token"
        child = subprocess.run(
            shlex.split(script),
            cwd=workspace,
            env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        return completed_shell_command(child.stdout + child.stderr, exit_code=child.returncode)

    commands = FakeCommands(run_handler=run)
    async with stub_enabled_shell(commands) as shell:
        shell.deps.layers["shell"]["config"]["output_directory"] = str(output_path)
        for path in ("unrelated.txt", "../proof.txt", "/proof.txt", f"{output_path}/../other/proof.txt"):
            with pytest.raises(ValueError):
                await upload_call_artifact(shell, path, max_size=5)
        assert commands.run_calls == []
        for path in ("large.txt", "link.txt", "alias/proof file.txt", "pipe"):
            with pytest.raises(ValueError, match="Workspace artifact upload failed"):
                await upload_call_artifact(shell, f"{output_path}/{path}", max_size=5)
        assert not upload_record.exists()
        result = await upload_call_artifact(shell, str(output_path / "proof file.txt"), max_size=5)

    assert result.model_dump(exclude_none=True) == mapping
    record = json.loads(upload_record.read_text())
    assert record["argv"] == ["file", "upload", "--no-download-link", "--"]
    assert record["text"] == "proof"
    staged = Path(record["path"])
    assert staged.name == "proof file.txt"
    assert not staged.parent.exists()
