"""Agent deletion uses real admission and one transaction before external cleanup."""

from dataclasses import dataclass, field, replace
from http import HTTPStatus
from uuid import uuid4

import pytest
from celery import Celery
from celery import current_app as current_celery_app
from celery.signals import before_task_publish
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from constants.resource_access_token import ResourceAccessTokenResourceType
from events.app_event import app_was_deleted
from machinery.context import RequestContext
from models.account import TenantAccountJoin, TenantAccountRole
from models.agent import (
    Agent,
    AgentConfigVersionKind,
    AgentHomeSnapshot,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.enums import AppStatus, TagType
from models.evaluation import (
    EvaluationConfiguration,
    EvaluationRun,
    EvaluationRunItem,
    EvaluationRunStatus,
    EvaluationTargetType,
)
from models.model import App, AppMode, Tag, TagBinding
from models.resource_access_token import ResourceAccessToken, ResourceAccessTokenRelation
from repositories.agent.agent_app_repository import AgentAppRepository
from services.agent.agent_app_service import AgentAppDeletionService
from services.entities.app_entities import AppDeletion, AppEvent
from services.errors.app import AppDeploymentCheckError, AppStillDeployedError
from services.evaluation_service import EvaluationService
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)


@dataclass
class RecordedCleanup:
    """Record external cleanup after verifying the deletion committed."""

    sessions: sessionmaker[Session]
    published: list[AppDeletion] = field(default_factory=list)
    deployment_refusal: Exception | None = None
    deployments_asked: list[str] = field(default_factory=list)

    def require_undeployed(self, app_id: str) -> None:
        self.deployments_asked.append(app_id)
        if self.deployment_refusal is not None:
            raise self.deployment_refusal

    def deleted(self, context: RequestContext, deleted: AppDeletion) -> None:
        assert context.active_workspace_id == deleted.app.tenant_id
        with self.sessions() as session:
            assert session.get(App, deleted.app.id) is None
            assert deleted.backing_agent_id is not None
            agent = session.get(Agent, deleted.backing_agent_id)
            assert agent is not None
            assert agent.status == AgentStatus.ARCHIVED
        self.published.append(deleted)


@pytest.fixture
def cleanup(harness: Harness) -> RecordedCleanup:
    services = harness.client.application.extensions["application_services"]
    recorded = RecordedCleanup(sessions=harness.sessions)
    repository = AgentAppRepository(
        session_factory=harness.sessions, stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup
    )
    harness.client.application.extensions["application_services"] = replace(
        services,
        agent_apps=replace(
            services.agent_apps,
            lifecycle=AgentAppDeletionService(
                store=repository,
                require_undeployed=recorded.require_undeployed,
                notify_deleted=recorded.deleted,
                backfill=True,
            ),
        ),
    )
    return recorded


def _create_access_token(harness: Harness, app_id: str) -> str:
    with harness.sessions.begin() as session:
        token = ResourceAccessToken(
            tenant_id=harness.tenant_id,
            name="API access",
            track_id=str(uuid4())[:24],
            token=str(uuid4()),
            created_by=harness.account_id,
        )
        session.add(token)
        session.flush()
        session.add(
            ResourceAccessTokenRelation(
                token_id=token.id, resource_type=ResourceAccessTokenResourceType.APP, app_id=app_id
            )
        )
        return token.id


def _create_evaluation(harness: Harness, *, agent_id: str, tenant_id: str) -> tuple[str, str, str]:
    """Persist a completed Agent evaluation and its config and item for transaction assertions."""
    with harness.sessions.begin() as session:
        config = EvaluationConfiguration(
            tenant_id=tenant_id,
            target_type=EvaluationTargetType.AGENTS,
            target_id=agent_id,
            created_by=harness.account_id,
            updated_by=harness.account_id,
        )
        session.add(config)
        session.flush()
        run = EvaluationRun(
            tenant_id=tenant_id,
            target_type=EvaluationTargetType.AGENTS,
            target_id=agent_id,
            evaluation_config_id=config.id,
            config_snapshot="{}",
            status=EvaluationRunStatus.COMPLETED,
            created_by=harness.account_id,
        )
        session.add(run)
        session.flush()
        item = EvaluationRunItem(evaluation_run_id=run.id, item_index=0)
        session.add(item)
        session.flush()
        return config.id, run.id, item.id


