import base64
import json
import shlex

import pytest
from pydantic_ai import RunContext
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from dify_agent.adapters.shell.protocols import CompleteShellCommandResult
from dify_agent.layers.transcript import layer as transcript
from dify_agent.runtime.context import Deps, Services


class FakeShell:
    """Small in-memory stand-in for the shell commands the transcript layer emits."""

    def __init__(self, *, read_suffix: str = "") -> None:
        self.files: dict[str, bytes] = {}
        self.read_suffix = read_suffix

    async def run_remote_script_complete(self, script: str, *, timeout: float = 30, max_output_bytes: int = 0, **_):
        if script.startswith("if [ -f"):
            parts = shlex.split(script)
            path = parts[3]
            if path not in self.files:
                return self._result("MISSING\n")
            data = self.files[path]
            if "cat" in script:
                return self._result(data.decode())
            return self._result("PRESENT\n" + base64.b64encode(data).decode() + self.read_suffix)
        if script.startswith("printf"):
            parts = shlex.split(script)
            encoded, path = parts[2], parts[7]
            data = base64.b64decode(encoded)
            self.files[path] = data
            self.files[parts[11]] = data
            return self._result("")
        raise AssertionError(f"unexpected script: {script}")

    @staticmethod
    def _result(output: str) -> CompleteShellCommandResult:
        return CompleteShellCommandResult(
            job_id="job",
            status="done",
            done=True,
            exit_code=0,
            output=output,
            output_complete=True,
            incomplete_reason=None,
            offset=0,
        )


def _deps(shell: FakeShell) -> Deps:
    deps = Deps(
        layers={"transcript": {"config": {"shell": "shell", "path": ".dify_transcript.json"}, "state": {}}},
        services=Services(plugin_daemon_http_client=None, dify_api_http_client=None),  # type: ignore[arg-type]
        run_id="run",
    )
    deps.resources.shells["shell"] = shell  # type: ignore[assignment]
    return deps


def _ctx(deps: Deps) -> RunContext[Deps]:
    ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
    ctx.messages.append(ModelRequest(parts=[UserPromptPart(content="task")]))
    return ctx


def _request(ctx: RunContext[Deps]) -> ModelRequestContext:
    return ModelRequestContext(
        model=ctx.model,
        messages=list(ctx.messages),
        model_settings=None,
        model_request_parameters=ModelRequestParameters(),
    )


def _read(ctx: RunContext[Deps]) -> list[dict]:
    return json.loads(ctx.deps.resources.shells["shell"].files[".dify_transcript.json"])["items"]


def test_instructions_describe_context_self_management():
    ctx = _ctx(_deps(FakeShell()))

    instructions = transcript.Capability("transcript")._instructions(ctx)

    assert "`./.dify_transcript.json`" in instructions
    assert "context usage" in instructions
    assert "URGENT" in instructions
    assert "[harness] auto-compacted transcript" in instructions
    assert "do not wait for 100%" in instructions
    assert "70" not in instructions
    assert "first user message" in instructions
    assert "current goal" in instructions
    assert "unfinished work" in instructions
    assert '{"items": [...]}' in instructions


@pytest.mark.anyio
async def test_first_request_initializes_the_transcript_file():
    shell = FakeShell()
    ctx = _ctx(_deps(shell))
    ops = transcript._TranscriptOperations("transcript", ctx.deps, None)

    await ops.before_model_request(ctx, _request(ctx))

    assert len(_read(ctx)) == 1
    assert ctx.deps.layers["transcript"]["state"]["last_saved_item_count"] == 1


@pytest.mark.anyio
async def test_valid_edit_is_adopted_and_the_new_tail_is_kept():
    shell = FakeShell()
    ctx = _ctx(_deps(shell))
    ops = transcript._TranscriptOperations("transcript", ctx.deps, None)
    await ops.before_model_request(ctx, _request(ctx))

    ctx.messages.append(ModelResponse(parts=[TextPart(content="working")]))
    ctx.messages.append(ModelRequest(parts=[UserPromptPart(content="tool result")]))
    edited = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "short"}]}]
    shell.files[".dify_transcript.json"] = json.dumps({"items": edited}).encode()

    request = await ops.before_model_request(ctx, _request(ctx))

    assert isinstance(ctx.messages[0], ModelRequest)
    assert ctx.messages[0].parts[0].content == "short"
    assert any("tool result" in str(getattr(part, "content", "")) for message in ctx.messages for part in message.parts)
    assert request.messages is ctx.messages
    loaded_notices = [
        str(getattr(part, "content", ""))
        for message in ctx.messages
        for part in message.parts
        if "[harness] loaded your edited transcript.json" in str(getattr(part, "content", ""))
    ]
    assert len(loaded_notices) == 1
    # Adoption must not persist a status line before the request has run; the
    # save happens after the response/tool step when usage is available.
    assert not any(
        str(getattr(part, "content", "")).startswith("[harness] turn=") for m in ctx.messages for part in m.parts
    )


