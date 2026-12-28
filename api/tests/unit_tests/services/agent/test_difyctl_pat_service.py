"""Contract tests for Agent-managed difyctl PAT lifecycle, purge revocation, and runtime serialization."""

from __future__ import annotations

import json
from datetime import datetime
from typing import override
from uuid import uuid4

import pytest
import sqlalchemy as sa
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.shell import DifyShellLayerConfig
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from clients.agent_backend.request_builder import (
    DIFY_SHELL_LAYER_ID,
    AgentBackendAgentAppRunInput,
    AgentBackendModelConfig,
    AgentBackendRunRequestBuilder,
    AgentBackendWorkflowNodeRunInput,
    redact_for_agent_backend_log,
)
from controllers.console.agent.difyctl_pat import _serialize_status
from core.workflow.nodes.agent_v2.runtime_request_builder import build_shell_layer_config
from libs.datetime_utils import naive_utc_now
from machinery.context import AccountRequestContext, RequestContext
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigRevision,
    AgentConfigSnapshot,
    AgentDebugConversation,
    AgentHomeSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkspaceBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.personal_access_token import PersonalAccessToken
from repositories.agent.agent_difyctl_pat_repository import AgentDifyctlPatRepository
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
from services.agent.difyctl_pat_service import AgentDifyctlPatService
from services.agent.difyctl_pat_store import DifyctlPatAgentArchivedError, DifyctlPatAgentNotFoundError
from services.personal_access_token_service import (
    PersonalAccessTokenCreateResult,
    PersonalAccessTokenScopes,
    PersonalAccessTokenSummary,
)


def _create_sqlite_session_maker() -> sessionmaker[Session]:
    engine = create_engine("sqlite:///:memory:", future=True)
    tables = [
        Tenant.__table__,
        Account.__table__,
        TenantAccountJoin.__table__,
        PersonalAccessToken.__table__,
        Agent.__table__,
        AgentDebugConversation.__table__,
        AgentConfigRevision.__table__,
        AgentConfigDraft.__table__,
        AgentConfigSnapshot.__table__,
        AgentHomeSnapshot.__table__,
        AgentWorkspaceBinding.__table__,
    ]
    for table in tables:
        assert isinstance(table, sa.Table)
        table.create(bind=engine, checkfirst=True)
    return sessionmaker(bind=engine, expire_on_commit=False)


class _FakePatService:
    """In-memory PersonalAccessTokenService double backed by the test SQLite database."""

    def __init__(self, session_maker: sessionmaker[Session]) -> None:
        self._session_maker = session_maker
        self.created_calls: list[dict[str, object]] = []
        self.revoked_calls: list[tuple[str, str]] = []
        self._counter = 0

    def create(
        self,
        context: AccountRequestContext,
        *,
        name: str,
        expiration_days: int | None,
        creation_key: str | None = None,
        scopes: PersonalAccessTokenScopes,
    ) -> PersonalAccessTokenCreateResult:
        self._counter += 1
        token_id = str(uuid4())
        last_four = f"{self._counter:04d}"
        secret = f"pat_{token_id.replace('-', '')}_secret_value_{last_four}"
        now = naive_utc_now()
        self.created_calls.append(
            {
                "context": context,
                "name": name,
                "expiration_days": expiration_days,
                "creation_key": creation_key,
                "scopes": scopes,
                "token_id": token_id,
                "secret": secret,
            }
        )
        with self._session_maker.begin() as session:
            pat = PersonalAccessToken(
                account_id=context.account_id,
                name=name,
                secret_digest=f"digest-{token_id}",
                secret_last_four=last_four,
                expires_at=None,
                resource_scope_mode=scopes.resource_mode,
                workspace_scope_mode=scopes.workspace_mode,
            )
            pat.id = token_id
            session.add(pat)
        summary = PersonalAccessTokenSummary(
            id=token_id,
            name=name,
            secret_last_four=last_four,
            created_at=now,
            expires_at=None,
            resource_scope_mode=scopes.resource_mode,
            workspace_scope_mode=scopes.workspace_mode,
        )
        return PersonalAccessTokenCreateResult(token=summary, secret=secret)

    def revoke(self, context: AccountRequestContext, *, token_id: str) -> None:
        self.revoked_calls.append((context.account_id, token_id))
        with self._session_maker.begin() as session:
            session.execute(
                sa.update(PersonalAccessToken)
                .where(PersonalAccessToken.id == token_id, PersonalAccessToken.revoked_at.is_(None))
                .values(revoked_at=naive_utc_now())
            )


