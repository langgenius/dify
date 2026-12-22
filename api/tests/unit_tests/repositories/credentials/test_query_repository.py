"""Unit tests for persisted credential permission policy.

Tests visibility filtering and complete domain reads against real SQLite rows.
"""

from dataclasses import replace
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from core.plugin.entities.plugin_daemon import CredentialType as TriggerCredentialType
from models.account import Account, TenantAccountRole
from models.credential_permission import CredentialPermission, CredentialType
from models.enums import PermissionEnum
from models.oauth import DatasourceProvider
from models.provider import ProviderCredential
from models.tools import BuiltinToolProvider
from models.trigger import TriggerSubscription, WorkflowPluginTrigger
from repositories.credentials.query_repository import (
    CredentialQueryRepository,
    apply_credential_visibility_filter_for_actor,
)
from services.credentials.query import ToolCredentialMetadata


@pytest.fixture
def tenant_id() -> str:
    return str(uuid4())


@pytest.fixture
def user_id() -> str:
    return str(uuid4())


@pytest.fixture
def other_user_id() -> str:
    return str(uuid4())


@pytest.fixture
def repository(sqlite_session_factory: sessionmaker[Session]) -> CredentialQueryRepository:
    return CredentialQueryRepository(session_factory=sqlite_session_factory)


@pytest.mark.parametrize("provider", ["openai", "langgenius/openai/openai"])
def test_model_aliases_preserve_visibility_and_tenant_scope(
    sqlite_session: Session, repository: CredentialQueryRepository, provider: str
) -> None:
    tenant, actor, teammate = (str(uuid4()) for _ in range(3))
    rows = [
        ProviderCredential(
            tenant_id=tenant,
            provider_name="openai" if index % 2 else "langgenius/openai/openai",
            credential_name=name,
            encrypted_config="encrypted",
            user_id=owner,
            visibility=visibility,
        )
        for index, (name, owner, visibility) in enumerate(
            [
                ("team", teammate, PermissionEnum.ALL_TEAM),
                ("mine", actor, PermissionEnum.ONLY_ME),
                ("legacy", None, PermissionEnum.ONLY_ME),
                ("shared", teammate, PermissionEnum.PARTIAL_TEAM),
                ("disabled", teammate, PermissionEnum.PARTIAL_TEAM),
                ("wrong-tenant-grant", teammate, PermissionEnum.PARTIAL_TEAM),
                ("wrong-type-grant", teammate, PermissionEnum.PARTIAL_TEAM),
                ("private", teammate, PermissionEnum.ONLY_ME),
            ]
        )
    ]
    for index, row in enumerate(rows):
        row.created_at = datetime(2026, 1, index + 1)
    sqlite_session.add_all(rows)
    sqlite_session.add_all(
        [
            CredentialPermission(
                credential_id=rows[index].id,
                credential_type=CredentialType.BUILTIN_TOOL_PROVIDER
                if index == 6
                else CredentialType.PROVIDER_CREDENTIAL,
                account_id=actor,
                tenant_id=str(uuid4()) if index == 5 else tenant,
                has_permission=index != 4,
            )
            for index in (3, 4, 5, 6)
        ]
    )
    sqlite_session.add_all(
        [
            ProviderCredential(
                tenant_id=str(uuid4()), provider_name="openai", credential_name="foreign", encrypted_config="secret"
            ),
            ProviderCredential(
                tenant_id=tenant,
                provider_name="anthropic",
                credential_name="different-provider",
                encrypted_config="secret",
            ),
        ]
    )
    sqlite_session.commit()

    records = repository.list_models(workspace_id=tenant, provider=provider, actor_id=actor)

    assert [record.name for record in records] == ["shared", "legacy", "mine", "team"]
    internal = repository.list_models(workspace_id=tenant, provider=provider, actor_id=None)
    assert {record.id for record in internal} == {row.id for row in rows}
    assert not repository.list_models(workspace_id=tenant, provider="langgenius/other/openai", actor_id=actor)


