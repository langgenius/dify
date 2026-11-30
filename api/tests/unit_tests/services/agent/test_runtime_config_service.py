from datetime import datetime

import pytest
from sqlalchemy.orm import Session

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentScope,
    AgentSource,
    AgentWorkingResourceStatus,
    AgentWorkspaceBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.model import App, Conversation
from services.agent.errors import AgentVersionNotFoundError
from services.agent.runtime_config_service import AgentRuntimeConfigService


def _soul(prompt: str) -> AgentSoulConfig:
    """Build a valid Soul whose prompt identifies the selected generation."""
    return AgentSoulConfig.model_validate(
        {
            "prompt": {"system_prompt": prompt},
            "app_features": {"suggested_questions_after_answer": {"enabled": True}},
        }
    )


@pytest.fixture
def published_soul(sqlite_session: Session) -> AgentSoulConfig:
    """Stage a published Agent and its active snapshot in the caller's transaction."""
    soul = _soul("published")
    sqlite_session.add_all(
        [
            Agent(
                id="agent-1",
                tenant_id="tenant-1",
                name="Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                app_id="app-1",
                active_config_snapshot_id="published-snapshot",
            ),
            AgentConfigSnapshot(
                id="published-snapshot",
                tenant_id="tenant-1",
                agent_id="agent-1",
                version=2,
                config_snapshot=soul,
            ),
        ]
    )
    sqlite_session.flush()
    return soul


def _resolve(
    session: Session,
    *,
    binding_id: str | None = None,
    account_id: str | None = None,
    use_debug_draft: bool = False,
) -> AgentSoulConfig | None:
    """Resolve the admitted app and conversation in the fixture's open transaction."""
    return AgentRuntimeConfigService(session).resolve_conversation_soul(
        app_model=App(id="app-1", tenant_id="tenant-1"),
        conversation=Conversation(id="conversation-1", agent_workspace_binding_id=binding_id),
        account_id=account_id,
        use_debug_draft=use_debug_draft,
    )


def _binding(
    *,
    version_id: str,
    version_kind: AgentConfigVersionKind,
    tenant_id: str = "tenant-1",
    app_id: str = "app-1",
) -> AgentWorkspaceBinding:
    """Build a historical binding for the requested generation."""
    return AgentWorkspaceBinding(
        id="binding-1",
        tenant_id=tenant_id,
        app_id=app_id,
        workspace_id="workspace-1",
        backend_binding_ref="binding-ref-1",
        agent_id="agent-1",
        agent_config_version_id=version_id,
        agent_config_version_kind=version_kind,
        status=AgentWorkingResourceStatus.RETIRED,
    )


@pytest.mark.parametrize("has_mapping", [False, True])
def test_debug_without_current_draft_falls_back_to_published_soul(
    sqlite_session: Session, published_soul: AgentSoulConfig, has_mapping: bool
) -> None:
    """Missing mappings or drafts fall through without committing the caller's transaction."""
    if has_mapping:
        sqlite_session.add(
            AgentDebugConversation(
                tenant_id="tenant-1",
                app_id="app-1",
                account_id="account-1",
                conversation_id="conversation-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DRAFT,
            )
        )
    sqlite_session.flush()
    transaction = sqlite_session.get_transaction()
    assert transaction is not None

    assert _resolve(sqlite_session, account_id="account-1", use_debug_draft=True) == published_soul
    assert sqlite_session.get_transaction() is transaction
    assert transaction.is_active


def test_normal_debug_draft_ignores_newer_account_owned_draft(sqlite_session: Session) -> None:
    """A normal debug mapping resolves the shared draft even if a newer row has an owner."""
    shared_soul = _soul("shared draft")
    sqlite_session.add_all(
        [
            AgentDebugConversation(
                tenant_id="tenant-1",
                app_id="app-1",
                account_id="account-1",
                conversation_id="conversation-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DRAFT,
            ),
            AgentConfigDraft(
                tenant_id="tenant-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DRAFT,
                config_snapshot=shared_soul,
                updated_at=datetime(2026, 1, 1),
            ),
            AgentConfigDraft(
                tenant_id="tenant-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DRAFT,
                account_id="account-2",
                draft_owner_key="account-2",
                config_snapshot=_soul("malformed account-owned draft"),
                updated_at=datetime(2026, 1, 2),
            ),
        ]
    )
    sqlite_session.flush()

    assert _resolve(sqlite_session, account_id="account-1", use_debug_draft=True) == shared_soul


