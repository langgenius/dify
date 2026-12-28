"""Direct Agent App references use the same caller identities as Workflow references."""

import json
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from enums.agent import AgentConfigDraftType
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentKind,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentCallCandidateKind,
    AgentCallCandidateRef,
    AgentSoulConfig,
    WorkflowNodeJobConfig,
)
from models.external_agent import ExternalAgentHead
from models.model import App, AppMode
from repositories.agent.agent_app_references import load_calling_apps
from repositories.agent.agent_roster_queries import load_reference_counts_by_agent_id
from repositories.external_agents.asset_repository import ExternalAssetRepository
from tests.helpers.unit.agent_model_factories import make_test_agent, make_test_agent_snapshot
from tests.helpers.unit.model_factories import make_app, make_workflow

_TENANT = str(uuid4())
_EDITOR = str(uuid4())


def _caller(session: Session, name: str, *, tenant: str = _TENANT) -> tuple[Agent, App]:
    app = make_app(app_id=str(uuid4()), tenant_id=tenant, name=name, mode=AppMode.AGENT)
    agent = make_test_agent(
        agent_id=str(uuid4()), tenant_id=tenant, name=f"Agent {name}", app_id=app.id, source=AgentSource.AGENT_APP
    )
    agent.created_by = agent.updated_by = _EDITOR
    session.add_all((app, agent))
    return agent, app


def _draft(session: Session, caller: Agent, soul: AgentSoulConfig, *, private: bool = False) -> None:
    owner = str(uuid4()) if private else None
    session.add(
        AgentConfigDraft(
            agent_id=caller.id,
            tenant_id=caller.tenant_id,
            draft_type=AgentConfigDraftType.DEBUG_BUILD if private else AgentConfigDraftType.DRAFT,
            account_id=owner,
            draft_owner_key=owner or "",
            config_snapshot=soul,
        )
    )


def _snapshot(session: Session, caller: Agent, soul: AgentSoulConfig, *, version: int = 1, seed: bool = False) -> None:
    snapshot = make_test_agent_snapshot(
        snapshot_id=str(uuid4()),
        tenant_id=caller.tenant_id,
        agent_id=caller.id,
        version=version,
        agent_soul=soul,
    )
    snapshot.created_by = _EDITOR
    session.add(snapshot)
    session.add(
        AgentConfigRevision(
            tenant_id=caller.tenant_id,
            agent_id=caller.id,
            current_snapshot_id=snapshot.id,
            previous_snapshot_id=caller.active_config_snapshot_id,
            revision=version,
            operation=AgentConfigRevisionOperation.CREATE_VERSION
            if seed
            else AgentConfigRevisionOperation.PUBLISH_DRAFT,
        )
    )
    caller.active_config_snapshot_id = snapshot.id
    caller.active_config_is_published = not seed


def _node(session: Session, app: App, target: str) -> None:
    workflow = make_workflow(workflow_id=str(uuid4()), tenant_id=app.tenant_id, app_id=app.id, created_by=_EDITOR)
    session.add(workflow)
    session.add(
        WorkflowAgentNodeBinding(
            tenant_id=app.tenant_id,
            app_id=app.id,
            agent_id=target,
            workflow_id=workflow.id,
            workflow_version=workflow.version,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            node_job_config=WorkflowNodeJobConfig(),
        )
    )


# spec: agent-v2-access/count-direct-agent-app-callers-once
def test_dify_references_count_visible_direct_apps_once_across_current_sources(sqlite_session: Session) -> None:
    session = sqlite_session
    target, _ = _caller(session, "Child")
    uses_child = AgentSoulConfig(
        call_agents=[AgentCallCandidateRef(kind=AgentCallCandidateKind.DIFY, agent_id=target.id)]
    )
    _draft(session, target, uses_child)  # A self-reference must not count.
    parent, app = _caller(session, "Parent")
    parent.backing_app_id = str(uuid4())
    _draft(session, parent, uses_child)
    _snapshot(session, parent, uses_child)
    snapshot_only, _ = _caller(session, "Published only")
    _snapshot(session, snapshot_only, uses_child)
    _draft(session, snapshot_only, AgentSoulConfig())
    snapshot_only.active_config_is_published = False  # Draft edits do not unpublish the serving snapshot.
    draft_only, _ = _caller(session, "Draft only")
    _draft(session, draft_only, uses_child)

    private, _ = _caller(session, "Personal build")
    _draft(session, private, uses_child, private=True)
    removed, _ = _caller(session, "Historical only")
    _snapshot(session, removed, uses_child)
    _snapshot(session, removed, AgentSoulConfig(), version=2)
    unpublished, _ = _caller(session, "Unpublished snapshot")
    _snapshot(session, unpublished, uses_child, seed=True)
    archived, _ = _caller(session, "Archived")
    archived.status = AgentStatus.ARCHIVED
    _draft(session, archived, uses_child)
    foreign, _ = _caller(session, "Other tenant", tenant=str(uuid4()))
    _draft(session, foreign, uses_child)
    indirect = make_app(app_id=str(uuid4()), tenant_id=_TENANT, mode=AppMode.WORKFLOW)
    session.add(indirect)
    _node(session, indirect, parent.id)
    session.flush()

    ids = [target.id, str(uuid4())]
    callers = load_calling_apps(session, tenant_id=_TENANT, agent_ids=ids)
    assert set(callers) == {target.id}
    assert sorted(item["agent_id"] for item in callers[target.id]) == sorted(
        [parent.id, snapshot_only.id, draft_only.id]
    )
    visible = load_calling_apps(session, tenant_id=_TENANT, agent_ids=ids, accessible_agent_ids={parent.id})
    (link,) = visible[target.id]
    assert (link["app_id"], link["app_name"], link["agent_id"]) == (app.id, app.name, parent.id)
    assert load_calling_apps(session, tenant_id=_TENANT, agent_ids=ids, accessible_agent_ids=set()) == {}
    assert load_calling_apps(session, tenant_id=_TENANT, agent_ids=ids, kind=AgentCallCandidateKind.EXTERNAL) == {}
    assert load_reference_counts_by_agent_id(session, tenant_id=_TENANT, agent_ids=ids, calling_apps=visible) == {
        target.id: 1
    }

    # The same public App can also own a draft node. A distinct Chatflow contributes one more App.
    _node(session, app, target.id)
    chat = make_app(app_id=str(uuid4()), tenant_id=_TENANT, mode=AppMode.ADVANCED_CHAT)
    session.add(chat)
    _node(session, chat, target.id)
    session.flush()
    counts = load_reference_counts_by_agent_id(session, tenant_id=_TENANT, agent_ids=ids, calling_apps=callers)
    assert counts == {target.id: 4}


