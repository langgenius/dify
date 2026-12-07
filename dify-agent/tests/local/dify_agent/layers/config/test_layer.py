"""Eager config pre-pulls persist state; conditional skill tools return full content or error observations."""

import json

import httpx
import pytest
from pydantic import ValidationError
from pydantic_ai import RunContext
from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from dify_agent.adapters.shell.protocols import CompleteShellCommandResult, ShellProviderError
from dify_agent.layers.config import layer as config_module
from dify_agent.layers.shell.layer import ShellSession
from dify_agent.protocol.schemas import RunLayerSpec, RunSucceededEvent
from dify_agent.runtime.context import Deps, Services
from dify_agent.runtime_backend import RuntimeBackendProfile
from tests.local.dify_agent.runtime.test_runner import Backend, Commands, request, run_runner, runtime_specs


@pytest.mark.anyio
async def test_first_pull_failure_retries_then_current_config_refreshes_without_repull(monkeypatch):
    commands = Commands()
    backend = Backend(commands)
    pulls = []
    fail = True

    async def pull(session, script, **kwargs):
        assert backend.active
        assert kwargs["inject_agent_stub_env"] is True
        pulls.append(script)
        output = (
            ""
            if fail
            else json.dumps(
                {"items": [{"name": "skill", "directory_path": "/skills/skill", "skill_md": "Instructions from skill"}]}
            )
        )
        return CompleteShellCommandResult("pull", "exited", True, 1 if fail else 0, output, True, None, len(output))

    monkeypatch.setattr(ShellSession, "run_remote_script", pull)
    seen_instructions = []

    async def stream(messages, info):
        assert "Instructions from skill" in info.instructions
        seen_instructions.append(info.instructions)
        yield "done"

    def spec(note, *, writable=False):
        return RunLayerSpec(
            name="config",
            config={
                "mentioned_skill_names": ["skill"],
                "note": note,
                "config_version": {"kind": "build_draft" if writable else "snapshot", "writable": writable},
            },
        )

    async with httpx.AsyncClient() as client:
        services = Services(client, client, runtime_backend_profile=RuntimeBackendProfile(None, backend))
        # Config precedes both resources in the submitted list; native ordering owns entry.
        first, _ = run_runner(request(spec("original"), *runtime_specs()), services, monkeypatch, stream)
        with pytest.raises(config_module.DifyConfigLayerError):
            await first.run()
        assert first.terminal_session_snapshot.layers["config"]["initialized"] is False
        assert backend.released == 1
        fail = False
        second, _ = run_runner(
            request(spec("original"), *runtime_specs(), snapshot=first.terminal_session_snapshot),
            services,
            monkeypatch,
            stream,
            run_id="second",
        )
        await second.run()
        assert second.terminal_session_snapshot.layers["config"]["initialized"] is True
        third, _ = run_runner(
            request(spec("revised", writable=True), *runtime_specs(), snapshot=second.terminal_session_snapshot),
            services,
            monkeypatch,
            stream,
            run_id="third",
        )
        await third.run()
        assert len(pulls) == 2
        assert backend.acquired == backend.released == 3
        state = third.terminal_session_snapshot.layers["config"]
        assert "original" in seen_instructions[0] and "revised" in seen_instructions[1]
        assert "dify-agent config env push --help" not in seen_instructions[0]
        assert "dify-agent config env push --help" in seen_instructions[1]
        assert "dify-agent config prompt pull --help" in seen_instructions[0]
        assert "dify-agent config prompt pull --help" in seen_instructions[1]
        assert "dify-agent config prompt push --help" not in seen_instructions[0]
        assert "dify-agent config prompt push --help" in seen_instructions[1]
        assert "already-built run requests keep their prompt" in seen_instructions[1]
        assert set(state) == {"initialized", "pulled_skill_outputs", "pulled_file_outputs"}
        assert "Instructions from skill" in state["pulled_skill_outputs"]["skill"]


def _skill_spec(*skills):
    return RunLayerSpec(name="config", config={"skills": [{"name": name} for name in skills]})


def _pull_result(output, *, exit_code=0, complete=True):
    return CompleteShellCommandResult(
        "pull", "exited", True, exit_code, output, complete, None if complete else "output_limit", len(output)
    )


