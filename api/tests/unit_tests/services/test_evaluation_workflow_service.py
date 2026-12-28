"""Tests for evaluation-specific workflow service behavior."""

import json
from collections.abc import Callable
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from blinker import Signal
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from enums import CloudPlan, DeploymentEdition
from graphon.enums import BuiltinNodeTypes
from models.enums import AppStatus
from models.model import App, AppMode
from models.workflow import Workflow, WorkflowKind, WorkflowType
from services.app.access import AppRunAccessFilter
from services.billing_client import billing
from services.errors.app import WorkflowNotFoundError
from services.errors.billing import BillingUpstreamUnavailableError
from services.errors.evaluation import (
    EvaluationDisabledError,
    EvaluationEntitlementUnavailableError,
    EvaluationPlanRequiredError,
)
from services.feature_service import WorkflowPublishEntitlement
from services.workflow_service import WorkflowService
from tests.helpers import billing_builders as builders
from tests.helpers.unit.model_factories import make_account, make_app


def _workflow(
    *,
    workflow_id: str,
    tenant_id: str,
    app_id: str,
    kind: WorkflowKind,
    version: str,
    workflow_type: WorkflowType = WorkflowType.WORKFLOW,
    nodes: list[dict[str, object]] | None = None,
) -> Workflow:
    return Workflow(
        id=workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        type=workflow_type,
        kind=kind,
        version=version,
        graph=json.dumps({"nodes": nodes or [], "edges": []}),
        _features="{}",
        created_by=str(uuid4()),
        _environment_variables="{}",
        _conversation_variables="{}",
        _rag_pipeline_variables="{}",
    )


@pytest.mark.parametrize("node_type", [BuiltinNodeTypes.HUMAN_INPUT, "trigger-webhook"])
def test_evaluation_workflow_rejects_nodes_that_can_pause_or_trigger(node_type: str) -> None:
    workflow = _workflow(
        workflow_id=str(uuid4()),
        tenant_id=str(uuid4()),
        app_id=str(uuid4()),
        kind=WorkflowKind.EVALUATION,
        version="1",
        nodes=[{"id": "blocked-node", "data": {"type": node_type, "title": "Blocked"}}],
    )

    with pytest.raises(ValueError, match="cannot contain trigger or human-input nodes"):
        WorkflowService._validate_evaluation_workflow_nodes(workflow)


def test_evaluation_workflow_requires_workflow_app_type() -> None:
    workflow = _workflow(
        workflow_id=str(uuid4()),
        tenant_id=str(uuid4()),
        app_id=str(uuid4()),
        kind=WorkflowKind.EVALUATION,
        version="1",
        workflow_type=WorkflowType.CHAT,
    )

    with pytest.raises(ValueError, match="must use the workflow app type"):
        WorkflowService._validate_evaluation_workflow_nodes(workflow)


def test_evaluation_workflow_requires_declared_end_output() -> None:
    workflow = _workflow(
        workflow_id=str(uuid4()),
        tenant_id=str(uuid4()),
        app_id=str(uuid4()),
        kind=WorkflowKind.EVALUATION,
        version="1",
        nodes=[{"id": "end", "data": {"type": BuiltinNodeTypes.END, "outputs": []}}],
    )

    with pytest.raises(ValueError, match="at least one End node output"):
        WorkflowService._validate_evaluation_workflow_nodes(workflow)


def test_ordinary_publish_preserves_active_evaluation_kind(sqlite_session: Session) -> None:
    active_workflow_id = str(uuid4())
    app = App(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
        name="Evaluator",
        description="",
        mode=AppMode.WORKFLOW,
        workflow_id=active_workflow_id,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )
    active_workflow = _workflow(
        workflow_id=active_workflow_id,
        tenant_id=app.tenant_id,
        app_id=app.id,
        kind=WorkflowKind.EVALUATION,
        version="1",
    )
    sqlite_session.add_all([app, active_workflow])
    sqlite_session.flush()

    kind = WorkflowService._resolve_publish_workflow_kind(
        session=sqlite_session,
        app_model=app,
        requested_kind=None,
    )

    assert kind == WorkflowKind.EVALUATION


