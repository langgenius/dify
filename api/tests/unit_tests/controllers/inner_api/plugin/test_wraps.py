"""
Unit tests for inner_api plugin decorators
"""

from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from controllers.inner_api.plugin.wraps import (
    TenantUserPayload,
    get_user,
    get_user_tenant,
    plugin_data,
)
from models.account import Tenant
from models.enums import DEFAULT_END_USER_SESSION_ID, EndUserType
from models.model import EndUser

_USER_UUID = "00000000-0000-4000-8000-000000000001"


def _persist_tenant(sqlite_session_factory: sessionmaker[Session], *, tenant_id: str = "tenant123") -> Tenant:
    tenant = Tenant(name=f"Tenant {tenant_id}")
    tenant.id = tenant_id
    with sqlite_session_factory.begin() as session:
        session.add(tenant)
    return tenant


def _persist_end_user(
    sqlite_session_factory: sessionmaker[Session],
    *,
    tenant_id: str = "tenant123",
    user_id: str,
    session_id: str,
    is_anonymous: bool = False,
) -> EndUser:
    user = EndUser(
        id=user_id,
        tenant_id=tenant_id,
        type=EndUserType.SERVICE_API,
        _is_anonymous=is_anonymous,
        session_id=session_id,
    )
    with sqlite_session_factory.begin() as session:
        session.add(user)
    return user


class TestTenantUserPayload:
    """Test TenantUserPayload Pydantic model"""

    def test_valid_payload(self) -> None:
        """Test valid payload passes validation"""
        data = {"tenant_id": "tenant123", "user_id": "user456"}
        payload = TenantUserPayload.model_validate(data)
        assert payload.tenant_id == "tenant123"
        assert payload.user_id == "user456"

    def test_missing_tenant_id(self) -> None:
        """Test missing tenant_id raises ValidationError"""
        with pytest.raises(ValidationError):
            TenantUserPayload.model_validate({"user_id": "user456"})

    def test_missing_user_id(self) -> None:
        """Test missing user_id raises ValidationError"""
        with pytest.raises(ValidationError):
            TenantUserPayload.model_validate({"tenant_id": "tenant123"})


