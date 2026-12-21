import json
from collections.abc import Sequence
from dataclasses import dataclass, field

import httpx
import pytest
from pydantic import ValidationError

from enums import WebAppAccessMode
from services.app.webapp_access_settings import AllowedGroup, AllowedMember, AllowedSubjects, WebAppAccessChange
from services.enterprise.enterprise_service import WebAppSettings
from services.errors.enterprise import EnterpriseAPIError, EnterpriseAPINotFoundError
from services.webapp_access_adapters import EnterpriseWebAppAccessPolicyGateway
from services.webapp_access_query_service import WebAppAccessUnavailableError


@dataclass
class EnterpriseWebAppAuthStub:
    access_mode: str = WebAppAccessMode.PRIVATE.value
    allowed: object = True
    access_mode_error: Exception | None = None
    permission_error: Exception | None = None
    access_mode_calls: list[str] = field(default_factory=list)
    permission_calls: list[tuple[str, str]] = field(default_factory=list)
    subjects: object = None
    updates: list[tuple[str, str, Sequence[str], Sequence[str]]] = field(default_factory=list)

    def get_app_access_mode_by_id(self, app_id: str) -> WebAppSettings:
        self.access_mode_calls.append(app_id)
        if self.access_mode_error is not None:
            raise self.access_mode_error
        return WebAppSettings(accessMode=self.access_mode)

    def get_app_allowed_subjects(self, app_id: str) -> object:
        assert app_id == "app-1"
        return self.subjects

    def update_app_access_mode(
        self, app_id: str, access_mode: str, *, group_ids: Sequence[str], member_ids: Sequence[str]
    ) -> None:
        if self.access_mode_error is not None:
            raise self.access_mode_error
        self.updates.append((app_id, access_mode, group_ids, member_ids))

    def is_user_allowed_to_access_webapp(self, user_id: str, app_id: str) -> object:
        self.permission_calls.append((user_id, app_id))
        if self.permission_error is not None:
            raise self.permission_error
        return self.allowed


def test_get_access_mode_converts_enterprise_settings() -> None:
    webapp_auth = EnterpriseWebAppAuthStub(access_mode=WebAppAccessMode.PRIVATE_ALL.value)
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=webapp_auth)

    assert gateway.get_access_mode("app-1") is WebAppAccessMode.PRIVATE_ALL
    assert webapp_auth.access_mode_calls == ["app-1"]


@pytest.mark.parametrize(
    "enterprise_error",
    [
        pytest.param(EnterpriseAPINotFoundError(), id="not-found"),
        pytest.param(EnterpriseAPIError(), id="api-error"),
        pytest.param(httpx.ConnectError("connection failed"), id="transport"),
        pytest.param(json.JSONDecodeError("invalid", "", 0), id="invalid-json"),
        pytest.param(UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid"), id="invalid-encoding"),
        pytest.param(
            ValidationError.from_exception_data(WebAppSettings.__name__, []),
            id="invalid-response",
        ),
    ],
)
def test_get_access_mode_maps_known_enterprise_errors(enterprise_error: Exception) -> None:
    gateway = EnterpriseWebAppAccessPolicyGateway(
        webapp_auth=EnterpriseWebAppAuthStub(access_mode_error=enterprise_error)
    )

    with pytest.raises(WebAppAccessUnavailableError) as raised:
        gateway.get_access_mode("app-1")

    assert raised.value.__cause__ is enterprise_error


def test_get_access_mode_maps_unknown_mode_to_unavailable() -> None:
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseWebAppAuthStub(access_mode="invalid"))

    with pytest.raises(WebAppAccessUnavailableError) as raised:
        gateway.get_access_mode("app-1")

    assert isinstance(raised.value.__cause__, ValueError)


def test_an_answer_without_a_mode_is_unavailable_instead_of_private(monkeypatch: pytest.MonkeyPatch) -> None:
    webapp_auth = EnterpriseWebAppAuthStub()
    monkeypatch.setattr(webapp_auth, "get_app_access_mode_by_id", lambda _app_id: WebAppSettings())

    with pytest.raises(WebAppAccessUnavailableError):
        EnterpriseWebAppAccessPolicyGateway(webapp_auth=webapp_auth).get_access_mode("app-1")


