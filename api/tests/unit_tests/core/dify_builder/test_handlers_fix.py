"""Tests for the run-fix + checklist handlers (Tasks 6-7).

Port of dify-enterprise/server/pkg/enterprise/biz/dify_builder/handlers_fix_test.go
— both the run-fix cases and the checklist-fix flow / ``fix_registry()``
cases (``## ---- checklist-fix flow ----``).
"""

from dataclasses import replace
from datetime import datetime
from typing import NoReturn, Unpack

import pytest
import pytest_mock

from core.dify_builder.contract import PreflightContextCard, PreflightIssue
from core.dify_builder.errors import DraftWouldNotStartError
from core.dify_builder.models import (
    Action,
    Actor,
    ApplyResult,
    ChecklistError,
    ConversationItem,
    Diagnosis,
    DifyBuilderContext,
    EntryMode,
    Graph,
    Inputs,
    MutationIntent,
    NodeOutput,
    Risk,
    Run,
    Session,
    StartSchema,
    Turn,
)
from core.dify_builder.state import PcState
from runtime_contracts.builder.execution import BuilderExecutionRefusal
from services.dify_builder.application.handlers_fix import (
    build_change_set,
    endpoint_variable_names,
    fix_registry,
    handle_apply,
    handle_await_decision,
    handle_propose,
    handle_verify,
    is_input_failure,
)
from services.dify_builder.application.runner import Env, Runner
from services.dify_builder.run_mapping import TRUNCATED_STREAM_ERROR
from tests.unit_tests.core.dify_builder.fakes import (
    FakeDifyPort,
    FixtureEnv,
    InMemoryRepository,
    SessionOverrides,
    StubAgent,
    saved_test_context,
    successful_verification,
)
from tests.unit_tests.services.dify_builder.presentation_helpers import english_text

# ---- shared fixtures / helpers -------------------------------------------


def _actor() -> Actor:
    return Actor(account_id="acc-1", tenant_id="tenant-1")


def _session(**overrides: Unpack[SessionOverrides]) -> Session:
    return replace(
        Session(
            app_id="app",
            tenant_id="t",
            owner_account_id="u",
            entry_mode=EntryMode.FIX,
            current_state=PcState.FIX_DIAGNOSE,
        ),
        **overrides,
    )


def _new_env() -> tuple[FixtureEnv, InMemoryRepository]:
    repo = InMemoryRepository()
    env = FixtureEnv(
        dify=FakeDifyPort(),
        agent=StubAgent(),
        repo=repo,
        now=lambda: datetime.min,
    )
    return env, repo


def _seed_diagnose_session(repo: InMemoryRepository) -> Session:
    s = _session()
    repo.create_session(s, DifyBuilderContext(failed_run_id="TR-1"), [ConversationItem(kind="run-context", seq=0)])
    repo.save_run(s.id, Run(id="TR-1", kind="original-failed", status="failed", immutable=True))
    return s