def test_publish_kind_uses_explicit_request_or_standard_default(sqlite_session: Session) -> None:
    app = App(id=str(uuid4()), tenant_id=str(uuid4()), mode=AppMode.WORKFLOW)

    assert (
        WorkflowService._resolve_publish_workflow_kind(
            session=sqlite_session, app_model=app, requested_kind=WorkflowKind.EVALUATION
        )
        == WorkflowKind.EVALUATION
    )
    assert (
        WorkflowService._resolve_publish_workflow_kind(session=sqlite_session, app_model=app, requested_kind=None)
        == WorkflowKind.STANDARD
    )


@pytest.mark.parametrize("requested_kind", [None, WorkflowKind.EVALUATION])
@pytest.mark.parametrize(
    ("plan", "enabled", "error"),
    [
        (CloudPlan.SANDBOX, True, EvaluationPlanRequiredError),
        (CloudPlan.PROFESSIONAL, False, EvaluationDisabledError),
    ],
)
def test_cloud_cannot_publish_an_unavailable_evaluation_workflow(
    sqlite_session: Session,
    config_overrides: Callable[..., None],
    requested_kind: WorkflowKind | None,
    plan: CloudPlan,
    enabled: bool,
    error: type[Exception],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=enabled)
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    active_id = str(uuid4())
    app = make_app(app_id=app_id, tenant_id=tenant_id, mode=AppMode.WORKFLOW, workflow_id=active_id)
    active = _workflow(
        workflow_id=active_id,
        tenant_id=tenant_id,
        app_id=app_id,
        kind=WorkflowKind.EVALUATION,
        version="1",
    )
    draft = _workflow(
        workflow_id=str(uuid4()),
        tenant_id=tenant_id,
        app_id=app_id,
        kind=WorkflowKind.STANDARD,
        version=Workflow.VERSION_DRAFT,
    )
    sqlite_session.add_all([app, active, draft])
    # Commit: publish first prepares Tool setup from the draft in its own clean read session.
    sqlite_session.commit()

    with (
        patch(
            "services.workflow_service.FeatureService.get_workflow_publish_entitlement",
            return_value=WorkflowPublishEntitlement(
                plan=plan,
                workflow_max_tree_depth=30 if plan == CloudPlan.SANDBOX else 100,
            ),
        ) as get_entitlement,
        pytest.raises(error),
    ):
        WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)).publish_workflow(
            session=sqlite_session, app_model=app, account=make_account(), workflow_kind=requested_kind
        )

    if enabled:
        get_entitlement.assert_called_once_with(tenant_id)
    else:
        get_entitlement.assert_not_called()
    assert {workflow.id for workflow in sqlite_session.scalars(select(Workflow).where(Workflow.app_id == app_id))} == {
        active.id,
        draft.id,
    }


def test_cloud_evaluation_publish_reads_subscription_once_and_maps_billing_errors(
    sqlite_session: Session,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)
    tenant_id = str(uuid4())
    app = make_app(app_id=str(uuid4()), tenant_id=tenant_id, mode=AppMode.WORKFLOW)
    draft = _workflow(
        workflow_id=str(uuid4()),
        tenant_id=tenant_id,
        app_id=app.id,
        kind=WorkflowKind.STANDARD,
        version=Workflow.VERSION_DRAFT,
        nodes=[
            {"id": "start", "data": {"type": BuiltinNodeTypes.START}},
            {
                "id": "end",
                "data": {
                    "type": BuiltinNodeTypes.END,
                    "outputs": [{"variable": "score", "value_selector": ["start", "q"]}],
                },
            },
        ],
    )
    draft.graph = json.dumps(
        {
            "nodes": json.loads(draft.graph)["nodes"],
            "edges": [{"source": "start", "target": "end"}],
        }
    )
    sqlite_session.add_all([app, draft])
    sqlite_session.flush()
    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))

    with (
        patch.object(
            billing,
            "subscription_get_subscription_info",
            side_effect=BillingUpstreamUnavailableError("billing down"),
        ),
        pytest.raises(EvaluationEntitlementUnavailableError),
    ):
        service.publish_workflow(
            session=sqlite_session,
            app_model=app,
            account=make_account(),
            workflow_kind=WorkflowKind.EVALUATION,
        )

    with (
        patch.object(
            billing,
            "subscription_get_subscription_info",
            return_value=builders.subscription_info("professional", workflow_max_tree_depth=2),
        ) as read_subscription,
        patch("services.workflow_service.app_published_workflow_was_updated.send"),
    ):
        published = service.publish_workflow(
            session=sqlite_session,
            app_model=app,
            account=make_account(),
            workflow_kind=WorkflowKind.EVALUATION,
        )

    assert published.resolved_kind == WorkflowKind.EVALUATION
    read_subscription.assert_called_once_with(tenant_id=tenant_id, exclude_vector_space=True)


