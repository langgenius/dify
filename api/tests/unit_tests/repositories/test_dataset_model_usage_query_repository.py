from sqlalchemy import Select
from sqlalchemy.dialects import postgresql

from enums.account import TenantAccountRole
from repositories.knowledge.dataset_read_repository import list_visible_dataset_model_configurations


class _FakeScalars:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return list(self._rows)


class _FakeSession:
    """Records every statement and returns the configured rows for each one."""

    def __init__(self, rows: list[object] | None = None) -> None:
        self.rows = rows or []
        self.statements: list[Select[tuple[object, ...]]] = []

    def scalars(self, statement: Select[tuple[object, ...]]) -> _FakeScalars:
        self.statements.append(statement)
        return _FakeScalars(self.rows)

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


def _sql(statement: Select[tuple[object, ...]]) -> str:
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def _predicate(statement: Select[tuple[object, ...]]) -> str:
    """Return only the WHERE clause, because the SELECT list also names every column."""

    return _sql(statement).split("WHERE", 1)[1]


def _list(
    session: _FakeSession,
    *,
    accessible_dataset_ids: list[str] | None = None,
    include_own_datasets: bool = False,
    account_visibility: bool = True,
    rbac_enabled: bool = False,
    actor_role: TenantAccountRole | None = TenantAccountRole.NORMAL,
    include_all: bool = False,
) -> list[object]:
    return list(
        list_visible_dataset_model_configurations(
            session,  # pyrefly: ignore[bad-argument-type]
            tenant_id="workspace-1",
            actor_id="account-1",
            actor_role=actor_role,
            rbac_enabled=rbac_enabled,
            include_all=include_all,
            accessible_dataset_ids=accessible_dataset_ids,
            include_own_datasets=include_own_datasets,
            account_visibility=account_visibility,
        )
    )


def test_query_is_scoped_to_the_workspace() -> None:
    session = _FakeSession()

    _list(session)

    assert "datasets.tenant_id = 'workspace-1'" in _predicate(session.statements[-1])


def test_query_returns_every_visible_row_without_paginating() -> None:
    session = _FakeSession(rows=["dataset-1", "dataset-2"])

    assert _list(session) == ["dataset-1", "dataset-2"]
    assert len(session.statements) == 2
    assert "LIMIT" not in _sql(session.statements[0]).upper()


def test_rbac_scope_limits_rows_to_the_accessible_ids() -> None:
    session = _FakeSession()

    _list(session, accessible_dataset_ids=["dataset-1"])

    predicate = _predicate(session.statements[-1])
    assert "datasets.id IN ('dataset-1')" in predicate
    assert "datasets.maintainer = 'account-1' OR datasets.id IN ('dataset-1')" not in predicate


def test_rbac_scope_keeps_the_actor_own_datasets() -> None:
    session = _FakeSession()

    _list(session, accessible_dataset_ids=["dataset-1"], include_own_datasets=True)

    assert "datasets.maintainer = 'account-1' OR datasets.id IN ('dataset-1')" in _predicate(session.statements[-1])


def test_legacy_permissions_limit_rows_when_rbac_is_disabled() -> None:
    session = _FakeSession()

    _list(session)

    dataset_predicate = _predicate(session.statements[-1])
    assert "datasets.permission = 'all_team_members'" in dataset_predicate
    assert "datasets.maintainer = 'account-1'" in dataset_predicate


def test_owner_with_include_all_reads_every_workspace_dataset() -> None:
    session = _FakeSession()

    _list(session, actor_role=TenantAccountRole.OWNER, include_all=True)

    assert "datasets.permission = 'all_team_members'" not in _predicate(session.statements[-1])


def test_rbac_enabled_skips_the_legacy_permission_predicate() -> None:
    session = _FakeSession()

    _list(session, rbac_enabled=True)

    assert "datasets.permission" not in _predicate(session.statements[-1])


def test_workspace_scope_skips_the_account_acl() -> None:
    session = _FakeSession()

    _list(session, account_visibility=False)

    assert len(session.statements) == 1
    assert "datasets.permission" not in _predicate(session.statements[0])