def _seed_workspace_and_agent(
    session_maker: sessionmaker[Session],
    *,
    agent_status: AgentStatus = AgentStatus.ACTIVE,
    agent_name: str = "Support Agent",
) -> tuple[str, str, str, str]:
    tenant_id = str(uuid4())
    owner_id = str(uuid4())
    colleague_id = str(uuid4())
    agent_id = str(uuid4())
    with session_maker.begin() as session:
        tenant = Tenant(name="Workspace A")
        tenant.id = tenant_id
        owner = Account(name="Alice", email="alice@example.com")
        owner.id = owner_id
        owner.status = AccountStatus.ACTIVE
        colleague = Account(name="Bob", email="bob@example.com")
        colleague.id = colleague_id
        colleague.status = AccountStatus.ACTIVE
        session.add_all(
            [
                tenant,
                owner,
                colleague,
                TenantAccountJoin(tenant_id=tenant_id, account_id=owner_id, role=TenantAccountRole.OWNER),
                TenantAccountJoin(tenant_id=tenant_id, account_id=colleague_id, role=TenantAccountRole.EDITOR),
                Agent(
                    id=agent_id,
                    tenant_id=tenant_id,
                    name=agent_name,
                    agent_kind=AgentKind.DIFY_AGENT,
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    status=agent_status,
                ),
            ]
        )
    return tenant_id, owner_id, colleague_id, agent_id


def _ctx(tenant_id: str, account_id: str) -> RequestContext:
    return RequestContext(
        request_id="req-1",
        trace_id="trace-1",
        account_id=account_id,
        active_workspace_id=tenant_id,
    )


def test_difyctl_pat_lifecycle_status_rotation_and_delete() -> None:
    session_maker = _create_sqlite_session_maker()
    fake_pat = _FakePatService(session_maker)

    tenant_id, owner_id, colleague_id, agent_id = _seed_workspace_and_agent(session_maker)
    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=fake_pat,
        encrypt_token=lambda tid, token: f"enc:{tid}:{token}",
    )

    # 1. Initially disabled
    initial = service.get_status(_ctx(tenant_id, owner_id), agent_id)
    assert initial.enabled is False
    assert _serialize_status(initial) == {"enabled": False}

    # 2. Issue managed dual-none PAT
    issued = service.issue_or_rotate(_ctx(tenant_id, owner_id), agent_id)
    assert issued.enabled is True
    assert issued.status == "active"
    assert issued.secret_last_four == "0001"
    assert issued.is_owner is True
    assert issued.issuer_name == "Alice"
    assert issued.last_used_at is None
    serialized = _serialize_status(issued)
    assert set(serialized.keys()) == {
        "enabled",
        "status",
        "secret_last_four",
        "last_used_at",
        "is_owner",
        "issuer_name",
    }
    assert "secret" not in serialized
    assert "pat_id" not in serialized

    assert len(fake_pat.created_calls) == 1
    call = fake_pat.created_calls[0]
    assert call["name"] == "Agent: Support Agent"
    assert call["expiration_days"] is None
    assert call["scopes"] == PersonalAccessTokenScopes(workspace_mode="none", resource_mode="none")
    first_pat_id = call["token_id"]

    with session_maker() as session:
        agent = session.get(Agent, agent_id)
        assert agent is not None
        assert agent.difyctl_pat_id == first_pat_id
        assert agent.difyctl_pat_encrypted == f"enc:{tenant_id}:{call['secret']}"

    # 3. Colleague sees is_owner=False and issuer_name="Alice"
    colleague_view = service.get_status(_ctx(tenant_id, colleague_id), agent_id)
    assert colleague_view.enabled is True
    assert colleague_view.status == "active"
    assert colleague_view.is_owner is False
    assert colleague_view.issuer_name == "Alice"

    # 4. Colleague takes over -> atomically binds new PAT and revokes previous PAT
    rotated = service.issue_or_rotate(_ctx(tenant_id, colleague_id), agent_id)
    assert rotated.enabled is True
    assert rotated.status == "active"
    assert rotated.secret_last_four == "0002"
    assert rotated.is_owner is True
    assert rotated.issuer_name == "Bob"
    second_pat_id = fake_pat.created_calls[1]["token_id"]

    with session_maker() as session:
        first_pat = session.get(PersonalAccessToken, first_pat_id)
        second_pat = session.get(PersonalAccessToken, second_pat_id)
        assert first_pat is not None
        assert first_pat.revoked_at is not None
        assert second_pat is not None
        assert second_pat.revoked_at is None

    # 5. Disable & revoke clears columns and revokes active PAT; repeated delete is idempotent
    disabled = service.disable_and_revoke(_ctx(tenant_id, owner_id), agent_id)
    assert disabled.enabled is False
    assert _serialize_status(disabled) == {"enabled": False}
    with session_maker() as session:
        agent = session.get(Agent, agent_id)
        second_pat = session.get(PersonalAccessToken, second_pat_id)
        assert agent is not None
        assert agent.difyctl_pat_id is None
        assert agent.difyctl_pat_encrypted is None
        assert second_pat is not None
        assert second_pat.revoked_at is not None

    assert service.disable_and_revoke(_ctx(tenant_id, owner_id), agent_id).enabled is False


