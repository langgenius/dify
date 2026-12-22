import json

import pytest
from sqlalchemy import Select, event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from controllers.console.app.workflow import WorkflowResponse
from core.helper.encrypter import full_mask_token
from extensions.application_services.workflow import _sync_publication_knowledge_spaces
from graphon.variables import FloatVariable, IntegerVariable, SecretVariable, StringVariable
from machinery.context import RequestContext
from models import Account, App
from models.account import TenantAccountJoin, TenantAccountRole
from models.dataset import AppDatasetJoin
from models.model import AppMode
from models.workflow import Workflow, WorkflowKind, WorkflowVersionCounter
from repositories.workflow.definition_repository import (
    WorkflowDefinitionRepository,
    WorkflowDefinitionStore,
    workflow_record,
    workflow_snapshot,
)
from repositories.workflow.draft_repository import WorkflowDraftRepository
from services.agent.workflow_binding_service import WorkflowAgentPublishService
from services.app.console_service import ConsoleAppNotFoundError
from services.errors.workflow_service import DraftWorkflowDeletionError, WorkflowInUseError
from services.workflow.contracts import WorkflowOwner
from services.workflow.environment_variable_service import prepare_environment_variables
from services.workflow.publication_service import prepare_publication, publish_workflow
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant, make_workflow


@pytest.mark.parametrize(
    ("active_kind", "draft_kind", "expected_kind"),
    [
        (None, WorkflowKind.EVALUATION, WorkflowKind.STANDARD),
        (WorkflowKind.STANDARD, WorkflowKind.EVALUATION, WorkflowKind.STANDARD),
        (WorkflowKind.EVALUATION, WorkflowKind.STANDARD, WorkflowKind.EVALUATION),
    ],
)
def test_publish_preserves_active_evaluator_kind(
    sqlite_session: Session,
    active_kind: WorkflowKind | None,
    draft_kind: WorkflowKind,
    expected_kind: WorkflowKind,
) -> None:
    """The active publication, not the editable draft, determines the new kind."""
    active_id = "active-1" if active_kind is not None else None
    app = make_app(app_id="app-1", mode=AppMode.WORKFLOW, workflow_id=active_id)
    draft = make_workflow(workflow_id="draft-1", app_id=app.id, kind=draft_kind)
    sqlite_session.add_all([app, draft])
    if active_kind is not None:
        sqlite_session.add(make_workflow(workflow_id="active-1", app_id=app.id, kind=active_kind, version="2026-01-01"))
    sqlite_session.flush()

    published = WorkflowDefinitionStore.publish_workflow(
        session=sqlite_session,
        app_model=app,
        account=make_account(account_id="account-1"),
        marked_name="Release",
        marked_comment="",
    )
    sqlite_session.commit()

    assert published.kind == expected_kind
    assert published.version != draft.version
    assert sqlite_session.get(type(draft), published.id) is published


def test_workflow_record_preserves_variable_types_and_masks_stored_secrets(sqlite_session: Session) -> None:
    """Project persisted variables without decrypting secrets or changing storage."""
    stored = json.dumps(
        {
            "TEXT": {"name": "TEXT", "value_type": "string", "value": "hello"},
            "COUNT": {"name": "COUNT", "value_type": "number", "value": 42},
            "RATIO": {"name": "RATIO", "value_type": "number", "value": 1.5},
            "TOKEN": {"name": "TOKEN", "value_type": "secret", "value": "opaque-ciphertext"},
        }
    )
    workflow = make_workflow()
    workflow._environment_variables = stored
    sqlite_session.add(workflow)
    sqlite_session.commit()

    record = workflow_record(workflow, sqlite_session)
    variables = {variable.name: variable for variable in record.environment_variables}

    assert isinstance(variables["TEXT"], StringVariable)
    assert variables["TEXT"].value == "hello"
    assert isinstance(variables["COUNT"], IntegerVariable)
    assert variables["COUNT"].value == 42
    assert isinstance(variables["RATIO"], FloatVariable)
    assert variables["RATIO"].value == 1.5
    assert isinstance(variables["TOKEN"], SecretVariable)
    assert variables["TOKEN"].value == full_mask_token()
    assert workflow._environment_variables == stored
    sqlite_session.refresh(workflow)
    assert workflow._environment_variables == stored


