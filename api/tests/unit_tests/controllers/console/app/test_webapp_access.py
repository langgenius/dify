"""The console's web app access routes, through real admission and wiring down to the enterprise server's API."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from http import HTTPStatus

import pytest

from enums import DeploymentEdition, WebAppAccessMode
from models.account import TenantAccountJoin, TenantAccountRole
from services.enterprise.base import EnterpriseRequest
from services.errors.enterprise import EnterpriseAPIError
from tests.helpers.unit.config_override import config_overrides_context
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)

GROUP = {"id": "group-1", "name": "Support", "groupSize": 2}
MEMBER = {"id": "account-2", "name": "Ada", "email": "ada@example.com", "avatar": ""}


@dataclass
class EnterpriseServer:
    calls: list[tuple[str, str, object]] = field(default_factory=list)
    down: bool = False

    def send_request(
        self, method: str, endpoint: str, json: object = None, params: object = None, **_: object
    ) -> dict[str, object]:
        if endpoint not in {"/webapp/access-mode", "/webapp/subjects"}:
            return {}
        self.calls.append((method, endpoint, json or params))
        if self.down:
            raise EnterpriseAPIError()
        return {"groups": [GROUP], "members": [MEMBER]} if method == "GET" else {"message": "success"}


@pytest.fixture
def enterprise(monkeypatch: pytest.MonkeyPatch) -> Iterator[EnterpriseServer]:
    server = EnterpriseServer()
    monkeypatch.setattr(EnterpriseRequest, "send_request", server.send_request)
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE):
        yield server


def _set_role(harness: Harness, role: TenantAccountRole) -> None:
    with harness.sessions.begin() as session:
        join = session.query(TenantAccountJoin).filter_by(account_id=harness.account_id).one()
        join.role = role


def _url(app_id: str) -> str:
    return f"/console/api/apps/{app_id}/webapp-access"


def test_an_editor_sets_the_mode_and_list_and_reads_the_list(harness: Harness, enterprise: EnterpriseServer) -> None:
    _, app_id = harness.create_agent()
    _set_role(harness, TenantAccountRole.EDITOR)

    saved = harness.client.put(
        _url(app_id),
        headers=harness.headers,
        json={"access_mode": "private", "group_ids": ["group-1"], "member_ids": ["account-2"]},
    )
    listed = harness.client.get(f"{_url(app_id)}/subjects", headers=harness.headers)

    assert saved.status_code == HTTPStatus.OK, saved.get_json()
    assert listed.get_json() == {
        "groups": [{"id": "group-1", "name": "Support", "size": 2}],
        "members": [MEMBER],
    }
    assert enterprise.calls == [
        (
            "POST",
            "/webapp/access-mode",
            {
                "appId": app_id,
                "accessMode": WebAppAccessMode.PRIVATE,
                "subjects": [
                    {"subjectId": "group-1", "subjectType": "group"},
                    {"subjectId": "account-2", "subjectType": "account"},
                ],
            },
        ),
        ("GET", "/webapp/subjects", {"appId": app_id}),
    ]


def test_another_workspaces_app_is_not_found_even_for_an_owner(harness: Harness, enterprise: EnterpriseServer) -> None:
    _, app_id = harness.create_agent(tenant_id="00000000-0000-0000-0000-0000000000aa")

    saved = harness.client.put(_url(app_id), headers=harness.headers, json={"access_mode": "public"})
    listed = harness.client.get(f"{_url(app_id)}/subjects", headers=harness.headers)

    assert (saved.status_code, listed.status_code) == (HTTPStatus.NOT_FOUND, HTTPStatus.NOT_FOUND)
    assert enterprise.calls == []


def test_a_member_who_does_not_edit_apps_is_refused(harness: Harness, enterprise: EnterpriseServer) -> None:
    _, app_id = harness.create_agent()
    _set_role(harness, TenantAccountRole.NORMAL)

    saved = harness.client.put(_url(app_id), headers=harness.headers, json={"access_mode": "public"})
    listed = harness.client.get(f"{_url(app_id)}/subjects", headers=harness.headers)

    assert (saved.status_code, listed.status_code) == (HTTPStatus.FORBIDDEN, HTTPStatus.FORBIDDEN)
    assert enterprise.calls == []


def test_an_enterprise_failure_is_reported_as_unavailable(harness: Harness, enterprise: EnterpriseServer) -> None:
    _, app_id = harness.create_agent()
    enterprise.down = True

    saved = harness.client.put(_url(app_id), headers=harness.headers, json={"access_mode": "private_all"})

    assert saved.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert saved.get_json()["code"] == "webapp_access_unavailable"


def test_other_editions_have_no_such_route(harness: Harness) -> None:
    _, app_id = harness.create_agent()
    assert harness.client.get(f"{_url(app_id)}/subjects", headers=harness.headers).status_code == HTTPStatus.NOT_FOUND
