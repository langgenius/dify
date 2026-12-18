from collections.abc import Callable
from uuid import uuid4

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from enums import DeploymentEdition
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus
from models.model import AppMode
from services.app_quota_service import AppQuotaService
from services.entities.feature_entities import FeatureModel, LimitationModel, SystemFeatureModel
from services.errors.base import NoPermissionError
from services.feature_service import FeatureService
from services.feature_service_gateway import FeatureServiceGateway
from services.system_feature_service import SystemFeatureService
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant


def _make_agent(
    *,
    tenant_id: str,
    account_id: str,
    name: str,
    app_id: str | None = None,
    agent_kind: AgentKind = AgentKind.DIFY_AGENT,
    scope: AgentScope = AgentScope.ROSTER,
    source: AgentSource = AgentSource.ROSTER,
    status: AgentStatus = AgentStatus.ACTIVE,
) -> Agent:
    return Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        app_id=app_id,
        name=name,
        description="",
        agent_kind=agent_kind,
        scope=scope,
        source=source,
        status=status,
        created_by=account_id,
        updated_by=account_id,
    )


def test_public_system_features_delegate_to_existing_service(mocker: MockerFixture) -> None:
    system_features = SystemFeatureModel(
        agent_tracing_api_collection_enabled=False, deployment_edition=DeploymentEdition.COMMUNITY
    )
    get_system_features = mocker.patch.object(
        SystemFeatureService,
        "get_public_system_features",
        return_value=system_features,
    )

    result = FeatureServiceGateway().get_public_system_features()

    assert result is system_features
    get_system_features.assert_called_once_with()


def test_workspace_features_exclude_independently_queried_vector_space(mocker: MockerFixture) -> None:
    features = FeatureModel(vector_space=None)
    get_features = mocker.patch.object(FeatureService, "get_features", return_value=features)

    result = FeatureServiceGateway().get_workspace_features("workspace_123")

    assert result is features
    get_features.assert_called_once_with("workspace_123", exclude_vector_space=True)


def test_trial_models_delegate_to_workspace_aware_feature_service(mocker: MockerFixture) -> None:
    trial_models = ["langgenius/openai/openai"]
    get_trial_models = mocker.patch.object(FeatureService, "get_trial_models", return_value=trial_models)

    result = FeatureServiceGateway().get_trial_models("workspace_123")

    assert result == trial_models
    get_trial_models.assert_called_once_with("workspace_123")