class TestGetUser:
    """Test get_user function"""

    def test_should_return_existing_user_by_id(self, sqlite_session_factory: sessionmaker[Session]) -> None:
        """Test returning existing user when found by ID"""
        _persist_end_user(
            sqlite_session_factory,
            user_id=_USER_UUID,
            session_id="existing-session",
        )

        result = get_user("tenant123", _USER_UUID, session_maker=sqlite_session_factory)

        assert result.id == _USER_UUID
        assert result.tenant_id == "tenant123"

    def test_should_not_resolve_non_anonymous_users_across_tenants(
        self,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Test that explicit user IDs remain scoped to the current tenant."""
        _persist_end_user(
            sqlite_session_factory,
            tenant_id="tenant-foreign",
            user_id="foreign-user-id",
            session_id="foreign-session",
        )

        result = get_user("tenant-current", "foreign-user-id", session_maker=sqlite_session_factory)

        assert result.id != "foreign-user-id"
        assert result.tenant_id == "tenant-current"
        assert result.session_id == "foreign-user-id"
        with sqlite_session_factory() as session:
            current_tenant_users = session.scalars(select(EndUser).where(EndUser.tenant_id == "tenant-current")).all()
        assert [user.id for user in current_tenant_users] == [result.id]

    def test_should_return_existing_user_by_session_id_fallback_for_non_anonymous(
        self,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Non-anonymous user_id misses on EndUser.id but hits on
        EndUser.session_id — this is the plugin-daemon Reverse Invocation
        case where the daemon sends a stable session-derived UUID that
        was written into session_id on the first call. See #36736.
        """
        _persist_end_user(
            sqlite_session_factory,
            user_id="persisted-user-id",
            session_id="daemon-session-uuid",
        )

        result = get_user("tenant123", "daemon-session-uuid", session_maker=sqlite_session_factory)

        assert result.id == "persisted-user-id"
        with sqlite_session_factory() as session:
            users = session.scalars(select(EndUser)).all()
        assert [user.id for user in users] == ["persisted-user-id"]

    def test_should_skip_uuid_id_lookup_for_text_session_id(
        self,
        sqlite_engine: Engine,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Service actor names must not be compared with the UUID primary key."""
        _persist_end_user(
            sqlite_session_factory,
            user_id="persisted-user-id",
            session_id="knowledge-fs",
        )
        statements: list[str] = []

        def _record_statement(
            _connection: object,
            _cursor: object,
            statement: str,
            _parameters: object,
            _context: object,
            _executemany: bool,
        ) -> None:
            statements.append(statement)

        event.listen(sqlite_engine, "before_cursor_execute", _record_statement)
        try:
            result = get_user("tenant123", "knowledge-fs", session_maker=sqlite_session_factory)
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", _record_statement)

        assert result.id == "persisted-user-id"
        assert not any("WHERE end_users.id =" in statement for statement in statements)

    def test_should_return_existing_anonymous_user_by_session_id(
        self,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Test returning existing anonymous user by session_id"""
        _persist_end_user(
            sqlite_session_factory,
            user_id="anonymous-user-id",
            session_id="anonymous_session",
            is_anonymous=True,
        )

        result = get_user("tenant123", "anonymous_session", session_maker=sqlite_session_factory)

        assert result.id == "anonymous-user-id"

    def test_should_create_new_user_when_not_found(
        self,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Test creating new user when not found in database"""
        result = get_user("tenant123", "user123", session_maker=sqlite_session_factory)

        assert result.tenant_id == "tenant123"
        assert result.session_id == "user123"
        with sqlite_session_factory() as session:
            persisted_user = session.get(EndUser, result.id)
        assert persisted_user is not None
        assert persisted_user.session_id == "user123"

    def test_should_use_default_session_id_when_user_id_none(
        self,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Test using default session ID when user_id is None"""
        _persist_end_user(
            sqlite_session_factory,
            user_id="default-user-id",
            session_id=DEFAULT_END_USER_SESSION_ID,
            is_anonymous=True,
        )

        result = get_user("tenant123", None, session_maker=sqlite_session_factory)

        assert result.id == "default-user-id"
        assert result.session_id == DEFAULT_END_USER_SESSION_ID

    def test_should_raise_error_on_database_exception(
        self,
        sqlite_engine: Engine,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Test raising ValueError when database operation fails"""

        def _raise_database_error(*_args: object, **_kwargs: object) -> None:
            raise RuntimeError("Database error")

        event.listen(sqlite_engine, "before_cursor_execute", _raise_database_error)
        try:
            with pytest.raises(ValueError, match="user not found") as exc_info:
                get_user("tenant123", "user123", session_maker=sqlite_session_factory)
            # PEP 3134: the re-raised ValueError must chain the underlying database error.
            assert isinstance(exc_info.value.__cause__, RuntimeError)
            assert str(exc_info.value.__cause__) == "Database error"
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", _raise_database_error)


class TestGetUserTenant:
    """Test get_user_tenant decorator"""

    def test_should_inject_tenant_and_user_models(
        self,
        sqlite_session_factory: sessionmaker[Session],
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that decorator injects tenant_model and user_model into kwargs"""

        # Arrange
        def _protected_view(
            tenant_model: Tenant | None = None,
            user_model: EndUser | None = None,
            **kwargs: object,
        ) -> tuple[Tenant, EndUser]:
            assert tenant_model is not None
            assert user_model is not None
            return tenant_model, user_model

        protected_view = get_user_tenant(_protected_view, session_maker=sqlite_session_factory)

        _persist_tenant(sqlite_session_factory)
        _persist_end_user(
            sqlite_session_factory,
            user_id=_USER_UUID,
            session_id="user-session",
        )

        with app.test_request_context(json={"tenant_id": "tenant123", "user_id": _USER_UUID}):
            monkeypatch.setattr(app, "login_manager", MagicMock(), raising=False)
            with patch("controllers.inner_api.plugin.wraps.user_logged_in"):
                result = protected_view()

        tenant_model, user_model = result
        assert isinstance(tenant_model, Tenant)
        assert isinstance(user_model, EndUser)
        assert tenant_model.id == "tenant123"
        assert user_model.id == _USER_UUID

    def test_should_raise_error_when_tenant_id_missing(self, app: Flask) -> None:
        """Test that Pydantic ValidationError is raised when tenant_id is missing from payload"""

        # Arrange
        @get_user_tenant
        def protected_view(
            tenant_model: Tenant | None = None,
            user_model: EndUser | None = None,
            **kwargs: object,
        ) -> str:
            return "success"

        # Act & Assert - Pydantic validates payload before manual check
        with app.test_request_context(json={"user_id": "user456"}):
            with pytest.raises(ValidationError):
                protected_view()

    def test_should_raise_error_when_tenant_id_empty(self, app: Flask) -> None:
        """Test that ValueError is raised when tenant_id is an empty string"""

        @get_user_tenant
        def protected_view(
            tenant_model: Tenant | None = None,
            user_model: EndUser | None = None,
            **kwargs: object,
        ) -> str:
            return "success"

        with app.test_request_context(json={"tenant_id": "", "user_id": "user456"}):
            with pytest.raises(ValueError, match="tenant_id is required"):
                protected_view()

    def test_should_raise_error_when_tenant_not_found(
        self,
        sqlite_session_factory: sessionmaker[Session],
        app: Flask,
    ) -> None:
        """Test that ValueError is raised when tenant is not found"""

        # Arrange
        def _protected_view(
            tenant_model: Tenant | None = None,
            user_model: EndUser | None = None,
            **kwargs: object,
        ) -> str:
            return "success"

        protected_view = get_user_tenant(_protected_view, session_maker=sqlite_session_factory)

        with app.test_request_context(json={"tenant_id": "nonexistent", "user_id": "user456"}):
            with pytest.raises(ValueError, match="tenant not found"):
                protected_view()

    def test_should_use_default_session_id_when_user_id_empty(
        self,
        sqlite_session_factory: sessionmaker[Session],
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that default session ID is used when user_id is empty string"""

        # Arrange
        @get_user_tenant
        def protected_view(
            tenant_model: Tenant | None = None,
            user_model: EndUser | None = None,
            **kwargs: object,
        ) -> tuple[Tenant, EndUser]:
            assert tenant_model is not None
            assert user_model is not None
            return tenant_model, user_model

        _persist_tenant(sqlite_session_factory)
        _persist_end_user(
            sqlite_session_factory,
            user_id="default-user-id",
            session_id=DEFAULT_END_USER_SESSION_ID,
            is_anonymous=True,
        )

        with app.test_request_context(json={"tenant_id": "tenant123", "user_id": ""}):
            monkeypatch.setattr(app, "login_manager", MagicMock(), raising=False)
            with patch("controllers.inner_api.plugin.wraps.user_logged_in"):
                result = protected_view()

        tenant_model, user_model = result
        assert isinstance(tenant_model, Tenant)
        assert isinstance(user_model, EndUser)
        assert tenant_model.id == "tenant123"
        assert user_model.id == "default-user-id"
        assert user_model.session_id == DEFAULT_END_USER_SESSION_ID


class PluginTestPayload(BaseModel):
    """Simple test payload class"""

    value: str | None = None


class TestPluginData:
    """Test plugin_data decorator"""

    def test_should_inject_valid_payload(self, app: Flask) -> None:
        """Test that valid payload is injected into kwargs"""

        # Arrange
        @plugin_data(payload_type=PluginTestPayload)
        def protected_view(
            payload: PluginTestPayload | None = None,
            **kwargs: object,
        ) -> PluginTestPayload:
            assert payload is not None
            return payload

        # Act
        with app.test_request_context(json={"value": "test_data"}):
            result = protected_view()

        # Assert
        assert result.value == "test_data"

    def test_should_raise_error_on_invalid_json(self, app: Flask) -> None:
        """Test that ValueError is raised when JSON parsing fails"""

        # Arrange
        @plugin_data(payload_type=PluginTestPayload)
        def protected_view(
            payload: PluginTestPayload | None = None,
            **kwargs: object,
        ) -> PluginTestPayload:
            assert payload is not None
            return payload

        # Act & Assert - Malformed JSON triggers ValueError
        with app.test_request_context(data="not valid json", content_type="application/json"):
            with pytest.raises(ValueError, match="invalid json") as exc_info:
                protected_view()
            # PEP 3134: the re-raised ValueError must chain the underlying JSON parse failure.
            assert exc_info.value.__cause__ is not None
            assert isinstance(exc_info.value.__cause__, Exception)

    def test_should_raise_error_on_invalid_payload(self, app: Flask) -> None:
        """Test that ValueError is raised when payload validation fails"""

        # Arrange
        class InvalidPayload(BaseModel):
            value: int

        @plugin_data(payload_type=InvalidPayload)
        def protected_view(
            payload: PluginTestPayload | None = None,
            **kwargs: object,
        ) -> PluginTestPayload:
            assert payload is not None
            return payload

        # Act & Assert
        with app.test_request_context(json={"data": "test"}):
            with pytest.raises(ValueError, match="invalid payload") as exc_info:
                protected_view()
            # PEP 3134: the re-raised ValueError must chain the underlying validation failure.
            assert exc_info.value.__cause__ is not None
            assert isinstance(exc_info.value.__cause__, ValidationError)

    def test_should_work_as_parameterized_decorator(self, app: Flask) -> None:
        """Test that decorator works when used with parentheses"""

        # Arrange
        @plugin_data(payload_type=PluginTestPayload)
        def protected_view(
            payload: PluginTestPayload | None = None,
            **kwargs: object,
        ) -> PluginTestPayload:
            assert payload is not None
            return payload

        # Act
        with app.test_request_context(json={"value": "parameterized"}):
            result = protected_view()

        # Assert
        assert result.value == "parameterized"