# spec: agent-v2-lifecycle/release-only-one-slot
@pytest.mark.parametrize("status", [AgentStatus.ACTIVE, AgentStatus.DISABLED])
def test_delete_archives_agent_and_removes_access_grants_before_cleanup(
    harness: Harness, cleanup: RecordedCleanup, status: AgentStatus
) -> None:
    agent_id, app_id = harness.create_agent(published=True)
    candidates = [
        make_app(app_id=str(uuid4()), tenant_id=harness.tenant_id, status=AppStatus.DISABLED) for _ in range(2)
    ]
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_id).status = status
        session.add_all(candidates)
    token_id = _create_access_token(harness, app_id)

    response = harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers)

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert response.data == b""
    assert cleanup.deployments_asked == [app_id]
    with harness.sessions() as session:
        assert session.get(App, app_id) is None
        agent = session.get(Agent, agent_id)
        assert agent is not None
        assert agent.status == AgentStatus.ARCHIVED
        assert agent.archived_by == harness.account_id
        restored = [app for app in candidates if session.get_one(App, app.id).status == AppStatus.NORMAL]
        assert len(restored) == (1 if status == AgentStatus.ACTIVE else 0)
        assert session.get(ResourceAccessToken, token_id) is None
        assert (
            session.scalar(
                select(ResourceAccessTokenRelation.id).where(ResourceAccessTokenRelation.token_id == token_id)
            )
            is None
        )
    [published] = cleanup.published
    assert published.app.id == app_id
    assert published.app.tenant_id == harness.tenant_id
    assert published.backing_agent_id == agent_id


@pytest.mark.usefixtures("cleanup")
def test_delete_removes_only_the_archived_agents_tag_bindings(harness: Harness) -> None:
    agent_id, _ = harness.create_agent()
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_id).name = "Archived Agent"
    other_id, _ = harness.create_agent()
    with harness.sessions.begin() as session:
        tag = Tag(tenant_id=harness.tenant_id, type=TagType.AGENT, name="Research", created_by=harness.account_id)
        session.add(tag)
        session.flush()
        tag_id = tag.id
        session.add_all(
            TagBinding(tenant_id=harness.tenant_id, tag_id=tag_id, target_id=target_id, created_by=harness.account_id)
            for target_id in (agent_id, other_id)
        )

    response = harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers)
    assert response.status_code == HTTPStatus.NO_CONTENT
    with harness.sessions() as session:
        assert session.get(Tag, tag_id) is not None
        assert session.scalars(select(TagBinding.target_id).where(TagBinding.tag_id == tag_id)).all() == [other_id]