def test_list_evaluation_workflows_returns_only_each_apps_active_version(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    active_workflow_id = str(uuid4())
    app = App(
        id=app_id,
        tenant_id=tenant_id,
        name="Evaluator",
        description="",
        mode=AppMode.WORKFLOW,
        workflow_id=active_workflow_id,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )
    active_workflow = _workflow(
        workflow_id=active_workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        kind=WorkflowKind.EVALUATION,
        version="2",
    )
    historical_workflow = _workflow(
        workflow_id=str(uuid4()),
        tenant_id=tenant_id,
        app_id=app_id,
        kind=WorkflowKind.EVALUATION,
        version="1",
    )
    chat_app_id = str(uuid4())
    chat_workflow_id = str(uuid4())
    chat_app = App(
        id=chat_app_id,
        tenant_id=tenant_id,
        name="Chat evaluator",
        description="",
        mode=AppMode.ADVANCED_CHAT,
        workflow_id=chat_workflow_id,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )
    chat_workflow = _workflow(
        workflow_id=chat_workflow_id,
        tenant_id=tenant_id,
        app_id=chat_app_id,
        kind=WorkflowKind.EVALUATION,
        version="1",
        workflow_type=WorkflowType.CHAT,
    )
    sqlite_session.add_all([app, active_workflow, historical_workflow, chat_app, chat_workflow])
    sqlite_session.commit()

    workflow_service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    workflows, has_more = workflow_service.list_published_evaluation_workflows(
        session=sqlite_session,
        tenant_id=tenant_id,
        page=1,
        limit=10,
    )

    assert [workflow.id for workflow in workflows] == [active_workflow_id]
    assert has_more is False


def test_list_evaluation_workflows_filters_owner_name_and_escaped_keyword(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    owner_id = str(uuid4())
    workflows: list[Workflow] = []
    apps: list[App] = []
    for app_name, marked_name, creator in (
        ("Per%cent evaluator", "Named evaluator", owner_id),
        ("Percent other", "Other evaluator", str(uuid4())),
        ("Unnamed", "", owner_id),
    ):
        app_id = str(uuid4())
        workflow_id = str(uuid4())
        apps.append(
            App(
                id=app_id,
                tenant_id=tenant_id,
                name=app_name,
                description="",
                mode=AppMode.WORKFLOW,
                workflow_id=workflow_id,
                status=AppStatus.NORMAL,
                enable_site=True,
                enable_api=True,
                max_active_requests=0,
            )
        )
        workflow = _workflow(
            workflow_id=workflow_id,
            tenant_id=tenant_id,
            app_id=app_id,
            kind=WorkflowKind.EVALUATION,
            version="1",
        )
        workflow.marked_name = marked_name
        workflow.created_by = creator
        workflows.append(workflow)
    sqlite_session.add_all([*apps, *workflows])
    sqlite_session.commit()

    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    first_page, has_more = service.list_published_evaluation_workflows(
        session=sqlite_session, tenant_id=tenant_id, page=1, limit=1
    )
    assert len(first_page) == 1
    assert has_more is True

    filtered, has_more = service.list_published_evaluation_workflows(
        session=sqlite_session,
        tenant_id=tenant_id,
        page=1,
        limit=10,
        user_id=owner_id,
        named_only=True,
        keyword="  per%cent  ",
    )
    assert [workflow.id for workflow in filtered] == [workflows[0].id]
    assert has_more is False


def test_list_evaluation_workflows_filters_run_access_before_pagination(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    account_id = str(uuid4())
    workflows_by_name: dict[str, Workflow] = {}
    for order, (name, maintainer) in enumerate(
        (("older-denied", None), ("maintained", account_id), ("allowed", None), ("newer-denied", None)),
        start=1,
    ):
        app_id = str(uuid4())
        workflow_id = str(uuid4())
        app = make_app(
            app_id=app_id,
            tenant_id=tenant_id,
            mode=AppMode.WORKFLOW,
            workflow_id=workflow_id,
            maintainer=maintainer,
        )
        workflow = _workflow(
            workflow_id=workflow_id,
            tenant_id=tenant_id,
            app_id=app_id,
            kind=WorkflowKind.EVALUATION,
            version="1",
        )
        workflow.created_at = datetime(2026, 1, 1, 0, order)
        sqlite_session.add_all([app, workflow])
        workflows_by_name[name] = workflow
    sqlite_session.commit()

    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    run_access = AppRunAccessFilter(
        account_id, allowed_app_ids={workflows_by_name["allowed"].app_id}, denied_app_ids=set()
    )
    first_page, first_has_more = service.list_published_evaluation_workflows(
        session=sqlite_session, tenant_id=tenant_id, page=1, limit=1, run_access=run_access
    )
    second_page, second_has_more = service.list_published_evaluation_workflows(
        session=sqlite_session, tenant_id=tenant_id, page=2, limit=1, run_access=run_access
    )

    assert [workflow.id for workflow in first_page] == [workflows_by_name["allowed"].id]
    assert first_has_more is True
    assert [workflow.id for workflow in second_page] == [workflows_by_name["maintained"].id]
    assert second_has_more is False

    maintained_only, has_more = service.list_published_evaluation_workflows(
        session=sqlite_session,
        tenant_id=tenant_id,
        page=1,
        limit=10,
        run_access=AppRunAccessFilter(account_id, allowed_app_ids=set(), denied_app_ids=set()),
    )
    assert [workflow.id for workflow in maintained_only] == [workflows_by_name["maintained"].id]
    assert has_more is False

    default_access = AppRunAccessFilter(
        account_id,
        allowed_app_ids=None,
        denied_app_ids={workflows_by_name["newer-denied"].app_id},
    )
    page, has_more = service.list_published_evaluation_workflows(
        session=sqlite_session, tenant_id=tenant_id, page=1, limit=1, run_access=default_access
    )
    assert [workflow.id for workflow in page] == [workflows_by_name["allowed"].id]
    assert has_more is True


def test_convert_published_workflow_kind_updates_only_active_version(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, ENABLE_EVALUATION=True)
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    active_id = str(uuid4())
    account_id = str(uuid4())
    app = App(
        id=app_id,
        tenant_id=tenant_id,
        name="Evaluator",
        description="",
        mode=AppMode.WORKFLOW,
        workflow_id=active_id,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )
    active = _workflow(
        workflow_id=active_id,
        tenant_id=tenant_id,
        app_id=app_id,
        kind=WorkflowKind.STANDARD,
        version="2",
        nodes=[
            {"id": "unknown", "data": {"type": 17}},
            {"id": "end", "data": {"type": BuiltinNodeTypes.END, "outputs": [{"variable": "score"}]}},
        ],
    )
    historical = _workflow(
        workflow_id=str(uuid4()), tenant_id=tenant_id, app_id=app_id, kind=WorkflowKind.STANDARD, version="1"
    )
    sqlite_session.add_all([app, active, historical])
    sqlite_session.commit()
    published_updates: list[tuple[str, Session]] = []

    def record_published_update(sender: App, *, published_workflow: Workflow, session: Session) -> None:
        assert sender is app
        published_updates.append((published_workflow.id, session))

    published_signal = Signal()
    published_signal.connect(record_published_update)
    monkeypatch.setattr("services.workflow_service.app_published_workflow_was_updated", published_signal)
    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    account = make_account(account_id=account_id)
    converted = service.convert_published_workflow_kind(
        session=sqlite_session, app_model=app, target_kind=WorkflowKind.EVALUATION, account=account
    )
    sqlite_session.flush()

    assert converted is active
    assert converted.resolved_kind == WorkflowKind.EVALUATION
    assert converted.updated_by == account_id
    assert historical.resolved_kind == WorkflowKind.STANDARD
    assert published_updates == [(active_id, sqlite_session)]
    assert (
        service.convert_published_workflow_kind(
            session=sqlite_session, app_model=app, target_kind=WorkflowKind.EVALUATION, account=account
        )
        is active
    )
    assert published_updates == [(active_id, sqlite_session)]


@pytest.mark.parametrize("target_kind", [WorkflowKind.EVALUATION, WorkflowKind.STANDARD])
def test_cloud_sandbox_rejects_both_conversion_directions(
    sqlite_session: Session,
    config_overrides: Callable[..., None],
    target_kind: WorkflowKind,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)
    active_id = str(uuid4())
    active_kind = WorkflowKind.STANDARD if target_kind == WorkflowKind.EVALUATION else WorkflowKind.EVALUATION
    app = make_app(app_id=str(uuid4()), tenant_id=str(uuid4()), workflow_id=active_id, mode=AppMode.WORKFLOW)
    active = _workflow(
        workflow_id=active_id,
        tenant_id=app.tenant_id,
        app_id=app.id,
        kind=active_kind,
        version="1",
    )
    sqlite_session.add_all([app, active])
    sqlite_session.flush()
    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))

    with (
        patch(
            "services.workflow_service.FeatureService.get_workspace_plan",
            return_value=CloudPlan.SANDBOX,
        ) as get_workspace_plan,
        pytest.raises(EvaluationPlanRequiredError),
    ):
        service.convert_published_workflow_kind(
            session=sqlite_session, app_model=app, target_kind=target_kind, account=make_account()
        )

    get_workspace_plan.assert_called_once_with(app.tenant_id)
    sqlite_session.refresh(active)
    assert active.resolved_kind == active_kind


@pytest.mark.parametrize("plan", ["professional", "team"])
@pytest.mark.parametrize("target_kind", [WorkflowKind.EVALUATION, WorkflowKind.STANDARD])
def test_cloud_paid_plan_allows_both_conversion_directions(
    sqlite_session: Session,
    config_overrides: Callable[..., None],
    target_kind: WorkflowKind,
    plan: str,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)
    active_id = str(uuid4())
    active_kind = WorkflowKind.STANDARD if target_kind == WorkflowKind.EVALUATION else WorkflowKind.EVALUATION
    app = make_app(app_id=str(uuid4()), tenant_id=str(uuid4()), workflow_id=active_id, mode=AppMode.WORKFLOW)
    active = _workflow(
        workflow_id=active_id,
        tenant_id=app.tenant_id,
        app_id=app.id,
        kind=active_kind,
        version="1",
        nodes=[{"id": "end", "data": {"type": BuiltinNodeTypes.END, "outputs": [{"variable": "score"}]}}],
    )
    sqlite_session.add_all([app, active])
    sqlite_session.flush()

    with (
        patch("services.workflow_service.FeatureService.get_workspace_plan", return_value=CloudPlan(plan)),
        patch("services.workflow_service.app_published_workflow_was_updated.send"),
    ):
        converted = WorkflowService(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)
        ).convert_published_workflow_kind(
            session=sqlite_session, app_model=app, target_kind=target_kind, account=make_account()
        )

    assert converted.resolved_kind == target_kind


