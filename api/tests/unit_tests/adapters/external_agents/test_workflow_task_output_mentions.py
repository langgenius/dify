"""External workflow tasks send output mentions as typed, readable instructions."""

import pytest
from sqlalchemy import select

from adapters.external_agents.workflow_node import ExternalAgentNodeDependencies, task_parts
from core.app.entities.app_invoke_entities import InvokeFrom
from extensions.ext_application_services import ApplicationServices
from graphon.node_events.node import PauseRequestedEvent
from graphon.runtime import RuntimeState, VariablePool
from models.agent import WorkflowAgentNodeBinding
from repositories.external_agents.observability_repository import ExternalObservabilityRepository
from services.external_agents.io_contracts import OutputField, OutputFieldKind
from services.external_agents.traceability import TraceLimits
from services.external_agents.workflow_runtime import ExternalNodeJob, ExternalOutputDeclaration
from tests.helpers.external_agent_node import ExternalAgentNode
from tests.helpers.node_factory import DifyNodeFactory
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.unit_tests.repositories.external_agents import test_runtime_repository as runtime_fixtures
from tests.unit_tests.repositories.external_agents.test_runtime_repository import (
    RemoteAgent,
    WorkflowDomain,
    command,
    required_id,
    service,
)
from tests.workflow_test_utils import build_test_graph_init_params

domain = runtime_fixtures.domain
workflow_domain = runtime_fixtures.workflow_domain


def test_external_workflow_dispatch_sends_typed_output_reference(
    workflow_domain: WorkflowDomain, account_application_services: ApplicationServices
) -> None:
    db_domain, identity, workflow_id, _ = workflow_domain
    repository, sessions, scope, _, _ = db_domain
    job = ExternalNodeJob(
        agent_task="Return [§output:vendor_name:display label§].",
        agent_declared_outputs=(ExternalOutputDeclaration(name="vendor_name", type="string"),),
    )
    with sessions.begin() as session:
        binding = session.scalar(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == scope.tenant_id,
                WorkflowAgentNodeBinding.app_id == scope.app_id,
                WorkflowAgentNodeBinding.workflow_id == workflow_id,
                WorkflowAgentNodeBinding.node_id == identity.node_id,
            )
        )
        assert binding is not None
        binding.external_job_config = job.model_dump(mode="json", exclude_unset=True)
    remote = RemoteAgent()
    runtime, clock, _, _ = service(db_domain, remote)
    app_id = required_id(scope.app_id)
    config = {
        "id": identity.node_id,
        "data": {
            "type": "agent",
            "version": "2",
            "agent_node_kind": "external_a2a",
            **job.model_dump(mode="json", exclude_unset=True, exclude={"schema_version"}),
        },
    }
    params = build_test_graph_init_params(
        workflow_id=workflow_id,
        graph_config={"nodes": [config], "edges": []},
        tenant_id=scope.tenant_id,
        app_id=app_id,
        user_id=scope.initiator_id,
        invoke_from=InvokeFrom.SERVICE_API,
    )
    pool = VariablePool()
    pool.add(("sys", "workflow_run_id"), identity.workflow_run_id)
    state = RuntimeState(variable_pool=pool, start_at=0, workflow_id=workflow_id)
    state.graph_execution.get_or_create_node_execution(
        frame_id="root", node_id=identity.node_id
    ).execution_id = identity.execution_id
    factory = DifyNodeFactory(
        init_params=params,
        runtime_state=state,
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=account_application_services.files,
        external_agent_dependencies=ExternalAgentNodeDependencies(
            service=runtime,
            store=repository,
            bindings=repository,
            usage=ExternalObservabilityRepository(sessions=sessions, limits=TraceLimits()),
            now=clock.now,
            enqueue=lambda: None,
            enabled=True,
            root_app_id=app_id,
        ),
    )
    node = factory.create_node(config)
    assert isinstance(node, ExternalAgentNode)
    node.bind_execution_id(identity.execution_id)

    events = list(node._run())
    assert len(events) == 1
    assert isinstance(events[0], PauseRequestedEvent)
    command(db_domain, runtime, clock, "dispatch")
    assert len(remote.sent) == 1
    assert remote.sent[0].parts == ({"text": "Return vendor_name (string)."},)


@pytest.mark.parametrize("marker", ["[§output:reports§]", "§output:reports:REPORTS§", "[§reports:REPORTS:output§]"])
def test_task_parts_render_legacy_mentions_without_interpreting_variable_values(marker: str) -> None:
    pool = VariablePool()
    literal_value = "[§output:reports:literal input§]"
    pool.add(("source", "text"), literal_value)
    reports = OutputField(
        name="reports", kind=OutputFieldKind.ARRAY, item=OutputField(name="item", kind=OutputFieldKind.FILE)
    )

    parts = task_parts(f"Read {{{{#source.text#}}}} and produce {marker}.", pool, output_fields=(reports,))

    assert parts == ({"text": "Read "}, {"text": literal_value}, {"text": " and produce reports (array[file])."})


def test_task_parts_degrade_unknown_output_mentions_to_plain_text() -> None:
    parts = task_parts("Return [§output:removed:report§].", VariablePool())

    assert parts == ({"text": "Return report."},)