async def _run_skill_reads(monkeypatch, pulls, calls, *skills):
    """Drive one run whose model issues each read call in turn; return pull scripts and tool results."""
    backend = Backend(Commands())
    scripts = []

    async def pull(session, script, **kwargs):
        assert kwargs["inject_agent_stub_env"] is True
        scripts.append(script)
        result = pulls.pop(0)
        if isinstance(result, RuntimeError):
            raise result
        return result

    monkeypatch.setattr(ShellSession, "run_remote_script", pull)
    observed = []

    async def stream(messages, info):
        if len(messages) > 1:
            observed.append(messages[-1].parts[0])
        if len(observed) == len(calls):
            yield "done"
            return
        args = json.dumps({"name": calls[len(observed)]})
        yield {0: DeltaToolCall(name="read_config_skill_md", json_args=args, tool_call_id=f"read-{len(observed)}")}

    async with httpx.AsyncClient() as client:
        services = Services(client, client, runtime_backend_profile=RuntimeBackendProfile(None, backend))
        runner, sink = run_runner(request(_skill_spec(*skills), *runtime_specs()), services, monkeypatch, stream)
        await runner.run()
        terminal = sink.events["test"][-1]
        assert isinstance(terminal, RunSucceededEvent) and terminal.data.output == "done"
        assert terminal.data.session_snapshot.layers["config"] == {
            "initialized": True,
            "pulled_skill_outputs": {},
            "pulled_file_outputs": {},
        }
        assert not pulls
    return scripts, observed


@pytest.mark.anyio
async def test_read_config_skill_md_returns_full_large_skill_after_consecutive_unknown_names(monkeypatch):
    decisive = "VERIFY THE IMPORT ROW COUNT BEFORE COMMITTING"
    skill_md = "# Alpha\n" + "A" * 5600 + decisive + "B" * 5600
    payload = json.dumps({"items": [{"name": "alpha", "directory_path": "/skills/alpha", "skill_md": skill_md}]})

    scripts, observed = await _run_skill_reads(
        monkeypatch, [_pull_result(payload)], ["other", "missing", "alpha"], "alpha"
    )

    assert all(isinstance(part, ToolReturnPart) for part in observed)
    assert [part.content for part in observed[:2]] == ["unknown config skill: other", "unknown config skill: missing"]
    assert observed[2].content == skill_md
    assert scripts == ["set -eu\ndify-agent config skills pull --json alpha"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("failed_pull", "expected_error"),
    [
        (_pull_result("pull failed", exit_code=1), "pull failed in shell"),
        (_pull_result("partial", complete=False), "output was incomplete"),
        (_pull_result("invalid json"), "invalid JSON pull output"),
        (_pull_result('{"items": []}'), "missing skill content"),
        (ShellProviderError("shell provider unavailable"), "shell provider unavailable"),
        (RuntimeError("missing active Runtime lease"), "missing active Runtime lease"),
        (RuntimeError("agent stub env unavailable"), "agent stub env unavailable"),
    ],
)
async def test_read_config_skill_md_recovers_after_unknown_name_and_consecutive_pull_errors(
    monkeypatch, failed_pull, expected_error
):
    payload = json.dumps({"items": [{"name": "alpha", "skill_md": "é"}]})

    _, observed = await _run_skill_reads(
        monkeypatch,
        [failed_pull, failed_pull, _pull_result(payload)],
        ["other", "alpha", "alpha", "alpha"],
        "alpha",
    )

    assert all(isinstance(part, ToolReturnPart) for part in observed)
    assert observed[0].content == "unknown config skill: other"
    assert all(expected_error in part.content for part in observed[1:3])
    assert observed[3].content == "é"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("field", "payload", "expected_error"),
    [
        ("config", {"skills": "invalid"}, "skills"),
        ("state", {"pulled_skill_outputs": "invalid"}, "pulled_skill_outputs"),
    ],
)
async def test_read_config_skill_md_does_not_mask_invalid_layer_data(field, payload, expected_error):
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={"config": {"config": _skill_spec("alpha").config, "state": {}}},
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        toolset = config_module.Capability("config").get_toolset()
        tools = await toolset.get_tools(ctx)
        # Isolate dispatch validation from the prepare hook's own config validation.
        deps.layers["config"][field] = payload

        with pytest.raises(ValidationError, match=expected_error):
            await toolset.call_tool("read_config_skill_md", {"name": "alpha"}, ctx, tools["read_config_skill_md"])


@pytest.mark.anyio
@pytest.mark.parametrize("skills", [(), ("alpha",)])
async def test_read_config_skill_md_prepare_only_requires_config(skills):
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={"config": {"config": _skill_spec(*skills).config, "state": {"pulled_skill_outputs": "invalid"}}},
            services=Services(client, client),
            run_id="test",
        )
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())

        tools = await config_module.Capability("config").get_toolset().get_tools(ctx)

    assert ("read_config_skill_md" in tools) is bool(skills)


