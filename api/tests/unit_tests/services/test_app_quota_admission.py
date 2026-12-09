"""Authoritative Cloud Apps quota admission, preflight, and concurrency tests for SNP-1304."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from constants.oauth_bearer import TokenType
from controllers.console.wraps import cloud_edition_billing_resource_check
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.requirements import CheckAppQuota
from controllers.openapi.auth.subjects import AccountSubject
from domain.app_quota import UNLIMITED_APP_QUOTA, AppQuotaAllowance
from libs.oauth_bearer import AuthContext
from machinery.context import RequestContext
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentKind,
    AgentQuotaStatus,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.base import TypeBase
from models.model import App, AppMode, AppModelConfig
from models.workflow import Workflow, WorkflowType
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.app_quota_repository import (
    admit_app_quota_growth,
    count_app_quota_resources,
    create_app_record,
    create_hidden_agent_runtime_app_record,
    create_roster_agent_record,
    create_workflow_only_agent_record,
)
from services.agent.agent_app_contracts import AgentAppCopy
from services.agent.composer_service import AgentComposerService
from services.agent.roster_package_exporter import RosterAgentPackageExporter
from services.agent.roster_package_importer import RosterAgentPackageImporter
from services.agent.roster_service import AgentRosterService
from services.app.console_gateway import AppLifecycleGateway, AppTransferGateway
from services.app_dsl_service import AppDslService, PendingData
from services.app_package_service import AppPackageService
from services.app_quota_service import AppQuotaService
from services.app_service import AppCreationSettings, AppService
from services.billing_service import BillingService
from services.entities.agent_entities import (
    ComposerSavePayload,
    ComposerSaveStrategy,
    ComposerVariant,
    RosterAgentCreatePayload,
)
from services.entities.app_entities import CreateAppParams
from services.entities.dsl_entities import ImportMode, ImportStatus, PackagedWorkflowTool
from services.entities.feature_entities import FeatureModel, LimitationModel
from services.errors.app import AppQuotaCheckError
from services.errors.base import NoPermissionError
from services.evaluation_service import EvaluationService
from services.feature_service import FeatureService
from services.recommended_app_package_service import RecommendedAppPackageService
from services.workflow_service import WorkflowService
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant, make_workflow


def _seed_workspace(
    factory: sessionmaker[Session],
    *,
    role: TenantAccountRole = TenantAccountRole.OWNER,
) -> tuple[Tenant, Account, RequestContext]:
    tenant_id = str(uuid4())
    account_id = str(uuid4())
    tenant = make_tenant(tenant_id=tenant_id, name="Quota Workspace")
    account = make_account(account_id=account_id, name="Owner", email=f"owner-{account_id[:8]}@example.com")
    account._current_tenant = tenant
    with factory.begin() as session:
        session.add_all(
            [
                tenant,
                account,
                TenantAccountJoin(tenant_id=tenant_id, account_id=account_id, role=role, current=True),
            ]
        )
    return tenant, account, RequestContext("req-quota", None, account_id, tenant_id)


def _add_roster_agent(
    session: Session,
    *,
    tenant_id: str,
    account_id: str,
    name: str,
    status: AgentStatus = AgentStatus.ACTIVE,
    quota_status: AgentQuotaStatus = AgentQuotaStatus.NORMAL,
    scope: AgentScope = AgentScope.ROSTER,
    source: AgentSource = AgentSource.ROSTER,
) -> Agent:
    agent = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name=name,
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=scope,
        source=source,
        status=status,
        quota_status=quota_status,
        created_by=account_id,
        updated_by=account_id,
    )
    session.add(agent)
    return agent


def _patch_features(monkeypatch: pytest.MonkeyPatch, *, size: int, limit: int) -> None:
    monkeypatch.setattr(
        FeatureService,
        "get_features",
        lambda *_args, **_kwargs: FeatureModel(apps=LimitationModel(size=size, limit=limit)),
    )


def _minimal_workflow_dsl(name: str = "Imported Workflow") -> str:
    return (
        "version: 0.7.0\n"
        "kind: app\n"
        "app:\n"
        f"  name: {name}\n"
        "  mode: workflow\n"
        "  icon: robot\n"
        "  icon_background: '#FFEAD5'\n"
        "  description: ''\n"
        "workflow:\n"
        "  graph:\n"
        "    nodes:\n"
        "      - id: start\n"
        "        data:\n"
        "          type: start\n"
        "          title: Start\n"
        "          variables: []\n"
        "    edges: []\n"
        "  features: {}\n"
        "  environment_variables: []\n"
        "  conversation_variables: []\n"
    )


class _EmptyRecommendedSources:
    def get_package_source(self, app_id: str, version_id: UUID) -> None:
        del app_id, version_id


def test_preflight_uses_projection_for_stale_billing_unlimited_non_cloud_and_outage(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, _context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id

    with sqlite_session_factory.begin() as session:
        # Non-counted rows: universal app, hidden runtime mode='agent' app, inline agent, archived roster agent.
        session.add_all(
            [
                make_app(app_id=str(uuid4()), tenant_id=tenant_id, mode=AppMode.CHAT, is_universal=True),
                make_app(app_id=str(uuid4()), tenant_id=tenant_id, mode=AppMode.AGENT),
            ]
        )
        _add_roster_agent(
            session,
            tenant_id=tenant_id,
            account_id=account.id,
            name="Inline Only",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
        )
        _add_roster_agent(
            session,
            tenant_id=tenant_id,
            account_id=account.id,
            name="Archived Roster",
            status=AgentStatus.ARCHIVED,
        )

    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    # Stale-high Billing size=99 must not block when actual DB projection usage is 0 and limit is 1.
    _patch_features(monkeypatch, size=99, limit=1)
    assert AppQuotaService.check_preflight_quota(
        tenant_id=tenant_id,
        added_slots=1,
        session_factory=sqlite_session_factory,
    ) == AppQuotaAllowance(limit=1)

    # Add one quota-disabled unbacked Roster Agent: usage is now 1.
    with sqlite_session_factory.begin() as session:
        _add_roster_agent(
            session,
            tenant_id=tenant_id,
            account_id=account.id,
            name="Disabled Roster",
            quota_status=AgentQuotaStatus.DISABLED,
        )

    # Stale-low Billing size=0 must still reject because actual DB projection usage is 1 out of limit=1.
    _patch_features(monkeypatch, size=0, limit=1)
    with pytest.raises(NoPermissionError, match="limit"):
        AppQuotaService.check_preflight_quota(
            tenant_id=tenant_id,
            added_slots=1,
            session_factory=sqlite_session_factory,
        )

    # Exact-limit equality (1 + 1 == 2) is allowed.
    _patch_features(monkeypatch, size=0, limit=2)
    assert AppQuotaService.check_preflight_quota(
        tenant_id=tenant_id,
        added_slots=1,
        session_factory=sqlite_session_factory,
    ) == AppQuotaAllowance(limit=2)

    # Zero-growth passes even when already over limit, without needing Billing.
    _patch_features(monkeypatch, size=99, limit=1)
    assert (
        AppQuotaService.check_preflight_quota(
            tenant_id=tenant_id,
            added_slots=0,
            session_factory=sqlite_session_factory,
        )
        == UNLIMITED_APP_QUOTA
    )

    # Unlimited plans (limit <= 0) pass.
    for unlimited in (0, -1):
        _patch_features(monkeypatch, size=100, limit=unlimited)
        assert (
            AppQuotaService.check_preflight_quota(
                tenant_id=tenant_id,
                added_slots=5,
                session_factory=sqlite_session_factory,
            )
            == UNLIMITED_APP_QUOTA
        )

    # Billing failure raises AppQuotaCheckError, never NoPermissionError.
    def _outage(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("billing down")

    monkeypatch.setattr(FeatureService, "get_features", _outage)
    with pytest.raises(AppQuotaCheckError, match="Unable to check the app quota"):
        AppQuotaService.check_preflight_quota(
            tenant_id=tenant_id,
            added_slots=1,
            session_factory=sqlite_session_factory,
        )

    # Non-Cloud skips Billing completely even when get_features would fail.
    config_overrides(DEPLOYMENT_EDITION="COMMUNITY")
    assert (
        AppQuotaService.check_preflight_quota(
            tenant_id=tenant_id,
            added_slots=1,
            session_factory=sqlite_session_factory,
        )
        == UNLIMITED_APP_QUOTA
    )


def test_invalidate_billing_cache_handles_non_cloud_and_redis_failures(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    calls: list[str] = []

    def _record_clean(tenant_id: str) -> None:
        calls.append(tenant_id)

    monkeypatch.setattr(BillingService, "clean_billing_info_cache", _record_clean)

    config_overrides(DEPLOYMENT_EDITION="COMMUNITY")
    AppQuotaService.invalidate_billing_cache("tenant-community")
    assert calls == []

    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    AppQuotaService.invalidate_billing_cache("tenant-cloud")
    assert calls == ["tenant-cloud"]

    def _redis_down(_tenant_id: str) -> None:
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr(BillingService, "clean_billing_info_cache", _redis_down)
    # Must swallow and log without failing an already-committed operation.
    AppQuotaService.invalidate_billing_cache("tenant-cloud")


def test_app_lifecycle_gateway_and_workflow_tool_plan_enforce_projected_quota(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    with sqlite_session_factory.begin() as session:
        agent = _add_roster_agent(session, tenant_id=tenant_id, account_id=account.id, name="Existing Roster")
        agent_id = agent.id

    gateway = AppLifecycleGateway(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )
    normal_settings = AppCreationSettings(
        app={"is_universal": False, "enable_site": True, "enable_api": True},
        model_config=None,
    )
    universal_settings = AppCreationSettings(
        app={"is_universal": True, "enable_site": True, "enable_api": True},
        model_config=None,
    )

    # Stale-low size=0 with 1 Roster Agent in DB out of limit=1 rejects ordinary App creation.
    _patch_features(monkeypatch, size=0, limit=1)
    with pytest.raises(NoPermissionError, match="limit"):
        gateway.create(context, CreateAppParams(name="Blocked Workflow", mode="workflow"), normal_settings)
    with sqlite_session_factory() as session:
        assert session.scalar(select(sa.func.count(App.id)).where(App.tenant_id == tenant_id)) == 0

    # Universal App creation adds 0 slots and succeeds even at/over capacity.
    universal = gateway.create(context, CreateAppParams(name="Universal App", mode="workflow"), universal_settings)
    assert universal.id
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 1

    # Archiving the Roster Agent releases its slot; stale-high size=99 still allows creating the App.
    with sqlite_session_factory.begin() as session:
        stored_agent = session.get(Agent, agent_id)
        assert stored_agent is not None
        stored_agent.status = AgentStatus.ARCHIVED
    _patch_features(monkeypatch, size=99, limit=1)
    created = gateway.create(context, CreateAppParams(name="Allowed Workflow", mode="workflow"), normal_settings)
    assert created.id
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 1

    # Workflow tool planning counts missing tools + creates_root_app against the shared projection.
    transfers = AppTransferGateway(
        session_factory=sqlite_session_factory,
        dsl_factory=AppDslService,
        packages=AppPackageService(),
        agent_packages=RosterAgentPackageExporter(),
        agent_importer=RosterAgentPackageImporter(),
        recommended_packages=RecommendedAppPackageService(
            sources=_EmptyRecommendedSources(),
            exporter=RosterAgentPackageExporter(),
        ),
    )
    missing_tool = PackagedWorkflowTool(
        id="w_000001",
        provider_id=str(uuid4()),
        name="missing_tool",
        label="Missing Tool",
        description="",
        path="w_000001.ifpkg",
        size=10,
        sha256="0" * 64,
        icon={"content": "robot", "background": "#FFEAD5"},
        parameters=[],
        labels=[],
        privacy_policy="",
    )

    # Overwrite with 0 missing tools while already at/over limit (usage=1, limit=1) succeeds.
    _patch_features(monkeypatch, size=0, limit=1)
    assert transfers.plan_workflow_tools(context, [], creates_root_app=False) == {}

    # Overwrite adding 1 missing tool while at limit (1 + 1 > 1) is rejected.
    with pytest.raises(NoPermissionError, match="limit"):
        transfers.plan_workflow_tools(context, [missing_tool], creates_root_app=False)

    # New root + 1 missing tool needs 2 slots; at usage=1, limit=2 (1 + 2 > 2) is rejected.
    _patch_features(monkeypatch, size=0, limit=2)
    with pytest.raises(NoPermissionError, match="limit"):
        transfers.plan_workflow_tools(context, [missing_tool], creates_root_app=True)

    # At usage=1, limit=3 (1 + 2 == 3) is admitted.
    _patch_features(monkeypatch, size=0, limit=3)
    planned = transfers.plan_workflow_tools(context, [missing_tool], creates_root_app=True)
    assert planned[missing_tool.provider_id].create is True


def test_dsl_import_overwrite_and_pending_confirm_enforce_quota(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, _context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    monkeypatch.setattr(
        "services.app_dsl_service.WorkflowService",
        lambda: WorkflowService(session_maker=sqlite_session_factory),
    )

    existing_app_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add(
            make_app(
                app_id=existing_app_id,
                tenant_id=tenant_id,
                name="Existing Workflow",
                mode=AppMode.WORKFLOW,
            )
        )
        _add_roster_agent(session, tenant_id=tenant_id, account_id=account.id, name="Roster Consuming Slot")

    # Workspace is already OVER limit (usage=2, limit=1) with stale-low Billing size=0.
    _patch_features(monkeypatch, size=0, limit=1)

    # New root import is rejected.
    with sqlite_session_factory() as session:
        with pytest.raises(NoPermissionError, match="limit"):
            AppDslService(session).import_app(
                account=account,
                import_mode=ImportMode.YAML_CONTENT,
                yaml_content=_minimal_workflow_dsl("Blocked Root"),
            )

    # Overwrite of an existing App is zero-growth and succeeds even while over limit.
    with sqlite_session_factory() as session:
        overwrite = AppDslService(session).import_app(
            account=account,
            import_mode=ImportMode.YAML_CONTENT,
            yaml_content=_minimal_workflow_dsl("Overwritten Workflow"),
            app_id=existing_app_id,
        )
        assert overwrite.status in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_WARNINGS}
        assert overwrite.app_id == existing_app_id
        assert overwrite.app_created is False

    # Pending confirmation rechecks the live projection after usage fills up.
    pending_id = str(uuid4())
    pending = PendingData(
        import_mode=ImportMode.YAML_CONTENT,
        yaml_content=_minimal_workflow_dsl("Pending Workflow"),
        tenant_id=tenant_id,
        account_id=account.id,
    )
    pending_store: dict[str, bytes] = {f"app_import_info:{pending_id}": pending.model_dump_json().encode()}

    class _FakeRedis:
        def get(self, key: str) -> bytes | None:
            return pending_store.get(key)

        def delete(self, key: str) -> None:
            pending_store.pop(key, None)

    monkeypatch.setattr("services.app_dsl_service.redis_client", _FakeRedis())
    _patch_features(monkeypatch, size=0, limit=2)
    with sqlite_session_factory() as session:
        with pytest.raises(NoPermissionError, match="limit"):
            AppDslService(session).confirm_import(import_id=pending_id, account=account)
        # Pending import entry remains intact on quota failure.
        assert f"app_import_info:{pending_id}" in pending_store


def test_workflow_converter_enforces_quota_and_invalidates_cache(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, _context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    source_app_id = str(uuid4())
    config_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        app = make_app(
            app_id=source_app_id,
            tenant_id=tenant_id,
            name="Basic Chat",
            mode=AppMode.CHAT,
            app_model_config_id=config_id,
        )
        model_config = AppModelConfig(
            app_id=source_app_id,
            provider="openai",
            model_id="gpt-4",
            configs={},
            model='{"provider": "openai", "name": "gpt-4", "mode": "chat", "completion_params": {}}',
            pre_prompt="Hello",
            user_input_form="[]",
            created_by=account.id,
            updated_by=account.id,
        )
        model_config.id = config_id
        session.add_all([app, model_config])

    invalidated: list[str] = []
    monkeypatch.setattr(AppQuotaService, "invalidate_billing_cache", invalidated.append)
    monkeypatch.setattr("services.workflow_service.SystemFeatureService.is_webapp_auth_enabled", lambda: False)

    # At capacity (usage=1, limit=1) with stale-low Billing size=0 -> rejected with no new App or cache wipe.
    _patch_features(monkeypatch, size=0, limit=1)
    with sqlite_session_factory() as session:
        source_app = session.get(App, source_app_id)
        assert source_app is not None
        with pytest.raises(NoPermissionError, match="limit"):
            WorkflowService(session_maker=sqlite_session_factory).convert_to_workflow(
                app_model=source_app,
                account=account,
                args={"name": "Converted Workflow"},
                session=session,
            )
    assert invalidated == []
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 1

    # Raise limit to 2 -> conversion succeeds, count becomes 2, and Billing cache is invalidated.
    _patch_features(monkeypatch, size=0, limit=2)
    with sqlite_session_factory() as session:
        source_app = session.get(App, source_app_id)
        assert source_app is not None
        new_app = WorkflowService(session_maker=sqlite_session_factory).convert_to_workflow(
            app_model=source_app,
            account=account,
            args={"name": "Converted Workflow"},
            session=session,
        )
        assert new_app.id != source_app_id
    assert invalidated == [tenant_id]
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 2


def test_agent_app_repository_create_copy_and_hidden_runtime_materialization(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    with sqlite_session_factory.begin() as session:
        ordinary_app_id = str(uuid4())
        session.add(make_app(app_id=ordinary_app_id, tenant_id=tenant_id, name="Ordinary App", mode=AppMode.WORKFLOW))
        inline_agent = _add_roster_agent(
            session,
            tenant_id=tenant_id,
            account_id=account.id,
            name="Inline Agent",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
        )
        inline_agent.app_id = ordinary_app_id
        inline_agent.workflow_id = str(uuid4())
        inline_agent.workflow_node_id = "node-inline-1"
        inline_agent_id = inline_agent.id

    repo = AgentAppRepository(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )
    agent_settings = AppCreationSettings(
        app={"is_universal": False, "enable_site": False, "enable_api": False},
        model_config=None,
    )

    # Create at capacity (usage=1 ordinary App, limit=1) -> rejected, no partial rows.
    _patch_features(monkeypatch, size=0, limit=1)
    with pytest.raises(NoPermissionError, match="limit"):
        repo.create_agent_app(
            context,
            CreateAppParams(name="Blocked Agent", mode="agent"),
            agent_settings,
            default_model=None,
            quota=AppQuotaService.resolve_quota(tenant_id),
        )
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 1

    # Create at limit=2 -> succeeds and consumes exactly 1 slot total (not 2 for App + backing Agent).
    _patch_features(monkeypatch, size=0, limit=2)
    created_app = repo.create_agent_app(
        context,
        CreateAppParams(name="Native Agent", mode="agent"),
        agent_settings,
        default_model=None,
        quota=AppQuotaService.resolve_quota(tenant_id),
    )
    assert created_app.bound_agent_id is not None
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 2

    # Copy at capacity (usage=2, limit=2) -> rejected.
    with pytest.raises(NoPermissionError, match="limit"):
        repo.copy_agent_app(
            context,
            created_app.bound_agent_id,
            AgentAppCopy(
                name="Blocked Copy",
                description=None,
                role=None,
                icon_type=None,
                icon=None,
                icon_background=None,
            ),
            agent_settings,
            quota=AppQuotaService.resolve_quota(tenant_id),
        )
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 2

    # Copy at limit=3 -> succeeds, count becomes 3.
    _patch_features(monkeypatch, size=0, limit=3)
    copied = repo.copy_agent_app(
        context,
        created_app.bound_agent_id,
        AgentAppCopy(
            name="Copied Agent",
            description=None,
            role=None,
            icon_type=None,
            icon=None,
            icon_background=None,
        ),
        agent_settings,
        quota=AppQuotaService.resolve_quota(tenant_id),
    )
    assert copied.app.bound_agent_id is not None
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 3

    # Hidden runtime App materialization for an inline Agent succeeds while over limit and adds 0 slots.
    _patch_features(monkeypatch, size=0, limit=1)
    runtime_app_id = repo.resolve_runtime_app_id(tenant_id=tenant_id, agent_id=inline_agent_id)
    assert runtime_app_id
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 3


def test_roster_service_and_composer_enforce_quota_and_exempt_non_growth_saves(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, _context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    workflow_app_id = str(uuid4())
    workflow_id = str(uuid4())
    unbacked_agent_app_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_app(app_id=workflow_app_id, tenant_id=tenant_id, name="Composer Host", mode=AppMode.WORKFLOW),
                make_workflow(
                    workflow_id=workflow_id,
                    tenant_id=tenant_id,
                    app_id=workflow_app_id,
                    workflow_type=WorkflowType.WORKFLOW,
                    version=Workflow.VERSION_DRAFT,
                    graph='{"nodes": [{"id": "node-1", "data": {"type": "agent_v2"}}], "edges": []}',
                    created_by=account.id,
                ),
                make_app(
                    app_id=unbacked_agent_app_id,
                    tenant_id=tenant_id,
                    name="Legacy Agent App",
                    mode=AppMode.AGENT,
                ),
            ]
        )

    invalidated: list[str] = []
    monkeypatch.setattr(AppQuotaService, "invalidate_billing_cache", invalidated.append)
    monkeypatch.setattr("services.agent.roster_service.initialize_agent_rbac_access", lambda **_kwargs: None)
    monkeypatch.setattr(
        "services.agent.composer_service.WorkflowAgentRetirementService.retire_unowned",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(AppService, "finalize_created_app", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(AppService, "prepare_agent_soul", lambda *_args, **_kwargs: AgentSoulConfig())

    # 1. AgentRosterService.create_roster_agent blocked at capacity (usage=1 workflow App, limit=1).
    _patch_features(monkeypatch, size=0, limit=1)
    with sqlite_session_factory() as session:
        with pytest.raises(NoPermissionError, match="limit"):
            AgentRosterService(session).create_roster_agent(
                tenant_id=tenant_id,
                account_id=account.id,
                payload=RosterAgentCreatePayload(
                    name="Blocked Roster",
                    description="",
                    agent_soul=AgentSoulConfig(),
                ),
            )
    assert invalidated == []

    # Allowed at limit=2 -> persists and invalidates cache.
    _patch_features(monkeypatch, size=0, limit=2)
    with sqlite_session_factory() as session:
        created_roster = AgentRosterService(session).create_roster_agent(
            tenant_id=tenant_id,
            account_id=account.id,
            payload=RosterAgentCreatePayload(
                name="Allowed Roster",
                description="",
                agent_soul=AgentSoulConfig(),
            ),
        )
        assert created_roster.id
    assert invalidated == [tenant_id]
    invalidated.clear()

    # 2. Workflow composer NODE_JOB_ONLY creates an inline WORKFLOW_ONLY Agent while OVER limit (usage=2, limit=1).
    _patch_features(monkeypatch, size=0, limit=1)
    with sqlite_session_factory() as session:
        AgentComposerService.save_workflow_composer(
            session=session,
            tenant_id=tenant_id,
            app_id=workflow_app_id,
            node_id="node-1",
            account_id=account.id,
            payload=ComposerSavePayload.model_validate(
                {
                    "variant": ComposerVariant.WORKFLOW.value,
                    "save_strategy": ComposerSaveStrategy.NODE_JOB_ONLY.value,
                    "agent_soul": {"prompt": {"system_prompt": "Inline"}},
                }
            ),
        )
    assert invalidated == []
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 2

    # 3. SAVE_AS_NEW_AGENT and SAVE_TO_ROSTER are blocked at capacity (usage=2, limit=2).
    _patch_features(monkeypatch, size=0, limit=2)
    for strategy in (ComposerSaveStrategy.SAVE_AS_NEW_AGENT, ComposerSaveStrategy.SAVE_TO_ROSTER):
        with sqlite_session_factory() as session:
            with pytest.raises(NoPermissionError, match="limit"):
                AgentComposerService.save_workflow_composer(
                    session=session,
                    tenant_id=tenant_id,
                    app_id=workflow_app_id,
                    node_id="node-1",
                    account_id=account.id,
                    payload=ComposerSavePayload.model_validate(
                        {
                            "variant": ComposerVariant.WORKFLOW.value,
                            "save_strategy": strategy.value,
                            "soul_lock": {"locked": False},
                            "new_agent_name": f"Blocked {strategy.value}",
                            "agent_soul": {"prompt": {"system_prompt": "Roster"}},
                        }
                    ),
                )
    assert invalidated == []

    # 4. SAVE_AS_NEW_AGENT succeeds at limit=3 and invalidates Billing cache.
    _patch_features(monkeypatch, size=0, limit=3)
    with sqlite_session_factory() as session:
        AgentComposerService.save_workflow_composer(
            session=session,
            tenant_id=tenant_id,
            app_id=workflow_app_id,
            node_id="node-1",
            account_id=account.id,
            payload=ComposerSavePayload.model_validate(
                {
                    "variant": ComposerVariant.WORKFLOW.value,
                    "save_strategy": ComposerSaveStrategy.SAVE_AS_NEW_AGENT.value,
                    "soul_lock": {"locked": False},
                    "new_agent_name": "Promoted Roster",
                    "agent_soul": {"prompt": {"system_prompt": "Roster"}},
                }
            ),
        )
    assert invalidated == [tenant_id]
    with sqlite_session_factory() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 3

    # 5. save_agent_app_composer rejects creating a missing backing Roster Agent at capacity (usage=3, limit=3).
    with sqlite_session_factory() as session:
        with pytest.raises(NoPermissionError, match="limit"):
            AgentComposerService.save_agent_app_composer(
                session=session,
                tenant_id=tenant_id,
                app_id=unbacked_agent_app_id,
                account_id=account.id,
                payload=ComposerSavePayload.model_validate(
                    {
                        "variant": ComposerVariant.AGENT_APP.value,
                        "save_strategy": ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION.value,
                        "new_agent_name": "Missing Backing",
                        "agent_soul": {"prompt": {"system_prompt": "Draft"}},
                    }
                ),
            )

    # Once a backing Agent exists, draft saves are zero-growth and succeed even while over limit (usage=4, limit=1).
    with sqlite_session_factory.begin() as session:
        backing_agent = Agent(
            id=str(uuid4()),
            tenant_id=tenant_id,
            name="Existing Backing",
            description="",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            app_id=unbacked_agent_app_id,
            backing_app_id=unbacked_agent_app_id,
            status=AgentStatus.ACTIVE,
            created_by=account.id,
            updated_by=account.id,
        )
        snapshot = AgentConfigSnapshot(
            id=str(uuid4()),
            tenant_id=tenant_id,
            agent_id=backing_agent.id,
            version=1,
            config_snapshot=AgentSoulConfig(),
            created_by=account.id,
        )
        backing_agent.active_config_snapshot_id = snapshot.id
        session.add_all([backing_agent, snapshot])

    _patch_features(monkeypatch, size=0, limit=1)
    with sqlite_session_factory() as session:
        saved = AgentComposerService.save_agent_app_composer(
            session=session,
            tenant_id=tenant_id,
            app_id=unbacked_agent_app_id,
            account_id=account.id,
            payload=ComposerSavePayload.model_validate(
                {
                    "variant": ComposerVariant.AGENT_APP.value,
                    "save_strategy": ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION.value,
                    "agent_soul": {"prompt": {"system_prompt": "Updated Draft"}},
                }
            ),
        )
        session.commit()
        assert saved["variant"] == ComposerVariant.AGENT_APP.value
        assert (
            session.scalar(
                select(sa.func.count(AgentConfigDraft.id)).where(
                    AgentConfigDraft.tenant_id == tenant_id,
                    AgentConfigDraft.draft_type == AgentConfigDraftType.DRAFT,
                )
            )
            == 1
        )


def test_openapi_check_app_quota_uses_shared_projection(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, _context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    subject = AccountSubject(
        AuthContext(
            token_type=TokenType.OAUTH_ACCOUNT,
            subject_email=account.email,
            subject_issuer=None,
            account_id=UUID(account.id),
            client_id=None,
            token_id=uuid4(),
            expires_at=None,
        )
    )

    # Stale-high Billing size=10 with 0 DB rows passes.
    _patch_features(monkeypatch, size=10, limit=1)
    with sqlite_session_factory() as session:
        ctx = Context(subject=subject, session=session, view_args={"workspace_id": tenant_id})
        ctx._workspace = tenant
        CheckAppQuota().run(subject, ctx, session)

    # Add 1 unbacked Roster Agent; stale-low Billing size=0 is rejected with 403 Forbidden.
    with sqlite_session_factory.begin() as session:
        _add_roster_agent(session, tenant_id=tenant_id, account_id=account.id, name="Roster Slot")
    _patch_features(monkeypatch, size=0, limit=1)
    with sqlite_session_factory() as session:
        ctx = Context(subject=subject, session=session, view_args={"workspace_id": tenant_id})
        ctx._workspace = tenant
        with pytest.raises(Forbidden, match="limit"):
            CheckAppQuota().run(subject, ctx, session)

    # Unlimited plan passes.
    _patch_features(monkeypatch, size=99, limit=0)
    with sqlite_session_factory() as session:
        ctx = Context(subject=subject, session=session, view_args={"workspace_id": tenant_id})
        ctx._workspace = tenant
        CheckAppQuota().run(subject, ctx, session)


def test_app_service_create_app_and_console_billing_wrap_enforce_projected_quota(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    tenant, account, _context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    monkeypatch.setattr(AppService, "finalize_created_app", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(AppService, "prepare_agent_soul", lambda *_args, **_kwargs: AgentSoulConfig())
    monkeypatch.setattr(
        "controllers.console.wraps.current_account_with_tenant",
        lambda: (account, tenant_id),
    )

    @cloud_edition_billing_resource_check("apps")
    def _console_create_view() -> str:
        return "admitted"

    # Stale-high Billing size=50 with 0 DB rows passes the Console wrap and creates a backed Agent App (1 slot).
    _patch_features(monkeypatch, size=50, limit=1)
    assert _console_create_view() == "admitted"
    with sqlite_session_factory() as session:
        created_agent_app = AppService().create_app(
            tenant_id,
            CreateAppParams(name="Backed Agent", mode="agent"),
            account,
            session=session,
        )
        assert created_agent_app.mode == AppMode.AGENT
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 1

    # Stale-low Billing size=0 with 1 logical slot in DB is rejected by both Console wrap (403) and AppService.
    _patch_features(monkeypatch, size=0, limit=1)
    with pytest.raises(Forbidden, match="limit"):
        _console_create_view()
    with sqlite_session_factory() as session:
        with pytest.raises(NoPermissionError, match="limit"):
            AppService().create_app(
                tenant_id,
                CreateAppParams(name="Blocked Workflow", mode="workflow"),
                account,
                session=session,
            )
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 1


def test_concurrent_last_slot_admissions_serialize_exactly_one_winner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    db_path = tmp_path / "concurrent_quota.sqlite3"
    engine = sa.create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    TypeBase.metadata.create_all(engine)
    concurrent_factory = sessionmaker(bind=engine, expire_on_commit=False)

    try:
        tenant, account, context = _seed_workspace(concurrent_factory)
        tenant_id = tenant.id
        with concurrent_factory.begin() as session:
            session.add(make_app(app_id=str(uuid4()), tenant_id=tenant_id, name="Baseline App", mode=AppMode.WORKFLOW))

        config_overrides(DEPLOYMENT_EDITION="CLOUD")
        _patch_features(monkeypatch, size=0, limit=2)

        # Case A: An ordinary Workflow App creation and a native Roster Agent App creation
        # race in two independent transactions for the single remaining slot (usage=1, limit=2).
        barrier = threading.Barrier(2)
        outcomes: list[str] = []
        errors: list[Exception] = []
        lock = threading.Lock()

        lifecycle = AppLifecycleGateway(
            session_factory=concurrent_factory,
            stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
        )
        agent_repo = AgentAppRepository(
            session_factory=concurrent_factory,
            stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
        )
        workflow_settings = AppCreationSettings(
            app={"is_universal": False, "enable_site": True, "enable_api": True},
            model_config=None,
        )
        agent_settings = AppCreationSettings(
            app={"is_universal": False, "enable_site": False, "enable_api": False},
            model_config=None,
        )

        def _create_workflow_app() -> None:
            barrier.wait(timeout=10)
            try:
                lifecycle.create(
                    context,
                    CreateAppParams(name="Racing Workflow", mode="workflow"),
                    workflow_settings,
                )
                with lock:
                    outcomes.append("workflow")
            except Exception as exc:
                with lock:
                    errors.append(exc)

        def _create_agent_app() -> None:
            quota = AppQuotaService.resolve_quota(tenant_id)
            barrier.wait(timeout=10)
            try:
                agent_repo.create_agent_app(
                    context,
                    CreateAppParams(name="Racing Agent", mode="agent"),
                    agent_settings,
                    default_model=None,
                    quota=quota,
                )
                with lock:
                    outcomes.append("agent")
            except Exception as exc:
                with lock:
                    errors.append(exc)

        threads = [
            threading.Thread(target=_create_workflow_app),
            threading.Thread(target=_create_agent_app),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
            assert not thread.is_alive()

        assert len(outcomes) == 1
        assert len(errors) == 1
        assert isinstance(errors[0], NoPermissionError)
        with concurrent_factory() as session:
            assert count_app_quota_resources(session, tenant_id=tenant_id) == 2

        # Case B: Two direct transactional writers race for slot 3 (usage=2, limit=3).
        barrier_b = threading.Barrier(2)
        outcomes_b: list[str] = []
        errors_b: list[Exception] = []

        def _direct_writer(kind: str) -> None:
            barrier_b.wait(timeout=10)
            try:
                with concurrent_factory.begin() as session:
                    admit_app_quota_growth(
                        session, tenant_id=tenant_id, quota=AppQuotaAllowance(limit=3), added_slots=1
                    )
                    if kind == "app":
                        session.add(
                            make_app(app_id=str(uuid4()), tenant_id=tenant_id, name="Direct App", mode=AppMode.WORKFLOW)
                        )
                    else:
                        _add_roster_agent(session, tenant_id=tenant_id, account_id=account.id, name="Direct Roster")
                with lock:
                    outcomes_b.append(kind)
            except Exception as exc:
                with lock:
                    errors_b.append(exc)

        threads_b = [
            threading.Thread(target=_direct_writer, args=("app",)),
            threading.Thread(target=_direct_writer, args=("roster",)),
        ]
        for thread in threads_b:
            thread.start()
        for thread in threads_b:
            thread.join(timeout=15)
            assert not thread.is_alive()

        assert len(outcomes_b) == 1
        assert len(errors_b) == 1
        assert isinstance(errors_b[0], NoPermissionError)
        with concurrent_factory() as session:
            assert count_app_quota_resources(session, tenant_id=tenant_id) == 3
    finally:
        engine.dispose()


def test_app_quota_allowance_and_centralized_creation_primitives(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    for invalid_limit in (0, -1):
        with pytest.raises(ValueError, match="positive"):
            AppQuotaAllowance(limit=invalid_limit)
    assert AppQuotaAllowance(limit=None) == UNLIMITED_APP_QUOTA

    tenant, account, _context = _seed_workspace(sqlite_session_factory)
    tenant_id = tenant.id
    quota = AppQuotaAllowance(limit=2)

    with sqlite_session_factory.begin() as session:
        app = create_app_record(
            session,
            tenant_id=tenant_id,
            name="Counted Workflow",
            mode=AppMode.WORKFLOW,
            enable_site=True,
            enable_api=True,
            created_by=account.id,
            maintainer=account.id,
            updated_by=account.id,
            quota=quota,
        )
        assert app.id
        roster = create_roster_agent_record(
            session,
            tenant_id=tenant_id,
            name="Counted Roster",
            source=AgentSource.ROSTER,
            created_by=account.id,
            updated_by=account.id,
            quota=quota,
        )
        assert roster.scope == AgentScope.ROSTER
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 2

    # At limit=2, ordinary Apps and Roster Agents are rejected by the creation primitives themselves.
    with pytest.raises(NoPermissionError, match="limit"):
        with sqlite_session_factory.begin() as session:
            create_app_record(
                session,
                tenant_id=tenant_id,
                name="Blocked Workflow",
                mode=AppMode.WORKFLOW,
                enable_site=True,
                enable_api=True,
                quota=quota,
            )

    with pytest.raises(NoPermissionError, match="limit"):
        with sqlite_session_factory.begin() as session:
            create_roster_agent_record(
                session,
                tenant_id=tenant_id,
                name="Blocked Roster",
                source=AgentSource.ROSTER,
                quota=quota,
            )

    # Zero-slot records (universal App, hidden runtime App, workflow-only Agent) succeed at capacity.
    with sqlite_session_factory.begin() as session:
        universal = create_app_record(
            session,
            tenant_id=tenant_id,
            name="Universal App",
            mode=AppMode.WORKFLOW,
            enable_site=True,
            enable_api=True,
            is_universal=True,
            quota=quota,
        )
        hidden = create_hidden_agent_runtime_app_record(
            session,
            tenant_id=tenant_id,
            name="Hidden Runtime",
            created_by=account.id,
            maintainer=account.id,
            updated_by=account.id,
        )
        workflow_agent = create_workflow_only_agent_record(
            session,
            tenant_id=tenant_id,
            name="Workflow Only",
            source=AgentSource.WORKFLOW,
            backing_app_id=hidden.id,
            created_by=account.id,
            updated_by=account.id,
        )
        assert universal.is_universal is True
        assert hidden.mode == AppMode.AGENT
        assert workflow_agent.scope == AgentScope.WORKFLOW_ONLY
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 2