def test_difyctl_pat_status_derives_access_issue_and_revoked() -> None:
    session_maker = _create_sqlite_session_maker()
    fake_pat = _FakePatService(session_maker)
    tenant_id, owner_id, colleague_id, agent_id = _seed_workspace_and_agent(session_maker)
    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=fake_pat,
        encrypt_token=lambda _tid, tok: f"enc:{tok}",
    )

    service.issue_or_rotate(_ctx(tenant_id, owner_id), agent_id)
    pat_id = fake_pat.created_calls[0]["token_id"]

    # Issuer loses workspace membership -> access_issue
    with session_maker.begin() as session:
        session.execute(
            sa.delete(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == tenant_id,
                TenantAccountJoin.account_id == owner_id,
            )
        )
    status = service.get_status(_ctx(tenant_id, colleague_id), agent_id)
    assert status.status == "access_issue"

    # Restore membership, ban issuer account -> access_issue
    with session_maker.begin() as session:
        session.add(TenantAccountJoin(tenant_id=tenant_id, account_id=owner_id, role=TenantAccountRole.OWNER))
        session.execute(sa.update(Account).where(Account.id == owner_id).values(status=AccountStatus.BANNED))
    status = service.get_status(_ctx(tenant_id, colleague_id), agent_id)
    assert status.status == "access_issue"

    # Restore account active, revoke PAT directly -> revoked
    used_at = datetime(2026, 12, 8, 10, 0, 0)
    with session_maker.begin() as session:
        session.execute(sa.update(Account).where(Account.id == owner_id).values(status=AccountStatus.ACTIVE))
        session.execute(
            sa.update(PersonalAccessToken)
            .where(PersonalAccessToken.id == pat_id)
            .values(revoked_at=naive_utc_now(), last_used_at=used_at)
        )
    status = service.get_status(_ctx(tenant_id, owner_id), agent_id)
    assert status.status == "revoked"
    assert status.last_used_at == used_at
    assert _serialize_status(status)["last_used_at"] == "2026-12-08T10:00:00Z"


def test_difyctl_pat_issue_compensates_by_revoking_new_pat_on_bind_failure() -> None:
    session_maker = _create_sqlite_session_maker()
    fake_pat = _FakePatService(session_maker)
    tenant_id, owner_id, _colleague_id, agent_id = _seed_workspace_and_agent(session_maker)

    def _archive_during_encrypt(_tenant_id: str, token: str) -> str:
        # Simulate concurrent archiving between PAT creation and the FOR UPDATE bind transaction.
        with session_maker.begin() as session:
            session.execute(sa.update(Agent).where(Agent.id == agent_id).values(status=AgentStatus.ARCHIVED))
        return f"enc:{token}"

    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=fake_pat,
        encrypt_token=_archive_during_encrypt,
    )

    with pytest.raises(DifyctlPatAgentArchivedError):
        service.issue_or_rotate(_ctx(tenant_id, owner_id), agent_id)

    assert len(fake_pat.created_calls) == 1
    created_pat_id = fake_pat.created_calls[0]["token_id"]
    assert fake_pat.revoked_calls == [(owner_id, created_pat_id)]
    with session_maker() as session:
        pat = session.get(PersonalAccessToken, created_pat_id)
        agent = session.get(Agent, agent_id)
        assert pat is not None
        assert pat.revoked_at is not None
        assert agent is not None
        assert agent.difyctl_pat_id is None


