from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from inspect import unwrap as _generator_api_unwrap
from typing import NoReturn
from unittest.mock import MagicMock

import pytest
from flask import Flask, Response, request
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.app import generator as generator_module
from controllers.console.app.error import ProviderNotInitializeError
from controllers.console.app.generator import (
    InstructionGeneratePayload,
    InstructionTemplatePayload,
    RuleCodeGeneratePayload,
    RuleGeneratePayload,
    RuleStructuredOutputPayload,
    WorkflowGeneratePayload,
    WorkflowGeneratePlanEventResponse,
    WorkflowGenerateResponse,
    WorkflowGenerateResultEventResponse,
    WorkflowGraph,
    WorkflowInstructionSuggestionsPayload,
)
from core.app.app_config.entities import ModelConfig
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.llm_generator.llm_generator import WorkflowInstructionSuggestionsCall
from core.model_manager import ModelInstance
from core.workflow.generator.types import (
    GraphDict,
    GraphNodeDict,
    WorkflowGenerateResultDict,
    WorkflowGenerationModeRequest,
    WorkflowGraphMode,
)
from graphon.model_runtime.entities.llm_entities import LLMMode
from graphon.model_runtime.errors.invoke import InvokeError
from machinery.context import RequestContext
from models.dataset import Dataset
from models.model import App, AppMode
from models.workflow import Workflow
from tests.helpers.unit.model_factories import make_dataset, make_workflow


def _persist_app(session: Session, *, tenant_id: str = "t1") -> App:
    app_model = App(
        id="app-1",
        tenant_id=tenant_id,
        name="Workflow App",
        description="",
        mode=AppMode.WORKFLOW,
        enable_site=False,
        enable_api=False,
        max_active_requests=None,
    )
    session.add(app_model)
    session.commit()
    return app_model


def _generator_api_model_config() -> ModelConfig:
    return ModelConfig(provider="openai", name="gpt-4o", mode=LLMMode.CHAT)


def _workflow(graph_dict: dict[str, object]) -> Workflow:
    return make_workflow(workflow_id="workflow-1", tenant_id="t1", graph=graph_dict)


class _StubWorkflowService:
    """Stand-in for WorkflowService that records the arguments it receives."""

    app_model: App | None = None
    session: Session | None = None

    def __init__(self, workflow: Workflow | None) -> None:
        self._workflow = workflow

    def get_draft_workflow(self, app_model: App, *, session: Session) -> Workflow | None:
        self.app_model = app_model
        self.session = session
        return self._workflow


def _install_workflow_service(monkeypatch: pytest.MonkeyPatch, workflow: Workflow | None) -> _StubWorkflowService:
    service = _StubWorkflowService(workflow)
    monkeypatch.setattr(generator_module, "WorkflowService", lambda: service)
    return service


def test_rule_generate_success(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.RuleGenerateApi()
    method = _generator_api_unwrap(api.post)

    rule_config = {
        "prompt": "You are a helpful assistant.",
        "variables": ["topic"],
        "opening_statement": "Hi",
        "error": "",
    }
    monkeypatch.setattr(generator_module.LLMGenerator, "generate_rule_config", lambda **_kwargs: rule_config)

    with app.test_request_context(
        "/console/api/rule-generate",
        method="POST",
        json={"instruction": "do it", "model_config": _generator_api_model_config().model_dump(mode="json")},
    ):
        response = method(api, RuleGeneratePayload.model_validate(request.get_json()), "t1")

    assert response == rule_config


@pytest.mark.parametrize("sqlite_session", [(App,)], indirect=True)
def test_instruction_generate_app_not_found(app: Flask, sqlite_session: Session) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)
    _persist_app(sqlite_session, tenant_id="other-tenant")

    with app.test_request_context(
        "/console/api/instruction-generate",
        method="POST",
        json={
            "flow_id": "app-1",
            "node_id": "node-1",
            "instruction": "do",
            "model_config": _generator_api_model_config().model_dump(mode="json"),
        },
    ):
        response, status = method(
            api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1"
        )

    assert status == 400
    assert response["error"] == "app app-1 not found"
    assert sqlite_session.get(App, "app-1") is not None


