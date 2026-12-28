"""Owner-chain protection and scope-local configuration replacement contracts."""

from dataclasses import asdict
from uuid import uuid4

import pytest
from sqlalchemy import Table, delete, event, inspect, select, update
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from sqlalchemy.sql import Select

from context.connection_execution import WorkspaceConnectionScope
from models.account import Tenant, TenantAccountJoin, TenantAccountRole
from models.installed_app_connection import InstalledAppConnectionConfiguration
from models.model import App, Conversation, InstalledApp, Message
from models.workflow import Workflow
from repositories.installed_app_connection_repository import SQLAlchemyInstalledConnectionRepository
from services.end_user_connections.errors import (
    ConnectionConfigurationError,
    ConnectionIdentityError,
    ConnectionRevisionChangedError,
)
from services.installed_app_connections import InstalledConnectionConfiguration
from tests.helpers.installed_app_connections import (
    InstalledConnectionData,
    member_conversation,
    seed_installed_connections,
)


@pytest.fixture
def data(sqlite_session_factory: sessionmaker[Session]) -> InstalledConnectionData:
    return seed_installed_connections(sqlite_session_factory)


def _move_to_other_workspace(sessions: sessionmaker[Session], data: InstalledConnectionData, change: str) -> None:
    """Move one link of the fixture's owner chain to another active workspace.

    The member stays active in some workspace and every other link keeps
    matching, so only the tenant predicate guarding the moved link can reject it.
    """
    other_tenant = Tenant(name="Other workspace")
    with sessions.begin() as session:
        session.add(other_tenant)
        session.flush()
        if change == "membership":
            # The member leaves the installation's workspace but remains active in another one.
            session.execute(
                delete(TenantAccountJoin).where(
                    TenantAccountJoin.tenant_id == data.tenant.id,
                    TenantAccountJoin.account_id == data.account.id,
                )
            )
            session.add(
                TenantAccountJoin(tenant_id=other_tenant.id, account_id=data.account.id, role=TenantAccountRole.NORMAL)
            )
        elif change == "installation_tenant":
            session.execute(
                update(InstalledApp).where(InstalledApp.id == data.installation.id).values(tenant_id=other_tenant.id)
            )
        elif change == "app_tenant":
            session.execute(update(App).where(App.id == data.app.id).values(tenant_id=other_tenant.id))
        elif change == "app_and_workflow_tenant":
            # An installation of another workspace's published app; the app/workflow pair still agrees.
            session.execute(update(App).where(App.id == data.app.id).values(tenant_id=other_tenant.id))
            session.execute(update(Workflow).where(Workflow.id == data.workflow.id).values(tenant_id=other_tenant.id))
        elif change == "workflow_tenant":
            session.execute(update(Workflow).where(Workflow.id == data.workflow.id).values(tenant_id=other_tenant.id))
        else:
            raise AssertionError(change)


@pytest.mark.parametrize("change", ["membership", "installation_tenant", "app_and_workflow_tenant", "workflow_tenant"])
def test_graph_requires_every_owner_link_in_the_admitted_workspace(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData, change: str
) -> None:
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    assert repository.graph(data.scope).installation.id == data.installation.id
    _move_to_other_workspace(sqlite_session_factory, data, change)

    with pytest.raises(ConnectionIdentityError):
        repository.graph(data.scope)
    with pytest.raises(ConnectionIdentityError):
        repository.configuration(data.scope, None)


def test_graph_rejects_a_scope_naming_another_workspace_for_a_cross_workspace_app(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData
) -> None:
    """The scope tenant must own the installation, even when it owns the installed app."""
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    app_owner = Tenant(name="App owner workspace")
    with sqlite_session_factory.begin() as session:
        session.add(app_owner)
        session.flush()
        session.execute(update(App).where(App.id == data.app.id).values(tenant_id=app_owner.id))
        session.execute(update(Workflow).where(Workflow.id == data.workflow.id).values(tenant_id=app_owner.id))
    scope = WorkspaceConnectionScope(
        tenant_id=app_owner.id, installed_app_id=data.installation.id, account_id=data.account.id
    )

    with pytest.raises(ConnectionIdentityError):
        repository.graph(scope)