def test_difyctl_pat_rejects_missing_and_archived_agents() -> None:
    session_maker = _create_sqlite_session_maker()
    fake_pat = _FakePatService(session_maker)
    tenant_id, owner_id, _colleague_id, archived_agent_id = _seed_workspace_and_agent(
        session_maker, agent_status=AgentStatus.ARCHIVED
    )
    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=fake_pat,
        encrypt_token=lambda _tid, tok: f"enc:{tok}",
    )

    with pytest.raises(DifyctlPatAgentNotFoundError):
        service.get_status(_ctx(tenant_id, owner_id), str(uuid4()))
    with pytest.raises(DifyctlPatAgentNotFoundError):
        service.get_status(_ctx(tenant_id, owner_id), archived_agent_id)
    with pytest.raises(DifyctlPatAgentArchivedError):
        service.issue_or_rotate(_ctx(tenant_id, owner_id), archived_agent_id)
    with pytest.raises(DifyctlPatAgentArchivedError):
        service.disable_and_revoke(_ctx(tenant_id, owner_id), archived_agent_id)
    assert fake_pat.created_calls == []


def test_purge_archived_agents_batch_revokes_bound_difyctl_pats() -> None:
    session_maker = _create_sqlite_session_maker()
    tenant_id, owner_id, _colleague_id, agent_id = _seed_workspace_and_agent(
        session_maker, agent_status=AgentStatus.ARCHIVED
    )
    pat_live_id = str(uuid4())
    pat_other_id = str(uuid4())
    with session_maker.begin() as session:
        pat_live = PersonalAccessToken(
            account_id=owner_id,
            name="Agent: Archived",
            secret_digest="digest-live",
            secret_last_four="1111",
            expires_at=None,
            resource_scope_mode="none",
            workspace_scope_mode="none",
        )
        pat_live.id = pat_live_id
        pat_other = PersonalAccessToken(
            account_id=owner_id,
            name="Personal",
            secret_digest="digest-other",
            secret_last_four="2222",
            expires_at=None,
            resource_scope_mode="all",
            workspace_scope_mode="all",
        )
        pat_other.id = pat_other_id
        session.add_all([pat_live, pat_other])
        session.execute(
            sa.update(Agent)
            .where(Agent.id == agent_id)
            .values(difyctl_pat_id=pat_live_id, difyctl_pat_encrypted="enc:secret")
        )

    repo = AgentResourceCollectionRepository(session_factory=session_maker)
    repo.purge_archived_agents(tenant_id=tenant_id, agent_ids=[agent_id])

    with session_maker() as session:
        assert session.get(Agent, agent_id) is None
        revoked_pat = session.get(PersonalAccessToken, pat_live_id)
        untouched_pat = session.get(PersonalAccessToken, pat_other_id)
        assert revoked_pat is not None
        assert revoked_pat.revoked_at is not None
        assert untouched_pat is not None
        assert untouched_pat.revoked_at is None