def test_datasource_hidden_default_and_complete_owner_scope(
    sqlite_session: Session, repository: CredentialQueryRepository
) -> None:
    tenant, actor, teammate = (str(uuid4()) for _ in range(3))
    visible = DatasourceProvider(
        tenant_id=tenant,
        name="visible",
        provider="notion",
        plugin_id="plugin",
        auth_type="oauth2",
        encrypted_credentials={"access_token": "encrypted"},
        user_id=actor,
        visibility=PermissionEnum.ONLY_ME,
    )
    hidden_default = DatasourceProvider(
        tenant_id=tenant,
        name="hidden",
        provider="notion",
        plugin_id="plugin",
        auth_type="oauth2",
        encrypted_credentials={},
        user_id=teammate,
        visibility=PermissionEnum.ONLY_ME,
        is_default=True,
    )
    sqlite_session.add_all([visible, hidden_default])
    for owner, provider, plugin in [
        (str(uuid4()), "notion", "plugin"),
        (tenant, "other", "plugin"),
        (tenant, "notion", "other"),
    ]:
        sqlite_session.add(
            DatasourceProvider(
                tenant_id=owner,
                name="unrelated",
                provider=provider,
                plugin_id=plugin,
                auth_type="oauth2",
                encrypted_credentials={},
                is_default=True,
            )
        )
    sqlite_session.commit()

    records = repository.list_datasources(workspace_id=tenant, provider="notion", plugin_id="plugin", actor_id=actor)

    assert len(records) == 1
    assert records[0].id == visible.id
    assert records[0].encrypted_credentials == {"access_token": "encrypted"}
    assert records[0].is_default is False
    internal = repository.list_datasources(workspace_id=tenant, provider="notion", plugin_id="plugin", actor_id=None)
    assert list(internal) == []


def test_tool_borrowing_members_and_default_do_not_escape_scope_or_write_state(
    sqlite_session: Session, repository: CredentialQueryRepository
) -> None:
    tenant, actor, teammate = (str(uuid4()) for _ in range(3))
    visible = BuiltinToolProvider(
        name="visible",
        tenant_id=tenant,
        user_id=actor,
        provider="tool",
        visibility=PermissionEnum.PARTIAL_TEAM,
        encrypted_credentials='{"api_key": "encrypted"}',
    )
    borrowed = BuiltinToolProvider(
        name="borrowed",
        tenant_id=tenant,
        user_id=teammate,
        provider="tool",
        visibility=PermissionEnum.ONLY_ME,
        is_default=True,
    )
    foreign = BuiltinToolProvider(name="foreign", tenant_id=str(uuid4()), user_id=teammate, provider="tool")
    other_provider = BuiltinToolProvider(name="other", tenant_id=tenant, user_id=teammate, provider="other")
    sqlite_session.add_all([visible, borrowed, foreign, other_provider])
    sqlite_session.add_all(
        [
            CredentialPermission(
                credential_id=visible.id,
                credential_type=kind,
                account_id=member,
                tenant_id=owner,
                has_permission=enabled,
            )
            for member, owner, kind, enabled in [
                (teammate, tenant, CredentialType.BUILTIN_TOOL_PROVIDER, True),
                (str(uuid4()), tenant, CredentialType.BUILTIN_TOOL_PROVIDER, False),
                (str(uuid4()), str(uuid4()), CredentialType.BUILTIN_TOOL_PROVIDER, True),
                (str(uuid4()), tenant, CredentialType.PROVIDER_CREDENTIAL, True),
            ]
        ]
    )
    sqlite_session.commit()

    records = repository.list_tools(
        workspace_id=tenant,
        provider="tool",
        actor_id=actor,
        include_credential_ids=[visible.id, borrowed.id, borrowed.id, foreign.id, other_provider.id, ""],
    )

    assert [record.id for record in records] == [visible.id, borrowed.id]
    assert records[0].partial_member_ids == (teammate,)
    assert records[0].credentials == {"api_key": "encrypted"}
    assert records[0].is_default is True
    assert records[0].from_other_member is False
    assert records[1].from_other_member is True
    sqlite_session.refresh(visible)
    assert visible.is_default is False


@pytest.mark.parametrize("credential_id", [None, ""])
@pytest.mark.parametrize("has_default", [False, True])
def test_tool_lookup_prefers_configured_default_then_oldest_credential(
    sqlite_session_factory: sessionmaker[Session],
    repository: CredentialQueryRepository,
    credential_id: str | None,
    has_default: bool,
) -> None:
    tenant, actor = str(uuid4()), str(uuid4())
    rows = [
        BuiltinToolProvider(
            name=name,
            tenant_id=owner,
            user_id=actor,
            provider=provider,
            is_default=default,
        )
        for name, owner, provider, default in [
            ("foreign", str(uuid4()), "tool", True),
            ("other-provider", tenant, "other", True),
            ("oldest", tenant, "tool", False),
            ("newer", tenant, "tool", has_default),
            ("newest", tenant, "tool", has_default),
        ]
    ]
    for index, row in enumerate(rows):
        row.created_at = datetime(2026, 1, index + 1)
    with sqlite_session_factory.begin() as session:
        session.add_all(rows)

    result = repository.get_tool(workspace_id=tenant, provider="tool", credential_id=credential_id)

    assert result is not None
    assert result.id == rows[3 if has_default else 2].id


