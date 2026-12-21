"""Workspace Skill membership and published archive ownership across Agent versions."""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.skill import Skill, SkillVersion, SkillVersionManifest
from models.tools import ToolFile
from repositories.agent.agent_config_repository import AgentConfigRepository
from services.agent.config_assets_store import WorkspaceSkillSelection
from tests.helpers.unit.agent_model_factories import add_bound_workspace_skill, make_test_agent


@pytest.mark.parametrize("mismatch", ["agent-tenant", "skill-tenant", "version-skill", "file-tenant"])
def test_workspace_skill_rejects_inconsistent_ownership(
    sqlite_session_factory: sessionmaker[Session], mismatch: str
) -> None:
    """A valid binding must not expose a version owned by a different Skill or workspace."""
    agent = make_test_agent()
    tenant_id = agent.tenant_id
    other_tenant = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add(agent)
        file = add_bound_workspace_skill(session, agent=agent, snapshot_id=None, name="bound")
        session.flush()
        skill = session.scalars(select(Skill)).one()
        if mismatch == "agent-tenant":
            agent.tenant_id = other_tenant
        elif mismatch == "skill-tenant":
            skill.tenant_id = other_tenant
        elif mismatch == "version-skill":
            other = Skill(tenant_id=tenant_id, name="unbound", display_name="Unbound")
            session.add(other)
            session.flush()
            session.scalars(select(SkillVersion)).one().skill_id = other.id
        else:
            file.tenant_id = other_tenant

    store = AgentConfigRepository(session_factory=sqlite_session_factory)
    selection = WorkspaceSkillSelection(
        tenant_id=tenant_id, agent_id=agent.id, include_draft=True, config_snapshot_id=None
    )
    assert store.read_workspace_skills(selection) == ()


# spec: agent-v2-skills/publish-a-new-version-of-an-already-bound-skill
def test_historical_binding_tracks_the_skills_latest_published_version(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A snapshot pins membership, but a new Skill publication changes its archive and public metadata."""
    agent = make_test_agent()
    agent.active_config_snapshot_id = "new-snapshot"
    with sqlite_session_factory.begin() as session:
        session.add(agent)
        add_bound_workspace_skill(session, agent=agent, snapshot_id="older-snapshot", name="original")
        session.flush()
        skill = session.scalars(select(Skill)).one()
        file = ToolFile(
            tenant_id=agent.tenant_id,
            user_id="account-1",
            conversation_id=None,
            name="published.zip",
            file_key="tools/republished.zip",
            mimetype="application/zip",
            size=456,
        )
        next_version = SkillVersion(
            id=str(uuid4()),
            skill_id=skill.id,
            version_number=2,
            archive_tool_file_id=file.id,
            archive_size=file.size,
            hash_code="republished",
            manifest=SkillVersionManifest(files=[], name="published", description="Updated"),
        )
        session.add_all([file, next_version])
        skill.latest_published_version_id = next_version.id
        skill.name = "unpublished-edit"

    store = AgentConfigRepository(session_factory=sqlite_session_factory)
    selection = WorkspaceSkillSelection(
        tenant_id=agent.tenant_id, agent_id=agent.id, include_draft=False, config_snapshot_id="older-snapshot"
    )
    (selected,) = store.read_workspace_skills(selection)
    assert (selected.tool_file_id, selected.archive.storage_key) == (file.id, "tools/republished.zip")
    assert selected.published is not None
    assert (selected.version_id, selected.hash, selected.published.name) == (
        next_version.id,
        "republished",
        "published",
    )
    assert store.read_workspace_skills(replace(selection, config_snapshot_id=None)) == ()
