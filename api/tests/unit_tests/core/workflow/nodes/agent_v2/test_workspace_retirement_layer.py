import pytest

import extensions.ext_application_services as application_module
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.workflow.nodes.agent_v2 import workspace_retirement_layer as layer_module
from core.workflow.nodes.agent_v2.session_store import WorkflowAgentWorkspaceStore
from core.workflow.nodes.agent_v2.workspace_retirement_layer import WorkflowAgentWorkspaceRetirementLayer
from core.workflow.system_variables import build_system_variables
from graphon.engine.command import InMemoryChannel
from graphon.engine_events import GraphRunSucceededEvent
from graphon.runtime import ReadOnlyRuntimeStateWrapper, RuntimeState, VariablePool


def _run_context() -> DifyRunContext:
    return DifyRunContext(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="account-1",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
    )


@pytest.fixture
def runtime_state() -> ReadOnlyRuntimeStateWrapper:
    return ReadOnlyRuntimeStateWrapper(
        RuntimeState(
            workflow_id="workflow-1",
            variable_pool=VariablePool.from_bootstrap(
                system_variables=build_system_variables(workflow_execution_id="workflow-run-1")
            ),
            start_at=0,
        )
    )


def test_terminal_event_retires_workflow_workspace(
    monkeypatch: pytest.MonkeyPatch, runtime_state: ReadOnlyRuntimeStateWrapper
) -> None:
    events: list[str] = []

    class WorkflowCallCloser:
        def close_workflow_run(self, *, tenant_id: str, app_id: str, workflow_run_id: str) -> None:
            assert (tenant_id, app_id, workflow_run_id) == ("tenant-1", "app-1", "workflow-run-1")
            events.append("close_calls")

    def retire(_store: WorkflowAgentWorkspaceStore, *, tenant_id: str, app_id: str, workflow_run_id: str) -> list[str]:
        assert (tenant_id, app_id, workflow_run_id) == ("tenant-1", "app-1", "workflow-run-1")
        events.append("retire")
        return ["workspace-1"]

    def enqueue(*, tenant_id: str, workspace_ids: list[str]) -> None:
        assert (tenant_id, workspace_ids) == ("tenant-1", ["workspace-1"])
        events.append("enqueue")

    monkeypatch.setattr(application_module, "application_agent_call_launch", WorkflowCallCloser)
    monkeypatch.setattr(WorkflowAgentWorkspaceStore, "retire_workflow_run", retire)
    monkeypatch.setattr(layer_module, "enqueue_agent_resource_collection", enqueue)
    layer = WorkflowAgentWorkspaceRetirementLayer(dify_run_context=_run_context())
    layer.initialize(runtime_state, InMemoryChannel())

    layer.on_event(GraphRunSucceededEvent())

    assert events == ["close_calls", "retire", "enqueue"]