@pytest.mark.parametrize("requested", ["target", "foreign", "other-provider", "missing"])
def test_tool_lookup_requires_matching_id_tenant_and_provider(
    sqlite_session_factory: sessionmaker[Session],
    repository: CredentialQueryRepository,
    requested: str,
) -> None:
    tenant, actor = str(uuid4()), str(uuid4())
    rows = {
        name: BuiltinToolProvider(name=name, tenant_id=owner, user_id=actor, provider=provider)
        for name, owner, provider in [
            ("target", tenant, "tool"),
            ("foreign", str(uuid4()), "tool"),
            ("other-provider", tenant, "other"),
        ]
    }
    with sqlite_session_factory.begin() as session:
        session.add_all(rows.values())
    credential_id = str(uuid4()) if requested == "missing" else rows[requested].id

    result = repository.get_tool(workspace_id=tenant, provider="tool", credential_id=credential_id)

    if requested == "target":
        assert result is not None
        assert result.id == rows[requested].id
    else:
        assert result is None


def test_tool_lookup_returns_detached_values_without_writes_or_held_connections(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    repository: CredentialQueryRepository,
) -> None:
    tenant = str(uuid4())
    row = BuiltinToolProvider(
        name="stored",
        tenant_id=tenant,
        user_id=str(uuid4()),
        provider="tool",
        encrypted_credentials='{"api_key": "ciphertext", "nested": {"values": [0, false, ""]}}',
        credential_type=TriggerCredentialType.OAUTH2,
    )
    with sqlite_session_factory.begin() as session:
        session.add(row)
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    result = repository.get_tool(workspace_id=tenant, provider="tool", credential_id=row.id)

    assert pool.checkedout() == 0
    assert result is not None
    assert result.credential_type == "oauth2"
    assert result.credentials == {"api_key": "ciphertext", "nested": {"values": [0, False, ""]}}
    nested = result.credentials["nested"]
    assert isinstance(nested, dict)
    nested["values"].append("caller-only")
    with sqlite_session_factory() as session:
        stored = session.get(BuiltinToolProvider, row.id)
        assert stored is not None
        assert stored.encrypted_credentials == row.encrypted_credentials
        assert stored.is_default is False
    assert repository.get_tool(workspace_id=str(uuid4()), provider="tool", credential_id=row.id) is None
    assert pool.checkedout() == 0


def test_trigger_visibility_and_usage_counts_are_tenant_scoped(
    sqlite_session: Session, repository: CredentialQueryRepository
) -> None:
    tenant, actor, teammate, app_id = (str(uuid4()) for _ in range(4))
    rows = [
        TriggerSubscription(
            name=name,
            tenant_id=owner,
            user_id=teammate,
            provider_id=provider,
            endpoint_id=f"{name}-endpoint",
            parameters={"event": "created"},
            properties={"label": name},
            credentials={"api_key": "encrypted"},
            credential_type=TriggerCredentialType.API_KEY,
            visibility=visibility,
        )
        for name, owner, provider, visibility in [
            ("shared", tenant, "trigger", PermissionEnum.PARTIAL_TEAM),
            ("private", tenant, "trigger", PermissionEnum.ONLY_ME),
            ("foreign", str(uuid4()), "trigger", PermissionEnum.ALL_TEAM),
            ("other-provider", tenant, "other", PermissionEnum.ALL_TEAM),
        ]
    ]
    sqlite_session.add_all(rows)
    sqlite_session.add(
        CredentialPermission(
            credential_id=rows[0].id,
            credential_type=CredentialType.TRIGGER_SUBSCRIPTION,
            tenant_id=tenant,
            account_id=actor,
        )
    )
    sqlite_session.add_all(
        [
            WorkflowPluginTrigger(
                app_id=app,
                node_id=node,
                tenant_id=owner,
                provider_id="trigger",
                event_name="created",
                subscription_id=rows[0].id,
            )
            for owner, app, node in [
                (tenant, app_id, "node-1"),
                (tenant, app_id, "node-2"),
                (tenant, str(uuid4()), "node-3"),
                (str(uuid4()), str(uuid4()), "foreign-node"),
            ]
        ]
    )
    sqlite_session.commit()

    records = repository.list_trigger_subscriptions(workspace_id=tenant, provider="trigger", actor_id=actor)

    assert len(records) == 1
    assert records[0].id == rows[0].id
    assert records[0].workflows_in_use == 2
    assert records[0].parameters == {"event": "created"}
    assert records[0].endpoint_id == "shared-endpoint"
    assert records[0].credentials == {"api_key": "encrypted"}