@pytest.mark.parametrize("sqlite_session", [(App,)], indirect=True)
def test_instruction_generate_workflow_not_found(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)

    _persist_app(sqlite_session)
    _install_workflow_service(monkeypatch, workflow=None)

    with app.test_request_context(
        "/console/api/instruction-generate",
        method="POST",
        json={
            "flow_id": "app-1",
            "node_id": "node-1",
            "instruction": "do",
            "model_config": _generator_api_model_config().model_dump(mode="json"),
        },
    ):
        response, status = method(
            api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1"
        )

    assert status == 400
    assert response["error"] == "workflow app-1 not found"


@pytest.mark.parametrize("sqlite_session", [(App,)], indirect=True)
def test_instruction_generate_node_missing(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)

    _persist_app(sqlite_session)

    workflow = _workflow({"nodes": []})
    _install_workflow_service(monkeypatch, workflow=workflow)

    with app.test_request_context(
        "/console/api/instruction-generate",
        method="POST",
        json={
            "flow_id": "app-1",
            "node_id": "node-1",
            "instruction": "do",
            "model_config": _generator_api_model_config().model_dump(mode="json"),
        },
    ):
        response, status = method(
            api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1"
        )

    assert status == 400
    assert response["error"] == "node node-1 not found"


@pytest.mark.parametrize("sqlite_session", [(App,)], indirect=True)
def test_instruction_generate_code_node(app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)

    app_model = _persist_app(sqlite_session)

    workflow = _workflow(
        {
            "nodes": [
                {"id": "node-1", "data": {"type": "code"}},
            ]
        }
    )
    workflow_service = _install_workflow_service(monkeypatch, workflow=workflow)
    monkeypatch.setattr(generator_module.LLMGenerator, "generate_code", lambda **_kwargs: {"code": "x"})

    with app.test_request_context(
        "/console/api/instruction-generate",
        method="POST",
        json={
            "flow_id": "app-1",
            "node_id": "node-1",
            "instruction": "do",
            "model_config": _generator_api_model_config().model_dump(mode="json"),
        },
    ):
        response = method(api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1")

    assert response == {"code": "x"}
    assert workflow_service.app_model is app_model
    assert workflow_service.session is sqlite_session


@dataclass
class _LegacyModifyCall:
    tenant_id: str
    flow_id: str
    current: str
    instruction: str
    model_config: ModelConfig
    ideal_output: str | None
    session: Session


@pytest.mark.parametrize("sqlite_session", [(App,)], indirect=True)
def test_instruction_generate_legacy_modify(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)
    captured: _LegacyModifyCall | None = None

    def _capture(
        tenant_id: str,
        flow_id: str,
        current: str,
        instruction: str,
        model_config: ModelConfig,
        ideal_output: str | None,
        session: Session,
    ) -> dict[str, str]:
        nonlocal captured
        captured = _LegacyModifyCall(
            tenant_id=tenant_id,
            flow_id=flow_id,
            current=current,
            instruction=instruction,
            model_config=model_config,
            ideal_output=ideal_output,
            session=session,
        )
        return {"instruction": "ok"}

    monkeypatch.setattr(generator_module.LLMGenerator, "instruction_modify_legacy", _capture)

    with app.test_request_context(
        "/console/api/instruction-generate",
        method="POST",
        json={
            "flow_id": "app-1",
            "node_id": "",
            "current": "old",
            "instruction": "do",
            "model_config": _generator_api_model_config().model_dump(mode="json"),
        },
    ):
        response = method(api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1")

    assert response == {"instruction": "ok"}
    assert captured is not None
    assert captured.session is sqlite_session


@pytest.mark.parametrize("sqlite_session", [(App,)], indirect=True)
def test_instruction_generate_incompatible_params(app: Flask, sqlite_session: Session) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)
    with app.test_request_context(
        "/console/api/instruction-generate",
        method="POST",
        json={
            "flow_id": "app-1",
            "node_id": "",
            "current": "",
            "instruction": "do",
            "model_config": _generator_api_model_config().model_dump(mode="json"),
        },
    ):
        response, status = method(
            api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1"
        )

    assert status == 400
    assert response["error"] == "incompatible parameters"


def test_instruction_template_prompt(app: Flask) -> None:
    api = generator_module.InstructionGenerationTemplateApi()
    method = _generator_api_unwrap(api.post)

    with app.test_request_context(
        "/console/api/instruction-generate/template",
        method="POST",
        json={"type": "prompt"},
    ):
        response = method(api, InstructionTemplatePayload.model_validate(request.get_json()))

    assert "data" in response


def test_instruction_template_invalid_type(app: Flask) -> None:
    api = generator_module.InstructionGenerationTemplateApi()
    method = _generator_api_unwrap(api.post)

    with app.test_request_context(
        "/console/api/instruction-generate/template",
        method="POST",
        json={"type": "unknown"},
    ):
        with pytest.raises(ValueError, match="Invalid type: unknown"):
            method(api, InstructionTemplatePayload.model_validate(request.get_json()))


# ─ /workflow-generate ─────────────────────────────────────────────────────────


def _workflow_generate_payload(
    *,
    instruction: str = "Summarize a URL",
    current_graph: WorkflowGraph | None = None,
) -> WorkflowGeneratePayload:
    return WorkflowGeneratePayload(
        mode="workflow",
        instruction=instruction,
        ideal_output="A 3-sentence summary.",
        model_config=_generator_api_model_config(),
        current_graph=current_graph,
    )


def _workflow_graph(*, node_id: str | None = None) -> GraphDict:
    nodes: list[GraphNodeDict] = []
    if node_id:
        nodes.append(
            {
                "id": node_id,
                "type": "custom",
                "position": {"x": 0, "y": 0},
                "data": {"type": "start", "title": "Start"},
            }
        )
    return {"nodes": nodes, "edges": [], "viewport": {"x": 0, "y": 0, "zoom": 0.7}}


def _empty_graph() -> GraphDict:
    return {"nodes": [], "edges": [], "viewport": {"x": 0, "y": 0, "zoom": 0.7}}


def _empty_workflow_result() -> WorkflowGenerateResultDict:
    return {
        "graph": _empty_graph(),
        "message": "",
        "app_name": "",
        "icon": "",
        "error": "",
        "errors": [],
    }


def _stub_workflow_service(
    monkeypatch: pytest.MonkeyPatch,
    returns: WorkflowGenerateResultDict | None = None,
    raises: Exception | None = None,
) -> None:
    def _call(
        *,
        tenant_id: str,
        mode: WorkflowGenerationModeRequest,
        instruction: str,
        model_config: ModelConfig,
        ideal_output: str = "",
        current_graph: dict[str, object] | None = None,
        ready_tool_keys: frozenset[tuple[str, str]] | None = None,
        reply_language: str | None = None,
        model_instance_override: ModelInstance | None = None,
    ) -> WorkflowGenerateResultDict:
        if raises is not None:
            raise raises
        return returns or _empty_workflow_result()

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph", _call)


def test_workflow_generate_returns_service_result(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    graph = _workflow_graph(node_id="node-1")
    graph["nodes"][0]["parentId"] = "container-1"
    service_result: WorkflowGenerateResultDict = {
        "graph": graph,
        "message": "Summarize",
        "app_name": "",
        "icon": "",
        "error": "",
        "errors": [],
    }
    _stub_workflow_service(monkeypatch, returns=service_result)

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload().model_dump(mode="json", by_alias=True, exclude_none=True),
    ):
        response = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert response == WorkflowGenerateResponse(
        graph=WorkflowGraph.model_validate(graph),
        message="Summarize",
        app_name="",
        icon="",
        error="",
        errors=[],
        mode=None,
    ).model_dump(mode="json")
    assert response["graph"]["nodes"][0]["parentId"] == "container-1"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ProviderTokenNotInitError("missing token"), ProviderNotInitializeError),
        (QuotaExceededError(), generator_module.ProviderQuotaExceededError),
        (ModelCurrentlyNotSupportError("not supported"), generator_module.ProviderModelCurrentlyNotSupportError),
        (InvokeError("LLM unreachable"), generator_module.CompletionRequestError),
    ],
)
def test_workflow_generate_maps_provider_errors(
    app: Flask, monkeypatch: pytest.MonkeyPatch, error: Exception, expected: type[Exception]
) -> None:
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    _stub_workflow_service(monkeypatch, raises=error)

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload().model_dump(mode="json", by_alias=True, exclude_none=True),
    ):
        with pytest.raises(expected):
            method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")


