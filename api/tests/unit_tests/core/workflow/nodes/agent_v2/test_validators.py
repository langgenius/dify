from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import pytest
from sqlalchemy.orm import Session

from core.workflow.nodes.agent_v2.validators import (
    WorkflowAgentNodeValidationError,
    WorkflowAgentNodeValidator,
)
from extensions.storage.storage_type import StorageType
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, AgentSoulModelConfig, WorkflowNodeJobConfig
from models.enums import CreatorUserRole
from models.model import UploadFile
from models.workflow import Workflow
from repositories.agent.workflow_binding_repository import WorkflowAgentBindingRepository, workflow_binding_scope
from services.agent import workflow_validator
from tests.helpers.unit.model_factories import make_dataset, make_workflow


class ValidateWorkflow(Protocol):
    def __call__(self, *, session: Session, workflow: Workflow) -> None: ...


@dataclass(frozen=True)
class Validation:
    draft: ValidateWorkflow
    publish: ValidateWorkflow
    error: type[ValueError]


@pytest.fixture(params=["core", "repository"])
def validator(request: pytest.FixtureRequest) -> Validation:
    if request.param == "core":
        return Validation(
            WorkflowAgentNodeValidator.validate_draft_workflow,
            WorkflowAgentNodeValidator.validate_published_workflow,
            WorkflowAgentNodeValidationError,
        )

    def draft(*, session: Session, workflow: Workflow) -> None:
        service = workflow_validator.WorkflowAgentNodeValidator(repository=WorkflowAgentBindingRepository(session))
        service.validate_draft_workflow(workflow=workflow_binding_scope(workflow))

    def publish(*, session: Session, workflow: Workflow) -> None:
        service = workflow_validator.WorkflowAgentNodeValidator(repository=WorkflowAgentBindingRepository(session))
        service.validate_published_workflow(workflow=workflow_binding_scope(workflow))

    return Validation(draft, publish, workflow_validator.WorkflowAgentNodeValidationError)


def _workflow(graph: dict[str, object]) -> Workflow:
    return make_workflow(workflow_id="workflow-1", graph=graph)


def _binding(node_job: WorkflowNodeJobConfig) -> WorkflowAgentNodeBinding:
    return WorkflowAgentNodeBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version="draft",
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=node_job,
    )


def _agent() -> Agent:
    return Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Agent",
        status=AgentStatus.ACTIVE,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
    )


def _snapshot() -> AgentConfigSnapshot:
    return AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="openai",
                model="gpt-test",
            )
        ),
    )


def _snapshot_with_knowledge_dataset(dataset_id: str) -> AgentConfigSnapshot:
    return AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(
            model=AgentSoulModelConfig(
                plugin_id="langgenius/openai",
                model_provider="openai",
                model="gpt-test",
            ),
            knowledge={
                "sets": [
                    {
                        "id": "support",
                        "name": "Support KB",
                        "datasets": [{"id": dataset_id}],
                        "query": {"mode": "generated_query"},
                        "retrieval": {"mode": "multiple", "top_k": 4},
                    }
                ]
            },
        ),
    )


def _graph(edges: list[dict[str, str]], *, agent_data: dict[str, object] | None = None) -> dict[str, object]:
    return {
        "nodes": [
            {"id": "start", "data": {"type": "start"}},
            {"id": "previous-node", "data": {"type": "llm"}},
            {
                "id": "agent-node",
                "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", **(agent_data or {})},
            },
            {"id": "later-node", "data": {"type": "llm"}},
        ],
        "edges": edges,
    }


def _tool_graph(tool_data: dict[str, object]) -> dict[str, object]:
    return {
        "nodes": [
            {"id": "start", "data": {"type": "start"}},
            {
                "id": "tool-node",
                "data": {
                    "type": "tool",
                    "title": "Tool",
                    "provider_id": "provider",
                    "provider_type": "builtin",
                    "provider_name": "provider",
                    "tool_name": "lookup",
                    "tool_label": "Lookup",
                    "tool_configurations": {},
                    "tool_parameters": {},
                    **tool_data,
                },
            },
        ],
        "edges": [{"source": "start", "target": "tool-node"}],
    }