def test_empty_lists_do_not_require_related_rows(repository: CredentialQueryRepository) -> None:
    assert repository.list_models(workspace_id="empty", provider="openai", actor_id="actor") == []
    assert (
        repository.list_datasources(workspace_id="empty", provider="notion", plugin_id="plugin", actor_id="actor") == []
    )
    assert repository.list_tools(workspace_id="empty", provider="tool", actor_id="actor") == []
    assert repository.list_trigger_subscriptions(workspace_id="empty", provider="trigger", actor_id="actor") == []


def _subscription(
    *,
    tenant_id: str,
    owner_id: str,
    name: str,
    visibility: PermissionEnum,
) -> TriggerSubscription:
    return TriggerSubscription(
        name=name,
        tenant_id=tenant_id,
        user_id=owner_id,
        provider_id="test/provider",
        endpoint_id=f"{name}-endpoint",
        parameters={},
        properties={},
        credentials={},
        credential_type=TriggerCredentialType.API_KEY,
        visibility=visibility,
    )


def _user(user_id: str, *, is_admin: bool) -> Account:
    user = Account(name="Credential User", email=f"{user_id}@example.com")
    user.id = user_id
    user.role = TenantAccountRole.ADMIN if is_admin else TenantAccountRole.NORMAL
    return user


class TestApplyVisibilityFilter:
    def test_admin_does_not_bypass_personal_visibility(
        self,
        sqlite_session: Session,
        tenant_id: str,
        user_id: str,
        other_user_id: str,
    ) -> None:
        private_subscription = _subscription(
            tenant_id=tenant_id,
            owner_id=other_user_id,
            name="private",
            visibility=PermissionEnum.ONLY_ME,
        )
        sqlite_session.add(private_subscription)
        sqlite_session.commit()

        query = apply_credential_visibility_filter_for_actor(
            select(TriggerSubscription).where(TriggerSubscription.tenant_id == tenant_id),
            tenant_id=tenant_id,
            model_id_column=TriggerSubscription.id,
            model_user_id_column=TriggerSubscription.user_id,
            model_visibility_column=TriggerSubscription.visibility,
            credential_type=CredentialType.TRIGGER_SUBSCRIPTION,
            actor_id=_user(user_id, is_admin=True).id,
        )

        assert sqlite_session.scalars(query).all() == []

    def test_non_admin_sees_team_owned_and_partial_member_subscriptions(
        self,
        sqlite_session: Session,
        tenant_id: str,
        user_id: str,
        other_user_id: str,
    ) -> None:
        team_subscription = _subscription(
            tenant_id=tenant_id,
            owner_id=other_user_id,
            name="team",
            visibility=PermissionEnum.ALL_TEAM,
        )
        owned_subscription = _subscription(
            tenant_id=tenant_id,
            owner_id=user_id,
            name="owned",
            visibility=PermissionEnum.ONLY_ME,
        )
        shared_subscription = _subscription(
            tenant_id=tenant_id,
            owner_id=other_user_id,
            name="shared",
            visibility=PermissionEnum.PARTIAL_TEAM,
        )
        private_subscription = _subscription(
            tenant_id=tenant_id,
            owner_id=other_user_id,
            name="private",
            visibility=PermissionEnum.ONLY_ME,
        )
        sqlite_session.add_all(
            [
                team_subscription,
                owned_subscription,
                shared_subscription,
                private_subscription,
                CredentialPermission(
                    credential_id=shared_subscription.id,
                    credential_type=CredentialType.TRIGGER_SUBSCRIPTION,
                    account_id=user_id,
                    tenant_id=tenant_id,
                ),
            ]
        )
        sqlite_session.commit()

        query = apply_credential_visibility_filter_for_actor(
            select(TriggerSubscription).where(TriggerSubscription.tenant_id == tenant_id),
            tenant_id=tenant_id,
            model_id_column=TriggerSubscription.id,
            model_user_id_column=TriggerSubscription.user_id,
            model_visibility_column=TriggerSubscription.visibility,
            credential_type=CredentialType.TRIGGER_SUBSCRIPTION,
            actor_id=_user(user_id, is_admin=False).id,
        )

        visible_ids = {subscription.id for subscription in sqlite_session.scalars(query)}
        assert visible_ids == {team_subscription.id, owned_subscription.id, shared_subscription.id}

    def test_partial_permissions_are_scoped_by_tenant(
        self,
        sqlite_session: Session,
        tenant_id: str,
        user_id: str,
        other_user_id: str,
    ) -> None:
        other_tenant_id = str(uuid4())
        shared_subscription = _subscription(
            tenant_id=tenant_id,
            owner_id=other_user_id,
            name="shared",
            visibility=PermissionEnum.PARTIAL_TEAM,
        )
        sqlite_session.add(shared_subscription)
        sqlite_session.flush()
        sqlite_session.add(
            CredentialPermission(
                credential_id=shared_subscription.id,
                credential_type=CredentialType.TRIGGER_SUBSCRIPTION,
                account_id=user_id,
                tenant_id=other_tenant_id,
            )
        )
        sqlite_session.commit()

        query = apply_credential_visibility_filter_for_actor(
            select(TriggerSubscription).where(TriggerSubscription.tenant_id == tenant_id),
            tenant_id=tenant_id,
            model_id_column=TriggerSubscription.id,
            model_user_id_column=TriggerSubscription.user_id,
            model_visibility_column=TriggerSubscription.visibility,
            credential_type=CredentialType.TRIGGER_SUBSCRIPTION,
            actor_id=_user(user_id, is_admin=False).id,
        )

        assert sqlite_session.scalars(query).all() == []