def test_workspace_features_align_apps_size_with_authoritative_app_quota_on_cloud(
    sqlite_session_factory: sessionmaker[Session],
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
) -> None:
    tenant_id = str(uuid4())
    other_tenant_id = str(uuid4())
    account_id = str(uuid4())
    backing_runtime_app_id = str(uuid4())

    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=tenant_id, name="Primary Workspace"),
                make_tenant(tenant_id=other_tenant_id, name="Other Workspace"),
                make_account(account_id=account_id, name="Owner", email=f"owner-{account_id[:8]}@example.com"),
                # Counted ordinary apps (2): normal + disabled.
                make_app(
                    app_id=str(uuid4()),
                    tenant_id=tenant_id,
                    name="Normal Workflow",
                    mode=AppMode.WORKFLOW,
                    status=AppStatus.NORMAL,
                ),
                make_app(
                    app_id=str(uuid4()),
                    tenant_id=tenant_id,
                    name="Disabled Chat",
                    mode=AppMode.CHAT,
                    status=AppStatus.DISABLED,
                ),
                # Excluded apps: universal, hidden runtime agent apps, and other tenant.
                make_app(
                    app_id=str(uuid4()),
                    tenant_id=tenant_id,
                    name="Universal App",
                    mode=AppMode.CHAT,
                    is_universal=True,
                ),
                make_app(
                    app_id=backing_runtime_app_id,
                    tenant_id=tenant_id,
                    name="Roster Runtime Backing App",
                    mode=AppMode.AGENT,
                ),
                make_app(
                    app_id=str(uuid4()),
                    tenant_id=tenant_id,
                    name="Standalone Hidden Runtime App",
                    mode=AppMode.AGENT,
                ),
                make_app(
                    app_id=str(uuid4()),
                    tenant_id=other_tenant_id,
                    name="Other Tenant App",
                    mode=AppMode.WORKFLOW,
                ),
                # Counted Roster Dify Agents (3): unbacked active + app-backed active (counted once) + disabled.
                _make_agent(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name="Unbacked Roster Agent",
                    app_id=None,
                    status=AgentStatus.ACTIVE,
                ),
                _make_agent(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name="App-backed Roster Agent",
                    app_id=backing_runtime_app_id,
                    status=AgentStatus.ACTIVE,
                ),
                _make_agent(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name="Disabled Roster Agent",
                    status=AgentStatus.DISABLED,
                ),
                # Excluded agents: external_a2a, workflow_only, archived, and other tenant.
                _make_agent(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name="External A2A Agent",
                    agent_kind=AgentKind.EXTERNAL_A2A,
                    status=AgentStatus.ACTIVE,
                ),
                _make_agent(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name="Workflow Inline Agent",
                    scope=AgentScope.WORKFLOW_ONLY,
                    source=AgentSource.WORKFLOW,
                    status=AgentStatus.ACTIVE,
                ),
                _make_agent(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name="Archived Roster Agent",
                    status=AgentStatus.ARCHIVED,
                ),
                _make_agent(
                    tenant_id=other_tenant_id,
                    account_id=account_id,
                    name="Other Tenant Roster Agent",
                    status=AgentStatus.ACTIVE,
                ),
            ]
        )

    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    events: list[str] = []

    def _fake_get_features(requested_tenant_id: str, *, exclude_vector_space: bool = False) -> FeatureModel:
        assert requested_tenant_id == tenant_id
        assert exclude_vector_space is True
        events.append("get_features")
        return FeatureModel(apps=LimitationModel(size=1, limit=5), vector_space=None)

    mocker.patch.object(FeatureService, "get_features", side_effect=_fake_get_features)

    def _tracked_session_factory() -> Session:
        events.append("open_session")
        return sqlite_session_factory()

    gateway = FeatureServiceGateway(session_factory=_tracked_session_factory)
    result = gateway.get_workspace_features(tenant_id)

    assert result.apps.size == 5
    assert result.apps.limit == 5
    # Billing HTTP read must complete before opening the database session (DIFY-DATA-03).
    assert events == ["get_features", "open_session"]

    # Shared preflight admission agrees with /console/api/features at exact capacity (5 / 5).
    with pytest.raises(NoPermissionError, match="limit"):
        AppQuotaService.check_preflight_quota(
            tenant_id=tenant_id,
            added_slots=1,
            session_factory=sqlite_session_factory,
        )


def test_workspace_features_skip_db_app_quota_count_outside_cloud(
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION="COMMUNITY")
    features = FeatureModel(apps=LimitationModel(size=2, limit=0), vector_space=None)
    mocker.patch.object(FeatureService, "get_features", return_value=features)
    session_factory = mocker.Mock()

    result = FeatureServiceGateway(session_factory=session_factory).get_workspace_features("workspace_123")

    assert result is features
    assert result.apps.size == 2
    session_factory.assert_not_called()


def test_workspace_features_skip_db_app_quota_count_for_unbound_session_and_blank_workspace(
    unbound_session: Session,
    mocker: MockerFixture,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    blank_features = FeatureModel(apps=LimitationModel(size=3, limit=5), vector_space=None)
    mocker.patch.object(FeatureService, "get_features", return_value=blank_features)
    session_factory = mocker.Mock(return_value=unbound_session)
    gateway = FeatureServiceGateway(session_factory=session_factory)

    assert gateway.get_workspace_features("").apps.size == 3
    session_factory.assert_not_called()

    unbound_features = FeatureModel(apps=LimitationModel(size=4, limit=5), vector_space=None)
    mocker.patch.object(FeatureService, "get_features", return_value=unbound_features)

    assert gateway.get_workspace_features("workspace_123").apps.size == 4
    session_factory.assert_called_once_with()