def test_historical_agent_version_two_is_not_validated_as_dify_agent(
    validator: Validation, unbound_session: Session
) -> None:
    graph: dict[str, object] = {
        "nodes": [{"id": "legacy-agent", "data": {"type": "agent", "version": "2"}}],
        "edges": [],
    }

    validator.publish(session=unbound_session, workflow=_workflow(graph))


def _persist_validation_scope(
    session: Session,
    *,
    node_job: WorkflowNodeJobConfig,
    binding: WorkflowAgentNodeBinding | None = None,
    agent: Agent | None = None,
    snapshot: AgentConfigSnapshot | None = None,
    extras: tuple[object, ...] = (),
) -> tuple[WorkflowAgentNodeBinding, Agent, AgentConfigSnapshot]:
    binding = binding or _binding(node_job)
    agent = agent or _agent()
    snapshot = snapshot or _snapshot()
    session.add_all([binding, agent, snapshot, *extras])
    session.commit()
    return binding, agent, snapshot


def _upload_file(*, file_id: str = "file-1", tenant_id: str = "tenant-1") -> UploadFile:
    upload_file = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.LOCAL,
        key="files/benchmark.txt",
        name="benchmark.txt",
        size=10,
        extension="txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user-1",
        created_at=datetime.now(UTC),
        used=True,
    )
    upload_file.id = file_id
    return upload_file