def test_builder_actual_model_credential_id_cannot_borrow_visible_alternate(
    sqlite_session: Session,
    repository: CredentialQueryRepository,
) -> None:
    tenant, actor, other = (str(uuid4()) for _ in range(3))
    visible = ProviderCredential(
        tenant_id=tenant,
        provider_name="openai",
        credential_name="team",
        encrypted_config="encrypted",
        user_id=other,
        visibility=PermissionEnum.ALL_TEAM,
    )
    hidden = ProviderCredential(
        tenant_id=tenant,
        provider_name="openai",
        credential_name="private",
        encrypted_config="encrypted",
        user_id=other,
        visibility=PermissionEnum.ONLY_ME,
    )
    sqlite_session.add_all([visible, hidden])
    sqlite_session.commit()
    assert repository.model_credentials_visible(
        workspace_id=tenant,
        actor_id=actor,
        provider="langgenius/openai/openai",
        provider_credential_ids=[visible.id],
        model_credential_ids=[],
    )
    assert not repository.model_credentials_visible(
        workspace_id=tenant,
        actor_id=actor,
        provider="langgenius/other/openai",
        provider_credential_ids=[visible.id],
        model_credential_ids=[],
    )
    assert not repository.model_credentials_visible(
        workspace_id=tenant,
        actor_id=actor,
        provider="openai",
        provider_credential_ids=[hidden.id],
        model_credential_ids=[],
    )
    assert not repository.model_credentials_visible(
        workspace_id=str(uuid4()),
        actor_id=actor,
        provider="openai",
        provider_credential_ids=[visible.id],
        model_credential_ids=[],
    )