@pytest.mark.parametrize(
    ("account_id", "use_debug_draft", "expected_prompt"),
    [
        ("account-1", True, "personal build draft"),
        ("account-2", True, "historical snapshot"),
        ("account-1", False, "historical snapshot"),
        (None, True, "historical snapshot"),
    ],
)
@pytest.mark.usefixtures("published_soul")
def test_conversation_soul_prefers_only_current_debug_account_over_bound_snapshot(
    sqlite_session: Session,
    account_id: str | None,
    use_debug_draft: bool,
    expected_prompt: str,
) -> None:
    """Only the scoped debugger uses the current draft ahead of a retired binding and published Soul."""
    sqlite_session.add_all(
        [
            _binding(version_id="old-snapshot", version_kind=AgentConfigVersionKind.SNAPSHOT),
            AgentConfigSnapshot(
                id="old-snapshot",
                tenant_id="tenant-1",
                agent_id="agent-1",
                version=1,
                config_snapshot=_soul("historical snapshot"),
            ),
            AgentDebugConversation(
                tenant_id="tenant-1",
                app_id="app-1",
                account_id="account-1",
                conversation_id="conversation-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
            ),
            AgentDebugConversation(
                tenant_id="tenant-1",
                app_id="app-1",
                account_id="account-2",
                conversation_id="conversation-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
            ),
            AgentConfigDraft(
                tenant_id="tenant-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id="account-1",
                draft_owner_key="account-1",
                config_snapshot=_soul("personal build draft"),
            ),
        ]
    )
    sqlite_session.flush()
    sqlite_session.expire_all()

    assert _resolve(
        sqlite_session, binding_id="binding-1", account_id=account_id, use_debug_draft=use_debug_draft
    ) == _soul(expected_prompt)


@pytest.mark.parametrize("version_kind", [AgentConfigVersionKind.SNAPSHOT, AgentConfigVersionKind.DRAFT])
@pytest.mark.parametrize(
    "scope",
    [
        "missing_binding",
        "foreign_binding_tenant",
        "foreign_app",
        "foreign_agent",
        "foreign_version_tenant",
        "missing_version",
    ],
)
def test_invalid_binding_chain_falls_back_to_published_soul(
    sqlite_session: Session,
    published_soul: AgentSoulConfig,
    version_kind: AgentConfigVersionKind,
    scope: str,
) -> None:
    """A binding and its saved generation must both be visible in the conversation's owner scope."""
    if scope != "missing_binding":
        sqlite_session.add(
            _binding(
                version_id="bound-version",
                version_kind=version_kind,
                tenant_id="other-tenant" if scope == "foreign_binding_tenant" else "tenant-1",
                app_id="other-app" if scope == "foreign_app" else "app-1",
            )
        )

    if scope != "missing_version":
        owner = "other-agent" if scope == "foreign_agent" else "agent-1"
        version_tenant = "other-tenant" if scope == "foreign_version_tenant" else "tenant-1"
        if version_kind == AgentConfigVersionKind.SNAPSHOT:
            sqlite_session.add(
                AgentConfigSnapshot(
                    id="bound-version",
                    tenant_id=version_tenant,
                    agent_id=owner,
                    version=1,
                    config_snapshot=_soul("unavailable version"),
                )
            )
        else:
            sqlite_session.add(
                AgentConfigDraft(
                    id="bound-version",
                    tenant_id=version_tenant,
                    agent_id=owner,
                    draft_type=AgentConfigDraftType.DRAFT,
                    config_snapshot=_soul("unavailable version"),
                )
            )
    sqlite_session.flush()
    sqlite_session.expire_all()

    assert _resolve(sqlite_session, binding_id="binding-1") == published_soul


@pytest.mark.usefixtures("published_soul")
def test_bound_draft_uses_recorded_generation(sqlite_session: Session) -> None:
    """A saved draft id takes precedence over published settings even for a non-debug read."""
    bound = _soul("bound draft")
    sqlite_session.add_all(
        [
            _binding(version_id="draft-1", version_kind=AgentConfigVersionKind.DRAFT),
            AgentConfigDraft(
                id="draft-1",
                tenant_id="tenant-1",
                agent_id="agent-1",
                draft_type=AgentConfigDraftType.DRAFT,
                config_snapshot=bound,
            ),
        ]
    )
    sqlite_session.flush()

    assert _resolve(sqlite_session, binding_id="binding-1", account_id="account-1") == bound


def test_published_soul_without_backing_agent_returns_none(sqlite_session: Session) -> None:
    """Existing historical Agent Apps without a backing Agent retain the caller's fallback."""
    assert AgentRuntimeConfigService(sqlite_session).get_published_soul(tenant_id="tenant-1", app_id="app-1") is None


@pytest.mark.parametrize("version_id", [None, "missing-version", "foreign-version"])
def test_published_soul_requires_the_active_version_under_its_agent(
    sqlite_session: Session, version_id: str | None
) -> None:
    """Existing backing Agents with a missing or foreign active pointer keep the legacy error."""
    sqlite_session.add_all(
        [
            Agent(
                id="agent-1",
                tenant_id="tenant-1",
                name="Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                app_id="app-1",
                active_config_snapshot_id=version_id,
            ),
            AgentConfigSnapshot(
                id="foreign-version",
                tenant_id="tenant-1",
                agent_id="other-agent",
                version=1,
                config_snapshot=_soul("foreign version"),
            ),
        ]
    )
    sqlite_session.flush()

    with pytest.raises(AgentVersionNotFoundError, match="Agent config version not found"):
        _resolve(sqlite_session)