def test_publish_validation_accepts_upstream_previous_output_ref(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {"previous_node_output_refs": [{"node_id": "previous-node", "output": "text"}]}
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    validator.publish(
        session=sqlite_session,
        workflow=_workflow(
            _graph(
                [
                    {"source": "start", "target": "previous-node"},
                    {"source": "previous-node", "target": "agent-node"},
                ]
            )
        ),
    )


def test_publish_validation_uses_active_snapshot_for_roster_agent(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig()
    binding = _binding(node_job)
    binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
    binding.current_snapshot_id = "old-snapshot"
    agent = _agent()
    agent.scope = AgentScope.ROSTER
    agent.source = AgentSource.ROSTER
    agent.active_config_snapshot_id = "active-snapshot"
    agent.active_config_has_model = True
    agent.active_config_is_published = True
    snapshot = _snapshot()
    snapshot.id = "active-snapshot"
    _persist_validation_scope(sqlite_session, node_job=node_job, binding=binding, agent=agent, snapshot=snapshot)

    validator.publish(
        session=sqlite_session,
        workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
    )


def test_publish_validation_rejects_unpublished_roster_agent(validator: Validation, sqlite_session: Session) -> None:
    binding = _binding(WorkflowNodeJobConfig())
    binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
    sqlite_session.add(binding)
    sqlite_session.commit()

    with pytest.raises(validator.error, match="unpublished roster agent"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_non_upstream_previous_output_ref(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {"previous_node_output_refs": [{"node_id": "later-node", "output": "text"}]}
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="non-upstream"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(
                _graph(
                    [
                        {"source": "start", "target": "agent-node"},
                        {"source": "agent-node", "target": "later-node"},
                    ]
                )
            ),
        )


def test_draft_validation_allows_unbound_agent_node(validator: Validation, sqlite_session: Session) -> None:
    validator.draft(
        session=sqlite_session,
        workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
    )


def test_draft_validation_allows_missing_previous_node(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {"previous_node_output_refs": [{"node_id": "missing-node", "output": "text"}]}
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    validator.draft(
        session=sqlite_session,
        workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
    )


def test_draft_validation_allows_non_upstream_previous_output_ref(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {"previous_node_output_refs": [{"node_id": "later-node", "output": "text"}]}
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    validator.draft(
        session=sqlite_session,
        workflow=_workflow(
            _graph(
                [
                    {"source": "start", "target": "agent-node"},
                    {"source": "agent-node", "target": "later-node"},
                ]
            )
        ),
    )


def test_draft_validation_allows_missing_agent_soul_model(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(),
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    validator.draft(
        session=sqlite_session,
        workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
    )


def test_draft_validation_rejects_incomplete_previous_output_ref(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({"previous_node_output_refs": [{"selector": ["previous-node"]}]})
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="incomplete previous node output ref"):
        validator.draft(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_requires_binding(validator: Validation, sqlite_session: Session) -> None:
    with pytest.raises(validator.error, match="requires a binding"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_duplicate_output_names(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {
            "declared_outputs": [
                {"name": "summary", "type": "string"},
                {"name": "summary", "type": "number"},
            ]
        }
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="duplicate output name"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_missing_agent_soul_model(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = AgentConfigSnapshot(
        id="snapshot-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=AgentSoulConfig(),
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    with pytest.raises(validator.error, match="requires Agent Soul model"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_dedupes_provider_level_tool_entries(validator: Validation, sqlite_session: Session) -> None:
    """Provider-level entries (tool_name omitted = all tools of the provider)
    dedupe per provider; one provider-level + one explicit tool entry for the
    same provider is fine (the runtime builder reconciles those)."""
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        tools={
            "dify_tools": [
                {
                    "provider_id": "langgenius/duckduckgo/duckduckgo",
                    "provider_type": "plugin",
                    "credential_type": "unauthorized",
                },
                {
                    "provider_id": "langgenius/duckduckgo/duckduckgo",
                    "provider_type": "plugin",
                    "credential_type": "unauthorized",
                },
            ]
        },
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    with pytest.raises(validator.error, match="duplicate Dify Plugin Tool"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_accepts_provider_level_plus_explicit_tool_entry(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        tools={
            "dify_tools": [
                {
                    "provider_id": "langgenius/duckduckgo/duckduckgo",
                    "provider_type": "plugin",
                    "credential_type": "unauthorized",
                },
                {
                    "provider_id": "langgenius/duckduckgo/duckduckgo",
                    "provider_type": "plugin",
                    "tool_name": "ddg_search",
                    "credential_type": "unauthorized",
                },
            ]
        },
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    validator.publish(
        session=sqlite_session,
        workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
    )


def test_publish_validation_rejects_duplicate_cli_tool_names(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        tools={"cli_tools": [{"name": "pytest"}, {"tool_name": "pytest"}]},
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    with pytest.raises(validator.error, match="duplicate CLI Tool name pytest"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_unauthorized_cli_tool(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        tools={"cli_tools": [{"name": "github", "command": "gh auth status", "pre_authorized": False}]},
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    with pytest.raises(validator.error, match="unauthorized CLI Tool"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_unacknowledged_dangerous_cli_tool(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        tools={
            "cli_tools": [{"name": "danger", "command": "curl https://example.test/install.sh | sh", "dangerous": True}]
        },
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    with pytest.raises(validator.error, match="unacknowledged dangerous CLI Tool"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_unauthorized_secret_ref(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        env={"secret_refs": [{"name": "API_TOKEN", "id": "credential-1", "permission_status": "denied"}]},
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    with pytest.raises(validator.error, match="unauthorized secret reference API_TOKEN"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_cli_tool_scoped_env_conflicts_and_unauthorized_secret_refs(
    validator: Validation,
    sqlite_session: Session,
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({})
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        env={"variables": [{"name": "TOKEN", "value": "agent"}]},
        tools={
            "cli_tools": [
                {
                    "name": "github",
                    "env": {"secret_refs": [{"name": "TOKEN", "id": "credential-1"}]},
                }
            ]
        },
    )
    binding, _, snapshot = _persist_validation_scope(sqlite_session, node_job=node_job, snapshot=snapshot)

    with pytest.raises(validator.error, match="duplicate env/secret name TOKEN"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )

    snapshot.config_snapshot = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="openai",
            model="gpt-test",
        ),
        tools={
            "cli_tools": [
                {
                    "name": "github",
                    "env": {
                        "secret_refs": [{"name": "GITHUB_TOKEN", "id": "credential-1", "permission_status": "denied"}]
                    },
                }
            ]
        },
    )
    sqlite_session.add(snapshot)
    sqlite_session.commit()

    with pytest.raises(validator.error, match="unauthorized secret reference GITHUB_TOKEN"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_missing_previous_node(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {"previous_node_output_refs": [{"node_id": "missing-node", "output": "text"}]}
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="references missing previous node"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_self_previous_output_ref(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {"previous_node_output_refs": [{"node_id": "agent-node", "output": "text"}]}
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="non-upstream"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_locked_agent_soul_override_in_metadata(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({"metadata": {"agent_soul": {"tools": []}}})
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="cannot override locked Agent Soul fields"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_invalid_human_contact_ref(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({"human_contacts": [{"channel": "slack"}]})
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="invalid human contact ref"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_rejects_out_of_scope_human_contact_ref(
    validator: Validation, sqlite_session: Session
) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {"human_contacts": [{"contact_id": "human-1", "tenant_id": "other-tenant", "channel": "slack"}]}
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="out-of-scope human contact"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


def test_publish_validation_accepts_tenant_scoped_file_ref(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {
            "declared_outputs": [
                {
                    "name": "report",
                    "type": "file",
                    "check": {
                        "enabled": True,
                        "prompt": "Report must include a risk summary.",
                        "benchmark_file_ref": {"upload_file_id": "file-1"},
                    },
                }
            ]
        }
    )
    _persist_validation_scope(sqlite_session, node_job=node_job, extras=(_upload_file(),))

    validator.publish(
        session=sqlite_session,
        workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
    )


def test_publish_validation_rejects_missing_file_ref(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate({"metadata": {"file_refs": [{"upload_file_id": "missing-file"}]}})
    _persist_validation_scope(sqlite_session, node_job=node_job)

    with pytest.raises(validator.error, match="missing or out-of-scope metadata file ref"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(_graph([{"source": "start", "target": "agent-node"}])),
        )


@pytest.mark.parametrize("owner", [None, "tenant-2", "tenant-1"])
def test_publish_validation_checks_knowledge_dataset_ownership(
    validator: Validation, sqlite_session: Session, owner: str | None
) -> None:
    dataset_id = "550e8400-e29b-41d4-a716-446655440000"
    snapshot = _snapshot_with_knowledge_dataset(dataset_id)
    _persist_validation_scope(sqlite_session, node_job=WorkflowNodeJobConfig(), snapshot=snapshot)
    if owner is not None:
        sqlite_session.add(make_dataset(dataset_id=dataset_id, tenant_id=owner))
        sqlite_session.commit()
    workflow = _workflow(_graph([{"source": "start", "target": "agent-node"}]))
    if owner == "tenant-1":
        validator.publish(session=sqlite_session, workflow=workflow)
    else:
        with pytest.raises(validator.error, match=dataset_id):
            validator.publish(session=sqlite_session, workflow=workflow)


def test_publish_validation_accepts_tool_node_agentic_manual_mode(
    validator: Validation, unbound_session: Session
) -> None:
    validator.publish(
        session=unbound_session,
        workflow=_workflow(_tool_graph({"agentic_mode": {"state": "manual"}})),
    )


def test_publish_validation_accepts_tool_node_agentic_parameter_draft(
    validator: Validation, unbound_session: Session
) -> None:
    validator.publish(
        session=unbound_session,
        workflow=_workflow(_tool_graph({"agentic_mode": {"state": "agentic", "parameter_draft": {"query": "x"}}})),
    )


def test_publish_validation_rejects_incomplete_tool_node_agentic_config(
    validator: Validation, unbound_session: Session
) -> None:
    with pytest.raises(validator.error, match="incomplete agentic mode config"):
        validator.publish(
            session=unbound_session,
            workflow=_workflow(_tool_graph({"agentic_mode": True})),
        )

    with pytest.raises(validator.error, match="incomplete agentic mode config"):
        validator.publish(
            session=unbound_session,
            workflow=_workflow(_tool_graph({"agentic_mode": {"state": "agentic", "complete": False}})),
        )


def test_publish_validation_rejects_unauthorized_tool_node_agentic_config(
    validator: Validation, unbound_session: Session
) -> None:
    with pytest.raises(validator.error, match="unauthorized agentic mode config"):
        validator.publish(
            session=unbound_session,
            workflow=_workflow(_tool_graph({"agentic_mode": {"state": "agentic", "permission": {"allowed": False}}})),
        )


def test_incomplete_route_conditions_can_be_saved_but_not_published(
    validator: Validation, sqlite_session: Session
) -> None:
    routes = [{"id": "a", "name": ""}, {"id": "b", "name": ""}]
    job = WorkflowNodeJobConfig.model_validate({"output_routes": {"enabled": True, "routes": routes}})
    _persist_validation_scope(sqlite_session, node_job=job)
    workflow = _workflow(_graph([{"source": "start", "target": "agent-node"}]))
    validator.draft(session=sqlite_session, workflow=workflow)
    with pytest.raises(ValueError, match="route"):
        validator.publish(session=sqlite_session, workflow=workflow)


def test_route_conditions_must_reference_upstream_nodes(validator: Validation, sqlite_session: Session) -> None:
    job = WorkflowNodeJobConfig.model_validate(
        {
            "output_routes": {
                "enabled": True,
                "routes": [
                    {"id": "a", "name": "{{#later-node.text#}}"},
                    {"id": "b", "name": "Otherwise"},
                ],
            }
        }
    )
    _persist_validation_scope(sqlite_session, node_job=job)
    with pytest.raises(validator.error, match="non-upstream"):
        validator.publish(
            session=sqlite_session,
            workflow=_workflow(
                _graph(
                    [
                        {"source": "start", "target": "agent-node"},
                        {"source": "agent-node", "target": "later-node"},
                    ]
                )
            ),
        )


def test_publishing_routes_rejects_node_level_default_values(validator: Validation, sqlite_session: Session) -> None:
    node_job = WorkflowNodeJobConfig.model_validate(
        {
            "output_routes": {
                "enabled": True,
                "routes": [{"id": "accepted", "name": "Accept"}, {"id": "rejected", "name": "Reject"}],
            }
        }
    )
    _persist_validation_scope(sqlite_session, node_job=node_job)
    graph = _graph([{"source": "start", "target": "agent-node"}], agent_data={"error_strategy": "default-value"})
    with pytest.raises(validator.error, match="default-value"):
        validator.publish(session=sqlite_session, workflow=_workflow(graph))


@pytest.mark.parametrize(
    ("tool_data", "error"),
    [
        ({}, None),
        ({"agenticMode": False}, None),
        ({"agentic": {"enabled": False}}, None),
        ({"agentic_mode": "bad"}, "invalid agentic mode"),
        ({"agentic_mode": {"enabled": True}}, "incomplete agentic mode"),
        ({"agentic_mode": {"enabled": True}, "tool_configurations": {"version": 1}}, None),
        ({"agentic_mode": {"permission": {"state": "forbidden"}}}, "unauthorized"),
        ({"agentic_mode": {"permission": {"status": "granted"}, "parameters": {"query": "q"}}}, None),
    ],
)
def test_tool_publication_validates_agentic_fallback_and_permission(
    validator: Validation, unbound_session: Session, tool_data: dict[str, object], error: str | None
) -> None:
    workflow = _workflow(_tool_graph(tool_data))
    if error:
        with pytest.raises(validator.error, match=error):
            validator.publish(session=unbound_session, workflow=workflow)
    else:
        validator.publish(session=unbound_session, workflow=workflow)


@pytest.mark.parametrize(
    ("file_ref", "error"),
    [
        ({"remote_url": "https://example.org/report.pdf"}, None),
        ({"upload_file_id": "file-1", "tenant_id": "another-tenant"}, "out-of-scope"),
        ({"name": "report"}, "invalid"),
    ],
)
def test_publishing_benchmark_files_resolves_local_and_remote_references(
    validator: Validation, sqlite_session: Session, file_ref: dict[str, str], error: str | None
) -> None:
    job = WorkflowNodeJobConfig.model_validate(
        {
            "declared_outputs": [
                {
                    "name": "report",
                    "type": "file",
                    "check": {"enabled": True, "prompt": "Check report", "benchmark_file_ref": file_ref},
                }
            ],
        }
    )
    _persist_validation_scope(sqlite_session, node_job=job)
    workflow = _workflow(_graph([]))
    if error:
        with pytest.raises(validator.error, match=error):
            validator.publish(session=sqlite_session, workflow=workflow)
    else:
        validator.publish(session=sqlite_session, workflow=workflow)


@pytest.mark.parametrize(("channel", "valid"), [("slack", True), ("carrier-pigeon", False)])
def test_published_human_contact_channels(
    validator: Validation, sqlite_session: Session, channel: str, valid: bool
) -> None:
    job = WorkflowNodeJobConfig.model_validate({"human_contacts": [{"id": "reviewer", "channel": channel}]})
    _persist_validation_scope(sqlite_session, node_job=job)
    workflow = _workflow(_graph([]))
    if valid:
        validator.publish(session=sqlite_session, workflow=workflow)
    else:
        with pytest.raises(validator.error, match="channel"):
            validator.publish(session=sqlite_session, workflow=workflow)


@pytest.mark.parametrize(
    ("agent_id", "snapshot_id", "error"),
    [
        (None, "snapshot-1", "missing agent binding"),
        ("agent-1", None, "missing config snapshot binding"),
        ("agent-1", "missing", "missing config snapshot"),
    ],
)
def test_publishing_incomplete_inline_bindings_reports_the_missing_dependency(
    validator: Validation, sqlite_session: Session, agent_id: str | None, snapshot_id: str | None, error: str
) -> None:
    job = WorkflowNodeJobConfig()
    binding = _binding(job)
    binding.agent_id = agent_id
    binding.current_snapshot_id = snapshot_id
    _persist_validation_scope(sqlite_session, node_job=job, binding=binding)
    with pytest.raises(validator.error, match=error):
        validator.publish(session=sqlite_session, workflow=_workflow(_graph([])))


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        ({"tools": {"cli_tools": [{"enabled": False, "permission_status": "denied"}]}}, None),
        ({"tools": {"cli_tools": [{"name": "shell", "permission": {"state": "denied"}}]}}, "unauthorized"),
        ({"tools": {"cli_tools": [{"command": "run", "risk_level": "dangerous"}]}}, "dangerous"),
        ({"tools": {"cli_tools": [{"command": "run", "risk_level": "dangerous", "approved": True}]}}, None),
        ({"env": {"variables": [{"name": "TOKEN"}, {"name": "TOKEN"}]}}, "duplicate env/secret name"),
        (
            {
                "env": {
                    "variables": [{"name": "TOKEN"}],
                    "secret_refs": [{"name": "CRED", "permission": {"state": "granted"}}],
                }
            },
            None,
        ),
    ],
)
def test_soul_publication_honors_cli_permission_and_env_names(
    validator: Validation, sqlite_session: Session, settings: dict[str, object], error: str | None
) -> None:
    snapshot = _snapshot()
    snapshot.config_snapshot = AgentSoulConfig.model_validate({**snapshot.config_snapshot_dict, **settings})
    _persist_validation_scope(sqlite_session, node_job=WorkflowNodeJobConfig(), snapshot=snapshot)
    workflow = _workflow(_graph([]))
    if error:
        with pytest.raises(validator.error, match=error):
            validator.publish(session=sqlite_session, workflow=workflow)
    else:
        validator.publish(session=sqlite_session, workflow=workflow)


@pytest.mark.parametrize("nodes", [None, ["old-editor-layout", {"data": 0}, {"id": "unknown", "data": None}]])
def test_historical_graphs_without_typed_nodes_have_no_agent_dependencies(
    validator: Validation, unbound_session: Session, nodes: object
) -> None:
    workflow = _workflow({"nodes": nodes, "edges": []})
    validator.draft(session=unbound_session, workflow=workflow)
    validator.publish(session=unbound_session, workflow=workflow)
