"""Persisted resume-envelope compatibility remains independent of engine layers."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.app.layers.pause_state_persist_layer import (
    WorkflowResumptionContext,
    _AdvancedChatAppGenerateEntityWrapper,
    _WorkflowGenerateEntityWrapper,
)
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import NodeState
from graphon.runtime import RuntimeState, VariablePool
from models.model import AppMode
from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE


def _build_workflow_generate_entity_for_roundtrip() -> WorkflowResumptionContext:
    """Create a WorkflowAppGenerateEntity with realistic data for WorkflowResumptionContext tests."""
    app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-roundtrip",
        app_id="app-roundtrip",
        app_mode=AppMode.WORKFLOW,
        workflow_id="workflow-roundtrip",
    )
    serialized_state = json.dumps({"state": "workflow"})

    return WorkflowResumptionContext(
        serialized_graph_runtime_state=serialized_state,
        generate_entity=_WorkflowGenerateEntityWrapper(
            entity=WorkflowAppGenerateEntity(
                user_from=UserFrom.ACCOUNT,
                task_id="workflow-task",
                app_config=app_config,
                inputs={"input_key": "input_value"},
                files=[],
                user_id="user-roundtrip",
                stream=False,
                invoke_from=InvokeFrom.DEBUGGER,
                workflow_execution_id="workflow-exec-roundtrip",
                extras={"trace_session_id": "session-1"},
            )
        ),
    )


def _build_advanced_chat_generate_entity_for_roundtrip() -> WorkflowResumptionContext:
    """Create an AdvancedChatAppGenerateEntity with realistic data for WorkflowResumptionContext tests."""
    app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-advanced",
        app_id="app-advanced",
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_id="workflow-advanced",
    )
    serialized_state = json.dumps({"state": "workflow"})

    return WorkflowResumptionContext(
        serialized_graph_runtime_state=serialized_state,
        generate_entity=_AdvancedChatAppGenerateEntityWrapper(
            entity=AdvancedChatAppGenerateEntity(
                task_id="advanced-task",
                app_config=app_config,
                inputs={"topic": "roundtrip"},
                files=[],
                user_id="advanced-user",
                stream=False,
                invoke_from=InvokeFrom.DEBUGGER,
                workflow_run_id="advanced-run-id",
                query="Explain serialization behavior",
                extras={"trace_session_id": "session-1"},
            )
        ),
    )


@pytest.mark.parametrize(
    "state",
    [
        pytest.param(
            _build_advanced_chat_generate_entity_for_roundtrip(),
            id="advanced_chat",
        ),
        pytest.param(
            _build_workflow_generate_entity_for_roundtrip(),
            id="workflow",
        ),
    ],
)
def test_workflow_resumption_context_dumps_loads_roundtrip(state: WorkflowResumptionContext) -> None:
    """WorkflowResumptionContext roundtrip preserves workflow generate entity metadata."""
    dumped = state.dumps()
    loaded = WorkflowResumptionContext.loads(dumped)

    assert loaded == state
    assert loaded.serialized_graph_runtime_state == state.serialized_graph_runtime_state
    restored_entity = loaded.get_generate_entity()
    assert isinstance(restored_entity, type(state.generate_entity.entity))
    assert restored_entity.extras["trace_session_id"] == "session-1"


def test_resumption_context_defaults_elapsed_time_for_legacy_snapshots() -> None:
    context = _build_workflow_generate_entity_for_roundtrip()
    payload = context.model_dump()
    payload.pop("elapsed_time")

    restored = WorkflowResumptionContext.loads(json.dumps(payload))

    assert restored.elapsed_time == 0.0
    assert restored.get_generate_entity().workflow_execution_timing.elapsed_time == 0.0


def test_legacy_pause_recovers_entry_across_a_previously_submitted_form() -> None:
    """After a form resumes, its node can still be unknown at the next pause."""
    runtime = RuntimeState(workflow_id="workflow", variable_pool=VariablePool(), start_at=0)
    runtime.restore_graph_state(
        node_states={"later": NodeState.TAKEN, "approval": NodeState.UNKNOWN, "entry": NodeState.TAKEN},
        edge_states={"to-form": NodeState.TAKEN, "from-form": NodeState.TAKEN},
    )
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = runtime.dumps()
    graph = {
        "nodes": [
            {"id": "later", "data": {"type": "trigger-webhook"}},
            {"id": "entry", "data": {"type": "trigger-schedule"}},
            {"id": "approval", "data": {"type": "human-input"}},
            {"id": "note", "type": "custom-note", "parentId": 1},
        ],
        "edges": [
            {"id": "to-form", "source": "entry", "target": "approval"},
            {"id": "from-form", "source": "approval", "target": "later"},
        ],
    }
    assert context.legacy_workflow_root_node_id(graph) == "entry"


@pytest.mark.parametrize("user_from", [UserFrom.ACCOUNT, UserFrom.END_USER])
def test_resumption_context_preserves_explicit_workflow_user_from(user_from: UserFrom) -> None:
    context = _build_workflow_generate_entity_for_roundtrip()
    entity = context.get_generate_entity()
    assert isinstance(entity, WorkflowAppGenerateEntity)
    entity.invoke_from = InvokeFrom.SERVICE_API
    entity.user_from = user_from

    restored = WorkflowResumptionContext.loads(context.dumps()).get_generate_entity()

    assert isinstance(restored, WorkflowAppGenerateEntity)
    assert restored.user_from == user_from
    assert restored.invoke_from == InvokeFrom.SERVICE_API


@pytest.mark.parametrize("invoke_from", list(InvokeFrom))
def test_legacy_workflow_snapshot_uses_previous_runner_role(invoke_from: InvokeFrom) -> None:
    payload = _build_workflow_generate_entity_for_roundtrip().model_dump(mode="json")
    entity = payload["generate_entity"]["entity"]
    entity.pop("user_from")
    entity["invoke_from"] = invoke_from.value

    restored = WorkflowResumptionContext.loads(json.dumps(payload)).get_generate_entity()

    expected = UserFrom.ACCOUNT if invoke_from in (InvokeFrom.DEBUGGER, InvokeFrom.EXPLORE) else UserFrom.END_USER
    assert isinstance(restored, WorkflowAppGenerateEntity)
    assert restored.user_from == expected
    # Normalization must not rewrite the source payload.
    assert "user_from" not in entity


@pytest.mark.parametrize("field", ["single_iteration_run", "single_loop_run"])
def test_legacy_single_node_snapshot_preserves_debugger_role(field: str) -> None:
    payload = _build_workflow_generate_entity_for_roundtrip().model_dump(mode="json")
    entity = payload["generate_entity"]["entity"]
    entity.pop("user_from")
    entity["invoke_from"] = InvokeFrom.SERVICE_API.value
    entity[field] = {"node_id": "node", "inputs": {}}

    restored = WorkflowResumptionContext.loads(json.dumps(payload)).get_generate_entity()

    assert isinstance(restored, WorkflowAppGenerateEntity)
    assert restored.user_from == UserFrom.ACCOUNT


@pytest.mark.parametrize("role", [None, "invalid-role"])
def test_snapshot_does_not_replace_invalid_explicit_identity(role: str | None) -> None:
    payload = _build_workflow_generate_entity_for_roundtrip().model_dump(mode="json")
    payload["generate_entity"]["entity"]["user_from"] = role

    with pytest.raises(ValidationError):
        WorkflowResumptionContext.loads(json.dumps(payload))


def test_new_execution_requires_explicit_identity() -> None:
    payload = _build_workflow_generate_entity_for_roundtrip().get_generate_entity().model_dump(mode="json")
    payload.pop("user_from")

    with pytest.raises(ValidationError, match="user_from"):
        WorkflowAppGenerateEntity.model_validate(payload)


def _legacy_external_wait_snapshot() -> str:
    """Read a RuntimeState snapshot written by the Graphon 0.8 pin 7ca07f52."""
    return (Path(__file__).parent / "fixtures" / "graphon_08_external_wait_runtime.json").read_text()


def test_resume_legacy_external_waits_preserves_invocation_and_frame_identities() -> None:
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = _legacy_external_wait_snapshot()
    original = context.dumps()

    restored_context = WorkflowResumptionContext.loads(original)
    restored = RuntimeState.from_snapshot(restored_context.serialized_graph_runtime_state)

    assert restored.graph_execution.paused
    first, second, approval = restored.graph_execution.pause_reasons
    assert isinstance(first, ExternalWait)
    assert isinstance(second, ExternalWait)
    assert [
        (reason.wait_type, reason.wait_id, reason.node_id, reason.node_title, reason.node_execution_id, reason.frame_id)
        for reason in (first, second)
    ] == [
        (EXTERNAL_AGENT_WAIT_TYPE, "invocation-0", "agent", "External agent", "execution-0", "iteration:0"),
        (EXTERNAL_AGENT_WAIT_TYPE, "invocation-1", "agent", "External agent", "execution-1", "iteration:1"),
    ]
    assert approval.model_dump(mode="json") == {
        "TYPE": "hitl_required",
        "session_id": "approval-session",
        "node_id": "approval",
        "node_title": "Approval",
    }
    assert {key: execution.execution_id for key, execution in restored.graph_execution.node_executions.items()} == {
        ("iteration:0", "agent"): "execution-0",
        ("iteration:1", "agent"): "execution-1",
    }
    assert context.dumps() == original


def test_resumption_preserves_current_external_wait_snapshot_bytes() -> None:
    runtime = RuntimeState(variable_pool=VariablePool(), start_at=0, workflow_id="workflow-current")
    other_wait = ExternalWait(
        wait_type="example.wait",
        wait_id="wait-example",
        node_id="node",
        node_title="Node",
        node_execution_id="execution-current",
        frame_id="root",
    )
    runtime.graph_execution.pause(other_wait)
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = runtime.dumps()

    restored_context = WorkflowResumptionContext.loads(context.dumps())

    assert restored_context.serialized_graph_runtime_state == context.serialized_graph_runtime_state
    assert RuntimeState.from_snapshot(
        restored_context.serialized_graph_runtime_state
    ).graph_execution.pause_reasons == [other_wait]


@pytest.mark.parametrize("changes", [{"wait_type": "example.interrupted"}, {"execution_id": ""}])
def test_resumption_does_not_reclassify_incomplete_external_wait(changes: dict[str, str]) -> None:
    runtime = json.loads(_legacy_external_wait_snapshot())
    graph = json.loads(runtime["graph_execution"])
    graph["pause_reasons"] = [{**graph["pause_reasons"][0], **changes}]
    runtime["graph_execution"] = json.dumps(graph)
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = json.dumps(runtime)

    restored_context = WorkflowResumptionContext.loads(context.dumps())

    assert restored_context.serialized_graph_runtime_state == context.serialized_graph_runtime_state
    with pytest.raises(ValidationError):
        RuntimeState.from_snapshot(restored_context.serialized_graph_runtime_state)


@pytest.mark.parametrize(("runtime_version", "graph_version"), [("4.0", "2.0"), ("3.0", "3.0")])
def test_resumption_scopes_legacy_wait_migration_to_known_versions(runtime_version: str, graph_version: str) -> None:
    runtime = json.loads(_legacy_external_wait_snapshot())
    graph = json.loads(runtime["graph_execution"])
    graph["version"] = graph_version
    runtime.update(version=runtime_version, graph_execution=json.dumps(graph))
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = json.dumps(runtime)

    restored = WorkflowResumptionContext.loads(context.dumps())

    assert restored.serialized_graph_runtime_state == context.serialized_graph_runtime_state


@pytest.mark.parametrize(
    "corrupt_graph",
    [
        pytest.param(lambda graph: graph, id="unserialized-graph"),
        pytest.param(lambda graph: json.dumps(graph)[:-1], id="truncated-graph"),
        pytest.param(lambda graph: json.dumps({**graph, "pause_reasons": "external_wait"}), id="invalid-reason-list"),
        pytest.param(lambda graph: json.dumps({**graph, "pause_reasons": ["external_wait"]}), id="invalid-reason"),
    ],
)
def test_resumption_preserves_malformed_graph_for_runtime_validation(
    corrupt_graph: Callable[[dict[str, object]], object],
) -> None:
    runtime = json.loads(_legacy_external_wait_snapshot())
    runtime["graph_execution"] = corrupt_graph(json.loads(runtime["graph_execution"]))
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = json.dumps(runtime)

    restored = WorkflowResumptionContext.loads(context.dumps())

    assert restored.serialized_graph_runtime_state == context.serialized_graph_runtime_state
    with pytest.raises(ValidationError):
        RuntimeState.from_snapshot(restored.serialized_graph_runtime_state)


_BOOTSTRAP_POOL_KEYS = (
    "user_inputs",
    "system_variables",
    "environment_variables",
    "conversation_variables",
    "rag_pipeline_variables",
)


def _legacy_1_13_pause_snapshot() -> str:
    """Read a RuntimeState snapshot written by Dify 1.13.0."""
    return (Path(__file__).parent / "fixtures" / "dify_1_13_pause_runtime.json").read_text()


def test_resume_legacy_1_13_pause_keeps_saved_variables() -> None:
    """A run paused by Dify 1.13.0 leaves PAUSED with the values it saved."""
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = _legacy_1_13_pause_snapshot()

    restored_context = WorkflowResumptionContext.loads(context.dumps())
    restored = RuntimeState.from_snapshot(restored_context.serialized_graph_runtime_state)

    assert restored.graph_execution.paused
    assert [reason.model_dump(mode="json") for reason in restored.graph_execution.pause_reasons] == [
        {
            "TYPE": "hitl_required",
            "session_id": "form-legacy",
            "node_id": "human_input",
            "node_title": "Collect order",
        }
    ]
    assert [task.node_id for task in restored.deferred_ready_queue.take_all()] == ["human_input"]
    for selector, expected in [
        (("sys", "user_id"), "user-legacy"),
        (("env", "API_BASE_URL"), "https://api.example.test"),
        (("conversation", "topic"), "order status"),
        (("start", "question"), "Where is my order?"),
        (("llm", "text"), "Let me check that order."),
    ]:
        variable = restored.variable_pool.get(list(selector))
        assert variable is not None, selector
        assert variable.value == expected, selector
    assert restored.total_tokens == 0
    assert restored.node_run_steps == 2


def test_resumption_preserves_1_13_snapshot_without_bootstrap_keys() -> None:
    """An already normalized 1.13 snapshot reaches the runtime unchanged."""
    runtime = json.loads(_legacy_1_13_pause_snapshot())
    for key in _BOOTSTRAP_POOL_KEYS:
        runtime["variable_pool"].pop(key)
    serialized = json.dumps(runtime)
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = serialized

    restored_context = WorkflowResumptionContext.loads(context.dumps())

    assert restored_context.serialized_graph_runtime_state == serialized
    assert RuntimeState.from_snapshot(serialized).variable_pool.get(["env", "API_BASE_URL"]) is not None


def test_resumption_leaves_malformed_1_13_pool_for_runtime_validation() -> None:
    """A pool that is not an object keeps failing in Graphon instead of being rewritten."""
    runtime = json.loads(_legacy_1_13_pause_snapshot())
    runtime["variable_pool"] = ["user_inputs"]
    serialized = json.dumps(runtime)
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = serialized

    restored_context = WorkflowResumptionContext.loads(context.dumps())

    assert restored_context.serialized_graph_runtime_state == serialized
    with pytest.raises(ValidationError):
        RuntimeState.from_snapshot(serialized)


def test_resumption_leaves_1_13_pool_without_dictionary_for_runtime_validation() -> None:
    """Bootstrap keys without the dictionary that keeps their values are not dropped."""
    runtime = json.loads(_legacy_1_13_pause_snapshot())
    runtime["variable_pool"].pop("variable_dictionary")
    serialized = json.dumps(runtime)
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = serialized

    restored_context = WorkflowResumptionContext.loads(context.dumps())

    assert restored_context.serialized_graph_runtime_state == serialized
    with pytest.raises(ValidationError, match="no longer accepts legacy bootstrap inputs"):
        RuntimeState.from_snapshot(serialized)


def test_resumption_scopes_bootstrap_key_migration_to_version_1() -> None:
    """Bootstrap keys in a current-version snapshot stay a runtime validation error."""
    runtime = json.loads(_legacy_1_13_pause_snapshot())
    runtime["version"] = "3.0"
    serialized = json.dumps(runtime)
    context = _build_workflow_generate_entity_for_roundtrip()
    context.serialized_graph_runtime_state = serialized

    restored_context = WorkflowResumptionContext.loads(context.dumps())

    assert restored_context.serialized_graph_runtime_state == serialized
    with pytest.raises(ValidationError, match="no longer accepts legacy bootstrap inputs"):
        RuntimeState.from_snapshot(serialized)