def test_enterprise_conversion_skips_cloud_billing(
    sqlite_session: Session, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, ENABLE_EVALUATION=True)
    active_id = str(uuid4())
    app = make_app(app_id=str(uuid4()), tenant_id=str(uuid4()), workflow_id=active_id, mode=AppMode.WORKFLOW)
    active = _workflow(
        workflow_id=active_id,
        tenant_id=app.tenant_id,
        app_id=app.id,
        kind=WorkflowKind.EVALUATION,
        version="1",
    )
    sqlite_session.add_all([app, active])
    sqlite_session.flush()

    with (
        patch("services.workflow_service.FeatureService.get_workspace_plan", side_effect=AssertionError("no billing")),
        patch("services.workflow_service.app_published_workflow_was_updated.send"),
    ):
        converted = WorkflowService(
            sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)
        ).convert_published_workflow_kind(
            session=sqlite_session, app_model=app, target_kind=WorkflowKind.STANDARD, account=make_account()
        )

    assert converted.resolved_kind == WorkflowKind.STANDARD


def test_cloud_conversion_propagates_billing_failure(config_overrides: Callable[..., None]) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)

    with (
        patch(
            "services.workflow_service.FeatureService.get_workspace_plan",
            side_effect=BillingUpstreamUnavailableError("billing unavailable"),
        ),
        pytest.raises(EvaluationEntitlementUnavailableError),
    ):
        WorkflowService._require_evaluation_workflow_access(str(uuid4()))