@pytest.mark.parametrize("change", ["membership", "installation_tenant", "app_tenant", "workflow_tenant"])
def test_save_rejects_an_owner_link_moved_to_another_workspace_after_the_graph_read(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData, change: str
) -> None:
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    graph = repository.graph(data.scope)
    _move_to_other_workspace(sqlite_session_factory, data, change)

    with pytest.raises(ConnectionIdentityError):
        repository.save(data.scope, graph, data.configuration, None)
    with sqlite_session_factory() as session:
        assert session.scalar(select(InstalledAppConnectionConfiguration.id)) is None


def test_configuration_ignores_a_saved_row_owned_by_another_workspace(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData
) -> None:
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.add(
            InstalledAppConnectionConfiguration(
                tenant_id=str(uuid4()),
                installed_app_id=data.installation.id,
                app_id=data.app.id,
                account_id=data.account.id,
                scope_id="",
                connection_revision=data.revision,
                connections=f'{{"root": "{data.credential.id}"}}',
            )
        )

    assert repository.configuration(data.scope, None) is None


def test_replacements_preserve_row_identity_and_allow_idempotent_saves(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData
) -> None:
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    graph = repository.graph(data.scope)
    repository.save(data.scope, graph, data.configuration, None)
    with sqlite_session_factory() as session:
        original_id = session.scalars(select(InstalledAppConnectionConfiguration.id)).one()
    replacement = InstalledConnectionConfiguration(str(uuid4()), {})
    repository.save(data.scope, graph, replacement, None)
    repository.save(data.scope, graph, replacement, None)
    assert repository.configuration(data.scope, None) == replacement
    with sqlite_session_factory() as session:
        assert session.scalars(select(InstalledAppConnectionConfiguration.id)).one() == original_id


@pytest.mark.parametrize("owner_field", ["tenant_id", "app_id"])
def test_conflicting_owner_is_not_overwritten(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData, owner_field: str
) -> None:
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    graph = repository.graph(data.scope)
    saved = InstalledAppConnectionConfiguration(
        tenant_id=data.tenant.id,
        installed_app_id=data.installation.id,
        app_id=data.app.id,
        account_id=data.account.id,
        scope_id="",
        connection_revision=data.revision,
        connections="{}",
    )
    foreign_owner = str(uuid4())
    setattr(saved, owner_field, foreign_owner)
    with sqlite_session_factory.begin() as session:
        session.add(saved)
    with pytest.raises(ConnectionIdentityError):
        repository.save(data.scope, graph, data.configuration, None)
    with sqlite_session_factory() as session:
        unchanged = session.get(InstalledAppConnectionConfiguration, saved.id)
        assert unchanged is not None
        assert inspect(unchanged).attrs[owner_field].value == foreign_owner
        assert unchanged.connections == "{}"


@pytest.mark.parametrize("change", ["publication", "graph"])
def test_protection_uses_current_projection_not_stale_orm_identity(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData, change: str
) -> None:
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    graph = repository.graph(data.scope)
    with sqlite_session_factory.begin() as session:
        app = session.get(App, data.app.id)
        workflow = session.get(Workflow, data.workflow.id)
        assert app is not None
        assert workflow is not None
        statement = (
            update(App).where(App.id == app.id).values(workflow_id=str(uuid4()))
            if change == "publication"
            else update(Workflow).where(Workflow.id == workflow.id).values(graph='{"nodes":[],"edges":[]}')
        )
        session.execute(statement.execution_options(synchronize_session=False))
        assert app.workflow_id == graph.workflow_id
        assert workflow.graph_dict == graph.graph
        with pytest.raises(ConnectionRevisionChangedError):
            repository._save(session, data.scope, graph, data.configuration, None)
        assert session.scalar(select(InstalledAppConnectionConfiguration.id)) is None


