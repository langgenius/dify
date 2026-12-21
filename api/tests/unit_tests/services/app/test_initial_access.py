"""New apps start private, copies start like their source, and an app without its setting stays offline."""

from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import pytest
from sqlalchemy.orm import Session

from enums import DeploymentEdition
from models.model import App
from services.app.initial_access import InitialAccessNotSavedError, start_like_source, start_private
from services.enterprise.base import EnterpriseRequest
from services.errors.enterprise import EnterpriseServiceError
from tests.helpers.unit.model_factories import make_app

SETTING_WRITTEN = {"message": "success"}


@dataclass
class Enterprise:
    source: object = field(default_factory=dict)
    written: object = field(default_factory=lambda: SETTING_WRITTEN)
    modes: list[tuple[str, str]] = field(default_factory=list)

    def send(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, str] | None = None,
    ) -> object:
        if (method, endpoint) == ("GET", "/webapp/access-mode/id"):
            assert params == {"appId": "source"}
            answer = self.source
        else:
            assert (method, endpoint) == ("POST", "/webapp/access-mode")
            assert json is not None
            self.modes.append((json["appId"], json["accessMode"]))
            answer = self.written
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def enterprise(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> Enterprise:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    server = Enterprise()
    monkeypatch.setattr(EnterpriseRequest, "send_request", server.send)
    return server


@pytest.fixture
def new_app(sqlite_session: Session) -> App:
    app = make_app(app_id="new", enable_site=True, enable_api=True)
    sqlite_session.add_all([app, make_app(app_id="other", enable_site=True, enable_api=True)])
    sqlite_session.commit()
    return app


def test_a_new_app_starts_private(enterprise: Enterprise, new_app: App, sqlite_session: Session) -> None:
    start_private("new")

    assert enterprise.modes == [("new", "private")]
    sqlite_session.refresh(new_app)
    assert (new_app.enable_site, new_app.enable_api) == (True, True)


@pytest.mark.usefixtures("new_app")
@pytest.mark.parametrize("mode", ["public", "private", "private_all", "sso_verified"])
def test_a_copy_starts_like_its_source(enterprise: Enterprise, mode: str) -> None:
    enterprise.source = {"accessMode": mode}
    start_like_source("source", "new")
    assert enterprise.modes == [("new", mode)]


@pytest.mark.usefixtures("new_app")
@pytest.mark.parametrize(("mode", "started"), [("public", "private"), ("sso_verified", "sso_verified")])
def test_a_copy_does_not_start_public_when_the_server_disables_it(
    enterprise: Enterprise, config_overrides: Callable[..., None], mode: str, started: str
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, WEBAPP_PUBLIC_ACCESS_ENABLED=False)
    enterprise.source = {"accessMode": mode}
    start_like_source("source", "new")
    assert enterprise.modes == [("new", started)]


@pytest.mark.usefixtures("new_app")
@pytest.mark.parametrize(
    "source", [{}, {"accessMode": None}, httpx.ReadTimeout("slow"), EnterpriseServiceError("down")]
)
def test_a_copy_starts_private_while_its_source_cannot_be_read(enterprise: Enterprise, source: object) -> None:
    enterprise.source = source
    start_like_source("source", "new")
    assert enterprise.modes == [("new", "private")]


@pytest.mark.parametrize(
    ("source", "written"),
    [
        ({"accessMode": "private"}, EnterpriseServiceError("down")),
        ({"accessMode": "private"}, httpx.ReadTimeout("slow")),
        ({"accessMode": "a mode from a newer server"}, SETTING_WRITTEN),
    ],
)
def test_an_app_whose_access_cannot_be_set_is_taken_offline(
    enterprise: Enterprise, new_app: App, sqlite_session: Session, source: object, written: object
) -> None:
    enterprise.source, enterprise.written = source, written

    with pytest.raises(InitialAccessNotSavedError):
        start_like_source("source", "new")

    sqlite_session.expire_all()
    assert (new_app.enable_site, new_app.enable_api) == (False, False)
    other = sqlite_session.get(App, "other")
    assert other is not None
    assert (other.enable_site, other.enable_api) == (True, True)


@pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.CLOUD])
def test_only_enterprise_has_web_app_access(
    enterprise: Enterprise, config_overrides: Callable[..., None], edition: DeploymentEdition
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)
    start_private("new")
    start_like_source("source", "new")
    assert enterprise.modes == []