def test_builder_tool_lookup_does_not_substitute_for_a_private_default(
    sqlite_session: Session, repository: CredentialQueryRepository, tenant_id: str, user_id: str, other_user_id: str
) -> None:
    provider = "langgenius/search/search"
    private = BuiltinToolProvider(
        tenant_id=tenant_id,
        user_id=user_id,
        provider=provider,
        name="Private default",
        visibility=PermissionEnum.ONLY_ME,
        is_default=True,
    )
    shared = BuiltinToolProvider(tenant_id=tenant_id, user_id=user_id, provider="search", name="Shared")
    sqlite_session.add_all([private, shared])
    sqlite_session.commit()

    lookup = {"workspace_id": tenant_id, "provider": provider, "legacy_provider": "search"}
    assert repository.list_visible_tool_provider_ids(workspace_id=tenant_id, actor_id=None) == {"search"}
    assert repository.list_visible_tool_provider_ids(workspace_id=tenant_id, actor_id=user_id) == {provider, "search"}
    assert repository.resolve_tool_credential_metadata(**lookup, actor_id=other_user_id, credential_id=None) is None
    assert repository.resolve_tool_credential_metadata(
        **lookup, actor_id=user_id, credential_id=None
    ) == ToolCredentialMetadata(id=private.id, provider=provider)
    assert repository.resolve_tool_credential_metadata(
        **lookup, actor_id=other_user_id, credential_id=shared.id
    ) == ToolCredentialMetadata(id=shared.id, provider="search")


@pytest.fixture
def runtime_repository(sqlite_session_factory: sessionmaker[Session]) -> CredentialQueryRepository:
    with sqlite_session_factory.begin() as session:
        for index, (identity, provider, default) in enumerate(
            [
                ("oldest", "provider", False),
                ("default", "org/plugin/provider", True),
                ("other", "other", True),
            ]
        ):
            row = BuiltinToolProvider(
                tenant_id="workspace",
                user_id="owner",
                provider=provider,
                name=identity,
                credential_type=TriggerCredentialType.OAUTH2,
                encrypted_credentials='{"token":"old"}',
                expires_at=1,
                is_default=default,
            )
            row.id = identity
            row.created_at = datetime(2026, 1, index + 1)
            row.updated_at = datetime(2026, 1, 1)
            session.add(row)
    return CredentialQueryRepository(session_factory=sqlite_session_factory)


def test_lookup_is_scoped_and_prefers_default(runtime_repository: CredentialQueryRepository) -> None:
    providers = ("org/plugin/provider", "provider")
    record = runtime_repository.get_tool_credential(workspace_id="workspace", providers=providers, credential_id=None)
    assert record is not None
    assert record.id == "default"
    assert (
        runtime_repository.get_tool_credential(workspace_id="other", providers=providers, credential_id="default")
        is None
    )
    assert (
        runtime_repository.get_tool_credential(workspace_id="workspace", providers=providers, credential_id="other")
        is None
    )
    oldest = runtime_repository.get_tool_credential(
        workspace_id="workspace", providers=("provider",), credential_id=None
    )
    assert oldest is not None
    assert oldest.id == "oldest"


