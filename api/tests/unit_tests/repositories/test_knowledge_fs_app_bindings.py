"""Exercise the published Workflow's Agent bindings using a real database session."""

from dify_agent.protocol.knowledge_fs import KnowledgeFsBinding
from sqlalchemy.orm import Session

from models.agent import AgentConfigSnapshot, WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.workflow import Workflow
from repositories.knowledge_fs_app_bindings import collect_workflow_agent_knowledge_space_ids

SPACE = "00000000-0000-4000-8000-000000000001"
BINDING = KnowledgeFsBinding(id="docs", control_space_id=SPACE, name="产品说明")
SOUL = AgentSoulConfig.model_validate({"knowledge": {"spaces": [BINDING.model_dump()]}})


def test_workflow_space_union_reads_frozen_snapshots_not_graph_soul(sqlite_session: Session) -> None:
    other_space = KnowledgeFsBinding(id="other", control_space_id="00000000-0000-4000-8000-000000000009", name="other")
    other_soul = AgentSoulConfig.model_validate({"knowledge": {"spaces": [other_space.model_dump()]}})

    def binding(node_id: str, agent_id: str, snapshot_id: str, workflow_version: str) -> WorkflowAgentNodeBinding:
        return WorkflowAgentNodeBinding(
            tenant_id="tenant",
            app_id="app",
            workflow_id="workflow",
            workflow_version=workflow_version,
            node_id=node_id,
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id=agent_id,
            current_snapshot_id=snapshot_id,
            node_job_config=WorkflowNodeJobConfig(),
        )

    sqlite_session.add_all(
        [
            AgentConfigSnapshot(
                id="snapshot-1", tenant_id="tenant", agent_id="agent-1", version=1, config_snapshot=SOUL
            ),
            AgentConfigSnapshot(
                id="snapshot-2", tenant_id="tenant", agent_id="agent-2", version=1, config_snapshot=SOUL
            ),
            # A newer snapshot of agent-1 that the published binding does not point at.
            AgentConfigSnapshot(
                id="snapshot-1-newer", tenant_id="tenant", agent_id="agent-1", version=2, config_snapshot=other_soul
            ),
            AgentConfigSnapshot(
                id="snapshot-draft", tenant_id="tenant", agent_id="agent-3", version=1, config_snapshot=other_soul
            ),
            binding("node-1", "agent-1", "snapshot-1", "published"),
            binding("node-2", "agent-2", "snapshot-2", "published"),
            # The draft copy of the same workflow binds a different Agent.
            binding("node-1", "agent-3", "snapshot-draft", "draft"),
        ]
    )
    sqlite_session.flush()

    workflow = Workflow(tenant_id="tenant", app_id="app", id="workflow", version="published")
    assert collect_workflow_agent_knowledge_space_ids(session=sqlite_session, workflow=workflow) == (SPACE,)