def _drive_to_await_verify(env: Env, repo: InMemoryRepository) -> tuple[Runner, Session]:
    s = _seed_diagnose_session(repo)
    runner = Runner(env, fix_registry())
    turn = Turn(action=Action(kind="request_fix", base_version=1), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_VERIFY
    return runner, out


def _drive_to_await_decision(env: Env, repo: InMemoryRepository) -> tuple[Runner, Session]:
    runner, s = _drive_to_await_verify(env, repo)
    turn = Turn(action=Action(kind="run_verify", base_version=s.version), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_TESTDATA
    turn = Turn(
        action=Action(kind="provide_testdata", payload={"mode": "mock"}, base_version=out.version), actor=_actor()
    )
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_DECISION
    return runner, out


# ---- apply ---------------------------------------------------------------


def test_apply_refuses_to_apply_an_empty_staged_repair() -> None:
    """ESQ1-291 in Fix: handle_propose routes straight to fix.apply whenever
    the risk is low, including when the agent found no safe fix at all.
    Applying nothing and then spending a verify run on it re-offers the
    identical failure forever."""
    env, repo = _new_env()
    s = _session(current_state=PcState.FIX_APPLY)
    fc = DifyBuilderContext(staged_repair=[])

    result = handle_apply(env, Turn(actor=_actor()), s, fc)

    assert result.next == PcState.FIX_AWAIT_DECISION
    assert [item.kind for item in result.items] == ["assistant_turn"]
    assert result.items[0].payload["reply_mode"] == "complete"
    assert "No fix is staged" in english_text(result.items[0].payload["reply_text"])
    assert not env.fake_dify.applied, "nothing staged -> the adapter must not be called"


def test_apply_surfaces_a_stale_intent_instead_of_failing_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """ESQ1-271: apply_repair re-validates against the draft as it is NOW.
    An uncaught ValueError here reaches the runner and kills the session."""

    env, _repo = _new_env()

    def _stale(*_args: object, **_kwargs: object) -> NoReturn:
        raise ValueError("path 'outputs.result': no key 'outputs' at outputs")

    monkeypatch.setattr(env.fake_dify, "apply_repair", _stale)
    s = _session(current_state=PcState.FIX_APPLY)
    fc = DifyBuilderContext(
        staged_repair=[MutationIntent(op="set_node_config", args={"node_id": "code", "path": "o.r", "value": 1})]
    )

    result = handle_apply(env, Turn(actor=_actor()), s, fc)

    assert result.next == PcState.FIX_AWAIT_DECISION
    assert not any(i.kind == "error" for i in result.items)
    assistant = next(i for i in result.items if i.kind == "assistant_turn")
    assert "Couldn't apply the fix" in english_text(assistant.payload["reply_text"])
    assert "no key 'outputs'" in english_text(assistant.payload["reply_text"])
    assert result.context is not None
    assert result.context.staged_repair == []


def test_apply_says_a_fix_that_would_not_start_is_not_a_stale_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fix the preflight rejected applied fine; it would leave a draft that
    fails at Graph.init. Same recovery as a stale intent, true reason."""

    env, _repo = _new_env()

    def _would_not_start(*_args: object, **_kwargs: object) -> NoReturn:
        raise DraftWouldNotStartError("the draft would not start: node 'code' (code): 1 validation error")

    monkeypatch.setattr(env.fake_dify, "apply_repair", _would_not_start)
    s = _session(current_state=PcState.FIX_APPLY)
    fc = DifyBuilderContext(
        staged_repair=[MutationIntent(op="set_node_config", args={"node_id": "code", "path": "o.r", "value": 1})]
    )

    result = handle_apply(env, Turn(actor=_actor()), s, fc)

    assert result.next == PcState.FIX_AWAIT_DECISION
    assistant = next(i for i in result.items if i.kind == "assistant_turn")
    assert "The workflow can't start" in english_text(assistant.payload["reply_text"])
    assert "the draft would not start: node 'code' (code): 1 validation error" in english_text(
        assistant.payload["reply_text"]
    )
    assert assistant.payload["execution"]["status"] == "error"
    assert result.context is not None
    assert result.context.staged_repair == []


# ---- await_approval ------------------------------------------------------


def test_await_approval_stray_action_no_auto_apply_approve_advances() -> None:
    env, repo = _new_env()
    assert isinstance(env.agent, StubAgent)
    env.agent.risk_level = "high"
    s = _seed_diagnose_session(repo)

    runner = Runner(env, fix_registry())
    turn = Turn(action=Action(kind="request_fix", base_version=1), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_APPROVAL

    # (a) a stray/unknown action must NOT auto-apply the high-risk repair.
    turn = Turn(action=Action(kind="undo", base_version=out.version), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_APPROVAL, (
        "an unknown/stray action must not auto-apply a high-risk repair"
    )

    # (b) an explicit approval advances past the gate.
    turn = Turn(action=Action(kind="approve_repair", base_version=out.version), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_VERIFY


# ---- verify ---------------------------------------------------------------


def test_run_validation_exposes_testdata_form_for_start_inputs() -> None:
    env, repo = _new_env()
    env.fake_dify.graph = {
        "nodes": [
            {
                "id": "start",
                "data": {
                    "type": "start",
                    "variables": [
                        {"variable": "topic", "label": "Topic", "type": "text-input"},
                        {"variable": "attachment", "label": "Attachment", "type": "file"},
                    ],
                },
            }
        ]
    }
    runner, s = _drive_to_await_verify(env, repo)

    out = runner.advance(
        s.id,
        Turn(action=Action(kind="run_verify", base_version=s.version), actor=_actor()),
    )

    assert out.current_state == PcState.FIX_AWAIT_TESTDATA
    items = repo.list_conversation(s.id)
    form = next(item for item in items if item.kind == "form")
    assert form.payload["variant"] == "testdata"
    assert [(field["key"], field["type"]) for field in form.payload["fields"]] == [
        ("topic", "text-input"),
        ("attachment", "file"),
    ]
    assistant = next(
        item
        for item in reversed(items)
        if item.kind == "assistant_turn" and item.payload["stage_id"] == "fix.await_verify"
    )
    assert assistant.payload["cards"] == ["form"]


def test_mock_validation_inputs_use_the_workflow_start_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    env, repo = _new_env()
    env.fake_dify.graph = {
        "nodes": [
            {
                "id": "start",
                "data": {
                    "type": "start",
                    "variables": [{"variable": "topic", "label": "Topic", "type": "text-input"}],
                },
            }
        ]
    }
    captured_schema = {}

    def generate_mock_inputs(
        schema: StartSchema, prior_failed: Inputs, *, business_context: str = ""
    ) -> dict[str, str]:
        _ = business_context
        _ = prior_failed
        captured_schema.update(schema)
        return {"topic": "mock topic"}

    monkeypatch.setattr(env.agent, "generate_mock_inputs", generate_mock_inputs)
    runner, s = _drive_to_await_verify(env, repo)
    out = runner.advance(
        s.id,
        Turn(action=Action(kind="run_verify", base_version=s.version), actor=_actor()),
    )

    out = runner.advance(
        s.id,
        Turn(
            action=Action(kind="provide_testdata", payload={"mode": "mock"}, base_version=out.version),
            actor=_actor(),
        ),
    )

    assert out.current_state == PcState.FIX_AWAIT_DECISION
    assert captured_schema == {"variables": [{"variable": "topic", "label": "Topic", "type": "text-input"}]}
    _, fc = repo.get_session(s.id)
    assert repo.get_test_input(fc.test_input_ref).inputs == {"topic": "mock topic"}


def test_verify_mints_new_immutable_run_original_untouched() -> None:
    env, repo = _new_env()
    _runner, s = _drive_to_await_decision(env, repo)

    _, fc = repo.get_session(s.id)
    assert fc.verify_run_id
    assert fc.verify_run_id != fc.failed_run_id, "verify must mint a NEW run id"

    orig = repo.get_run(fc.failed_run_id)
    assert orig.status == "failed", "original failed run is never mutated"
    verify = repo.get_run(fc.verify_run_id)
    assert verify.kind == "verify"
    assert verify.immutable


# ---- await_decision --------------------------------------------------------


def test_decision_undo_is_append_only() -> None:
    env, repo = _new_env()
    runner, s = _drive_to_await_decision(env, repo)
    items_before = len(repo.list_conversation(s.id))
    version_before = s.version

    turn = Turn(action=Action(kind="undo", base_version=s.version), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.SUCCESS

    # history is append-only: undo added exactly one commit (version +1) and
    # one conversation item, never removing prior history.
    assert out.version == version_before + 1
    assert len(repo.list_conversation(s.id)) == items_before + 1


# ---- checklist-fix flow ----------------------------------------------------


def _seed_checklist_session(repo: InMemoryRepository, errors: list[ChecklistError]) -> Session:
    s = _session(entry_mode=EntryMode.FIX_CHECKLIST, current_state=PcState.CHECKLIST_DIAGNOSE)
    issues = [
        PreflightIssue(
            node_id=error.node_id,
            node_type=error.node_type,
            title=error.title,
            messages=list(error.messages),
            unconnected=error.unconnected,
            plugin_missing=error.plugin_missing,
        )
        for error in errors
    ]
    repo.create_session(
        s,
        DifyBuilderContext(source="checklist", checklist_errors=errors),
        [
            PreflightContextCard(
                node_count=len({issue.node_id for issue in issues}),
                issue_count=len(issues),
                issues=issues,
            ).to_item(seq=0, at_version=0)
        ],
    )
    return s


def _drive_checklist_to_await_recheck(env: Env, repo: InMemoryRepository) -> tuple[Runner, Session]:
    errors = [ChecklistError(node_id="n1", node_type="llm", title="LLM", messages=["missing prompt"])]
    s = _seed_checklist_session(repo, errors)

    runner = Runner(env, fix_registry())
    turn = Turn(action=Action(kind="request_fix", base_version=1), actor=_actor())
    out = runner.advance(s.id, turn)
    # low-risk stub => auto-advance checklist.diagnose -> checklist.propose -> fix.apply -> checklist.await_recheck
    assert out.current_state == PcState.CHECKLIST_AWAIT_RECHECK
    return runner, out


def test_checklist_fix_recheck_passed_requires_native_run_before_publish() -> None:
    env, repo = _new_env()
    fake = env.fake_dify
    runner, s = _drive_checklist_to_await_recheck(env, repo)

    turn = Turn(action=Action(kind="recheck", payload={"passed": True}, base_version=s.version), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_DECISION

    turn = Turn(action=Action(kind="publish", base_version=out.version), actor=_actor())
    out = runner.advance(s.id, turn)
    assert out.current_state == PcState.FIX_AWAIT_DECISION
    assert not fake.published


def test_checklist_fix_recheck_failed_loops_back_to_diagnose() -> None:
    env, repo = _new_env()
    runner, s = _drive_checklist_to_await_recheck(env, repo)

    remaining = [{"node_id": "n2", "node_type": "llm", "title": "LLM", "messages": ["still broken"]}]
    turn = Turn(
        action=Action(kind="recheck", payload={"passed": False, "remaining": remaining}, base_version=s.version),
        actor=_actor(),
    )
    out = runner.advance(s.id, turn)
    # low-risk stub => auto-advances checklist.diagnose -> checklist.propose
    # -> fix.apply -> checklist.await_recheck again
    assert out.current_state == PcState.CHECKLIST_AWAIT_RECHECK

    _, fc = repo.get_session(s.id)
    assert len(fc.checklist_errors) == 1
    assert fc.checklist_errors[0].node_id == "n2"
    assert fc.checklist_errors[0].messages == ["still broken"]
    assert not any(item.kind == "notice" for item in repo.list_conversation(s.id))


# ---- endpoint_variable_names -------------------------------------------------


@pytest.mark.parametrize(
    ("http_nodes", "expected"),
    [
        ([{"url": "{{#s.h_url#}}"}], {"h_url"}),
        # A path or query template is ordinary data: mocking ``city`` must not be blocked.
        ([{"url": "https://wttr.in/{{#s.city#}}"}], set()),
        # A template inside the parsed host is the endpoint; one in the same url's path is not.
        (
            [{"url": "https://{{#s.host#}}/v1"}, {"url": "https://api.{{#s.env#}}.acme.com/v1/{{#s.topic#}}"}],
            {"host", "env"},
        ),
        # Only a credential-keyed header or param counts: a search query or a language stays mockable.
        (
            [
                {
                    "url": "https://api.acme.com/v1/search",
                    "headers": "Accept-Language: {{#s.lang#}}",
                    "params": "q: {{#s.query#}}",
                    "authorization": {"type": "no-auth", "config": None},
                }
            ],
            set(),
        ),
        # Another node's output is an ordinary wired value.
        ([{"url": "{{#llm1.text#}}"}], set()),
        (
            [
                {
                    "url": "{{#s.h_url#}}",
                    "headers": "Authorization: Bearer {{#s.h_api_key#}}\nX-Trace: {{#llm1.text#}}",
                    "params": "",
                    "authorization": {"type": "no-auth", "config": None},
                }
            ],
            {"h_url", "h_api_key"},
        ),
        (
            [
                {
                    "url": "https://api.acme.com/v1",
                    "headers": "",
                    "params": "api_key: {{#s.p_key#}}",
                    "authorization": {
                        "type": "api-key",
                        "config": {"type": "bearer", "api_key": "{{#s.auth_key#}}"},
                    },
                }
            ],
            {"p_key", "auth_key"},
        ),
    ],
    ids=[
        "whole-url",
        "url-path",
        "inside-host",
        "ordinary-header-and-param",
        "non-start-node",
        "credential-header",
        "credential-param-and-authorization",
    ],
)
def test_endpoint_variable_names_finds_only_endpoints_and_credentials(
    http_nodes: list[Graph], expected: set[str]
) -> None:
    graph: Graph = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "variables": []}},
            {"id": "llm1", "data": {"type": "llm"}},
            *({"id": f"h{i}", "data": {"type": "http-request", **data}} for i, data in enumerate(http_nodes)),
        ],
        "edges": [],
    }
    assert endpoint_variable_names(graph) == expected


# ---- is_input_failure / testdata_form_fields -------------------------------


def test_is_input_failure_matches_input_signals() -> None:
    fail = Run(
        per_node=[
            NodeOutput(
                node_id="node2", status="failed", error="File variable not found for selector: ['start', 'document']"
            )
        ]
    )
    assert is_input_failure(fail) is True
    cfg = Run(per_node=[NodeOutput(node_id="llm", status="failed", error="model provider error: 500")])
    assert is_input_failure(cfg) is False
    assert is_input_failure(Run(per_node=[])) is False


def test_is_input_failure_does_not_misclassify_a_config_required_field_error() -> None:
    # I1 (final review, Important): "required" alone is too broad -- it also
    # fires on config/runtime faults that have nothing to do with test inputs,
    # misrouting them to the testdata gate where the diagnosed auto-repair is
    # never offered. Only genuinely input/file-shaped signals should match.

    cfg = Run(
        per_node=[NodeOutput(node_id="n1", status="failed", error="Node config invalid: field 'timeout' is required")]
    )
    assert is_input_failure(cfg) is False


def test_testdata_form_fields_copies_start_input_constraints() -> None:
    from services.dify_builder.application.handlers_fix import testdata_form_fields

    schema = {
        "variables": [
            {
                "variable": "format",
                "label": "Format",
                "type": "select",
                "options": ["PDF", "Markdown"],
                "required": True,
                "default": "PDF",
                "max_length": 20,
                "placeholder": "Choose a format",
                "hint": "Used for the final report",
                "unit": "characters",
                "json_schema": {"type": "string", "enum": ["PDF", "Markdown"]},
            },
            {
                "variable": "documents",
                "type": "file-list",
                "max_length": 4,
                "allowed_file_types": ["document", "custom"],
                "allowed_file_extensions": [".pdf", ".md"],
                "allowed_file_upload_methods": ["local_file", "remote_url"],
            },
            {
                "variable": "legacy_file",
                "type": "file",
                "number_limits": 2,
                "allowed_upload_methods": ["remote_url"],
                "json_schema": '{"type":"string"}',
            },
        ]
    }

    fields = testdata_form_fields(schema)

    assert fields[0].options == ["PDF", "Markdown"]
    assert fields[0].required is True
    assert fields[0].default == "PDF"
    assert fields[0].max_length == 20
    assert fields[0].placeholder == "Choose a format"
    assert fields[0].hint == "Used for the final report"
    assert fields[0].unit == "characters"
    assert fields[0].json_schema == {"type": "string", "enum": ["PDF", "Markdown"]}
    assert fields[1].allowed_file_types == ["document", "custom"]
    assert fields[1].allowed_file_extensions == [".pdf", ".md"]
    assert fields[1].allowed_file_upload_methods == ["local_file", "remote_url"]
    assert fields[1].max_length == 4
    assert fields[1].number_limits == 4
    assert fields[2].number_limits == 2
    assert fields[2].allowed_file_upload_methods == ["remote_url"]
    assert fields[2].json_schema == '{"type":"string"}'


def test_testdata_form_fields_drops_malformed_constraints() -> None:
    from services.dify_builder.application.handlers_fix import testdata_form_fields

    fields = testdata_form_fields(
        {
            "variables": [
                {
                    "variable": "document",
                    "type": "file",
                    "options": ["valid", {"not": "a string"}],
                    "required": "yes",
                    "default": ["not", "primitive"],
                    "max_length": True,
                    "number_limits": 0,
                    "allowed_file_types": ["document", 1],
                    "allowed_file_extensions": "pdf",
                    "allowed_file_upload_methods": {"method": "local_file"},
                    "placeholder": 1,
                    "hint": [],
                    "unit": False,
                    "json_schema": ["not", "schema"],
                }
            ]
        }
    )

    assert len(fields) == 1
    field = fields[0]
    assert field.options == ["valid"]
    assert field.required is False
    assert field.default is None
    assert field.max_length is None
    assert field.number_limits is None
    assert field.allowed_file_types == ["document"]
    assert field.allowed_file_extensions == []
    assert field.allowed_file_upload_methods == []
    assert field.placeholder is None
    assert field.hint is None
    assert field.unit is None
    assert field.json_schema is None


def test_build_change_set_survives_non_string_changed_nodes() -> None:
    """ESQ1-271: an int node id used to crash the whole session on join()."""

    # ApplyResult is @dataclass(kw_only=True) with every field defaulted
    # (models.py:213) -- pass only what the assertion needs.
    result = ApplyResult(new_hash="h")
    vars(result)["changed_nodes"] = [1, "n2"]
    changes, scope, change_set = build_change_set(result, default_scope="configuration", fallback_diff="repair")
    assert changes == ["1", "n2"]
    assert change_set.diff == "1; n2"
    assert scope == "configuration"


def test_verify_keeps_the_ports_run_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fix's ``Run(...)`` literal had no ``error=`` at all, so a launch failure
    was persisted with an empty error and diagnose saw nothing."""
    launch_error = "node 'node4' (http-request): body.data.0.type Field required [invalid_param]"
    env, _ = _new_env()
    monkeypatch.setattr(
        env.fake_dify,
        "run_draft",
        lambda *_a, **_k: Run(
            kind="verify", immutable=True, dify_run_id="", status="failed", per_node=[], error=launch_error
        ),
    )
    s = _session(current_state=PcState.FIX_VERIFY)

    res = handle_verify(env, Turn(actor=_actor()), s, saved_test_context(env.repo, s.id))

    assert res.next == PcState.FIX_AWAIT_DECISION
    assert res.run is not None
    assert res.run.status == "failed"
    assert res.run.error == launch_error


def test_verify_survives_a_run_draft_that_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Build and Edit already degrade a raising ``run_draft`` to a failed Run;
    Fix's ``handle_verify`` had no try/except and killed the advance."""
    env, _ = _new_env()
    monkeypatch.setattr(
        env.fake_dify, "run_draft", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("kaboom-provider"))
    )
    s = _session(current_state=PcState.FIX_VERIFY)

    res = handle_verify(env, Turn(actor=_actor()), s, saved_test_context(env.repo, s.id))

    assert res.next == PcState.FIX_AWAIT_DECISION
    assert res.run is not None
    assert res.run.status == "failed"
    assert res.run.error == "kaboom-provider"
    assert res.run.culprit_node_id == ""


def test_verify_marks_a_succeeded_run_that_reached_no_end_as_no_output(monkeypatch: pytest.MonkeyPatch) -> None:
    env, _ = _new_env()
    env.fake_dify.graph = {
        "nodes": [
            {"id": "node1", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "node2",
                "data": {"type": "if-else", "title": "Check", "cases": [{"case_id": "true", "conditions": []}]},
            },
            {"id": "node6", "data": {"type": "end", "title": "End", "outputs": []}},
        ],
        "edges": [
            {"source": "node1", "target": "node2"},
            {"source": "node2", "target": "node6", "sourceHandle": "else"},
        ],
    }
    monkeypatch.setattr(
        env.fake_dify,
        "run_draft",
        lambda *_a, **_k: Run(
            kind="verify",
            immutable=True,
            dify_run_id="run-f",
            verification=successful_verification(env.fake_dify, no_output=True),
            status="succeeded",
            per_node=[NodeOutput(node_id="node1", status="succeeded"), NodeOutput(node_id="node2", status="succeeded")],
        ),
    )
    s = _session(current_state=PcState.FIX_VERIFY)

    res = handle_verify(env, Turn(actor=_actor()), s, saved_test_context(env.repo, s.id))

    assert res.next == PcState.FIX_AWAIT_DECISION
    assert res.run is not None
    assert res.run.culprit_node_id == "node2"
    test_result = next(i for i in res.items if i.kind == "test_result")
    assert test_result.payload["status"] == "failed"
    assert "produced no terminal output" in english_text(test_result.payload["failure_reason"])
    assert "produced no terminal output" in english_text(
        next(i for i in res.items if i.kind == "assistant_turn").payload["reply_text"]
    )


def test_re_fix_after_unknown_requires_new_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-fix clears the input reference; another verification requires new inputs."""

    env, _ = _new_env()
    monkeypatch.setattr(
        env.fake_dify,
        "run_draft",
        lambda *_a, **_k: Run(
            kind="verify", immutable=True, status="running", per_node=[], error=TRUNCATED_STREAM_ERROR
        ),
    )
    s = _session(current_state=PcState.FIX_VERIFY)

    first = handle_verify(env, Turn(actor=_actor()), s, saved_test_context(env.repo, s.id))
    assert first.context is not None
    second = handle_verify(env, Turn(actor=_actor()), s, first.context)
    assert second.next == PcState.FIX_AWAIT_DECISION
    assert second.context is not None
    assert second.context.unknown_outcome_count == 0

    turn = Turn(action=Action(kind="re_fix", base_version=s.version), actor=_actor())
    assert second.context is not None
    re_fixed = handle_await_decision(env, turn, s, second.context)
    assert re_fixed.context is not None
    assert re_fixed.context.unknown_outcome_count == 0

    assert re_fixed.context is not None
    third = handle_verify(env, Turn(actor=_actor()), s, re_fixed.context)
    assert third.next == PcState.FIX_AWAIT_TESTDATA  # re_fix cleared inputs; new input is required.


_UNFED_AGGREGATOR_REASON = (
    "No safe automatic fix found — the repair would have applied cleanly and then not worked:\n"
    "the new branch node7 -> node5 would run and produce nothing: node5 is a variable-aggregator "
    'and none of its selectors is rooted at node7. Append ["node7", "output"] to node5\'s variables.'
)


def test_a_repair_the_guards_condemned_reaches_the_gate_with_its_reason(
    monkeypatch: pytest.MonkeyPatch,
    mocker: pytest_mock.MockerFixture,
) -> None:
    """Parity with Edit's refusal. ``propose_repair`` already refused to stage a
    batch the semantic guards condemned -- but it surfaced BLIND: the reason
    lived on ``fc.risk`` and was shown to nobody, so the human at the gate saw
    "No automatic fix found" with nothing to act on. The guards' text is
    engine-grounded and names the aggregator, the node and the selector, which
    is precisely what makes a manual fix possible."""
    env, _ = _new_env()
    s = _session()
    fc = DifyBuilderContext(diagnosis=Diagnosis(culprit_node_id="output", root_cause="Missing input"))
    written: list[object] = []
    mocker.patch.object(env.fake_dify, "apply_repair", side_effect=lambda *a, **k: written.append((a, k)))

    def propose_repair(
        diagnosis: Diagnosis, graph: Graph, *, reply_language: str | None = None
    ) -> tuple[list[MutationIntent], Risk]:
        del reply_language
        _ = diagnosis, graph
        return ([], Risk(level="high", reason=_UNFED_AGGREGATOR_REASON, has_external_side_effect=False))

    monkeypatch.setattr(env.agent, "propose_repair", propose_repair)

    result = handle_propose(env, Turn(actor=_actor()), s, fc)

    assert written == []  # nothing was written -- this step never writes, and nothing is staged for the one that does
    assert result.context is not None
    assert result.context.staged_repair == []
    assert result.next == PcState.FIX_AWAIT_APPROVAL
    turns = [i for i in result.items if i.kind == "assistant_turn"]
    assert _UNFED_AGGREGATOR_REASON in english_text(turns[-1].payload["reply_text"])
    assert "node5" in english_text(turns[-1].payload["reply_text"])
    assert turns[-1].payload["cards"] == []


def test_missing_test_input_ref_requests_test_data_without_launch(
    mocker: pytest_mock.MockerFixture,
) -> None:
    env, repo = _new_env()
    s = Session(
        app_id="app",
        tenant_id="tenant",
        owner_account_id="actor",
        entry_mode=EntryMode.FIX,
        current_state=PcState.FIX_VERIFY,
    )
    calls = []
    mocker.patch.object(env.fake_dify, "run_draft", side_effect=lambda *args, **_kwargs: calls.append(args))
    result = handle_verify(env, Turn(actor=_actor()), s, DifyBuilderContext())
    assert result.next == PcState.FIX_AWAIT_TESTDATA
    assert not calls


@pytest.mark.parametrize(
    "invalid",
    [
        "none",
        "running",
        "unknown",
        "cancelled",
        "succeeded",
        "mutable",
        "foreign-session",
        "foreign-task",
        "no-native",
        "policy-refusal",
        "stale-execution",
        "stale-graph",
        "unbound",
        "wrong-native",
        "unsealed",
        "simulated",
        "wrong-kind",
        "failed-unknown-proof",
        "blocked-native",
    ],
)
def test_re_fix_selects_only_current_owned_known_native_failure(invalid: str) -> None:
    """Re-fix changes diagnostic provenance, never launches or rewrites the original Run."""

    env, repo = _new_env()
    session = _session(id="session", current_state=PcState.FIX_AWAIT_DECISION)
    original = Run(id="original", kind="original-failed", status="failed", immutable=True)
    repo.save_run(session.id, original)
    latest = Run(
        id="verify",
        kind="verify",
        status="failed",
        dify_run_id="native-verify",
        immutable=True,
        origin_task_id="task",
        inputs_ref="verified-input",
        verification=successful_verification(env.fake_dify),
    )
    assert latest.verification is not None
    assert latest.verification.execution_evidence is not None
    latest.verification.execution_evidence = latest.verification.execution_evidence.model_copy(
        update={
            "safety_outcome": "native_failed",
            "native_run_id": "native-verify",
        }
    )
    if invalid == "wrong-native":
        latest.verification.execution_evidence = latest.verification.execution_evidence.model_copy(
            update={"native_run_id": "other-native"}
        )
    elif invalid == "unsealed":
        latest.verification.execution_evidence = latest.verification.execution_evidence.model_copy(
            update={"sealed": False}
        )
    elif invalid == "simulated":
        latest.verification.execution_evidence = latest.verification.execution_evidence.model_copy(
            update={"simulated_node_ids": ["parser"]}
        )
    elif invalid == "blocked-native":
        latest.verification.execution_evidence = latest.verification.execution_evidence.model_copy(
            update={"blocked_node_ids": ["parser"]}
        )
    elif invalid == "failed-unknown-proof":
        latest.verification.execution_evidence = latest.verification.execution_evidence.model_copy(
            update={"safety_outcome": "execution_evidence_unknown"}
        )
    elif invalid == "wrong-kind":
        latest.kind = "original-failed"
    elif invalid in {"running", "cancelled", "succeeded"}:
        latest.status = invalid
    elif invalid == "unknown":
        latest.status, latest.error = "running", TRUNCATED_STREAM_ERROR
    elif invalid == "mutable":
        latest.immutable = False
    elif invalid == "foreign-task":
        latest.origin_task_id = "another-task"
    elif invalid == "no-native":
        latest.dify_run_id = ""
    elif invalid == "policy-refusal":
        latest.execution_refusal = BuilderExecutionRefusal(reason_code="execution_permission_denied")
    elif invalid == "stale-execution":
        latest.verification.execution_revision = "old"
    elif invalid == "stale-graph":
        latest.verification.executed_graph_revision = "old"
    elif invalid == "unbound":
        latest.verification = None
    repo.save_run("another-session" if invalid == "foreign-session" else session.id, latest)
    context = DifyBuilderContext(failed_run_id="original", verify_run_id="verify", logical_task_id="task")
    before = repo.get_run("original")
    result = handle_await_decision(env, Turn(action=Action(kind="re_fix"), actor=_actor()), session, context)
    assert result.next == PcState.FIX_DIAGNOSE
    assert result.context is not None
    assert result.context.failed_run_id == ("verify" if invalid == "none" else "original")
    assert result.context.retained_test_input_ref == ("verified-input" if invalid == "none" else "")
    assert result.context.test_input_ref == ""
    assert result.run is None
    assert repo.get_run("original") == before