@pytest.mark.parametrize("stored", ["", "{}"])
def test_workflow_record_returns_empty_environment_variables(sqlite_session: Session, stored: str) -> None:
    """Project an empty stored environment to an empty list without rewriting it."""
    workflow = make_workflow()
    workflow._environment_variables = stored
    sqlite_session.add(workflow)
    sqlite_session.commit()

    record = workflow_record(workflow, sqlite_session)

    assert record.environment_variables == []
    assert workflow._environment_variables == stored


CONTEXT = RequestContext("request", None, "account-1", "tenant-1")


@pytest.fixture
def seeded(sqlite_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_account(),
                make_tenant(),
                TenantAccountJoin(tenant_id="tenant-1", account_id="account-1", role=TenantAccountRole.OWNER),
                make_app(workflow_id="published", mode=AppMode.WORKFLOW, created_by="account-1"),
                make_workflow(workflow_id="draft"),
                make_workflow(workflow_id="published", version="1", version_number=1),
                WorkflowVersionCounter(app_id="app-1", last_version_number=1),
            ]
        )
    return sqlite_session_factory


@pytest.fixture
def repository(seeded: sessionmaker[Session]) -> WorkflowDefinitionRepository:
    return WorkflowDefinitionRepository(
        session_factory=seeded, publication_knowledge_spaces=_sync_publication_knowledge_spaces
    )


def test_published_result_is_complete_after_session_closes(repository: WorkflowDefinitionRepository) -> None:
    record = repository.published(CONTEXT, "app-1")
    assert record is not None
    response = WorkflowResponse.model_validate(record, from_attributes=True).model_dump(mode="json")
    assert response["id"] == "published"
    assert response["version_number"] == 1
    assert response["created_by"]["id"] == "account-1"
    assert response["tool_published"] is False


