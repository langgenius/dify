"""Read Agent composer state without mutating stored drafts."""

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from models.agent import AgentConfigDraft, AgentConfigDraftType, AgentScope
from repositories.agent.agent_app_composer_queries import composer_identity, read_composer_state
from repositories.agent.agent_roster_queries import project_agent_draft_summary
from services.agent.app_composer_store import AgentComposerSnapshotMissingError
from services.entities.agent_entities import AgentSoulConfig, ComposerSaveStrategy
from tests.helpers.unit.agent_model_factories import make_test_agent, make_test_agent_snapshot


@pytest.mark.parametrize("scope", [AgentScope.ROSTER, AgentScope.WORKFLOW_ONLY])
@pytest.mark.parametrize("draft_state", ["missing", "current", "stale"])
def test_read_composer_state_never_persists_draft_changes(
    sqlite_session: Session, scope: AgentScope, draft_state: str
) -> None:
    session = sqlite_session
    agent = make_test_agent(scope=scope)
    agent.active_config_snapshot_id = "snapshot-2"
    agent.active_config_is_published = True
    snapshot = make_test_agent_snapshot(
        snapshot_id="snapshot-2",
        version=2,
        agent_soul=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "snapshot"}}),
    )
    draft = None
    session.add_all([agent, snapshot])
    if draft_state != "missing":
        draft = AgentConfigDraft(
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            draft_owner_key="",
            base_snapshot_id="snapshot-1" if draft_state == "stale" else snapshot.id,
            config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "draft edit"}}),
            created_by="account-1",
            updated_by="account-1",
        )
        session.add(draft)
    session.commit()
    original_draft = project_agent_draft_summary(draft) if draft is not None else None
    original_agent = composer_identity(agent)
    original_config = draft.config_snapshot_dict if draft is not None else None
    flushes: list[str] = []
    event.listen(session, "before_flush", lambda *_args: flushes.append("flush"))

    for _ in range(3):
        result = read_composer_state(session, agent=agent)
        expected_prompt = (
            "snapshot"
            if draft_state == "missing" or (scope == AgentScope.WORKFLOW_ONLY and draft_state == "stale")
            else "draft edit"
        )
        assert AgentSoulConfig.model_validate(result.agent_soul).prompt.system_prompt == expected_prompt
        assert result.draft == original_draft
        assert result.agent == original_agent
        assert result.active_config_is_published is True
        assert result.save_options == (ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,)
        assert not session.new
        assert not session.dirty
    session.commit()
    assert flushes == []
    persisted = session.scalars(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent.id)).all()
    assert len(persisted) == (0 if draft is None else 1)
    if draft is not None:
        session.refresh(draft)
        assert project_agent_draft_summary(draft) == original_draft
        assert draft.config_snapshot_dict == original_config


@pytest.mark.parametrize("snapshot_state", ["no_pointer", "missing", "wrong_tenant", "wrong_agent"])
def test_read_composer_state_requires_owned_snapshot_without_draft(
    sqlite_session: Session, snapshot_state: str
) -> None:
    agent = make_test_agent()
    agent.active_config_snapshot_id = None if snapshot_state == "no_pointer" else "snapshot-1"
    sqlite_session.add(agent)
    if snapshot_state in {"wrong_tenant", "wrong_agent"}:
        sqlite_session.add(
            make_test_agent_snapshot(
                tenant_id="other-tenant" if snapshot_state == "wrong_tenant" else agent.tenant_id,
                agent_id="other-agent" if snapshot_state == "wrong_agent" else agent.id,
            )
        )
    sqlite_session.commit()
    with pytest.raises(AgentComposerSnapshotMissingError):
        read_composer_state(sqlite_session, agent=agent)
    assert not sqlite_session.new
    assert not sqlite_session.dirty


def test_read_composer_state_does_not_select_personal_build_draft(sqlite_session: Session) -> None:
    agent = make_test_agent()
    snapshot = make_test_agent_snapshot()
    agent.active_config_snapshot_id = snapshot.id
    build_draft = AgentConfigDraft(
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
        account_id="account-1",
        draft_owner_key="account-1",
        config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "private build"}}),
    )
    sqlite_session.add_all([agent, snapshot, build_draft])
    sqlite_session.commit()
    result = read_composer_state(sqlite_session, agent=agent)
    assert result.draft is None
    assert result.agent_soul == snapshot.config_snapshot_dict
    assert not sqlite_session.new
    assert not sqlite_session.dirty