@dataclass
class _WorkflowGenerateCall:
    tenant_id: str
    mode: WorkflowGenerationModeRequest
    instruction: str
    model_config: ModelConfig
    ideal_output: str
    current_graph: dict[str, object] | None
    ready_tool_keys: frozenset[tuple[str, str]] | None
    reply_language: str | None
    model_instance_override: ModelInstance | None


def test_workflow_generate_forwards_current_graph_for_refine(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """cmd+k `/refine`: the optional current_graph field reaches the service."""
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    captured: _WorkflowGenerateCall | None = None

    def _capture(
        *,
        tenant_id: str,
        mode: WorkflowGenerationModeRequest,
        instruction: str,
        model_config: ModelConfig,
        ideal_output: str = "",
        current_graph: dict[str, object] | None = None,
        ready_tool_keys: frozenset[tuple[str, str]] | None = None,
        reply_language: str | None = None,
        model_instance_override: ModelInstance | None = None,
    ) -> WorkflowGenerateResultDict:
        nonlocal captured
        captured = _WorkflowGenerateCall(
            tenant_id=tenant_id,
            mode=mode,
            instruction=instruction,
            model_config=model_config,
            ideal_output=ideal_output,
            current_graph=current_graph,
            ready_tool_keys=ready_tool_keys,
            reply_language=reply_language,
            model_instance_override=model_instance_override,
        )
        return _empty_workflow_result()

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph", _capture)

    graph = _workflow_graph(node_id="node1")
    payload = _workflow_generate_payload(current_graph=WorkflowGraph.model_validate(graph))
    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=payload.model_dump(mode="json", by_alias=True, exclude_none=True),
    ):
        method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert captured is not None
    assert captured.current_graph == graph


