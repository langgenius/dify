"""Workflow nodes receive the application's authoritative KnowledgeFS runtime ports."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import cast
from unittest.mock import create_autospec

import pytest
from flask import Flask

from core.app.entities.app_invoke_entities import DifyRunContext
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.node_runtime import build_knowledge_fs_node_dependencies, build_knowledge_index_files
from extensions import ext_application_services
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables import StringSegment
from models.knowledge_fs import KnowledgeFSAppSpaceJoinType
from services.knowledge_fs import runtime as runtime_module
from services.knowledge_fs import workflow_runtime
from services.knowledge_fs.knowledge_retrieval_v2.knowledge_retrieval_v2_node import KnowledgeRetrievalV2Node
from services.knowledge_fs.resource import KnowledgeResourceRef
from services.knowledge_fs.retrieval_contracts import KnowledgeFSAppBindingPayload, KnowledgeFSRetrievalTestPayload
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.workflow_test_utils import build_test_graph_init_params


@dataclass
class _RecordingPort:
    """Records keyword calls per method and returns one stable result object per method."""

    calls: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    results: dict[str, object] = field(default_factory=dict)

    def _record(self, method: str, **kwargs: object) -> object:
        self.calls.setdefault(method, []).append(kwargs)
        return self.results.setdefault(method, object())

    def run_retrieval(self, **kwargs: object) -> object:
        return self._record("run_retrieval", **kwargs)

    def list_metadata_fields(self, **kwargs: object) -> object:
        return self._record("list_metadata_fields", **kwargs)

    def upsert_for_app(self, **kwargs: object) -> object:
        return self._record("upsert_for_app", **kwargs)


@dataclass
class _FakeRuntime:
    app_capabilities: _RecordingPort = field(default_factory=_RecordingPort)
    app_bindings: _RecordingPort = field(default_factory=_RecordingPort)


def test_application_registers_lazy_workflow_runtime_dependencies(
    monkeypatch: pytest.MonkeyPatch,
    application_service_graph: ext_application_services.ApplicationServices,
) -> None:
    app = Flask(__name__)
    runtime = _FakeRuntime()
    resolve_runtime = create_autospec(application_service_graph.knowledge_fs.load_runtime, return_value=runtime)

    services = replace(
        application_service_graph,
        knowledge_fs=replace(application_service_graph.knowledge_fs, load_runtime=resolve_runtime),
    )
    monkeypatch.setattr(ext_application_services, "build_application_services", lambda **_kwargs: services)

    ext_application_services.init_app(app)
    resolve_runtime.assert_not_called()

    with app.app_context():
        ports = build_knowledge_fs_node_dependencies()

    resolve_runtime.assert_not_called()
    capabilities = ports["capability_service"]
    assert isinstance(capabilities, workflow_runtime._LazyWorkflowCapabilities)
    assert ports["binding_service"] is capabilities
    run_context = cast(DifyRunContext, object())
    caller_kind = cast(KnowledgeFSAppSpaceJoinType, object())
    resource = cast(KnowledgeResourceRef, object())
    payload = cast(KnowledgeFSRetrievalTestPayload, object())
    binding_payload = cast(KnowledgeFSAppBindingPayload, object())
    assert (
        capabilities.run_retrieval(run_context=run_context, caller_kind=caller_kind, resource=resource, payload=payload)
        is runtime.app_capabilities.results["run_retrieval"]
    )
    assert runtime.app_capabilities.calls["run_retrieval"] == [
        {"run_context": run_context, "caller_kind": caller_kind, "resource": resource, "payload": payload}
    ]
    assert (
        capabilities.list_metadata_fields(
            run_context=run_context, caller_kind=caller_kind, resource=resource, cursor="next", limit=7
        )
        is runtime.app_capabilities.results["list_metadata_fields"]
    )
    assert runtime.app_capabilities.calls["list_metadata_fields"] == [
        {"run_context": run_context, "caller_kind": caller_kind, "resource": resource, "cursor": "next", "limit": 7}
    ]
    assert (
        capabilities.upsert(
            tenant_id="tenant", actor_account_id="actor", control_space_id="space", payload=binding_payload
        )
        is runtime.app_bindings.results["upsert_for_app"]
    )
    assert runtime.app_bindings.calls["upsert_for_app"] == [
        {"tenant_id": "tenant", "actor_account_id": "actor", "control_space_id": "space", "payload": binding_payload}
    ]
    assert resolve_runtime.call_count == 3
    assert ports["query_image_issuer"] == services.knowledge_fs.image_reader.issue
    assert ports["failed_retrieval_dispatcher"] is workflow_runtime.enqueue_workflow_failed_retrieval_capture


def test_graph_can_create_unused_retrieval_node_without_knowledge_fs_config(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    application_service_graph: ext_application_services.ApplicationServices,
) -> None:
    config_overrides(KNOWLEDGE_FS_BASE_URL=None)
    monkeypatch.setattr(runtime_module, "_runtime_cache", None)
    calls: list[None] = []

    def resolve_runtime() -> runtime_module.KnowledgeFSRuntime:
        calls.append(None)
        return application_service_graph.knowledge_fs.load_runtime()

    app = Flask(__name__)
    app.extensions["knowledge_fs_node_dependencies"] = lambda: workflow_runtime.build_knowledge_fs_node_dependencies(
        load_runtime=resolve_runtime, query_image_issuer=application_service_graph.knowledge_fs.image_reader.issue
    )
    pool = VariablePool()
    pool.add(["start", "query"], StringSegment(value="test query"))
    factory = DifyNodeFactory(
        init_params=build_test_graph_init_params(),
        runtime_state=RuntimeState(workflow_id="workflow", variable_pool=pool, start_at=time.perf_counter()),
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=build_knowledge_index_files(),
    )

    with app.app_context():
        node = factory.create_node(
            {
                "id": "retrieval",
                "data": {
                    "type": "knowledge-retrieval-v2",
                    "title": "Retrieval",
                    "control_space_ids": ["space"],
                    "query_variable_selector": ["start", "query"],
                },
            }
        )
        assert isinstance(node, KnowledgeRetrievalV2Node)
        assert calls == []
        # A skipped branch never initializes KnowledgeFS. Executing it still reports
        # the real configuration error rather than silently disabling retrieval.
        result = node._run()
        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert result.error == "Agent Knowledge Base draft binding could not be enabled for this workflow"
        assert len(calls) == 1
