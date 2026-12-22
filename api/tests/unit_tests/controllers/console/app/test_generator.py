from __future__ import annotations

import json
from collections.abc import Iterator
from inspect import unwrap as _generator_api_unwrap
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
    WorkflowInstructionImprovePayload,
    WorkflowInstructionSuggestionsPayload,
)
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.llm_generator.llm_generator import WorkflowInstructionSuggestionsCall
from core.workflow.generator.types import WorkflowGraphMode
from graphon.model_runtime.errors.invoke import InvokeError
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


def _generator_api_model_config_payload() -> dict[str, object]:
    return {
        "provider": "openai",
        "name": "gpt-4o",
        "mode": "chat",
        "completion_params": dict[str, object](),
    }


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
        json={"instruction": "do it", "model_config": _generator_api_model_config_payload()},
    ):
        response = method(api, RuleGeneratePayload.model_validate(request.get_json()), "t1")

    assert response == rule_config


def test_rule_code_generate_maps_token_error(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.RuleCodeGenerateApi()
    method = _generator_api_unwrap(api.post)

    def _raise(*_args: object, **_kwargs: object) -> None:
        raise ProviderTokenNotInitError("missing token")

    monkeypatch.setattr(generator_module.LLMGenerator, "generate_code", _raise)

    with app.test_request_context(
        "/console/api/rule-code-generate",
        method="POST",
        json={"instruction": "do it", "model_config": _generator_api_model_config_payload()},
    ):
        with pytest.raises(ProviderNotInitializeError):
            method(api, RuleCodeGeneratePayload.model_validate(request.get_json()), "t1")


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
            "model_config": _generator_api_model_config_payload(),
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
            "model_config": _generator_api_model_config_payload(),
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
            "model_config": _generator_api_model_config_payload(),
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
            "model_config": _generator_api_model_config_payload(),
        },
    ):
        response = method(api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1")

    assert response == {"code": "x"}
    assert workflow_service.app_model is app_model
    assert workflow_service.session is sqlite_session


@pytest.mark.parametrize("sqlite_session", [(App,)], indirect=True)
def test_instruction_generate_legacy_modify(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    api = generator_module.InstructionGenerateApi()
    method = _generator_api_unwrap(api.post)
    captured: dict[str, object] = {}

    def _capture(**kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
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
            "model_config": _generator_api_model_config_payload(),
        },
    ):
        response = method(api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1")

    assert response == {"instruction": "ok"}
    assert captured["session"] is sqlite_session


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
            "model_config": _generator_api_model_config_payload(),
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


def _workflow_generate_payload() -> dict[str, object]:
    return {
        "mode": "workflow",
        "instruction": "Summarize a URL",
        "ideal_output": "A 3-sentence summary.",
        "model_config": _generator_api_model_config_payload(),
    }


def _workflow_graph(*, node_id: str | None = None) -> dict[str, object]:
    nodes = []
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


def _empty_graph() -> dict[str, object]:
    return {"nodes": list[object](), "edges": list[object](), "viewport": {"x": 0, "y": 0, "zoom": 0.7}}


def _stub_workflow_service(
    monkeypatch: pytest.MonkeyPatch, returns: dict[str, object] | None = None, raises: Exception | None = None
) -> None:
    def _call(**_kwargs: object) -> dict[str, object]:
        if raises is not None:
            raise raises
        return returns or {
            "graph": _empty_graph(),
            "message": "",
            "error": "",
        }

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph", _call)


def test_workflow_generate_returns_service_result(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    graph = _workflow_graph(node_id="node-1")
    nodes = graph["nodes"]
    assert isinstance(nodes, list)
    first_node = nodes[0]
    assert isinstance(first_node, dict)
    first_node["parentId"] = "container-1"
    expected: dict[str, object] = {
        "graph": graph,
        "message": "Summarize",
        "app_name": "",
        "icon": "",
        "error": "",
        "errors": list[object](),
        "mode": None,
    }
    _stub_workflow_service(monkeypatch, returns=expected)

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload(),
    ):
        response = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert response == expected


def test_workflow_generate_response_schema_is_concrete() -> None:
    schema = generator_module.WorkflowGenerateResponse.model_json_schema()

    assert schema["properties"]["graph"]["$ref"].endswith("/$defs/WorkflowGraph")
    error_items = schema["properties"]["errors"]["items"]
    assert error_items["$ref"].endswith("/$defs/WorkflowGenerateErrorResponse")
    assert set(schema["$defs"]["WorkflowGenerateErrorCode"]["enum"]) == {
        code.value for code in generator_module.WorkflowGenerateErrorCode
    }


def test_workflow_generate_maps_provider_token_error(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """ProviderTokenNotInitError → ProviderNotInitializeError so the frontend
    can render the same "provider missing" UX as /rule-generate."""
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    _stub_workflow_service(monkeypatch, raises=ProviderTokenNotInitError("missing token"))

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload(),
    ):
        with pytest.raises(ProviderNotInitializeError):
            method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")


def test_workflow_generate_maps_quota_error(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    from controllers.console.app.error import ProviderQuotaExceededError
    from core.errors.error import QuotaExceededError

    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    _stub_workflow_service(monkeypatch, raises=QuotaExceededError())

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload(),
    ):
        with pytest.raises(ProviderQuotaExceededError):
            method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")


def test_workflow_generate_maps_model_not_support_error(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    from controllers.console.app.error import ProviderModelCurrentlyNotSupportError
    from core.errors.error import ModelCurrentlyNotSupportError

    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    _stub_workflow_service(monkeypatch, raises=ModelCurrentlyNotSupportError("not supported"))

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload(),
    ):
        with pytest.raises(ProviderModelCurrentlyNotSupportError):
            method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")


def test_workflow_generate_maps_invoke_error(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    from controllers.console.app.error import CompletionRequestError
    from graphon.model_runtime.errors.invoke import InvokeError

    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    _stub_workflow_service(monkeypatch, raises=InvokeError("LLM unreachable"))

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload(),
    ):
        with pytest.raises(CompletionRequestError):
            method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")


def test_workflow_generate_accepts_advanced_chat_mode(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """The payload enum accepts advanced-chat as well as workflow."""
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    captured: dict[str, object] = {}

    def _capture(**kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "graph": _empty_graph(),
            "message": "",
            "error": "",
        }

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph", _capture)

    payload = _workflow_generate_payload()
    payload["mode"] = "advanced-chat"
    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=payload,
    ):
        method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert captured["mode"] == "advanced-chat"
    assert captured["instruction"] == "Summarize a URL"
    assert captured["ideal_output"] == "A 3-sentence summary."


def test_workflow_generate_forwards_current_graph_for_refine(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """cmd+k `/refine`: the optional current_graph field reaches the service."""
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    captured: dict[str, object] = {}

    def _capture(**kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "graph": _empty_graph(),
            "message": "",
            "error": "",
        }

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph", _capture)

    graph = _workflow_graph(node_id="node1")
    payload = _workflow_generate_payload()
    payload["current_graph"] = graph
    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=payload,
    ):
        method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert captured["current_graph"] == graph


def test_workflow_generate_current_graph_defaults_to_none(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Omitting current_graph (the `/create` path) forwards None to the service."""
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    captured: dict[str, object] = {}

    def _capture(**kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "graph": _empty_graph(),
            "message": "",
            "error": "",
        }

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph", _capture)

    with app.test_request_context(
        "/console/api/workflow-generate",
        method="POST",
        json=_workflow_generate_payload(),
    ):
        method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert captured["current_graph"] is None


def test_workflow_generate_accepts_auto_mode(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 3: the payload Literal must accept ``auto``; the controller forwards
    it unchanged (the service resolves it) and returns the resolved ``mode``."""
    api = generator_module.WorkflowGenerateApi()
    method = _generator_api_unwrap(api.post)

    captured: dict[str, object] = {}

    def _capture(**kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "graph": _empty_graph(),
            "message": "",
            "error": "",
            "mode": "advanced-chat",
        }

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph", _capture)

    payload = _workflow_generate_payload()
    payload["mode"] = "auto"
    with app.test_request_context("/console/api/workflow-generate", method="POST", json=payload):
        response = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert captured["mode"] == "auto"
    assert response["mode"] == "advanced-chat"


# ─ /workflow-generate/suggestions ─────────────────────────────────────────────


def test_generate_instruction_suggestions_parses_and_cleans(sqlite_session: Session) -> None:
    """Task 1c (i): an injected model returning a JSON array is parsed + cleaned."""
    from core.llm_generator import llm_generator as llm_gen_module

    instance = MagicMock()
    instance.invoke_llm.return_value.message.get_text_content.return_value = '["Summarize a URL", "Translate text"]'
    result = llm_gen_module.LLMGenerator.generate_workflow_instruction_suggestions(
        tenant_id="t1", session=sqlite_session, mode=WorkflowGraphMode.WORKFLOW, count=4, model_instance=instance
    )

    assert result == ["Summarize a URL", "Translate text"]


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


def test_generate_instruction_suggestions_no_default_model_returns_empty(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    """Task 1c (ii): a missing default model degrades to an empty list, never raising."""
    from core.llm_generator import llm_generator as llm_gen_module

    _instance, manager = _improvement_model(monkeypatch, "")

    def unavailable(**_kwargs: object) -> None:
        raise ProviderTokenNotInitError("no default model")

    monkeypatch.setattr(manager, "get_default_model_instance", unavailable)

    result = llm_gen_module.LLMGenerator.generate_workflow_instruction_suggestions(
        tenant_id="t1", session=sqlite_session, mode=WorkflowGraphMode.WORKFLOW
    )

    assert result == []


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


def test_workflow_instruction_suggestions_route_empty_is_valid_200(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    """An empty list is a valid soft-fail response with an injected Session."""
    api = generator_module.WorkflowInstructionSuggestionsApi()
    method = _generator_api_unwrap(api.post)

    monkeypatch.setattr(
        generator_module.LLMGenerator,
        "generate_workflow_instruction_suggestions",
        lambda **_kwargs: [],
    )

    with app.test_request_context(
        "/console/api/workflow-generate/suggestions",
        method="POST",
        json={"mode": "advanced-chat"},
    ):
        payload = WorkflowInstructionSuggestionsPayload.model_validate(request.get_json())
        assert payload.mode is WorkflowGraphMode.ADVANCED_CHAT
        assert payload.model_dump(mode="json")["mode"] == "advanced-chat"
        response = method(api, payload, sqlite_session, "t1")

    assert response == {"suggestions": []}


# ─ /workflow-generate/improve ────────────────────────────────────


_SHORT_INSTRUCTION = "Build a finance expense workflow"
_EXPANDED_INSTRUCTION = (
    "Build a finance expense workflow. The submitter uploads a receipt and enters the amount and "
    "category. Check each claim against the expense policy, approve anything within limits, and "
    "route the rest to the manager for review. Return the decision and the reason."
)


def _improvement_model(monkeypatch: pytest.MonkeyPatch, reply: str) -> tuple[object, object]:
    from core.llm_generator import llm_generator as llm_gen_module
    from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
    from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
    from tests.helpers.unit.core.model_fixtures import make_model_instance

    manager = llm_gen_module.ModelManager.for_tenant(tenant_id="t1")
    instance = make_model_instance(provider="openai", model="gpt-4o")
    response = LLMResult(
        model="gpt-4o", prompt_messages=[], message=AssistantPromptMessage(content=reply), usage=LLMUsage.empty_usage()
    )
    monkeypatch.setattr(instance, "invoke_llm", lambda **_kwargs: response)
    monkeypatch.setattr(manager, "get_default_model_instance", lambda **_kwargs: instance)
    monkeypatch.setattr(llm_gen_module.ModelManager, "for_tenant", lambda **_kwargs: manager)
    return instance, manager


def test_improve_instruction_expands_a_short_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default model's rewrite is returned once it clears the echo/shrink checks."""
    from core.llm_generator import llm_generator as llm_gen_module

    _improvement_model(monkeypatch, _EXPANDED_INSTRUCTION)

    result = llm_gen_module.LLMGenerator.improve_workflow_instruction(
        tenant_id="t1", instruction=_SHORT_INSTRUCTION, mode=WorkflowGraphMode.WORKFLOW
    )

    assert result == _EXPANDED_INSTRUCTION


def test_improve_instruction_strips_fences_and_quotes(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fenced or quoted rewrite is unwrapped -- the field holds plain text."""
    from core.llm_generator import llm_generator as llm_gen_module

    _improvement_model(monkeypatch, f'```text\n"{_EXPANDED_INSTRUCTION}"\n```')

    result = llm_gen_module.LLMGenerator.improve_workflow_instruction(
        tenant_id="t1", instruction=_SHORT_INSTRUCTION, mode=WorkflowGraphMode.WORKFLOW
    )

    assert result == _EXPANDED_INSTRUCTION


@pytest.mark.parametrize(
    "reply",
    [
        _SHORT_INSTRUCTION,  # a verbatim echo
        "Build a finance flow",  # shorter than the input
        "   ",  # nothing usable
    ],
)
def test_improve_instruction_reports_no_change_when_it_did_not_improve(
    reply: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An echo, a shrink, or blank output all mean "no improvement" -- never a raise."""
    from core.llm_generator import llm_generator as llm_gen_module

    _improvement_model(monkeypatch, reply)

    result = llm_gen_module.LLMGenerator.improve_workflow_instruction(
        tenant_id="t1", instruction=_SHORT_INSTRUCTION, mode=WorkflowGraphMode.WORKFLOW
    )

    assert result == ""


def test_improve_instruction_no_default_model_returns_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing default model degrades to "no improvement", never raising."""
    from core.llm_generator import llm_generator as llm_gen_module

    _instance, manager = _improvement_model(monkeypatch, "")

    def unavailable(**_kwargs: object) -> None:
        raise ProviderTokenNotInitError("no default model")

    monkeypatch.setattr(manager, "get_default_model_instance", unavailable)

    result = llm_gen_module.LLMGenerator.improve_workflow_instruction(
        tenant_id="t1", instruction=_SHORT_INSTRUCTION, mode=WorkflowGraphMode.WORKFLOW
    )

    assert result == ""


def test_improve_instruction_llm_error_returns_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """An LLM failure is swallowed: the caller keeps the user's own text."""
    from core.llm_generator import llm_generator as llm_gen_module

    instance, _manager = _improvement_model(monkeypatch, "")

    def failed(**_kwargs: object) -> None:
        raise RuntimeError("upstream exploded")

    monkeypatch.setattr(instance, "invoke_llm", failed)

    result = llm_gen_module.LLMGenerator.improve_workflow_instruction(
        tenant_id="t1", instruction=_SHORT_INSTRUCTION, mode=WorkflowGraphMode.WORKFLOW
    )

    assert result == ""


def test_improve_instruction_route_returns_rewrite(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """The route reports the rewrite with ``changed: true`` and forwards mode/language."""
    api = generator_module.WorkflowInstructionImproveApi()
    method = _generator_api_unwrap(api.post)

    captured: dict[str, object] = {}

    def _improve(**kwargs: object) -> str:
        captured.update(kwargs)
        return _EXPANDED_INSTRUCTION

    monkeypatch.setattr(generator_module.LLMGenerator, "improve_workflow_instruction", _improve)

    with app.test_request_context(
        "/console/api/workflow-generate/improve",
        method="POST",
        json={"instruction": f"  {_SHORT_INSTRUCTION}  ", "mode": "advanced-chat", "language": "French"},
    ):
        response = method(api, WorkflowInstructionImprovePayload.model_validate(request.get_json()), "t1")

    assert response == {"instruction": _EXPANDED_INSTRUCTION, "changed": True}
    assert captured["instruction"] == _SHORT_INSTRUCTION  # trimmed before the model sees it
    assert captured["mode"] == "advanced-chat"
    assert captured["language"] == "French"
    assert captured["tenant_id"] == "t1"


def test_improve_instruction_route_soft_fail_keeps_the_users_text(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """A soft failure is a 200 carrying the caller's own instruction back."""
    api = generator_module.WorkflowInstructionImproveApi()
    method = _generator_api_unwrap(api.post)

    monkeypatch.setattr(generator_module.LLMGenerator, "improve_workflow_instruction", lambda **_kwargs: "")

    with app.test_request_context(
        "/console/api/workflow-generate/improve",
        method="POST",
        json={"instruction": _SHORT_INSTRUCTION},
    ):
        response = method(api, WorkflowInstructionImprovePayload.model_validate(request.get_json()), "t1")

    assert response == {"instruction": _SHORT_INSTRUCTION, "changed": False}


@pytest.mark.parametrize(
    ("instruction", "code"),
    [("   ", "EMPTY_INSTRUCTION"), ("x" * 10_001, "INSTRUCTION_TOO_LONG")],
)
def test_improve_instruction_route_rejects_bad_input_without_calling_the_model(
    instruction: str, code: str, app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The boundary guard rejects before spending an LLM round-trip."""
    api = generator_module.WorkflowInstructionImproveApi()
    method = _generator_api_unwrap(api.post)

    def _must_not_run(**_kwargs: object) -> None:
        raise AssertionError("the model must not be invoked for a rejected instruction")

    monkeypatch.setattr(generator_module.LLMGenerator, "improve_workflow_instruction", _must_not_run)

    with app.test_request_context(
        "/console/api/workflow-generate/improve",
        method="POST",
        json={"instruction": instruction},
    ):
        response = method(api, WorkflowInstructionImprovePayload.model_validate(request.get_json()), "t1")

    assert isinstance(response, tuple)
    assert len(response) == 2
    body, status = response
    assert isinstance(body, dict)
    assert isinstance(status, int)
    assert status == 400
    errors = body["errors"]
    assert isinstance(errors, list)
    first_error = errors[0]
    assert isinstance(first_error, dict)
    assert first_error["code"] == code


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


def test_workflow_generate_stream_emits_plan_then_result(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 2c: the stream endpoint writes one SSE frame per service event."""
    api = generator_module.WorkflowGenerateStreamApi()
    method = _generator_api_unwrap(api.post)

    def _stream(**_kwargs: object) -> Iterator[tuple[str, dict[str, object]]]:
        yield ("plan", {"title": "Summarizer", "mode": "workflow", "nodes": list[object]()})
        yield ("result", {"graph": _workflow_graph(), "error": "", "mode": "workflow"})

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph_stream", _stream)

    with app.test_request_context(
        "/console/api/workflow-generate/stream",
        method="POST",
        json=_workflow_generate_payload(),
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

    def _stream(**_kwargs: object) -> Iterator[tuple[str, dict[str, object]]]:
        raise ProviderTokenNotInitError("missing token")
        yield  # pragma: no cover - marks this a generator

    monkeypatch.setattr(generator_module.WorkflowGeneratorService, "generate_workflow_graph_stream", _stream)

    with app.test_request_context(
        "/console/api/workflow-generate/stream",
        method="POST",
        json=_workflow_generate_payload(),
    ):
        response = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")
        frames = _read_sse_frames(response)

    assert len(frames) == 1
    result = generator_module.WorkflowGenerateStreamEventResponse.model_validate(frames[0]).root
    assert isinstance(result, generator_module.WorkflowGenerateResultEventResponse)
    assert result.event == "result"
    assert [error.code for error in result.errors] == ["MODEL_ERROR"]
    assert result.graph.nodes == []


def test_workflow_generate_stream_rejects_empty_instruction(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 2c: empty instructions get a normal 400 JSON BEFORE the stream opens."""
    api = generator_module.WorkflowGenerateStreamApi()
    method = _generator_api_unwrap(api.post)

    payload = _workflow_generate_payload()
    payload["instruction"] = "   "
    with app.test_request_context("/console/api/workflow-generate/stream", method="POST", json=payload):
        response, status = method(api, WorkflowGeneratePayload.model_validate(request.get_json()), "t1")

    assert status == 400
    assert response["errors"][0]["code"] == "EMPTY_INSTRUCTION"


def _generator_api_missing_model_config_payload() -> dict[str, object]:
    return {
        "provider": "test_provider",
        "name": "test_model",
        "mode": "chat",
        "completion_params": dict[str, object](),
    }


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

        def _raise(*_args: object, _err: Exception = err_to_raise, **_kwargs: object) -> None:
            raise _err

        monkeypatch.setattr(generator_module.LLMGenerator, "generate_rule_config", _raise)

        with app.test_request_context(
            "/console/api/rule-generate",
            method="POST",
            json={"instruction": "do it", "model_config": _generator_api_missing_model_config_payload()},
        ):
            with pytest.raises(expected_exception):
                method(api, RuleGeneratePayload.model_validate(request.get_json()), "t1")


def test_rule_code_generate_exceptions(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    api = generator_module.RuleCodeGenerateApi()
    method = _generator_api_unwrap(api.post)

    exceptions_to_test = [
        (QuotaExceededError("quota error"), generator_module.ProviderQuotaExceededError),
        (ModelCurrentlyNotSupportError("model error"), generator_module.ProviderModelCurrentlyNotSupportError),
        (InvokeError("invoke error"), generator_module.CompletionRequestError),
    ]

    for err_to_raise, expected_exception in exceptions_to_test:

        def _raise(*_args: object, _err: Exception = err_to_raise, **_kwargs: object) -> None:
            raise _err

        monkeypatch.setattr(generator_module.LLMGenerator, "generate_code", _raise)

        with app.test_request_context(
            "/console/api/rule-code-generate",
            method="POST",
            json={"instruction": "do it", "model_config": _generator_api_missing_model_config_payload()},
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

        def _raise(*_args: object, _err: Exception = err_to_raise, **_kwargs: object) -> None:
            raise _err

        monkeypatch.setattr(generator_module.LLMGenerator, "generate_structured_output", _raise)

        with app.test_request_context(
            "/console/api/structured-output-generate",
            method="POST",
            json={"instruction": "do it", "model_config": _generator_api_missing_model_config_payload()},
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

        def _raise(*_args: object, _err: Exception = err_to_raise, **_kwargs: object) -> None:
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
                "model_config": _generator_api_missing_model_config_payload(),
            },
        ):
            with pytest.raises(expected_exception):
                method(api, InstructionGeneratePayload.model_validate(request.get_json()), sqlite_session, "t1")