def test_build_shell_layer_config_decrypts_difyctl_pat(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    def _fake_decrypt(tenant_id: str, ciphertext: str) -> str:
        calls.append((tenant_id, ciphertext))
        return "pat_decrypted_value"

    monkeypatch.setattr("core.workflow.nodes.agent_v2.runtime_request_builder.decrypt_token", _fake_decrypt)

    without_pat = build_shell_layer_config(AgentSoulConfig(), tenant_id="tenant-1", difyctl_pat_encrypted=None)
    assert without_pat.difyctl_token is None
    assert calls == []

    with_pat = build_shell_layer_config(AgentSoulConfig(), tenant_id="tenant-1", difyctl_pat_encrypted="enc-blob")
    assert with_pat.difyctl_token == "pat_decrypted_value"
    assert calls == [("tenant-1", "enc-blob")]


def test_request_builder_rolling_upgrade_excludes_none_difyctl_token_and_redacts_non_none() -> None:
    builder = AgentBackendRunRequestBuilder()
    model = AgentBackendModelConfig(
        plugin_id="langgenius/openai/openai",
        model_provider="openai",
        model="gpt-5",
    )
    execution_context = DifyExecutionContextLayerConfig(
        tenant_id="tenant-1",
        user_id="user-1",
        user_from="account",
        app_id="app-1",
        agent_mode="agent_app",
        invoke_from="debugger",
    )

    # Agent app without difyctl_token -> key omitted for rolling-upgrade compatibility
    app_req_without = builder.build_for_agent_app(
        AgentBackendAgentAppRunInput(
            model=model,
            execution_context=execution_context,
            backend_binding_ref="binding-1",
            user_prompt="hello",
            include_shell=True,
            shell_config=DifyShellLayerConfig(),
        )
    )
    app_shell_without = next(
        layer.config for layer in app_req_without.composition.layers if layer.name == DIFY_SHELL_LAYER_ID
    )
    assert "difyctl_token" not in app_shell_without

    # Workflow node without difyctl_token -> key omitted
    wf_req_without = builder.build_for_workflow_node(
        AgentBackendWorkflowNodeRunInput(
            model=model,
            execution_context=execution_context,
            backend_binding_ref="binding-1",
            workflow_node_job_prompt="job",
            user_prompt="hello",
            include_shell=True,
            shell_config=DifyShellLayerConfig(),
        )
    )
    wf_shell_without = next(
        layer.config for layer in wf_req_without.composition.layers if layer.name == DIFY_SHELL_LAYER_ID
    )
    assert "difyctl_token" not in wf_shell_without

    # With difyctl_token -> included in request, redacted in log copy
    secret_pat = "pat_0123456789abcdef_secret_token_value"
    app_req_with = builder.build_for_agent_app(
        AgentBackendAgentAppRunInput(
            model=model,
            execution_context=execution_context,
            backend_binding_ref="binding-1",
            user_prompt="hello",
            include_shell=True,
            shell_config=DifyShellLayerConfig(difyctl_token=secret_pat),
        )
    )
    app_shell_with = next(
        layer.config for layer in app_req_with.composition.layers if layer.name == DIFY_SHELL_LAYER_ID
    )
    assert app_shell_with["difyctl_token"] == secret_pat

    redacted = redact_for_agent_backend_log(app_req_with)
    assert isinstance(redacted, dict)
    redacted_shell = next(
        layer["config"] for layer in redacted["composition"]["layers"] if layer["name"] == DIFY_SHELL_LAYER_ID
    )
    assert redacted_shell["difyctl_token"] == "[REDACTED]"
    assert secret_pat not in json.dumps(redacted)


def test_cross_tenant_agent_raises_not_found_on_all_operations() -> None:
    session_maker = _create_sqlite_session_maker()
    tenant_id, account_id, _colleague_id, agent_id = _seed_workspace_and_agent(session_maker)
    foreign_tenant_id = str(uuid4())
    assert foreign_tenant_id != tenant_id

    pat_service = _FakePatService(session_maker)
    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=pat_service,
        encrypt_token=lambda _tid, tok: f"enc:{tok}",
    )
    foreign_ctx = _ctx(foreign_tenant_id, account_id)

    with pytest.raises(DifyctlPatAgentNotFoundError):
        service.get_status(foreign_ctx, agent_id)
    with pytest.raises(DifyctlPatAgentNotFoundError):
        service.issue_or_rotate(foreign_ctx, agent_id)
    with pytest.raises(DifyctlPatAgentNotFoundError):
        service.disable_and_revoke(foreign_ctx, agent_id)
    assert pat_service.created_calls == []


def test_get_status_degrades_gracefully_when_bound_pat_row_is_missing() -> None:
    session_maker = _create_sqlite_session_maker()
    tenant_id, account_id, _colleague_id, agent_id = _seed_workspace_and_agent(session_maker)
    missing_pat_id = str(uuid4())
    with session_maker.begin() as session:
        agent = session.get(Agent, agent_id)
        assert agent is not None
        agent.difyctl_pat_id = missing_pat_id
        agent.difyctl_pat_encrypted = "enc:dangling"

    pat_service = _FakePatService(session_maker)
    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=pat_service,
        encrypt_token=lambda _tid, tok: f"enc:{tok}",
    )
    status = service.get_status(_ctx(tenant_id, account_id), agent_id)

    assert status.enabled is True
    assert status.status == "revoked"
    assert status.secret_last_four is None
    assert status.last_used_at is None
    assert status.is_owner is False
    assert status.issuer_name is None


def test_difyctl_pat_issue_compensates_on_encrypt_failure_and_propagates_when_revoke_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session_maker = _create_sqlite_session_maker()
    tenant_id, owner_id, _colleague_id, agent_id = _seed_workspace_and_agent(session_maker)

    class _FailingRevokePatService(_FakePatService):
        @override
        def revoke(self, context: AccountRequestContext, *, token_id: str) -> None:
            self.revoked_calls.append((context.account_id, token_id))
            raise RuntimeError("revoke store unavailable")

    pat_service = _FailingRevokePatService(session_maker)

    def _fail_encrypt(_tenant_id: str, _secret: str) -> str:
        raise ValueError("tenant key missing")

    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=pat_service,
        encrypt_token=_fail_encrypt,
    )

    with caplog.at_level("WARNING"), pytest.raises(ValueError, match="tenant key missing"):
        service.issue_or_rotate(_ctx(tenant_id, owner_id), agent_id)

    assert len(pat_service.created_calls) == 1
    assert pat_service.revoked_calls == [(owner_id, pat_service.created_calls[0]["token_id"])]
    assert "Failed to compensate newly issued difyctl PAT" in caplog.text
    with session_maker() as session:
        agent = session.get(Agent, agent_id)
        assert agent is not None
        assert agent.difyctl_pat_id is None


