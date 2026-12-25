"""Persisted delegation configuration across publish, Workflow reuse and restore."""

from http import HTTPStatus
from uuid import uuid4

import pytest
from sqlalchemy import text

from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.workflow import Workflow
from tests.unit_tests.controllers.console.agent import test_api_access as api_access_tests
from tests.unit_tests.controllers.console.agent.test_api_access import Harness, NodeComposerTarget

harness = api_access_tests.harness
node_composer_target = api_access_tests.node_composer_target


def _native_candidate(harness: Harness) -> str:
    """Store a published roster target under the editor's workspace."""
    with harness.sessions.begin() as session:
        agent = Agent(
            name=f"Published target {uuid4()}",
            tenant_id=harness.tenant_id,
            source=AgentSource.ROSTER,
            scope=AgentScope.ROSTER,
            created_by=harness.account_id,
            active_config_has_model=True,
        )
        session.add(agent)
        session.flush()
        snapshot = AgentConfigSnapshot(
            agent_id=agent.id,
            tenant_id=harness.tenant_id,
            version=1,
            config_snapshot=AgentSoulConfig.model_validate(
                {
                    "model": {
                        "plugin_id": "langgenius/openai",
                        "model_provider": "openai",
                        "model": "gpt-test",
                    }
                }
            ),
        )
        session.add(snapshot)
        session.flush()
        agent.active_config_snapshot_id = snapshot.id
        return agent.id


def _save_body(revision: str, soul: dict[str, object]) -> dict[str, object]:
    """Build a revision-bearing save for the shared Agent Composer."""
    return {
        "variant": "agent_app",
        "save_strategy": "save_to_current_version",
        "expected_config_revision": revision,
        "agent_soul": soul,
    }


@pytest.mark.parametrize("node_composer_target", ["workflow"], indirect=True)
def test_publish_reads_the_same_delegation_in_workflow_and_restore_fences_stale_writes(
    harness: Harness, node_composer_target: NodeComposerTarget
) -> None:
    """Publish real config, reuse it through a Workflow job and restore it without reopening stale writes."""
    agent_id, _ = harness.create_agent()
    with harness.sessions.begin() as session:
        initial_snapshot = AgentConfigSnapshot(
            agent_id=agent_id, tenant_id=harness.tenant_id, version=1, config_snapshot=AgentSoulConfig()
        )
        session.add(initial_snapshot)
        session.flush()
        session.get_one(Agent, agent_id).active_config_snapshot_id = initial_snapshot.id
        # Store the historical JSON shape without passing it through today's serializer.
        session.execute(
            text("UPDATE agent_config_snapshots SET config_snapshot = :soul WHERE id = :snapshot_id"),
            {"soul": "{}", "snapshot_id": initial_snapshot.id},
        )
    candidate_id = _native_candidate(harness)
    token = f"[§agent:{candidate_id}:Published target§]"
    prompt = f"Ask {token}. Verify with {token}."
    agent_path = f"/console/api/agent/{agent_id}"
    path = f"{agent_path}/composer"
    initial_response = harness.client.get(path, headers=harness.headers)
    assert initial_response.status_code == HTTPStatus.OK, initial_response.get_json()
    initial = initial_response.get_json()
    assert initial["agent_soul"]["call_agents"] == []
    assert initial["agent_soul"]["allow_temporary_agents"] is False

    saved = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_body(
            initial["config_revision"],
            {
                "prompt": {"system_prompt": prompt},
                "model": {
                    "plugin_id": "langgenius/openai",
                    "model_provider": "langgenius/openai/openai",
                    "model": "gpt-4o",
                },
                "allow_temporary_agents": True,
            },
        ),
    )
    assert saved.status_code == HTTPStatus.OK, saved.get_json()
    response = saved.get_json()
    configured = response["agent_soul"]
    assert configured["call_agents"] == [{"agent_id": candidate_id, "kind": "dify"}]
    assert configured["prompt"]["system_prompt"] == prompt
    assert configured["allow_temporary_agents"] is True
    assert response["invalid_call_agent_ids"] == []

    published = harness.client.post(f"{agent_path}/publish", headers=harness.headers, json={})
    assert published.status_code == HTTPStatus.OK, published.get_json()
    version_id = published.get_json()["active_config_snapshot_id"]
    version_path = f"{agent_path}/versions/{version_id}"
    version = harness.client.get(version_path, headers=harness.headers)
    assert version.status_code == HTTPStatus.OK, version.get_json()
    assert version.get_json()["config_snapshot"] == configured

    with harness.sessions.begin() as session:
        session.add(
            WorkflowAgentNodeBinding(
                tenant_id=harness.tenant_id,
                app_id=node_composer_target.app_id,
                workflow_id=node_composer_target.workflow_id,
                workflow_version=Workflow.VERSION_DRAFT,
                node_id="node-1",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                agent_id=agent_id,
                current_snapshot_id=version_id,
                node_job_config=WorkflowNodeJobConfig(workflow_prompt="Original task"),
            )
        )
    node_path = node_composer_target.path
    workflow = harness.client.get(node_path, headers=harness.headers)
    assert workflow.status_code == HTTPStatus.OK, workflow.get_json()
    assert workflow.get_json()["agent_soul"] == configured
    edited_job = harness.client.put(
        node_path,
        headers=harness.headers,
        json={
            "variant": "workflow",
            "save_strategy": "node_job_only",
            "node_job": {"workflow_prompt": "New task"},
        },
    )
    assert edited_job.status_code == HTTPStatus.OK, edited_job.get_json()
    assert edited_job.get_json()["node_job"]["workflow_prompt"] == "New task"
    assert edited_job.get_json()["agent_soul"] == configured

    draft = harness.client.get(path, headers=harness.headers).get_json()
    without_candidate: dict[str, object] = {**configured, "call_agents": [], "allow_temporary_agents": False}
    removed = harness.client.put(
        path, headers=harness.headers, json=_save_body(draft["config_revision"], without_candidate)
    )
    assert removed.status_code == HTTPStatus.OK, removed.get_json()
    assert removed.get_json()["invalid_call_agent_ids"] == [candidate_id]
    assert removed.get_json()["agent_soul"]["prompt"]["system_prompt"] == prompt

    restored = harness.client.post(f"{version_path}/restore", headers=harness.headers)
    assert restored.status_code == HTTPStatus.OK, restored.get_json()
    restored_draft = harness.client.get(path, headers=harness.headers).get_json()
    assert restored_draft["config_revision"] != removed.get_json()["config_revision"]
    assert restored_draft["agent_soul"] == configured
    assert restored_draft["invalid_call_agent_ids"] == []
    stale = harness.client.put(
        path,
        headers=harness.headers,
        json=_save_body(removed.get_json()["config_revision"], without_candidate),
    )
    assert stale.status_code == HTTPStatus.CONFLICT, stale.get_json()
    assert harness.client.get(path, headers=harness.headers).get_json()["agent_soul"] == configured
