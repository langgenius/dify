"""One access rule per login kind: which door, the console or the web app, lets each login use an app."""

from dataclasses import dataclass, field
from typing import override

import pytest

from constants.oauth_bearer import SubjectType
from enums import WebAppAccessMode
from services.app.run_access import (
    AppAccessRefusedError,
    AppLogin,
    AppRunAccessService,
    AppTarget,
    ConsoleAccessUnavailableError,
    MemberAppAccessRefusedError,
    OutsideAppAccessRefusedError,
)
from services.webapp_access_query_service import WebAppAccessUnavailableError

APP = AppTarget(workspace_id="workspace-1", app_id="app-1")
MEMBER = AppLogin(kind=SubjectType.ACCOUNT, account_id="account-1")
OUTSIDE_SSO = AppLogin(kind=SubjectType.EXTERNAL_SSO, account_id=None)
WORKSPACE_TOKEN = AppLogin(kind=SubjectType.RESOURCE_ACCESS, account_id=None)


@dataclass
class Web:
    mode: WebAppAccessMode = WebAppAccessMode.PRIVATE
    admits: bool = False
    asked: list[str] = field(default_factory=list)

    def get_configured_access_mode(self, *, app_id: str) -> WebAppAccessMode:
        self.asked.append(app_id)
        return self.mode

    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool:
        self.asked.append(app_id)
        return self.admits and (user_id, app_id) == ("account-1", "app-1")


@dataclass
class Console:
    tests: bool = False
    views: bool = False
    asked: list[str] = field(default_factory=list)

    def may_test(self, account_id: str, app: AppTarget) -> bool:
        self.asked.append(account_id)
        return self.tests and app == APP

    def may_view(self, account_id: str, app: AppTarget) -> bool:
        self.asked.append(account_id)
        return self.views and app == APP


def test_every_login_kind_has_a_rule_for_both_uses() -> None:
    service = AppRunAccessService(
        console=Console(tests=True, views=True), web=Web(mode=WebAppAccessMode.PUBLIC, admits=True)
    )
    for kind in set(SubjectType) - {SubjectType.KNOWLEDGE_AGENT}:
        login = AppLogin(kind=kind, account_id="account-1" if kind.bound_to_account else None)
        service.require_run(login, APP)
        service.require_describe(login, APP)
    with pytest.raises(AppAccessRefusedError):
        service.require_run(AppLogin(kind=SubjectType.KNOWLEDGE_AGENT, account_id="account-1"), APP)


@pytest.mark.parametrize(
    ("may_test", "web_admits", "runs"),
    [(True, False, True), (False, True, True), (True, True, True), (False, False, False)],
    ids=["tests it in the console", "web access admits", "both", "neither"],
)
def test_a_member_runs_through_either_door(may_test: bool, web_admits: bool, runs: bool) -> None:
    service = AppRunAccessService(console=Console(tests=may_test), web=Web(admits=web_admits))
    if runs:
        service.require_run(MEMBER, APP)
        return
    with pytest.raises(MemberAppAccessRefusedError):
        service.require_run(MEMBER, APP)


def test_a_member_who_tests_the_app_runs_it_while_its_web_access_is_unavailable() -> None:
    class Unavailable(Web):
        @override
        def is_user_allowed(self, *, user_id: str, app_id: str) -> bool:
            raise WebAppAccessUnavailableError

    AppRunAccessService(console=Console(tests=True), web=Unavailable()).require_run(MEMBER, APP)
    with pytest.raises(WebAppAccessUnavailableError):
        AppRunAccessService(console=Console(), web=Unavailable()).require_run(MEMBER, APP)


class ConsoleOutage(Console):
    @override
    def may_test(self, account_id: str, app: AppTarget) -> bool:
        raise ConsoleAccessUnavailableError

    @override
    def may_view(self, account_id: str, app: AppTarget) -> bool:
        raise ConsoleAccessUnavailableError


def test_web_access_admits_a_member_while_the_console_cannot_answer() -> None:
    service = AppRunAccessService(console=ConsoleOutage(), web=Web(admits=True))
    service.require_describe(MEMBER, APP)
    service.require_run(MEMBER, APP)


def test_a_console_outage_is_reported_when_web_access_does_not_admit() -> None:
    service = AppRunAccessService(console=ConsoleOutage(), web=Web())
    for require in (service.require_describe, service.require_run):
        with pytest.raises(ConsoleAccessUnavailableError):
            require(MEMBER, APP)


def test_a_member_who_views_the_app_reads_its_detail_but_does_not_run_it() -> None:
    service = AppRunAccessService(console=Console(views=True), web=Web())
    service.require_describe(MEMBER, APP)
    with pytest.raises(MemberAppAccessRefusedError):
        service.require_run(MEMBER, APP)


def test_a_member_reads_the_detail_of_an_app_they_may_run() -> None:
    AppRunAccessService(console=Console(), web=Web(admits=True)).require_describe(MEMBER, APP)


def test_a_member_through_no_door_reads_nothing() -> None:
    with pytest.raises(MemberAppAccessRefusedError):
        AppRunAccessService(console=Console(), web=Web()).require_describe(MEMBER, APP)


@pytest.mark.parametrize("mode", list(WebAppAccessMode))
def test_an_outside_sso_login_uses_only_public_and_sso_apps_whatever_else_would_admit(mode: WebAppAccessMode) -> None:
    console = Console(tests=True, views=True)
    service = AppRunAccessService(console=console, web=Web(mode=mode, admits=True))
    for require in (service.require_run, service.require_describe):
        if mode in {WebAppAccessMode.PUBLIC, WebAppAccessMode.SSO_VERIFIED}:
            require(OUTSIDE_SSO, APP)
        else:
            with pytest.raises(OutsideAppAccessRefusedError):
                require(OUTSIDE_SSO, APP)
    assert console.asked == []


def test_a_workspace_token_is_held_to_its_own_bindings_only() -> None:
    console, web = Console(), Web()
    service = AppRunAccessService(console=console, web=web)
    service.require_run(WORKSPACE_TOKEN, APP)
    service.require_describe(WORKSPACE_TOKEN, APP)
    assert (console.asked, web.asked) == ([], [])


def test_a_member_login_without_an_account_is_refused() -> None:
    service = AppRunAccessService(console=Console(tests=True), web=Web(admits=True))
    with pytest.raises(MemberAppAccessRefusedError):
        service.require_run(AppLogin(kind=SubjectType.ACCOUNT, account_id=None), APP)
