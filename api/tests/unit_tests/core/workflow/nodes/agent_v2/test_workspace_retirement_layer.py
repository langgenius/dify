from unittest.mock import MagicMock

import pytest

import extensions.ext_application_services as application_module
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.workflow.nodes.agent_v2 import workspace_retirement_layer as layer_module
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
    store = MagicMock()
    events: list[str] = []

    class WorkflowCallCloser:
        def close_workflow_run(self, *, tenant_id: str, app_id: str, workflow_run_id: str) -> None:
            assert (tenant_id, app_id, workflow_run_id) == ("tenant-1", "app-1", "workflow-run-1")
            events.append("close_calls")

    monkeypatch.setattr(application_module, "application_agent_call_launch", WorkflowCallCloser)
    store.retire_workflow_run.side_effect = lambda **_kwargs: events.append("retire") or ["workspace-1"]
    enqueue = MagicMock(side_effect=lambda **_kwargs: events.append("enqueue"))
    monkeypatch.setattr(layer_module, "WorkflowAgentWorkspaceStore", MagicMock(return_value=store))
    monkeypatch.setattr(layer_module, "enqueue_agent_resource_collection", enqueue)
    layer = WorkflowAgentWorkspaceRetirementLayer(dify_run_context=_run_context())
    layer.initialize(runtime_state, InMemoryChannel())

    layer.on_event(GraphRunSucceededEvent())

    store.retire_workflow_run.assert_called_once_with(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="workflow-run-1",
    )
    enqueue.assert_called_once_with(tenant_id="tenant-1", workspace_ids=["workspace-1"])
    assert events == ["close_calls", "retire", "enqueue"]