# spec: agent-v2-access/count-direct-agent-app-callers-once
def test_external_reference_count_matches_scoped_deletion_preflight(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = ExternalAssetRepository(session_factory=sqlite_session_factory)
    target = str(uuid4())
    soul = AgentSoulConfig(call_agents=[AgentCallCandidateRef(kind=AgentCallCandidateKind.EXTERNAL, agent_id=target)])
    with sqlite_session_factory.begin() as session:
        asset = make_test_agent(agent_id=target, tenant_id=_TENANT)
        asset.agent_kind = AgentKind.EXTERNAL_A2A
        asset.created_by = asset.updated_by = _EDITOR
        session.add_all(
            (asset, ExternalAgentHead(tenant_id=_TENANT, agent_id=target, active_connection_revision_id=str(uuid4())))
        )
        parent, app = _caller(session, "Direct caller")
        _draft(session, parent, soul)
        _snapshot(session, parent, soul)
        hidden, _ = _caller(session, "Inaccessible")
        _draft(session, hidden, soul)
        via_parent = make_app(app_id=str(uuid4()), tenant_id=_TENANT, mode=AppMode.WORKFLOW)
        session.add(via_parent)
        _node(session, via_parent, parent.id)
        allowed = frozenset({app.id, via_parent.id})
        target_only = frozenset({target})
        session.flush()
        # Permission to preview the parent does not grant access to the App.
        assert (
            repo._reference_counts(
                session,
                tenant_id=_TENANT,
                agent_ids=[target],
                app_ids=frozenset({via_parent.id}),
                visible_ids=frozenset({target, parent.id}),
            )
            == {}
        )
        assert repo._reference_counts(session, tenant_id=_TENANT, agent_ids=[target], app_ids=allowed) == {target: 1}
        assert (
            repo._reference_counts(
                session, tenant_id=_TENANT, agent_ids=[target], app_ids=allowed, visible_ids=target_only
            )
            == {}
        )
    # The App itself is readable, but the caller Agent is not in the reader's roster.
    restricted = repo.references(tenant_id=_TENANT, agent_id=target, app_ids=allowed, visible_ids=target_only)
    assert restricted.apps == ()
    (reference,) = repo.references(tenant_id=_TENANT, agent_id=target, app_ids=allowed).apps
    assert (reference.app_id, reference.agent_id, reference.name, reference.mode) == (
        app.id,
        parent.id,
        app.name,
        "agent",
    )
    assert reference.node_ids == ()
    assert repo.references(tenant_id=_TENANT, agent_id=target, app_ids=frozenset()).apps == ()
    with sqlite_session_factory.begin() as session:
        _node(session, app, target)
        session.flush()
        assert repo._reference_counts(session, tenant_id=_TENANT, agent_ids=[target], app_ids=allowed) == {target: 1}
    (combined,) = repo.references(tenant_id=_TENANT, agent_id=target, app_ids=allowed).apps
    assert combined.agent_id == parent.id
    assert combined.node_ids == ("agent-node",)


def test_damaged_draft_keeps_only_valid_caller_references(sqlite_session: Session) -> None:
    """A bad sibling cannot hide valid references or grant a reference through unknown fields."""
    parent, _ = _caller(sqlite_session, "Parent")
    _draft(sqlite_session, parent, AgentSoulConfig())
    sqlite_session.flush()
    valid, malformed = str(uuid4()), str(uuid4())
    raw = json.dumps(
        {
            "call_agents": [
                {"kind": "dify", "agent_id": valid.upper()},
                {"kind": "dify", "agent_id": malformed, "unexpected": True},
                {"kind": "dify", "agent_id": "invalid"},
                None,
            ]
        }
    )
    sqlite_session.execute(
        text("UPDATE agent_config_drafts SET config_snapshot = :snapshot WHERE agent_id = :parent"),
        {"snapshot": raw, "parent": parent.id},
    )
    callers = load_calling_apps(sqlite_session, tenant_id=_TENANT, agent_ids=[valid, malformed])
    assert set(callers) == {valid}
    assert [row["agent_id"] for row in callers[valid]] == [parent.id]