def test_delete_retires_resources_and_preserves_shared_tokens(harness: Harness, cleanup: RecordedCleanup) -> None:
    agent_id, app_id = harness.create_agent()
    shared_token_id = _create_access_token(harness, app_id)
    with harness.sessions.begin() as session:
        other_app = App(
            tenant_id=harness.tenant_id,
            name="Other app",
            mode=AppMode.CHAT,
            enable_site=False,
            enable_api=True,
        )
        session.add(other_app)
        session.flush()
        other_app_id = other_app.id
        session.add(
            ResourceAccessTokenRelation(
                token_id=shared_token_id, resource_type=ResourceAccessTokenResourceType.APP, app_id=other_app_id
            )
        )
        workspace = AgentWorkspace(
            tenant_id=harness.tenant_id,
            app_id=app_id,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id=str(uuid4()),
            owner_scope_key="",
            backend_workspace_ref="workspace-ref",
        )
        session.add(workspace)
        session.flush()
        binding = AgentWorkspaceBinding(
            tenant_id=harness.tenant_id,
            app_id=app_id,
            workspace_id=workspace.id,
            agent_id=agent_id,
            agent_config_version_id=str(uuid4()),
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            backend_binding_ref="binding-ref",
        )
        snapshot = AgentHomeSnapshot(tenant_id=harness.tenant_id, agent_id=agent_id, snapshot_ref="snapshot-ref")
        session.add_all([binding, snapshot])
        session.flush()
        workspace_id, binding_id, snapshot_id = workspace.id, binding.id, snapshot.id

    response = harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers)

    assert response.status_code == HTTPStatus.NO_CONTENT
    with harness.sessions() as session:
        assert session.get(ResourceAccessToken, shared_token_id) is not None
        remaining = session.scalars(
            select(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.token_id == shared_token_id)
        ).all()
        assert [relation.app_id for relation in remaining] == [other_app_id]
        workspace = session.get(AgentWorkspace, workspace_id)
        binding = session.get(AgentWorkspaceBinding, binding_id)
        snapshot = session.get(AgentHomeSnapshot, snapshot_id)
        assert workspace is not None
        assert workspace.status == AgentWorkingResourceStatus.RETIRED
        assert binding is not None
        assert binding.status == AgentWorkingResourceStatus.RETIRED
        assert snapshot is not None
        assert snapshot.status == AgentWorkingResourceStatus.RETIRED
    [published] = cleanup.published
    # Retiring the last binding also retires its workspace; collection follows
    # the binding to that retired workspace.
    assert published.workspace_ids == []
    assert published.binding_ids == [binding_id]
    assert published.home_snapshot_ids == [snapshot_id]


def test_real_cleanup_publishes_tasks_after_commit(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent()
    config_id, run_id, item_id = _create_evaluation(harness, agent_id=agent_id, tenant_id=harness.tenant_id)
    foreign_config_id, foreign_run_id, foreign_item_id = _create_evaluation(
        harness, agent_id=agent_id, tenant_id=str(uuid4())
    )
    restore_app = current_celery_app.set_current
    broker = Celery("agent-app-delete-test", broker="memory://")
    broker.conf.update(task_always_eager=False, task_ignore_result=True, task_publish_retry=False)
    published: list[str] = []
    events: list[AppEvent] = []

    def on_publish(sender: str | None = None, **_kwargs: object) -> None:
        if sender is not None:
            with harness.sessions() as session:
                assert session.get(App, app_id) is None
                assert session.get(EvaluationConfiguration, config_id) is None
                assert session.get(EvaluationRun, run_id) is None
                assert session.get(EvaluationRunItem, item_id) is None
            published.append(sender)

    def on_deleted(sender: object) -> None:
        assert isinstance(sender, AppEvent)
        with harness.sessions() as session:
            assert session.get(App, app_id) is None
        events.append(sender)

    before_task_publish.connect(on_publish)
    app_was_deleted.connect(on_deleted, weak=False)
    try:
        response = harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers)
    finally:
        app_was_deleted.disconnect(on_deleted)
        broker.close()
        restore_app()
    assert response.status_code == HTTPStatus.NO_CONTENT
    assert [event.id for event in events] == [app_id]
    assert any("remove_app_and_related_data" in name for name in published)
    assert any("collect_agent_resources" in name for name in published)
    with harness.sessions() as session:
        assert session.get(EvaluationConfiguration, foreign_config_id) is not None
        assert session.get(EvaluationRun, foreign_run_id) is not None
        assert session.get(EvaluationRunItem, foreign_item_id) is not None