@pytest.mark.anyio
async def test_invalid_edit_is_reverted_and_reported_once():
    shell = FakeShell()
    ctx = _ctx(_deps(shell))
    ops = transcript._TranscriptOperations("transcript", ctx.deps, None)
    await ops.before_model_request(ctx, _request(ctx))

    shell.files[".dify_transcript.json"] = b"not json"
    request = await ops.before_model_request(ctx, _request(ctx))

    assert b"not json" not in shell.files[".dify_transcript.json"]
    assert any(
        "[harness] transcript.json was edited" in str(getattr(part, "content", ""))
        for m in request.messages
        for part in m.parts
    )
    notice_count = sum(
        "[harness] transcript.json was edited" in str(getattr(part, "content", ""))
        for m in ctx.messages
        for part in m.parts
    )
    await ops.before_model_request(ctx, _request(ctx))
    same_notice_count = sum(
        "[harness] transcript.json was edited" in str(getattr(part, "content", ""))
        for m in ctx.messages
        for part in m.parts
    )
    assert notice_count == same_notice_count == 1


@pytest.mark.anyio
async def test_after_run_saves_the_final_response_and_status_line():
    shell = FakeShell()
    ctx = _ctx(_deps(shell))
    ops = transcript._TranscriptOperations("transcript", ctx.deps, None)
    await ops.before_model_request(ctx, _request(ctx))
    ctx.messages.append(ModelResponse(parts=[TextPart(content="done")]))

    await ops.after_run(ctx)

    items = _read(ctx)
    assert items[-1]["parts"][0]["content"].startswith("[harness] turn=")
    assert any(item.get("parts", [{}])[0].get("content") == "done" for item in items)


@pytest.mark.anyio
async def test_status_line_uses_usage_accrued_after_the_request():
    shell = FakeShell()
    ctx = _ctx(_deps(shell))
    ops = transcript._TranscriptOperations("transcript", ctx.deps, None)
    await ops.before_model_request(ctx, _request(ctx))
    ctx.usage.requests = 1
    ctx.usage.input_tokens = 120
    ctx.usage.output_tokens = 30
    ctx.messages.append(ModelResponse(parts=[TextPart(content="done")]))

    await ops.after_run(ctx)

    status = _read(ctx)[-1]["parts"][0]["content"]
    assert "turn=1" in status
    assert "tokens_in=120" in status
    assert "tokens_out=30" in status


@pytest.mark.anyio
async def test_adopted_messages_flow_into_persisted_history_state():
    shell = FakeShell()
    deps = _deps(shell)
    deps.layers["history"] = {"config": {}, "state": {}}
    ctx = _ctx(deps)
    ops = transcript._TranscriptOperations("transcript", deps, None)
    await ops.before_model_request(ctx, _request(ctx))

    edited = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "short"}]}]
    shell.files[".dify_transcript.json"] = json.dumps({"items": edited}).encode()
    await ops.before_model_request(ctx, _request(ctx))

    from dify_agent.layers import history as history_layer

    history_layer.Capability("history").save_messages(deps, ctx.messages)

    saved = deps.layers["history"]["state"]["messages"]
    assert saved[0]["parts"][0]["content"] == "short"


@pytest.mark.anyio
async def test_non_ascii_shell_output_does_not_break_transcript_reads():
    shell = FakeShell(read_suffix="\n提示")
    ctx = _ctx(_deps(shell))
    ops = transcript._TranscriptOperations("transcript", ctx.deps, None)

    await ops.before_model_request(ctx, _request(ctx))

    assert _read(ctx)[0]["parts"][0]["content"] == "task"
