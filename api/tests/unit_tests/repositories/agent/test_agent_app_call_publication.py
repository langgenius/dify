"""Exercise the direct Agent App publication gate in its actual write transaction."""

from dataclasses import dataclass
from functools import partial
from typing import NoReturn
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.model import App
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.knowledge_fs_app_bindings import stage_published_agent_knowledge_bindings
from services.agent_call_publication import CallAgentFindingReason, CallAgentPublicationError, PublicationCheckStatus
from services.evaluation_service import EvaluationService
from tests.unit_tests.controllers.console.agent import test_api_access as api_access_tests
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

harness = api_access_tests.harness


def _soul(**values: object) -> AgentSoulConfig:
    """Use a real configured model so delegation is the publication concern."""
    return AgentSoulConfig.model_validate(
        {
            "model": {"plugin_id": "langgenius/openai", "model_provider": "openai", "model": "gpt-test"},
            **values,
        }
    )


def _unexpected_knowledge_load() -> NoReturn:
    """Empty publication bindings must not initialize an external KnowledgeFS integration."""
    raise AssertionError("This configuration has no KnowledgeFS bindings")


@dataclass(frozen=True)
class PublicationState:
    harness: Harness
    repository: AgentAppRepository
    agent_id: str
    app_id: str
    snapshot_id: str
    draft_id: str

    def set_draft(self, soul: AgentSoulConfig) -> None:
        """Stage an already-saved draft without changing the existing published release."""
        with self.harness.sessions.begin() as session:
            session.get_one(AgentConfigDraft, self.draft_id).config_snapshot = soul

    def assert_unchanged(self, soul: AgentSoulConfig) -> None:
        """Verify a failed publication retained the draft, release history and access settings."""
        with self.harness.sessions() as session:
            assert session.get_one(Agent, self.agent_id).active_config_snapshot_id == self.snapshot_id
            assert (
                AgentSoulConfig.model_validate(session.get_one(AgentConfigDraft, self.draft_id).config_snapshot_dict)
                == soul
            )
            assert list(
                session.scalars(select(AgentConfigSnapshot.id).where(AgentConfigSnapshot.agent_id == self.agent_id))
            ) == [self.snapshot_id]
            assert (
                len(
                    list(
                        session.scalars(
                            select(AgentConfigRevision.id).where(AgentConfigRevision.agent_id == self.agent_id)
                        )
                    )
                )
                == 1
            )
            app = session.get_one(App, self.app_id)
            assert app.enable_api is False
            assert app.enable_site is False


@pytest.fixture
def publication(harness: Harness) -> PublicationState:
    """Persist a publish-visible release and a separately editable shared draft."""
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        snapshot = AgentConfigSnapshot(
            tenant_id=harness.tenant_id, agent_id=agent_id, version=1, config_snapshot=_soul()
        )
        session.add(snapshot)
        session.flush()
        agent = session.get_one(Agent, agent_id)
        agent.active_config_snapshot_id = snapshot.id
        agent.active_config_has_model = True
        draft = AgentConfigDraft(
            tenant_id=harness.tenant_id,
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            draft_owner_key="",
            base_snapshot_id=snapshot.id,
            config_snapshot=_soul(),
        )
        session.add_all(
            [
                draft,
                AgentConfigRevision(
                    tenant_id=harness.tenant_id,
                    agent_id=agent_id,
                    current_snapshot_id=snapshot.id,
                    revision=1,
                    operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                ),
            ]
        )
        session.flush()
        state = PublicationState(
            harness,
            AgentAppRepository(
                session_factory=harness.sessions,
                stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
                stage_publication_bindings=partial(
                    stage_published_agent_knowledge_bindings, load_stager=_unexpected_knowledge_load
                ),
            ),
            agent_id,
            app_id,
            snapshot.id,
            draft.id,
        )
    return state


@pytest.mark.parametrize("prompt_only", [False, True], ids=["unmentioned-candidate", "removed-candidate-token"])
def test_direct_publish_blocks_all_invalid_references_without_changing_release(
    publication: PublicationState, prompt_only: bool
) -> None:
    missing = str(uuid4())
    soul = _soul(
        prompt={"system_prompt": f"Ask [§agent:{missing}:Retained reference§]" if prompt_only else "Ordinary prompt"},
        call_agents=[] if prompt_only else [{"agent_id": missing, "kind": "dify"}],
    )
    publication.set_draft(soul)
    source = publication.repository.prepare_publication(
        tenant_id=publication.harness.tenant_id, agent_id=publication.agent_id
    )
    with pytest.raises(CallAgentPublicationError):
        publication.repository.publish_composer(
            tenant_id=publication.harness.tenant_id,
            agent_id=publication.agent_id,
            account_id=publication.harness.account_id,
            source=source,
            version_note="Must not publish",
        )
    publication.assert_unchanged(soul)


