"""Admission-to-persistence mappings reject client session generation authority."""

from uuid import UUID

from models.agent_config_entities import WorkflowNodeJobConfig
from services.agent.session_policy import merge_workflow_agent_session_policy

_GENERATION = "00000000-0000-4000-8000-000000000001"
_FORGED_GENERATION = "00000000-0000-4000-8000-000000000002"


def test_omitted_mode_preserves_saved_policy_and_discards_client_generation() -> None:
    previous = WorkflowNodeJobConfig(continue_agent_session=False, session_generation=_GENERATION)
    requested = WorkflowNodeJobConfig(workflow_prompt="Updated task", session_generation=_FORGED_GENERATION)
    result = merge_workflow_agent_session_policy(previous=previous, node_job=requested, requested_enabled=None)
    assert result.continue_agent_session is False
    assert result.session_generation == _GENERATION
    assert result.workflow_prompt == "Updated task"
    assert requested.session_generation == _FORGED_GENERATION


def test_policy_change_generates_a_new_uuid_without_accepting_the_echoed_value() -> None:
    result = merge_workflow_agent_session_policy(
        previous=WorkflowNodeJobConfig(session_generation=_GENERATION),
        node_job=WorkflowNodeJobConfig(continue_agent_session=False, session_generation=_FORGED_GENERATION),
        requested_enabled=False,
    )
    assert result.continue_agent_session is False
    assert str(UUID(result.session_generation)) == result.session_generation
    assert result.session_generation not in {_GENERATION, _FORGED_GENERATION}