@pytest.mark.anyio
@pytest.mark.parametrize("skills", [(), ("alpha",)])
async def test_read_config_skill_md_is_offered_only_with_configured_skills(monkeypatch, skills):
    backend = Backend(Commands())
    seen = []

    async def stream(messages, info):
        seen.append(({t.name for t in info.function_tools}, info.instructions))
        yield "done"

    async with httpx.AsyncClient() as client:
        services = Services(client, client, runtime_backend_profile=RuntimeBackendProfile(None, backend))
        runner, _ = run_runner(request(_skill_spec(*skills), *runtime_specs()), services, monkeypatch, stream)
        await runner.run()

    tool_names, instructions = seen[0]
    assert ("read_config_skill_md" in tool_names) is bool(skills)
    assert ("read_config_skill_md(name)" in instructions) is bool(skills)


@pytest.mark.anyio
async def test_minimal_config_harness_hides_cli_help_and_skill_tool():
    """Minimal harness keeps only the manifest; CLI guidance and the skill tool are withheld."""
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={
                "config": {
                    "config": {"skills": [{"name": "alpha"}], "expose_cli_help": False},
                    "state": {},
                }
            },
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        tools = await capability.get_toolset().get_tools(ctx)
        instructions = capability._instructions(ctx)

    assert "read_config_skill_md" not in tools
    assert config_module._CONFIG_CONTEXT_HEADING in instructions
    assert config_module._CONFIG_CLI_USAGE_PROMPT not in instructions
    assert "Agent config CLI reference" not in instructions
    assert "dify-agent config note pull --help" not in instructions
    assert "read_config_skill_md(name)" not in instructions


@pytest.mark.anyio
async def test_config_note_is_labelled_untrusted_and_kept_out_of_the_manifest():
    """The shared agent note is rendered as labelled data, never inside the manifest JSON."""
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={"config": {"config": {"note": "Remember the token.", "note_writable": True}, "state": {}}},
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        instructions = capability._instructions(ctx)

    assert config_module._CONFIG_NOTE_HEADING in instructions
    assert "Remember the token." in instructions
    manifest_section = instructions[
        instructions.index(config_module._CONFIG_CONTEXT_HEADING) : instructions.index(
            config_module._CONFIG_NOTE_HEADING
        )
    ]
    assert '"note"' not in manifest_section
    assert '"note_writable"' not in manifest_section


@pytest.mark.anyio
async def test_config_note_section_is_omitted_when_note_is_empty():
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={"config": {"config": {}, "state": {}}},
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        instructions = capability._instructions(ctx)

    assert config_module._CONFIG_NOTE_HEADING not in instructions


@pytest.mark.anyio
async def test_config_note_push_help_is_advertised_when_note_is_writable():
    """The note is the agent's own memory, so normal runs advertise note push."""
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={"config": {"config": {"note": "Remember the token.", "note_writable": True}, "state": {}}},
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        instructions = capability._instructions(ctx)

    assert "dify-agent config note push --help" in instructions
    assert "dify-agent config prompt push --help" not in instructions


@pytest.mark.anyio
async def test_config_note_push_help_is_withheld_when_note_is_read_only():
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={"config": {"config": {"note": "Remember the token."}, "state": {}}},
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        instructions = capability._instructions(ctx)

    assert "dify-agent config note push --help" not in instructions


@pytest.mark.anyio
async def test_config_note_is_fenced_past_any_backtick_run_in_the_note():
    """A note cannot close its fence and escape into instruction position."""
    note = "first\n````\nsecond"
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={"config": {"config": {"note": note}, "state": {}}},
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        instructions = capability._instructions(ctx)

    assert f"`````\n{note}\n`````" in instructions


@pytest.mark.anyio
async def test_minimal_config_exposes_only_a_note_push_hint():
    """Minimal runs get one note hint without the full CLI reference."""
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={
                "config": {
                    "config": {"note": "Remember the token.", "note_writable": True, "expose_cli_help": False},
                    "state": {},
                }
            },
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        instructions = capability._instructions(ctx)

    assert config_module._NOTE_PUSH_HINT in instructions
    assert "dify-agent config note push" in instructions
    assert "from stdin" in instructions
    assert "<text>" not in instructions
    assert "<path>" not in instructions
    assert "Agent config CLI reference" not in instructions
    assert "dify-agent config note pull --help" not in instructions


@pytest.mark.anyio
async def test_minimal_config_withholds_the_note_push_hint_when_note_is_read_only():
    async with httpx.AsyncClient() as client:
        deps = Deps(
            layers={
                "config": {
                    "config": {"note": "Remember the token.", "expose_cli_help": False},
                    "state": {},
                }
            },
            services=Services(client, client),
            run_id="test",
        )
        deps.resources.shells["shell"] = ShellSession("shell", deps)
        ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
        capability = config_module.Capability("config")

        instructions = capability._instructions(ctx)

    assert config_module._NOTE_PUSH_HINT not in instructions