def test_update_version_remarks_masks_secrets_without_key_io(
    seeded: sessionmaker[Session], repository: WorkflowDefinitionRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.helper.encrypter import full_mask_token

    environment = json.dumps(
        {
            "API_KEY": {"id": "secret-id", "name": "API_KEY", "value_type": "secret", "value": "ciphertext"},
            "COUNT": {"id": "number-id", "name": "COUNT", "value_type": "number", "value": 3},
        }
    )
    with seeded.begin() as session:
        workflow = session.get(Workflow, "published")
        assert workflow is not None
        workflow._environment_variables = environment
    sessions: list[Session] = []

    def opened(session: Session, *_args: object) -> None:
        sessions.append(session)

    def key_io(**_kwargs: object) -> str:
        assert all(not session.in_transaction() for session in sessions)
        pytest.fail("A display-only projection must not wrap or unwrap secret values")

    monkeypatch.setattr("core.helper.encrypter.decrypt_token", key_io)
    monkeypatch.setattr("core.helper.encrypter.encrypt_token", key_io)
    event.listen(seeded, "after_begin", opened)
    try:
        record = repository.update(CONTEXT, "app-1", "published", {"marked_comment": "New remarks"})
        assert record is not None
        assert sessions
        assert all(not session.in_transaction() for session in sessions)
        assert {variable.name: variable.value for variable in record.environment_variables} == {
            "API_KEY": full_mask_token(),
            "COUNT": 3,
        }
        response = WorkflowResponse.model_validate(record, from_attributes=True)
        assert response.marked_comment == "New remarks"
        assert response.environment_variables[0].value == full_mask_token()
    finally:
        event.remove(seeded, "after_begin", opened)
    with seeded() as session:
        workflow = session.get(Workflow, "published")
        assert workflow is not None
        assert workflow.marked_comment == "New remarks"
        assert workflow.updated_by == CONTEXT.account_id
        assert workflow._environment_variables == environment


def test_version_counter_allocation_is_rolled_back_with_publication(seeded: sessionmaker[Session]) -> None:
    from repositories.workflow.version_repository import allocate_version_number

    with seeded.begin() as session:
        assert allocate_version_number(session=session, app_id="app-1") == 2
    with seeded() as session, session.begin():
        assert allocate_version_number(session=session, app_id="app-1") == 3
        session.rollback()
    with seeded.begin() as session:
        assert allocate_version_number(session=session, app_id="app-1") == 3


def test_draft_projection_does_not_mutate_persisted_graph(
    seeded: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        WorkflowAgentPublishService,
        "project_draft_bindings_to_graph",
        lambda _self, **_kwargs: {"nodes": [{"id": "projected"}]},
    )
    repository = WorkflowDefinitionRepository(
        session_factory=seeded, publication_knowledge_spaces=_sync_publication_knowledge_spaces
    )
    with repository.draft(CONTEXT, "app-1") as draft:
        assert draft is not None
        projected = WorkflowAgentPublishService(repository=draft.bindings).project_draft_bindings_to_graph(
            draft_workflow=draft.workflow
        )
    assert projected == {"nodes": [{"id": "projected"}]}
    with seeded() as session:
        draft = session.get(Workflow, "draft")
        assert draft is not None
        assert draft.graph_dict == {"nodes": [], "edges": []}


def test_queries_and_updates_keep_complete_owner_chain(
    repository: WorkflowDefinitionRepository, seeded: sessionmaker[Session]
) -> None:
    with pytest.raises(ConsoleAppNotFoundError):
        repository.published(CONTEXT._replace(active_workspace_id="tenant-2"), "app-1")
    with seeded.begin() as session:
        session.add(make_workflow(workflow_id="foreign", tenant_id="tenant-2", app_id="other-app", version="1"))
    assert repository.update(CONTEXT, "app-1", "foreign", {"marked_name": "modified"}) is None
    with seeded() as session:
        foreign = session.get(Workflow, "foreign")
        assert foreign is not None
        assert foreign.marked_name == ""


@pytest.mark.parametrize(
    ("workflow_id", "error"), [("draft", DraftWorkflowDeletionError), ("published", WorkflowInUseError)]
)
def test_delete_preserves_domain_rejections(
    repository: WorkflowDefinitionRepository, workflow_id: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        repository.delete(CONTEXT, WorkflowOwner("app-1"), workflow_id)


@pytest.mark.parametrize("retained", [set(), {"kept"}])
def test_dataset_sync_removes_every_duplicate_stale_relationship(
    seeded: sessionmaker[Session], retained: set[str]
) -> None:
    with seeded.begin() as session:
        session.add_all(
            [AppDatasetJoin(app_id="app-1", dataset_id=value) for value in ["removed", "removed", "kept", "kept"]]
        )
        session.add(AppDatasetJoin(app_id="other-app", dataset_id="removed"))
    with seeded.begin() as session:
        app = session.get(App, "app-1")
        assert app is not None
        WorkflowDefinitionStore.sync_dataset_relationships(session, app, retained)
    with seeded() as session:
        assert (
            set(session.scalars(select(AppDatasetJoin.dataset_id).where(AppDatasetJoin.app_id == "app-1"))) == retained
        )
        assert (
            session.scalars(select(AppDatasetJoin).where(AppDatasetJoin.app_id == "other-app")).one().dataset_id
            == "removed"
        )


@pytest.mark.parametrize("field", ["environment", "conversation"])
def test_variable_updates_lock_the_owned_draft_and_close_their_transaction(
    seeded: sessionmaker[Session], field: str
) -> None:
    repository = WorkflowDraftRepository(seeded)
    snapshot = repository.snapshot(CONTEXT, WorkflowOwner("app-1"))
    assert snapshot is not None
    sessions: list[Session] = []
    locked_statements: list[str] = []

    def capture(execution: ORMExecuteState) -> None:
        if not isinstance(execution.statement, Select):
            return
        statement = str(execution.statement.compile(dialect=postgresql.dialect()))
        if "FOR UPDATE" in statement:
            sessions.append(execution.session)
            locked_statements.append(statement)

    event.listen(seeded, "do_orm_execute", capture)
    variables = [StringVariable(id="changed", name="changed", value="new")]
    try:
        repository.update_draft_variables(
            CONTEXT,
            "app-1",
            expected=snapshot,
            environment_variables=prepare_environment_variables(
                tenant_id="tenant-1", source=snapshot, variables=variables
            ).value
            if field != "conversation"
            else None,
            conversation_variables=variables if field == "conversation" else None,
        )
    finally:
        event.remove(seeded, "do_orm_execute", capture)
    assert len(locked_statements) == 2
    assert "FROM apps" in locked_statements[0]
    assert all(
        column in locked_statements[1] for column in ["workflows.app_id", "workflows.tenant_id", "workflows.version"]
    )
    assert all(not session.in_transaction() for session in sessions)
    with seeded() as session:
        workflow = session.get(Workflow, "draft")
        assert workflow is not None
        actual = workflow.conversation_variables if field == "conversation" else workflow.environment_variables
        assert [(v.id, v.value) for v in actual] == [("changed", "new")]
        assert workflow.updated_by == "account-1"
        assert workflow.updated_at is not None


def test_variable_update_does_not_commit_an_ambient_session(seeded: sessionmaker[Session]) -> None:
    repository = WorkflowDraftRepository(seeded)
    with seeded() as caller:
        caller.add(make_account(account_id="uncommitted", email="uncommitted@example.com"))
        snapshot = repository.snapshot(CONTEXT, WorkflowOwner("app-1"))
        assert snapshot is not None
        repository.update_draft_variables(
            CONTEXT,
            "app-1",
            expected=snapshot,
            environment_variables="{}",
            conversation_variables=None,
        )
        with seeded() as reader:
            assert reader.get(Account, "uncommitted") is None
        assert caller.new
        caller.rollback()


def test_variable_update_commit_failure_rolls_back_all_fields(seeded: sessionmaker[Session]) -> None:
    repository = WorkflowDraftRepository(seeded)
    with seeded() as session:
        before = session.get(Workflow, "draft")
        assert before is not None
        snapshot = workflow_snapshot(before)

    def fail_commit(_session: Session) -> None:
        raise RuntimeError("commit failed")

    event.listen(seeded, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="commit failed"):
            repository.update_draft_variables(
                CONTEXT,
                "app-1",
                expected=snapshot,
                environment_variables=prepare_environment_variables(
                    tenant_id="tenant-1",
                    source=snapshot,
                    variables=[StringVariable(id="new-env", name="key", value="value")],
                ).value,
                conversation_variables=[StringVariable(id="new-conv", name="topic", value="value")],
            )
    finally:
        event.remove(seeded, "before_commit", fail_commit)
    with seeded() as session:
        after = session.get(Workflow, "draft")
        assert after is not None
        assert workflow_snapshot(after) == snapshot


def test_variable_update_rejects_another_tenant(seeded: sessionmaker[Session]) -> None:
    repository = WorkflowDraftRepository(seeded)
    snapshot = repository.snapshot(CONTEXT, WorkflowOwner("app-1"))
    assert snapshot is not None
    with pytest.raises(ConsoleAppNotFoundError):
        repository.update_draft_variables(
            CONTEXT._replace(active_workspace_id="other-tenant"),
            "app-1",
            expected=snapshot,
            environment_variables="{}",
            conversation_variables=None,
        )


def configure_runtime_draft(factory: sessionmaker[Session], name: str) -> None:
    with factory.begin() as session:
        draft = session.get(Workflow, "draft")
        assert draft is not None
        draft.graph = json.dumps(
            {
                "nodes": [
                    {"id": f"webhook-{name}", "data": {"type": "trigger-webhook", "title": name}},
                    {
                        "id": f"plugin-{name}",
                        "data": {
                            "type": "trigger-plugin",
                            "title": name,
                            "provider_id": "test/provider",
                            "event_name": "created",
                            "subscription_id": f"subscription-{name}",
                        },
                    },
                    {
                        "id": f"schedule-{name}",
                        "data": {
                            "type": "trigger-schedule",
                            "title": name,
                            "mode": "cron",
                            "cron_expression": "0 * * * *",
                            "timezone": "UTC",
                        },
                    },
                ],
                "edges": [],
            }
        )


def assert_runtime_configuration(factory: sessionmaker[Session], name: str) -> str:
    from models.trigger import AppTrigger, WorkflowPluginTrigger, WorkflowSchedulePlan, WorkflowWebhookTrigger

    with factory() as session:
        app = session.get(App, "app-1")
        assert app is not None
        version = session.get(Workflow, app.workflow_id)
        assert version is not None
        assert version.marked_name == name
        assert set(session.scalars(select(AppTrigger.node_id).where(AppTrigger.app_id == app.id))) == {
            f"webhook-{name}",
            f"plugin-{name}",
            f"schedule-{name}",
        }
        webhook = session.scalars(select(WorkflowWebhookTrigger).where(WorkflowWebhookTrigger.app_id == app.id)).one()
        assert webhook.node_id == f"webhook-{name}"
        assert len(webhook.webhook_id) == 24
        plugin = session.scalars(select(WorkflowPluginTrigger).where(WorkflowPluginTrigger.app_id == app.id)).one()
        assert plugin.node_id == f"plugin-{name}"
        assert plugin.subscription_id == f"subscription-{name}"
        schedule = session.scalars(select(WorkflowSchedulePlan).where(WorkflowSchedulePlan.app_id == app.id)).one()
        assert schedule.node_id == f"schedule-{name}"
        assert schedule.next_run_at is not None
        assert schedule.cron_expression == "0 * * * *"
        return version.id


def test_publishing_and_replacing_triggers_updates_the_active_version_atomically(
    seeded: sessionmaker[Session], repository: WorkflowDefinitionRepository
) -> None:
    from models.trigger import WorkflowSchedulePlan, WorkflowWebhookTrigger

    for name in ["first", "second"]:
        configure_runtime_draft(seeded, name)
        _, draft = repository.validation_state(CONTEXT, "app-1")
        assert draft is not None
        config = prepare_publication(draft)
        with repository.publication(CONTEXT, "app-1", draft, WorkflowKind.STANDARD) as transaction:
            version = publish_workflow(
                transaction,
                config,
                agent_service=WorkflowAgentPublishService(repository=transaction.bindings),
                agents=(),
                marked_name=name,
                marked_comment="",
            )
        assert assert_runtime_configuration(seeded, name) == version.id

    with seeded.begin() as session:
        row = session.get(Workflow, "draft")
        assert row is not None
        row.graph = '{"nodes": [], "edges": []}'
    _, draft = repository.validation_state(CONTEXT, "app-1")
    assert draft is not None
    with repository.publication(CONTEXT, "app-1", draft, WorkflowKind.STANDARD) as transaction:
        publish_workflow(
            transaction,
            prepare_publication(draft),
            agent_service=WorkflowAgentPublishService(repository=transaction.bindings),
            agents=(),
            marked_name="cleared",
            marked_comment="",
        )
    with seeded() as session:
        assert session.scalars(select(WorkflowSchedulePlan)).all() == []
        assert session.scalars(select(WorkflowWebhookTrigger)).all() == []