def test_convert_published_workflow_kind_rejects_missing_active_version(
    sqlite_session: Session, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, ENABLE_EVALUATION=True)
    app = App(id=str(uuid4()), tenant_id=str(uuid4()), workflow_id=str(uuid4()), mode=AppMode.WORKFLOW)
    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))

    with pytest.raises(WorkflowNotFoundError, match="Published workflow not found"):
        service.convert_published_workflow_kind(
            session=sqlite_session,
            app_model=app,
            target_kind=WorkflowKind.EVALUATION,
            account=make_account(account_id=str(uuid4())),
        )


def test_convert_published_workflow_kind_rejects_invalid_kind(sqlite_session: Session) -> None:
    app = App(id=str(uuid4()), tenant_id=str(uuid4()), mode=AppMode.WORKFLOW)
    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))

    with pytest.raises(ValueError, match="target_kind must be either"):
        service.convert_published_workflow_kind(
            session=sqlite_session,
            app_model=app,
            target_kind=WorkflowKind.SNIPPET,
            account=make_account(),
        )


def test_publish_evaluation_workflow_for_app_uses_caller_session(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    workflow_id = str(uuid4())
    app = make_app(app_id=app_id, tenant_id=tenant_id, mode=AppMode.WORKFLOW)
    account = make_account(account_id="account-1")
    created_at = datetime(2026, 11, 13)
    workflow = _workflow(
        workflow_id=workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        kind=WorkflowKind.EVALUATION,
        version="1",
    )
    workflow.created_at = created_at
    sqlite_session.add(app)
    sqlite_session.flush()
    calls: list[dict[str, object]] = []

    def publish(**kwargs: object) -> Workflow:
        calls.append(kwargs)
        return workflow

    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    monkeypatch.setattr(service, "publish_evaluation_workflow", publish)

    result = service.publish_evaluation_workflow_for_app(app_model=app, account=account, session=sqlite_session)

    assert result == created_at
    assert calls[0]["session"] is sqlite_session
    assert app.workflow_id == workflow_id
    assert app.updated_by == account.id


def test_convert_published_workflow_kind_for_app_uses_caller_session(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, ENABLE_EVALUATION=True)
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    active_id = str(uuid4())
    app = make_app(app_id=app_id, tenant_id=tenant_id, workflow_id=active_id, mode=AppMode.WORKFLOW)
    workflow = _workflow(
        workflow_id=active_id,
        tenant_id=tenant_id,
        app_id=app_id,
        kind=WorkflowKind.STANDARD,
        version="2",
        nodes=[{"id": "end", "data": {"type": BuiltinNodeTypes.END, "outputs": [{"variable": "score"}]}}],
    )
    sqlite_session.add_all([app, workflow])
    sqlite_session.flush()
    published_updates: list[tuple[str, Session]] = []

    def record_published_update(sender: App, *, published_workflow: Workflow, session: Session) -> None:
        assert sender is app
        published_updates.append((published_workflow.id, session))

    published_signal = Signal()
    published_signal.connect(record_published_update)
    monkeypatch.setattr("services.workflow_service.app_published_workflow_was_updated", published_signal)
    service = WorkflowService(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))

    result = service.convert_published_workflow_kind_for_app(
        app_model=app,
        target_kind=WorkflowKind.EVALUATION,
        account=make_account(account_id="account-1"),
        session=sqlite_session,
    )

    assert result == (workflow.id, "workflow", "evaluation", workflow.updated_at)
    assert workflow.resolved_kind == WorkflowKind.EVALUATION
    assert published_updates == [(workflow.id, sqlite_session)]