def test_delete_rejects_cross_tenant_and_wrong_app_mode(harness: Harness, cleanup: RecordedCleanup) -> None:
    foreign_id, foreign_app_id = harness.create_agent(tenant_id=str(uuid4()))
    wrong_mode_id, wrong_app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        app = session.get(App, wrong_app_id)
        assert app is not None
        app.mode = AppMode.CHAT

    for agent_id in (foreign_id, wrong_mode_id, str(uuid4())):
        assert (
            harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers).status_code
            == HTTPStatus.NOT_FOUND
        )
    with harness.sessions() as session:
        assert session.get(App, foreign_app_id) is not None
        assert session.get(App, wrong_app_id) is not None
    assert cleanup.published == []


@pytest.mark.parametrize(
    ("refusal", "status", "code"),
    [
        (AppStillDeployedError(), HTTPStatus.CONFLICT, "app_in_use"),
        (AppDeploymentCheckError(), HTTPStatus.SERVICE_UNAVAILABLE, "app_deploy_unavailable"),
    ],
)
@pytest.mark.parametrize("agent_status", [AgentStatus.ACTIVE, AgentStatus.DISABLED])
def test_an_agent_that_may_still_be_deployed_is_not_deleted(
    harness: Harness,
    cleanup: RecordedCleanup,
    refusal: Exception,
    status: HTTPStatus,
    code: str,
    agent_status: AgentStatus,
) -> None:
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_id).status = agent_status
    cleanup.deployment_refusal = refusal

    response = harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers)

    assert response.status_code == status
    assert response.get_json()["code"] == code
    assert cleanup.deployments_asked == [app_id]
    with harness.sessions() as session:
        assert session.get(App, app_id) is not None
        assert session.get_one(Agent, agent_id).status == agent_status
    assert cleanup.published == []


def test_delete_rejects_member_before_mutation(harness: Harness, cleanup: RecordedCleanup) -> None:
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id))
        assert membership is not None
        membership.role = TenantAccountRole.NORMAL
    assert (
        harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers).status_code
        == HTTPStatus.FORBIDDEN
    )
    with harness.sessions() as session:
        assert session.get(App, app_id) is not None
    assert cleanup.published == []


def test_rbac_allows_agent_owner_with_normal_workspace_role(harness: Harness, cleanup: RecordedCleanup) -> None:
    agent_id, app_id = harness.create_agent()
    with harness.sessions.begin() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id))
        assert membership is not None
        membership.role = TenantAccountRole.NORMAL
    with config_overrides_context(RBAC_ENABLED=True):
        response = harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers)
    assert response.status_code == HTTPStatus.NO_CONTENT
    with harness.sessions() as session:
        assert session.get(App, app_id) is None
    assert len(cleanup.published) == 1


def test_delete_rolls_back_grants_and_agent_when_app_write_fails(harness: Harness, cleanup: RecordedCleanup) -> None:
    agent_id, app_id = harness.create_agent()
    token_id = _create_access_token(harness, app_id)
    config_id, run_id, item_id = _create_evaluation(harness, agent_id=agent_id, tenant_id=harness.tenant_id)

    def reject_delete(_mapper: object, _connection: object, _target: object) -> None:
        raise RuntimeError("delete failed")

    event.listen(App, "before_delete", reject_delete)
    try:
        response = harness.client.delete(f"/console/api/agent/{agent_id}", headers=harness.headers)
    finally:
        event.remove(App, "before_delete", reject_delete)
    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    with harness.sessions() as session:
        assert session.get(App, app_id) is not None
        agent = session.get(Agent, agent_id)
        assert agent is not None
        assert agent.status == AgentStatus.ACTIVE
        assert session.get(ResourceAccessToken, token_id) is not None
        assert session.get(EvaluationConfiguration, config_id) is not None
        assert session.get(EvaluationRun, run_id) is not None
        assert session.get(EvaluationRunItem, item_id) is not None
        assert (
            session.scalar(
                select(ResourceAccessTokenRelation.id).where(ResourceAccessTokenRelation.token_id == token_id)
            )
            is not None
        )
    assert cleanup.published == []