# ─ /workflow-generate/suggestions ─────────────────────────────────────────────


def test_generate_instruction_suggestions_dedupes_and_caps(sqlite_session: Session) -> None:
    """Whitespace / surrounding quotes are stripped, case-insensitive dupes dropped, capped to count."""
    from core.llm_generator import llm_generator as llm_gen_module

    instance = MagicMock()
    instance.invoke_llm.return_value.message.get_text_content.return_value = (
        '["  Summarize a URL  ", "summarize a URL", "\'Translate text\'", "Draft an email", "Extra idea"]'
    )
    result = llm_gen_module.LLMGenerator.generate_workflow_instruction_suggestions(
        tenant_id="t1", session=sqlite_session, mode=WorkflowGraphMode.ADVANCED_CHAT, count=3, model_instance=instance
    )

    assert result == ["Summarize a URL", "Translate text", "Draft an email"]


def test_workflow_instruction_suggestions_route_returns_list(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """The injected SQLite Session reads committed tenant context.

    Preconditions: sqlite_session and sqlite_session_factory use the same SQLite
    database. Postconditions: the generator receives the exact Session, reads the
    persisted tenant context through it, and the committed row is visible to an
    independent Session.
    """
    dataset = make_dataset(dataset_id="suggestion-context", tenant_id="t1", name="Persisted KB")
    sqlite_session.add(dataset)
    sqlite_session.commit()

    api = generator_module.WorkflowInstructionSuggestionsApi()
    method = _generator_api_unwrap(api.post)

    captured: WorkflowInstructionSuggestionsCall | None = None
    captured_context: str | None = None

    def _suggest(
        *,
        tenant_id: str,
        session: Session,
        mode: WorkflowGraphMode,
        language: str | None,
        count: int,
    ) -> list[str]:
        nonlocal captured, captured_context
        captured = {
            "tenant_id": tenant_id,
            "session": session,
            "mode": mode,
            "language": language,
            "count": count,
        }
        captured_context = generator_module.LLMGenerator._build_suggestion_context(tenant_id, session=session)
        return ["Summarize a URL", "Translate text"]

    monkeypatch.setattr(generator_module.LLMGenerator, "generate_workflow_instruction_suggestions", _suggest)

    with app.test_request_context(
        "/console/api/workflow-generate/suggestions",
        method="POST",
        json={"mode": "workflow", "language": "French", "count": 3},
    ):
        payload = WorkflowInstructionSuggestionsPayload.model_validate(request.get_json())
        assert payload.mode is WorkflowGraphMode.WORKFLOW
        assert payload.model_dump(mode="json")["mode"] == "workflow"
        response = method(api, payload, sqlite_session, "t1")

    assert response == {"suggestions": ["Summarize a URL", "Translate text"]}
    assert captured is not None
    assert captured["session"] is sqlite_session
    assert captured["mode"] is WorkflowGraphMode.WORKFLOW
    assert captured["language"] == "French"
    assert captured["count"] == 3
    assert captured_context is not None
    assert "Persisted KB" in captured_context

    with sqlite_session_factory() as verification_session:
        persisted_dataset = verification_session.get(Dataset, "suggestion-context")
    assert persisted_dataset is not None
    assert persisted_dataset.name == "Persisted KB"


# ─ /workflow-generate/stream ──────────────────────────────────────────────────


def _read_sse_frames(response: Response) -> list[dict[str, object]]:
    """Decode an SSE Response body into its parsed ``data:`` JSON frames."""
    body = response.get_data(as_text=True)
    frames: list[dict[str, object]] = []
    for chunk in body.strip().split("\n\n"):
        chunk = chunk.strip()
        if chunk.startswith("data: "):
            frames.append(json.loads(chunk[len("data: ") :]))
    return frames


def _fragment_request_context() -> RequestContext:
    return RequestContext(request_id="req", trace_id=None, account_id="account", active_workspace_id="tenant")


@pytest.mark.parametrize(
    ("cause", "expected"),
    [
        (ProviderTokenNotInitError("missing"), ProviderNotInitializeError),
        (QuotaExceededError(), generator_module.ProviderQuotaExceededError),
        (InvokeError("unavailable"), generator_module.CompletionRequestError),
    ],
)
# spec: workflow-point-and-talk/reject-invalid-edits
def test_fragment_provider_errors_precede_stream(
    monkeypatch: pytest.MonkeyPatch, cause: Exception, expected: type[Exception]
) -> None:
    def unavailable(tenant_id: str, *, is_chatflow: bool) -> None:
        assert tenant_id == "tenant"
        assert not is_chatflow
        raise cause

    monkeypatch.setattr(generator_module, "fragment_model", unavailable)
    api = generator_module.WorkflowFragmentApi()
    payload = generator_module.FragmentPayload.model_validate(
        {"instruction": "move here", "nodes": [], "links": [], "origin": {"x": 0, "y": 0}}
    )
    with pytest.raises(expected):
        _generator_api_unwrap(api.post)(
            api, payload, _fragment_request_context(), App(tenant_id="tenant", mode=AppMode.WORKFLOW)
        )


# spec: workflow-point-and-talk/disable-point-and-talk-for-a-deployment
def test_fragment_stream_rejects_when_point_and_talk_disabled(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    from werkzeug.exceptions import NotFound

    from tests.helpers.unit.config_override import apply_config_overrides

    apply_config_overrides(monkeypatch, WORKFLOW_POINT_AND_TALK_ENABLED=False)
    called = False

    def fail_model(*_args: object, **_kwargs: object) -> None:
        nonlocal called
        called = True
        raise AssertionError("fragment_model must not run when Point and Talk is disabled")

    monkeypatch.setattr(generator_module, "fragment_model", fail_model)
    api = generator_module.WorkflowFragmentApi()
    with app.test_request_context("/apps/00000000-0000-0000-0000-000000000001/workflow-fragment", method="POST"):
        with pytest.raises(NotFound):
            api.post(app_model=App(tenant_id="tenant", mode=AppMode.WORKFLOW))
    assert not called


@pytest.mark.parametrize(
    "failure",
    [
        None,
        ValueError("private input"),
        InvokeError("model unavailable"),
        generator_module.FragmentError("invalid edit"),
        generator_module.RejectedOperationError("invalid field"),
    ],
)
# spec: workflow-point-and-talk/stream-edits-before-completion
def test_fragment_stream_only_commits_completed_edits(
    app: Flask, monkeypatch: pytest.MonkeyPatch, failure: ValueError | None
) -> None:
    @dataclass
    class Model:
        provider: str = "plugin"
        model_name: str = "demo"

    def stream(
        instance: Model,
        tenant_id: str,
        instruction: str,
        canvas: str,
        *,
        is_chatflow: bool,
        previous_turns: list[dict[str, str]],
        apply_error: str,
        reasoning_effort: str,
        draft: generator_module.DraftGraph | None,
        knowledge_base_search: object,
    ) -> Iterator[tuple[generator_module.ResolvedFragmentPlan, bool] | generator_module.FragmentProgress]:
        assert callable(knowledge_base_search)
        assert instance.provider == "plugin"
        assert tenant_id == "tenant"
        assert instruction == "move here"
        assert is_chatflow
        assert "instruction" not in json.loads(canvas)
        assert "previous_turns" not in json.loads(canvas)
        assert "apply_error" not in json.loads(canvas)
        assert "reasoning_effort" not in json.loads(canvas)
        assert "draft" not in json.loads(canvas)
        assert "CANARY_HTTP_AUTH" not in canvas
        assert draft is not None
        assert draft.nodes[0].data["answer"] == "private input"
        assert draft.nodes[1].data["authorization"]["config"]["api_key"] == "CANARY_HTTP_AUTH"
        assert reasoning_effort == "low"
        assert apply_error == "Unknown move target"
        assert previous_turns == [{"instruction": "move Search", "clarification": "Where?"}]
        plan = generator_module.ResolvedFragmentPlan.model_validate({"operations": [{"kind": "move", "id": "a"}]})
        yield generator_module.FragmentProgress(updates=2, tokens_per_second=None)
        yield plan, False
        if failure:
            raise failure
        yield plan, True

    monkeypatch.setattr(generator_module, "fragment_model", lambda *_args, **_kwargs: Model())
    monkeypatch.setattr(generator_module, "generate_fragment", stream)
    api = generator_module.WorkflowFragmentApi()
    payload = generator_module.FragmentPayload.model_validate(
        {
            "instruction": "move here",
            "draft": {
                "nodes": [
                    {"id": "a", "data": {"type": "answer", "answer": "private input"}},
                    {
                        "id": "http",
                        "data": {
                            "type": "http-request",
                            "authorization": {
                                "type": "api-key",
                                "config": {"type": "bearer", "api_key": "CANARY_HTTP_AUTH"},
                            },
                        },
                    },
                ],
                "links": [],
            },
            "nodes": [],
            "links": [],
            "origin": {"x": 0, "y": 0},
            "previous_turns": [{"instruction": "move Search", "clarification": "Where?"}],
            "apply_error": "Unknown move target",
        }
    )
    with app.test_request_context("/", method="POST"):
        response = _generator_api_unwrap(api.post)(
            api, payload, _fragment_request_context(), App(tenant_id="tenant", mode=AppMode.ADVANCED_CHAT)
        )
        frames = _read_sse_frames(response)
    assert [frame["event"] for frame in frames] == ["generation_progress", "plan", "error" if failure else "result"]
    if failure:
        assert frames[-1]["repairable"] == isinstance(failure, generator_module.RejectedOperationError)
    assert "private input" not in str(frames)


def test_workflow_generate_stream_emits_plan_then_result(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 2c: the stream endpoint writes one SSE frame per service event."""
    api = generator_module.WorkflowGenerateStreamApi()
    method = _generator_api_unwrap(api.post)

    def _stream(
        *,
        tenant_id: str,
        mode: WorkflowGenerationModeRequest,
        instruction: str,
        model_config: ModelConfig,
        ideal_output: str = "",
        current_graph: dict[str, object] | None = None,
        reply_language: str | None = None,
    ) -> Iterator[tuple[str, dict[str, object]]]:
        plan_event = WorkflowGeneratePlanEventResponse(
            title="Summarizer",
            mode=WorkflowGraphMode.WORKFLOW,
            nodes=[],
        )
        result_event = WorkflowGenerateResultEventResponse(
            graph=WorkflowGraph.model_validate(_workflow_graph()),
            error="",
            mode="workflow",
        )
        yield (plan_event.event, plan_event.model_dump(mode="json", exclude={"event"}))
        yield (result_event.event, result_event.model_dump(mode="json", exclude={"event"}))

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph_stream", _stream)

    with app.test_request_context(
        "/console/api/workflow-generate/stream",
        method="POST",
        json=_workflow_generate_payload().model_dump(mode="json", by_alias=True, exclude_none=True),
    ):
        response = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")
        assert response.mimetype == "text/event-stream"
        frames = _read_sse_frames(response)

    assert [f["event"] for f in frames] == ["plan", "result"]
    assert frames[0]["title"] == "Summarizer"
    assert frames[1]["mode"] == "workflow"


def test_workflow_generate_stream_provider_error_emits_result_event(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 2c: a provider-init error becomes a single MODEL_ERROR result frame, not a non-SSE error."""
    api = generator_module.WorkflowGenerateStreamApi()
    method = _generator_api_unwrap(api.post)

    def _stream(
        *,
        tenant_id: str,
        mode: WorkflowGenerationModeRequest,
        instruction: str,
        model_config: ModelConfig,
        ideal_output: str = "",
        current_graph: dict[str, object] | None = None,
        reply_language: str | None = None,
    ) -> Iterator[tuple[str, dict[str, object]]]:
        raise ProviderTokenNotInitError("missing token")
        yield  # pragma: no cover - marks this a generator

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph_stream", _stream)

    with app.test_request_context(
        "/console/api/workflow-generate/stream",
        method="POST",
        json=_workflow_generate_payload().model_dump(mode="json", by_alias=True, exclude_none=True),
    ):
        response = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")
        frames = _read_sse_frames(response)

    assert len(frames) == 1
    assert frames[0]["event"] == "result"
    result = generator_module.WorkflowGenerateStreamEventResponse.model_validate(frames[0]).root
    assert isinstance(result, generator_module.WorkflowGenerateResultEventResponse)
    assert result.event == "result"
    assert [error.code for error in result.errors] == ["MODEL_ERROR"]
    assert result.graph.nodes == []


def test_workflow_generate_stream_rejects_empty_instruction(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 2c: empty instructions get a normal 400 JSON BEFORE the stream opens."""
    api = generator_module.WorkflowGenerateStreamApi()
    method = _generator_api_unwrap(api.post)

    payload = _workflow_generate_payload(instruction="   ")
    with app.test_request_context(
        "/console/api/workflow-generate/stream",
        method="POST",
        json=payload.model_dump(mode="json", by_alias=True, exclude_none=True),
    ):
        response, status = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert status == 400
    assert response["errors"][0]["code"] == "EMPTY_INSTRUCTION"


def _generator_api_missing_model_config() -> ModelConfig:
    return ModelConfig(provider="test_provider", name="test_model", mode=LLMMode.CHAT)


def test_rule_generate_exceptions(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.RuleGenerateApi()
    method = _generator_api_unwrap(api.post)

    exceptions_to_test = [
        (ProviderTokenNotInitError("token error"), generator_module.ProviderNotInitializeError),
        (QuotaExceededError("quota error"), generator_module.ProviderQuotaExceededError),
        (ModelCurrentlyNotSupportError("model error"), generator_module.ProviderModelCurrentlyNotSupportError),
        (InvokeError("invoke error"), generator_module.CompletionRequestError),
    ]

    for err_to_raise, expected_exception in exceptions_to_test:

        def _raise(
            tenant_id: str,
            args: RuleGeneratePayload,
            *,
            app_id: str | None = None,
            _err: Exception = err_to_raise,
        ) -> NoReturn:
            raise _err

        monkeypatch.setattr(generator_module.LLMGenerator, "generate_rule_config", _raise)

        with app.test_request_context(
            "/console/api/rule-generate",
            method="POST",
            json={
                "instruction": "do it",
                "model_config": _generator_api_missing_model_config().model_dump(mode="json"),
            },
        ):
            with pytest.raises(expected_exception):
                method(api, RuleGeneratePayload.model_validate(request.get_json()), "t1")


def test_rule_code_generate_exceptions(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.RuleCodeGenerateApi()
    method = _generator_api_unwrap(api.post)

    exceptions_to_test = [
        (ProviderTokenNotInitError("token error"), generator_module.ProviderNotInitializeError),
        (QuotaExceededError("quota error"), generator_module.ProviderQuotaExceededError),
        (ModelCurrentlyNotSupportError("model error"), generator_module.ProviderModelCurrentlyNotSupportError),
        (InvokeError("invoke error"), generator_module.CompletionRequestError),
    ]

    for err_to_raise, expected_exception in exceptions_to_test:

        def _raise(
            tenant_id: str,
            args: RuleCodeGeneratePayload,
            *,
            app_id: str | None = None,
            _err: Exception = err_to_raise,
        ) -> NoReturn:
            raise _err

        monkeypatch.setattr(generator_module.LLMGenerator, "generate_code", _raise)

        with app.test_request_context(
            "/console/api/rule-code-generate",
            method="POST",
            json={
                "instruction": "do it",
                "model_config": _generator_api_missing_model_config().model_dump(mode="json"),
            },
        ):
            with pytest.raises(expected_exception):
                method(api, RuleCodeGeneratePayload.model_validate(request.get_json()), "t1")


def test_structured_output_generate_exceptions(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.RuleStructuredOutputGenerateApi()
    method = _generator_api_unwrap(api.post)

    exceptions_to_test = [
        (ProviderTokenNotInitError("token error"), generator_module.ProviderNotInitializeError),
        (QuotaExceededError("quota error"), generator_module.ProviderQuotaExceededError),
        (ModelCurrentlyNotSupportError("model error"), generator_module.ProviderModelCurrentlyNotSupportError),
        (InvokeError("invoke error"), generator_module.CompletionRequestError),
    ]

    for err_to_raise, expected_exception in exceptions_to_test:

        def _raise(
            tenant_id: str,
            args: RuleStructuredOutputPayload,
            *,
            app_id: str | None = None,
            _err: Exception = err_to_raise,
        ) -> NoReturn:
            raise _err

        monkeypatch.setattr(generator_module.LLMGenerator, "generate_structured_output", _raise)

        with app.test_request_context(
            "/console/api/structured-output-generate",
            method="POST",
            json={
                "instruction": "do it",
                "model_config": _generator_api_missing_model_config().model_dump(mode="json"),
            },
        ):
            with pytest.raises(expected_exception):
                method(api, RuleStructuredOutputPayload.model_validate(request.get_json()), "t1")


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
def test_instruction_generate_exceptions(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)

    exceptions_to_test = [
        (ProviderTokenNotInitError("token error"), generator_module.ProviderNotInitializeError),
        (QuotaExceededError("quota error"), generator_module.ProviderQuotaExceededError),
        (ModelCurrentlyNotSupportError("model error"), generator_module.ProviderModelCurrentlyNotSupportError),
        (InvokeError("invoke error"), generator_module.CompletionRequestError),
    ]

    for err_to_raise, expected_exception in exceptions_to_test:

        def _raise(
            tenant_id: str,
            flow_id: str,
            current: str,
            instruction: str,
            model_config: ModelConfig,
            ideal_output: str | None,
            session: Session,
            *,
            _err: Exception = err_to_raise,
        ) -> NoReturn:
            raise _err

        monkeypatch.setattr(generator_module.LLMGenerator, "instruction_modify_legacy", _raise)

        with app.test_request_context(
            "/console/api/instruction-generate",
            method="POST",
            json={
                "flow_id": "app-1",
                "node_id": "",
                "current": "old",
                "instruction": "do it",
                "model_config": _generator_api_missing_model_config().model_dump(mode="json"),
            },
        ):
            with pytest.raises(expected_exception):
                method(api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1")