def _published_target(publication: PublicationState, *, dirty_cycle: bool) -> str:
    """Persist a valid published target, optionally with an indirect cycle and invalid later draft."""
    with publication.harness.sessions.begin() as session:
        target = Agent(
            tenant_id=publication.harness.tenant_id,
            name="Child release",
            scope=AgentScope.ROSTER,
            source=AgentSource.ROSTER,
            active_config_has_model=True,
        )
        session.add(target)
        session.flush()
        snapshot = AgentConfigSnapshot(
            tenant_id=publication.harness.tenant_id,
            agent_id=target.id,
            version=1,
            config_snapshot=_soul(
                call_agents=[{"agent_id": publication.agent_id, "kind": "dify"}] if dirty_cycle else []
            ),
        )
        session.add(snapshot)
        session.flush()
        target.active_config_snapshot_id = snapshot.id
        target.active_config_is_published = not dirty_cycle
        if dirty_cycle:
            session.add(
                AgentConfigDraft(
                    tenant_id=publication.harness.tenant_id,
                    agent_id=target.id,
                    draft_type=AgentConfigDraftType.DRAFT,
                    account_id=None,
                    draft_owner_key="",
                    base_snapshot_id=snapshot.id,
                    config_snapshot=_soul(call_agents=[{"agent_id": str(uuid4()), "kind": "dify"}]),
                )
            )
        return target.id


def test_publication_rechecks_target_after_source_preparation(publication: PublicationState) -> None:
    target_id = _published_target(publication, dirty_cycle=False)
    soul = _soul(call_agents=[{"agent_id": target_id, "kind": "dify"}])
    publication.set_draft(soul)
    source = publication.repository.prepare_publication(
        tenant_id=publication.harness.tenant_id, agent_id=publication.agent_id
    )
    with publication.harness.sessions.begin() as session:
        session.get_one(Agent, target_id).status = AgentStatus.ARCHIVED
    with pytest.raises(CallAgentPublicationError):
        publication.repository.publish_composer(
            tenant_id=publication.harness.tenant_id,
            agent_id=publication.agent_id,
            account_id=publication.harness.account_id,
            source=source,
            version_note=None,
        )
    publication.assert_unchanged(soul)


def test_incomplete_target_read_rolls_back_publication_without_claiming_deletion(publication: PublicationState) -> None:
    target_id = _published_target(publication, dirty_cycle=False)
    soul = _soul(call_agents=[{"agent_id": target_id, "kind": "dify"}])
    publication.set_draft(soul)
    source = publication.repository.prepare_publication(
        tenant_id=publication.harness.tenant_id, agent_id=publication.agent_id
    )
    failed_reads: list[str] = []

    def fail_target_read(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        """Fail the actual catalog read after the publisher has locked and compared its source."""
        if "FROM agents" in statement and "agents.id IN" in statement:
            failed_reads.append(statement)
            raise OperationalError("target read unavailable", {}, RuntimeError("Database read unavailable"))

    engine = publication.harness.sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", fail_target_read)
    try:
        with pytest.raises(CallAgentPublicationError) as rejected:
            publication.repository.publish_composer(
                tenant_id=publication.harness.tenant_id,
                agent_id=publication.agent_id,
                account_id=publication.harness.account_id,
                source=source,
                version_note=None,
            )
    finally:
        event.remove(engine, "before_cursor_execute", fail_target_read)
    assert len(failed_reads) == 1
    assert rejected.value.report.status == PublicationCheckStatus.INCOMPLETE
    assert {finding.reason for finding in rejected.value.report.findings} == {CallAgentFindingReason.CHECK_INCOMPLETE}
    publication.assert_unchanged(soul)


def test_publication_ignores_target_dirty_draft_and_permits_indirect_cycle(publication: PublicationState) -> None:
    target_id = _published_target(publication, dirty_cycle=True)
    soul = _soul(call_agents=[{"agent_id": target_id, "kind": "dify"}])
    publication.set_draft(soul)
    source = publication.repository.prepare_publication(
        tenant_id=publication.harness.tenant_id, agent_id=publication.agent_id
    )
    result = publication.repository.publish_composer(
        tenant_id=publication.harness.tenant_id,
        agent_id=publication.agent_id,
        account_id=publication.harness.account_id,
        source=source,
        version_note="Direct dependency checked",
    )
    assert result.active_config_snapshot_id != publication.snapshot_id
    with publication.harness.sessions() as session:
        published = session.get_one(AgentConfigSnapshot, result.active_config_snapshot_id)
        assert AgentSoulConfig.model_validate(published.config_snapshot_dict) == soul


def test_ordinary_draft_save_keeps_an_invalid_reference_editable(publication: PublicationState) -> None:
    token = f"[§agent:{uuid4()}:Removed candidate§]"
    publication.set_draft(_soul(prompt={"system_prompt": token}))
    edited = _soul(prompt={"system_prompt": f"New instructions {token}"})
    saved = publication.repository.save_composer(
        tenant_id=publication.harness.tenant_id,
        agent_id=publication.agent_id,
        account_id=publication.harness.account_id,
        soul=edited,
    )
    assert saved.agent_soul["prompt"] == edited.prompt.model_dump(mode="json")
    publication.assert_unchanged(edited)