def test_get_access_mode_does_not_hide_unknown_errors() -> None:
    failure = TypeError("adapter bug")
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseWebAppAuthStub(access_mode_error=failure))

    with pytest.raises(TypeError) as raised:
        gateway.get_access_mode("app-1")

    assert raised.value is failure


def test_is_user_allowed_delegates_to_enterprise_service() -> None:
    webapp_auth = EnterpriseWebAppAuthStub(allowed=False)
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=webapp_auth)

    assert gateway.is_user_allowed(user_id="user-1", app_id="app-1") is False
    assert webapp_auth.permission_calls == [("user-1", "app-1")]


def test_is_user_allowed_maps_connection_failure() -> None:
    failure = httpx.ConnectError("connection failed")
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseWebAppAuthStub(permission_error=failure))

    with pytest.raises(WebAppAccessUnavailableError) as raised:
        gateway.is_user_allowed(user_id="user-1", app_id="app-1")

    assert raised.value.__cause__ is failure


@pytest.mark.parametrize("decision", ["false", "true", {"allowed": False}, 0, 1, None, []])
def test_permission_gateway_requires_an_explicit_boolean(decision: object) -> None:
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseWebAppAuthStub(allowed=decision))
    with pytest.raises(WebAppAccessUnavailableError):
        gateway.is_user_allowed(user_id="user-1", app_id="app-1")


@pytest.mark.parametrize("external", [False, True])
@pytest.mark.parametrize("timestamp", ["2023-01-01T00:00:00", "invalid", {"timestamp": "invalid"}])
def test_sso_update_must_be_an_aware_time(monkeypatch: pytest.MonkeyPatch, external: bool, timestamp: object) -> None:
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseWebAppAuthStub())
    monkeypatch.setattr("services.enterprise.base.EnterpriseRequest.send_request", lambda *_args: timestamp)
    with pytest.raises(WebAppAccessUnavailableError):
        gateway.sso_updated_at(external=external)


def test_allowed_subjects_are_read_from_the_enterprise_answer() -> None:
    webapp_auth = EnterpriseWebAppAuthStub(
        subjects={
            "groups": [{"id": "group-1", "name": "Support", "groupSize": 0}],
            "members": [{"id": "account-1", "name": "Ada", "email": "ada@example.com", "avatar": ""}],
        }
    )

    assert EnterpriseWebAppAccessPolicyGateway(webapp_auth=webapp_auth).get_allowed_subjects(
        "app-1"
    ) == AllowedSubjects(
        groups=[AllowedGroup(id="group-1", name="Support", size=0)],
        members=[AllowedMember(id="account-1", name="Ada", email="ada@example.com", avatar="")],
    )


@pytest.mark.parametrize("answer", [None, {}, {"groups": [], "members": [{"id": "account-1"}]}])
def test_an_incomplete_list_is_unavailable_instead_of_looking_empty(answer: object) -> None:
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseWebAppAuthStub(subjects=answer))
    with pytest.raises(WebAppAccessUnavailableError):
        gateway.get_allowed_subjects("app-1")


def test_an_update_sends_the_mode_with_its_list_and_maps_failures() -> None:
    webapp_auth = EnterpriseWebAppAuthStub()
    gateway = EnterpriseWebAppAccessPolicyGateway(webapp_auth=webapp_auth)
    change = WebAppAccessChange(mode=WebAppAccessMode.PRIVATE, group_ids=["group-1"], member_ids=["account-1"])

    gateway.update_access("app-1", change)

    assert webapp_auth.updates == [("app-1", WebAppAccessMode.PRIVATE, ["group-1"], ["account-1"])]
    webapp_auth.access_mode_error = EnterpriseAPIError()
    with pytest.raises(WebAppAccessUnavailableError):
        gateway.update_access("app-1", change)
