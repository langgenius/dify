"""SQLAlchemy persistence adapter for web passport issuance."""

from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import session_factory as global_session_factory
from models.enums import EndUserType
from models.model import App, EndUser, Site
from repositories.app.availability import app_quota_disabled
from repositories.public_web_app import public_web_app_stmt, read_public_web_app
from services.entities.passport_entities import EndUserRecord, WebAppRecord, WebPassportEndUserResolution
from services.webapp_access_query_service import WebAppQuotaDisabledError


def is_web_passport_app_quota_disabled(*, tenant_id: str, app_id: str, app_code: str) -> bool:
    """Only disclose disablement if the original passport still identifies a shareable site."""
    with global_session_factory.create_session() as session:
        stmt = (
            public_web_app_stmt()
            .with_only_columns(app_quota_disabled())
            .where(App.tenant_id == tenant_id, App.id == app_id, Site.code == app_code)
        )
        return session.scalar(stmt) is True


def get_web_passport_identity(
    app_id: str | None, app_code: str | None, end_user_id: str | None
) -> tuple[App | None, EndUser | None]:
    """Resolve a previously issued passport against the current published app and owner chain."""
    with global_session_factory.create_session() as session:
        row = session.execute(
            public_web_app_stmt()
            .with_only_columns(App, app_quota_disabled())
            .where(App.id == app_id, Site.code == app_code)
        ).one_or_none()
        if row is None:
            return None, None
        app, disabled = row
        if disabled:
            raise WebAppQuotaDisabledError
        end_user = session.scalar(
            select(EndUser).where(
                EndUser.id == end_user_id,
                EndUser.app_id == app.id,
                EndUser.tenant_id == app.tenant_id,
            )
        )
        return app, end_user


class WebPassportRepository:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        generate_session_id: Callable[[], str],
    ) -> None:
        self._session_factory = session_factory
        self._generate_session_id = generate_session_id

    def get_active_web_app(self, app_code: str) -> WebAppRecord | None:
        with self._session_factory() as session:
            return read_public_web_app(session, Site.code == app_code)

    def is_web_app_active(self, app: WebAppRecord) -> bool:
        with self._session_factory() as session:
            return self._is_web_app_active(session, app)

    def resolve_standard_end_user(
        self,
        app: WebAppRecord,
        session_id: str | None,
    ) -> WebPassportEndUserResolution:
        with self._session_factory.begin() as session:
            if not self._is_web_app_active(session, app):
                return WebPassportEndUserResolution(app_active=False, end_user=None)

            if session_id:
                end_user = self._find_end_user_by_session_id(session, app, session_id)
                if end_user is not None:
                    return WebPassportEndUserResolution(app_active=True, end_user=end_user)
            else:
                session_id = self._generate_unique_session_id(session)

            end_user = self._create_anonymous_end_user(session, app, session_id)
            return WebPassportEndUserResolution(app_active=True, end_user=end_user)

    def resolve_authenticated_end_user(
        self,
        app: WebAppRecord,
        *,
        end_user_id: str | None,
        session_id: str | None,
    ) -> WebPassportEndUserResolution:
        with self._session_factory.begin() as session:
            if not self._is_web_app_active(session, app):
                return WebPassportEndUserResolution(app_active=False, end_user=None)

            end_user = None
            if session_id:
                end_user = self._find_end_user_by_session_id(session, app, session_id)
                if end_user is None:
                    end_user = self._create_anonymous_end_user(session, app, session_id)
            elif end_user_id:
                end_user = self._find_end_user_by_id(session, app, end_user_id)

            return WebPassportEndUserResolution(app_active=True, end_user=end_user)

    def resolve_account_end_user(self, app: WebAppRecord, account_id: str) -> WebPassportEndUserResolution:
        stmt = select(EndUser.id).where(
            EndUser.tenant_id == app.tenant_id,
            EndUser.app_id == app.app_id,
            EndUser.type == EndUserType.BROWSER,
            EndUser.account_id == account_id,
        )
        with self._session_factory.begin() as session:
            if not self._is_web_app_active(session, app):
                return WebPassportEndUserResolution(app_active=False, end_user=None)
            end_user_id = session.scalar(stmt)
            if end_user_id is None:
                try:
                    with session.begin_nested():
                        end_user = EndUser(
                            tenant_id=app.tenant_id,
                            app_id=app.app_id,
                            type=EndUserType.BROWSER,
                            account_id=account_id,
                            _is_anonymous=False,
                            session_id=self._generate_unique_session_id(session),
                        )
                        session.add(end_user)
                        session.flush()
                        end_user_id = end_user.id
                except IntegrityError:
                    # A concurrent first visit may have created the same mapping.
                    end_user_id = session.scalar(stmt.with_for_update())
                    if end_user_id is None:
                        raise
            return WebPassportEndUserResolution(app_active=True, end_user=EndUserRecord(id=end_user_id))

    @staticmethod
    def _is_web_app_active(session: Session, app: WebAppRecord) -> bool:
        return (
            read_public_web_app(
                session,
                Site.code == app.app_code,
                Site.id == app.site_id,
                App.id == app.app_id,
                App.tenant_id == app.tenant_id,
            )
            is not None
        )

    @staticmethod
    def _find_end_user_by_id(session: Session, app: WebAppRecord, end_user_id: str) -> EndUserRecord | None:
        persisted_id = session.scalar(
            select(EndUser.id).where(
                EndUser.id == end_user_id,
                EndUser.tenant_id == app.tenant_id,
                EndUser.app_id == app.app_id,
                EndUser.account_id.is_(None),
            )
        )
        return EndUserRecord(id=persisted_id) if persisted_id is not None else None

    @staticmethod
    def _find_end_user_by_session_id(
        session: Session,
        app: WebAppRecord,
        session_id: str,
    ) -> EndUserRecord | None:
        end_user_id = session.scalar(
            select(EndUser.id).where(
                EndUser.session_id == session_id,
                EndUser.tenant_id == app.tenant_id,
                EndUser.app_id == app.app_id,
                EndUser.account_id.is_(None),
            )
        )
        return EndUserRecord(id=end_user_id) if end_user_id is not None else None

    @staticmethod
    def _create_anonymous_end_user(
        session: Session,
        app: WebAppRecord,
        session_id: str,
    ) -> EndUserRecord:
        end_user = EndUser(
            tenant_id=app.tenant_id,
            app_id=app.app_id,
            type=EndUserType.BROWSER,
            _is_anonymous=True,
            session_id=session_id,
        )
        session.add(end_user)
        session.flush()
        return EndUserRecord(id=end_user.id)

    def _generate_unique_session_id(self, session: Session) -> str:
        while True:
            session_id = self._generate_session_id()
            stmt = select(func.count()).select_from(EndUser).where(EndUser.session_id == session_id)
            if not session.scalar(stmt):
                return session_id
