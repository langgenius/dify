import json

from sqlalchemy import Select
from sqlalchemy.dialects import postgresql

from models.workflow import Workflow
from repositories import model_usage_query_repository as repository_module
from repositories.model_usage_query_repository import ModelUsageQueryRepository
from services.model_usage_query_service import WorkflowScope


class _Row:
    """Attribute bag standing in for one SQLAlchemy row read by the repository."""

    def __init__(self, **values: object) -> None:
        for key, value in values.items():
            setattr(self, key, value)


class _FakeResult:
    def __init__(self, rows: list[_Row]) -> None:
        self._rows = rows

    def all(self) -> list[_Row]:
        return list(self._rows)


class _FakeSession:
    def __init__(self, rows: list[_Row], app_model_rows: list[_Row]) -> None:
        self._rows = rows
        self._app_model_rows = app_model_rows
        self.statements: list[Select[tuple[object, ...]]] = []

    def execute(self, statement: Select[tuple[object, ...]]) -> _FakeResult:
        self.statements.append(statement)
        rows = self._app_model_rows if "app_model_configs" in str(statement) else self._rows
        return _FakeResult(rows)

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _FakeSessionFactory:
    def __init__(self, rows: list[_Row], app_model_rows: list[_Row]) -> None:
        self.session = _FakeSession(rows, app_model_rows)

    def __call__(self) -> _FakeSession:
        return self.session


def _row(**overrides: object) -> _Row:
    values: dict[str, object] = {
        "app_id": "app-1",
        "app_name": "Support bot",
        "app_mode": "workflow",
        "icon_type": "emoji",
        "icon": "robot",
        "icon_background": "#ffffff",
        "maintainer": "account-1",
        "version": "draft",
        "graph": json.dumps({"nodes": []}),
        "environment_variables": "{}",
    }
    values.update(overrides)
    return _Row(**values)


def _app_model_row(**overrides: object) -> _Row:
    values: dict[str, object] = {
        "app_id": "app-2",
        "app_name": "Support chat",
        "app_mode": "chat",
        "icon_type": "emoji",
        "icon": "robot",
        "icon_background": "#ffffff",
        "maintainer": "account-1",
        "app_model": json.dumps({"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"}),
    }
    values.update(overrides)
    return _Row(**values)


def _repository(
    rows: list[_Row], app_model_rows: list[_Row] | None = None
) -> tuple[ModelUsageQueryRepository, _FakeSessionFactory]:
    factory = _FakeSessionFactory(rows, app_model_rows or [])
    return (
        # The fake factory yields a statement-recording session; the repository
        # only relies on that structural surface.
        ModelUsageQueryRepository(session_factory=factory),  # pyrefly: ignore[bad-argument-type]
        factory,
    )


def test_repository_maps_app_identity_and_draft_scope() -> None:
    repository, _ = _repository([_row()])

    [source] = repository.list_workflow_sources(tenant_id="workspace-1")

    assert (source.app_id, source.app_name, source.app_mode) == ("app-1", "Support bot", "workflow")
    assert (source.icon_type, source.icon, source.icon_background) == ("emoji", "robot", "#ffffff")
    assert (source.maintainer, source.scope) == ("account-1", WorkflowScope.DRAFT)
    assert source.graph == {"nodes": []}
    assert source.environment_variables == {}


def test_repository_marks_non_draft_versions_as_published() -> None:
    repository, _ = _repository([_row(version="2026-11-01 10:00:00.000000")])

    [source] = repository.list_workflow_sources(tenant_id="workspace-1")

    assert source.scope is WorkflowScope.PUBLISHED


def test_repository_decodes_environment_variables() -> None:
    environment_variables = {
        "shared_model": {
            "name": "shared_model",
            "value_type": "llm",
            "value": {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
        }
    }
    repository, _ = _repository([_row(environment_variables=json.dumps(environment_variables))])

    [source] = repository.list_workflow_sources(tenant_id="workspace-1")

    assert source.environment_variables == environment_variables


def test_repository_treats_unusable_json_as_empty() -> None:
    repository, _ = _repository([_row(graph="{not json", environment_variables="[1, 2]")])

    [source] = repository.list_workflow_sources(tenant_id="workspace-1")

    assert source.graph == {}
    assert source.environment_variables == {}


def test_repository_treats_missing_payloads_as_empty() -> None:
    repository, _ = _repository([_row(graph=None, environment_variables=None)])

    [source] = repository.list_workflow_sources(tenant_id="workspace-1")

    assert source.graph == {}
    assert source.environment_variables == {}


def test_repository_returns_no_sources_for_an_empty_workspace() -> None:
    repository, _ = _repository([])

    assert repository.list_workflow_sources(tenant_id="workspace-1") == ()


def test_repository_statement_scopes_tenant_and_workflow_version() -> None:
    repository, factory = _repository([])

    repository.list_workflow_sources(tenant_id="workspace-1")

    workflow_statement, _ = factory.session.statements
    rendered = str(workflow_statement)
    assert "apps.tenant_id" in rendered
    assert "apps.mode" in rendered
    assert "workflows.version" in rendered
    assert "apps.workflow_id" in rendered
    assert Workflow.VERSION_DRAFT == "draft"


def test_repository_statement_scopes_workflow_app_modes() -> None:
    repository, factory = _repository([])

    repository.list_workflow_sources(tenant_id="workspace-1")

    workflow_statement, _ = factory.session.statements
    compiled = str(workflow_statement.compile(compile_kwargs={"literal_binds": True}))
    assert "'workflow'" in compiled
    assert "'advanced-chat'" in compiled


def test_repository_statement_scopes_app_model_types_and_takes_latest_config() -> None:
    repository, factory = _repository([])

    repository.list_workflow_sources(tenant_id="workspace-1")

    _, app_model_statement = factory.session.statements
    compiled = str(app_model_statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "'chat'" in compiled
    assert "'completion'" in compiled
    assert "'agent-chat'" in compiled
    assert "DISTINCT ON (apps.id)" in compiled
    assert "app_model_configs.updated_at DESC" in compiled


def test_repository_maps_app_model_source_without_a_workflow_scope() -> None:
    repository, _ = _repository([], [_app_model_row()])

    [source] = repository.list_workflow_sources(tenant_id="workspace-1")

    assert (source.app_id, source.app_mode, source.scope) == ("app-2", "chat", None)
    assert source.graph == {}
    assert source.environment_variables == {}
    assert source.app_model == {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"}


def test_repository_combines_workflow_and_app_model_sources() -> None:
    repository, _ = _repository([_row()], [_app_model_row()])

    sources = repository.list_workflow_sources(tenant_id="workspace-1")

    assert [(source.app_id, source.scope) for source in sources] == [
        ("app-1", WorkflowScope.DRAFT),
        ("app-2", None),
    ]


def test_decode_object_preserves_mapping_values() -> None:
    assert repository_module._decode_object('{"nodes": []}') == {"nodes": []}
    assert repository_module._decode_object("") == {}
    assert repository_module._decode_object("[]") == {}
    assert repository_module._decode_object(42) == {}
