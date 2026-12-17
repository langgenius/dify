"""Console App identity, availability and write-lock regression tests."""

import pytest
from sqlalchemy import Select, event
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import ORMExecuteState, Session

from models.enums import AppStatus
from models.model import IconType
from repositories.app.console_visibility import console_app_exists, find_console_app
from services.app.console_service import ConsoleDisabledResourceIdentity, ConsoleResourceQuotaDisabledError
from tests.helpers.unit.model_factories import make_app


def test_identity_and_locked_reads_each_issue_one_select(sqlite_session: Session) -> None:
    app = make_app()
    sqlite_session.add(app)
    sqlite_session.commit()
    sqlite_session.expunge_all()
    reads: list[str] = []

    def observe(state: ORMExecuteState) -> None:
        if isinstance(state.statement, Select):
            reads.append(str(state.statement.compile(dialect=postgresql.dialect())))

    event.listen(sqlite_session, "do_orm_execute", observe)
    try:
        assert console_app_exists(sqlite_session, workspace_id=app.tenant_id, app_id=app.id)
        assert not sqlite_session.identity_map
        assert len(reads) == 1
        assert "FOR UPDATE" not in reads[0]
        loaded = find_console_app(sqlite_session, workspace_id=app.tenant_id, app_id=app.id, for_update=True)
        assert loaded is not None
        assert loaded in sqlite_session
        assert len(reads) == 2
        assert "FOR UPDATE" in reads[1]
    finally:
        event.remove(sqlite_session, "do_orm_execute", observe)


def test_disabled_lookup_distinguishes_ownership_before_quota(sqlite_session: Session) -> None:
    app = make_app(status=AppStatus.DISABLED)
    app.name = "Locked App"
    app.icon_type = IconType.EMOJI
    app.icon = "🔒"
    app.icon_background = "#FFEAD5"
    app.maintainer = "maintainer-1"
    sqlite_session.add(app)
    sqlite_session.commit()
    expected_identity = ConsoleDisabledResourceIdentity(
        id=app.id,
        name="Locked App",
        icon_type="emoji",
        icon="🔒",
        icon_background="#FFEAD5",
    )
    for lookup in (find_console_app, console_app_exists):
        assert not lookup(sqlite_session, workspace_id="other", app_id=app.id)
        with pytest.raises(ConsoleResourceQuotaDisabledError) as exc_info:
            lookup(sqlite_session, workspace_id=app.tenant_id, app_id=app.id)
        assert exc_info.value.resource == expected_identity
        assert exc_info.value.maintainer == "maintainer-1"
        assert lookup(sqlite_session, workspace_id=app.tenant_id, app_id=app.id, include_disabled=True)