def test_difyctl_pat_issue_rejects_empty_secret_without_binding() -> None:
    session_maker = _create_sqlite_session_maker()
    tenant_id, owner_id, _colleague_id, agent_id = _seed_workspace_and_agent(session_maker)

    class _EmptySecretPatService(_FakePatService):
        @override
        def create(
            self,
            context: AccountRequestContext,
            *,
            name: str,
            expiration_days: int | None,
            creation_key: str | None = None,
            scopes: PersonalAccessTokenScopes,
        ) -> PersonalAccessTokenCreateResult:
            created = super().create(
                context,
                name=name,
                expiration_days=expiration_days,
                creation_key=creation_key,
                scopes=scopes,
            )
            return PersonalAccessTokenCreateResult(token=created.token, secret="")

    pat_service = _EmptySecretPatService(session_maker)
    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=pat_service,
        encrypt_token=lambda _tid, tok: f"enc:{tok}",
    )

    with pytest.raises(RuntimeError, match="did not return a secret"):
        service.issue_or_rotate(_ctx(tenant_id, owner_id), agent_id)
    assert pat_service.revoked_calls == []
    with session_maker() as session:
        agent = session.get(Agent, agent_id)
        assert agent is not None
        assert agent.difyctl_pat_id is None


def test_difyctl_pat_rotation_rolls_back_writes_and_compensates_new_pat_on_commit_failure() -> None:
    session_maker = _create_sqlite_session_maker()
    fake_pat = _FakePatService(session_maker)
    tenant_id, owner_id, colleague_id, agent_id = _seed_workspace_and_agent(session_maker)
    service = AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=session_maker),
        personal_access_tokens=fake_pat,
        encrypt_token=lambda tid, tok: f"enc:{tid}:{tok}",
    )

    service.issue_or_rotate(_ctx(tenant_id, owner_id), agent_id)
    first_pat_id = fake_pat.created_calls[0]["token_id"]
    assert isinstance(first_pat_id, str)
    original_encrypted = f"enc:{tenant_id}:{fake_pat.created_calls[0]['secret']}"

    observed_in_tx: list[tuple[str | None, bool]] = []

    def _fail_after_bind_writes(session: Session) -> None:
        if len(fake_pat.created_calls) != 2 or observed_in_tx:
            return
        second_pat_id = fake_pat.created_calls[1]["token_id"]
        assert isinstance(second_pat_id, str)
        pending_agent = session.get(Agent, agent_id)
        if pending_agent is None or pending_agent.difyctl_pat_id != second_pat_id:
            return
        pending_old_pat = session.get(PersonalAccessToken, first_pat_id)
        observed_in_tx.append(
            (
                pending_agent.difyctl_pat_id,
                pending_old_pat is not None and pending_old_pat.revoked_at is not None,
            )
        )
        raise RuntimeError("simulated commit failure")

    event.listen(session_maker, "before_commit", _fail_after_bind_writes)
    try:
        with pytest.raises(RuntimeError, match="simulated commit failure"):
            service.issue_or_rotate(_ctx(tenant_id, colleague_id), agent_id)
    finally:
        event.remove(session_maker, "before_commit", _fail_after_bind_writes)

    second_pat_id = fake_pat.created_calls[1]["token_id"]
    assert isinstance(second_pat_id, str)
    assert observed_in_tx == [(second_pat_id, True)]
    assert fake_pat.revoked_calls == [(colleague_id, second_pat_id)]
    with session_maker() as session:
        agent = session.get(Agent, agent_id)
        first_pat = session.get(PersonalAccessToken, first_pat_id)
        second_pat = session.get(PersonalAccessToken, second_pat_id)
        assert agent is not None
        assert agent.difyctl_pat_id == first_pat_id
        assert agent.difyctl_pat_encrypted == original_encrypted
        assert first_pat is not None
        assert first_pat.revoked_at is None
        assert second_pat is not None
        assert second_pat.revoked_at is not None