def test_refresh_commits_for_a_detached_snapshot(
    runtime_repository: CredentialQueryRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    record = runtime_repository.get_tool_credential(
        workspace_id="workspace", providers=("provider",), credential_id="oldest"
    )
    assert record is not None
    assert runtime_repository.update_tool_credential_if_unchanged(
        record=record, encrypted_credentials='{"token":"new"}', expires_at=500
    )
    with sqlite_session_factory() as session:
        persisted = session.get(BuiltinToolProvider, record.id)
        assert persisted is not None
        assert persisted.encrypted_credentials == '{"token":"new"}'
        assert persisted.expires_at == 500
        assert persisted.updated_at > datetime(2026, 1, 1)
    assert record.encrypted_credentials == '{"token":"old"}'
    assert not runtime_repository.update_tool_credential_if_unchanged(
        record=record, encrypted_credentials="stale", expires_at=600
    )


def test_unknown_refresh_rowcount_commits_when_values_match(
    runtime_repository: CredentialQueryRepository, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = runtime_repository.get_tool_credential(
        workspace_id="workspace", providers=("provider",), credential_id=None
    )
    assert record is not None
    monkeypatch.setattr(sqlite_engine.dialect.execution_ctx_cls, "rowcount", -1)

    assert runtime_repository.update_tool_credential_if_unchanged(
        record=record, encrypted_credentials="new", expires_at=500
    )
    assert runtime_repository.get_tool_credential(
        workspace_id="workspace", providers=("provider",), credential_id=None
    ) == replace(record, encrypted_credentials="new", expires_at=500)


def test_unknown_refresh_rowcount_rejects_stale_snapshot(
    runtime_repository: CredentialQueryRepository, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = runtime_repository.get_tool_credential(
        workspace_id="workspace", providers=("provider",), credential_id=None
    )
    assert record is not None
    assert record.encrypted_credentials is not None
    monkeypatch.setattr(sqlite_engine.dialect.execution_ctx_cls, "rowcount", -1)

    with pytest.raises(ValueError, match="affected-row count is uncertain"):
        runtime_repository.update_tool_credential_if_unchanged(
            record=replace(record, expires_at=2),
            encrypted_credentials=record.encrypted_credentials,
            expires_at=500,
        )
    assert (
        runtime_repository.get_tool_credential(workspace_id="workspace", providers=("provider",), credential_id=None)
        == record
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tenant_id", "other"),
        ("provider", "other"),
        ("user_id", "other"),
        ("credential_type", TriggerCredentialType.API_KEY),
        ("encrypted_credentials", "reauthorized"),
        ("expires_at", 2),
        ("deleted", None),
    ],
)
def test_refresh_preserves_concurrent_changes(
    runtime_repository: CredentialQueryRepository,
    sqlite_session_factory: sessionmaker[Session],
    field: str,
    value: object,
) -> None:
    record = runtime_repository.get_tool_credential(
        workspace_id="workspace", providers=("provider",), credential_id="oldest"
    )
    assert record is not None
    with sqlite_session_factory.begin() as session:
        statement = (
            delete(BuiltinToolProvider) if field == "deleted" else update(BuiltinToolProvider).values({field: value})
        )
        session.execute(statement.where(BuiltinToolProvider.id == record.id))
    assert not runtime_repository.update_tool_credential_if_unchanged(
        record=record, encrypted_credentials="refresh", expires_at=500
    )
    assert not runtime_repository.update_tool_credential_if_unchanged(
        record=replace(record, workspace_id="foreign"), encrypted_credentials="refresh", expires_at=500
    )


def test_trusted_model_config_needs_exact_workspace_provider_and_id(
    sqlite_session: Session, repository: CredentialQueryRepository
) -> None:
    row = ProviderCredential(
        tenant_id="workspace",
        provider_name="openai",
        credential_name="private",
        encrypted_config="ciphertext",
        user_id="owner",
        visibility=PermissionEnum.ONLY_ME,
    )
    sqlite_session.add(row)
    sqlite_session.commit()
    providers = ("langgenius/openai/openai", "openai")
    read = repository.get_model_credential_config
    assert read(workspace_id="workspace", providers=providers, credential_id=row.id) == "ciphertext"
    assert read(workspace_id="other", providers=providers, credential_id=row.id) is None
    assert read(workspace_id="workspace", providers=("vendor/ai/openai",), credential_id=row.id) is None
    assert read(workspace_id="workspace", providers=providers, credential_id="") is None


def test_trusted_tool_id_never_falls_back_to_default_or_another_workspace(
    runtime_repository: CredentialQueryRepository,
) -> None:
    read = runtime_repository.get_tool_credential
    assert read(workspace_id="workspace", providers=("provider",), credential_id="") is None
    assert read(workspace_id="other", providers=("provider",), credential_id="oldest") is None
    assert read(workspace_id="workspace", providers=("other",), credential_id="oldest") is None


def test_metadata_omits_secrets_and_preserves_hidden_workspace_default(
    sqlite_session: Session, repository: CredentialQueryRepository, sqlite_engine: Engine
) -> None:
    from sqlalchemy import event

    scope = {"tenant_id": "workspace", "plugin_id": "plugin", "provider": "notion"}
    visible = DatasourceProvider(**scope, name="visible", auth_type="oauth2", encrypted_credentials={"key": "secret"})
    hidden = DatasourceProvider(
        **scope,
        name="hidden",
        auth_type="oauth2",
        encrypted_credentials={},
        user_id="owner",
        visibility=PermissionEnum.ONLY_ME,
        is_default=True,
    )
    sqlite_session.add_all([visible, hidden])
    sqlite_session.commit()
    statements: list[str] = []

    def capture(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", capture)
    try:
        [item] = repository.list_datasource_metadata(workspace_id="workspace", plugin_id="plugin", provider="notion")
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", capture)
    assert statements
    assert all("encrypted_credentials" not in statement for statement in statements)
    assert item.id == visible.id
    assert item.is_default is False
    for workspace, plugin, provider in [
        ("other", "plugin", "notion"),
        ("workspace", "other", "notion"),
        ("workspace", "plugin", "other"),
    ]:
        assert not repository.list_datasource_metadata(workspace_id=workspace, plugin_id=plugin, provider=provider)