@pytest.mark.parametrize("initialize", [False, True])
def test_write_paths_use_one_shared_single_table_protection_pass(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData, initialize: bool
) -> None:
    repository = SQLAlchemyInstalledConnectionRepository(session_factory=sqlite_session_factory)
    statements: list[Select[tuple[object, ...]]] = []

    def observe(state: ORMExecuteState) -> None:
        if isinstance(state.statement, Select):
            statements.append(state.statement)

    event.listen(sqlite_session_factory, "do_orm_execute", observe)
    try:
        if initialize:
            with sqlite_session_factory.begin() as session:
                conversation = member_conversation(data)
                session.add(conversation)
                session.flush()
                repository.initialize_conversation(session, data.execution, conversation)
        else:
            repository.save(data.scope, repository.graph(data.scope), data.configuration, None)
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", observe)
    for dialect, shared_clause in [(postgresql.dialect(), "FOR SHARE"), (mysql.dialect(), "LOCK IN SHARE MODE")]:
        protected_tables = []
        for statement in statements:
            sql = str(statement.compile(dialect=dialect))
            assert "FOR UPDATE" not in sql
            if shared_clause in sql:
                tables = statement.get_final_froms()
                assert len(tables) == 1
                assert isinstance(tables[0], Table)
                protected_tables.append(tables[0].name)
        expected = ["tenants", "accounts", "tenant_account_joins", "installed_apps", "apps", "workflows"]
        assert protected_tables == expected + (["conversations"] if initialize else [])
    credential_reads = [statement for statement in statements if "tool_builtin_providers" in str(statement)]
    assert len(credential_reads) == 1
    credential_sql = str(credential_reads[0].compile(compile_kwargs={"literal_binds": True}))
    assert f"tool_builtin_providers.id IN ('{data.credential.id}')" in credential_sql
    assert "encrypted_credentials" not in credential_sql


@pytest.mark.parametrize("dialect", [postgresql.dialect(), mysql.dialect(), sqlite.dialect()])
def test_first_save_insert_preserves_conflicting_row(dialect: Dialect, data: InstalledConnectionData) -> None:
    row = InstalledAppConnectionConfiguration(
        tenant_id=data.tenant.id,
        installed_app_id=data.installation.id,
        app_id=data.app.id,
        account_id=data.account.id,
        scope_id="",
        connection_revision=data.revision,
        connections="{}",
    )
    statement = SQLAlchemyInstalledConnectionRepository._configuration_insert_statement(dialect.name, asdict(row))
    sql = str(statement.compile(dialect=dialect))
    if dialect.name == "mysql":
        assert "ON DUPLICATE KEY UPDATE id = installed_app_connection_configurations.id" in sql
    else:
        assert "ON CONFLICT (installed_app_id, account_id, scope_id) DO NOTHING" in sql


@pytest.mark.parametrize("failure", ["configuration", "outer_transaction"])
def test_initialization_does_not_commit_conversation_or_message(
    sqlite_session_factory: sessionmaker[Session], data: InstalledConnectionData, failure: str
) -> None:
    execution = data.execution
    if failure == "configuration":
        execution = execution.model_copy(
            update={"selections": (execution.selections[0].model_copy(update={"connection_id": str(uuid4())}),)}
        )
    error = ConnectionConfigurationError if failure == "configuration" else RuntimeError
    conversation = member_conversation(data)
    message = Message(
        app_id=data.app.id,
        conversation_id=conversation.id,
        from_account_id=data.account.id,
        from_source=conversation.from_source,
        query="Hello",
        answer="",
        message="",
        _inputs={},
    )

    def initialize_and_abort() -> None:
        with sqlite_session_factory.begin() as session:
            session.add_all([conversation, message])
            session.flush()
            SQLAlchemyInstalledConnectionRepository.initialize_conversation(session, execution, conversation)
            assert session.scalar(select(InstalledAppConnectionConfiguration.id)) is not None
            raise RuntimeError("Abort the caller's transaction")

    with pytest.raises(error):
        initialize_and_abort()
    with sqlite_session_factory() as session:
        assert session.get(Conversation, conversation.id) is None
        assert session.get(Message, message.id) is None
        assert session.scalar(select(InstalledAppConnectionConfiguration.id)) is None
