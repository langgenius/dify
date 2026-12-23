from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import override
from unittest.mock import patch

import pytest
from flask import Flask
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, HTTPException, Unauthorized

from constants.oauth_bearer import TokenType
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.openapi._catalog import CATALOG_HEADER, catalog_for
from controllers.openapi._errors import CatalogStale, OpenApiErrorCode, ServiceApiDisabled, WorkspaceMemberDisabled
from controllers.openapi.auth import loaders
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext, get_auth_ctx
from controllers.openapi.auth.personal_access import CheckPersonalAccess
from controllers.openapi.auth.pipelines import (
    _PIPELINES,
    AccountPipeline,
    ExternalSsoPipeline,
    Pipeline,
    _RequiresCurrentCatalog,
)
from controllers.openapi.auth.requirements import (
    CheckAppAccess,
    CheckAppApiEnabled,
    CheckSubject,
    CheckWorkspaceMember,
    Rank,
    Requirement,
)
from controllers.openapi.auth.spec import AdmissionContext, CatalogMeta, EndpointSpec, Kind
from controllers.openapi.auth.subjects import _SUBJECT_CLASSES, AccountSubject, Subject
from enums import DeploymentEdition
from enums.account import TenantAccountJoinStatus, TenantAccountRole
from extensions.application_services.app import AppServices
from machinery.context import AppRequestContext, RequestContext
from machinery.scope import UNRESTRICTED
from models.account import AccountStatus
from services.app.run_access import AppLogin, AppTarget, OutsideAppAccessRefusedError
from services.app_service import AppService
from services.webapp_access_query_service import WebAppAccessUnavailableError
from tests.helpers.unit.controllers.openapi.auth._world import (
    ACCOUNT_ID,
    APP_ID,
    SIGNED_IN_AT,
    TENANT_ID,
    account_subject,
    make_account,
    make_app,
    make_auth,
    make_ctx,
    make_membership,
    make_tenant,
    never_reached,
    outside_sso_last_changed,
    persist,
    sso_subject,
)

MOUNT = "controllers.openapi.auth.pipelines._mount_flask_login"
FEATURES = "controllers.openapi.auth.requirements.SystemFeatureService.get_public_system_features"


def _published_auth() -> AuthContext | None:
    """The auth context the pipeline published for this request; None when nothing is published."""
    try:
        return get_auth_ctx()
    except LookupError:
        return None


class _Recorded(Requirement):
    """Shared plumbing for the ordering test doubles. Declares no rank of its
    own, so a bare instance proves `Requirement`'s default applies.
    """

    def __init__(self, log: list[str], name: str) -> None:
        self._log = log
        self._name = name

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        self._log.append(self._name)


class _AtFirst(_Recorded):
    rank = Rank.FIRST


class _AtEarly(_Recorded):
    rank = Rank.EARLY


class _NoFixed(Pipeline):
    pass


def _current_catalog(app: Flask) -> dict[str, str]:
    return {CATALOG_HEADER: catalog_for(app)[1]}


def _run(
    pipeline: Pipeline,
    subject: Subject,
    ctx: Context,
    session: Session,
    *,
    requirements: tuple[Requirement, ...] = (),
    call: Callable[..., object] = lambda **_kwargs: None,
) -> object:
    return pipeline.run(
        subject=subject,
        auth=subject.auth,
        spec=EndpointSpec(
            requirements=requirements, catalog=CatalogMeta(op="test.op", kind=Kind.OBJECT, summary="test")
        ),
        ctx=ctx,
        session=session,
        call=call,
    )


@dataclass(frozen=True)
class _RunServices:
    apps: AppServices


def test_requirements_run_in_rank_order(sqlite_session: Session) -> None:
    log: list[str] = []
    subject = sso_subject()
    requirements = (_Recorded(log, "normal"), _AtEarly(log, "early"), _AtFirst(log, "first"))

    _run(_NoFixed(), subject, make_ctx(sqlite_session, subject), sqlite_session, requirements=requirements)

    assert log == ["first", "early", "normal"]


def test_equal_ranks_keep_declared_order(sqlite_session: Session) -> None:
    """Endpoint-declared before pipeline-fixed at equal rank — the property
    that keeps `CheckSubject` ahead of `_RequiresEnterprise`, and the reason the sort
    has to stay stable.
    """
    log: list[str] = []

    class _FixedRecorders(Pipeline):
        fixed = (_Recorded(log, "fixed-a"), _Recorded(log, "fixed-b"))

    subject = sso_subject()
    requirements = (_Recorded(log, "spec-a"), _Recorded(log, "spec-b"))

    _run(_FixedRecorders(), subject, make_ctx(sqlite_session, subject), sqlite_session, requirements=requirements)

    assert log == ["spec-a", "spec-b", "fixed-a", "fixed-b"]


@pytest.mark.parametrize("view_raises", [False, True])
def test_auth_ctx_is_published_for_the_view_and_reset_after_it(
    sqlite_session: Session,
    view_raises: bool,
) -> None:
    subject = sso_subject()
    seen: list[AuthContext | None] = []

    def call(**_kwargs: object) -> None:
        seen.append(_published_auth())
        if view_raises:
            raise RuntimeError("boom")

    ctx = make_ctx(sqlite_session, subject)
    if view_raises:
        with pytest.raises(RuntimeError):
            _run(_NoFixed(), subject, ctx, sqlite_session, call=call)
    else:
        _run(_NoFixed(), subject, ctx, sqlite_session, call=call)

    assert seen == [subject.auth]
    assert _published_auth() is None


def test_a_caller_that_cannot_be_resolved_leaves_the_auth_ctx_unset(
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A token outliving its account raises inside `ResolveCaller`, which is a
    requirement and so runs before `mounted`. Resolving after `set_auth_ctx`
    would strand the identity on the ContextVar that `libs/rate_limit` buckets
    on, with no reset to undo it.
    """
    monkeypatch.setattr(MOUNT, never_reached)
    subject = account_subject()

    with app.test_request_context("/openapi/v1/account", headers=_current_catalog(app)):
        with pytest.raises(Unauthorized, match="account not found"):
            _run(AccountPipeline(), subject, make_ctx(sqlite_session, subject), sqlite_session)

    assert _published_auth() is None


def test_the_requirements_that_share_a_datum_fetch_it_once(
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both declared requirements need the app — `CheckAppApiEnabled` directly,
    `CheckWorkspaceMember` through the workspace it hangs off — and the
    membership check and `ResolveCaller` both need the caller. Each is fetched once.
    """
    persist(sqlite_session, make_app(), make_tenant(), make_account(), make_membership())
    monkeypatch.setattr(MOUNT, lambda _user: None)
    subject = account_subject()

    with (
        app.test_request_context(f"/openapi/v1/apps/{APP_ID}", headers=_current_catalog(app)),
        patch.object(AppService, "get_app_by_id", wraps=AppService.get_app_by_id) as app_fetch,
        patch.object(
            loaders.application_services().workspaces.identity,
            "get_workspace",
            wraps=loaders.application_services().workspaces.identity.get_workspace,
        ) as workspace_fetch,
        patch.object(
            loaders.application_services().accounts.identity,
            "get_account_by_id",
            wraps=loaders.application_services().accounts.identity.get_account_by_id,
        ) as caller_fetch,
    ):
        _run(
            AccountPipeline(),
            subject,
            make_ctx(sqlite_session, subject, app_id=APP_ID),
            sqlite_session,
            requirements=(CheckAppApiEnabled(), CheckWorkspaceMember()),
        )

    assert (app_fetch.call_count, workspace_fetch.call_count, caller_fetch.call_count) == (1, 1, 1)


@pytest.mark.parametrize(
    ("requirements", "enable_api", "message"),
    [
        ((CheckSubject(allowed=[AccountSubject]),), True, "unsupported_token_type"),
        ((CheckAppApiEnabled(),), False, ServiceApiDisabled.description),
        ((CheckAppAccess(),), True, "subject_not_allowed_for_access_mode"),
    ],
    ids=["wrong subject (FIRST)", "api disabled (EARLY)", "webapp acl (NORMAL)"],
)
def test_a_refused_sso_request_never_creates_an_end_user(
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    app_services: AppServices,
    config_overrides: Callable[..., None],
    requirements: tuple[Requirement, ...],
    enable_api: bool,
    message: str,
) -> None:
    """`ResolveCaller` mints an `EndUser` row, so it has to run after every
    requirement that can refuse — one refusal per band, because a rank that
    moved it earlier would side-effect before the gate that exists to stop it.
    """
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    outside_sso_last_changed(monkeypatch, SIGNED_IN_AT)
    persist(sqlite_session, make_app(enable_api=enable_api), make_tenant())
    monkeypatch.setattr(MOUNT, never_reached)
    monkeypatch.setattr("controllers.openapi.auth.subjects.application_services", never_reached)

    def refuse(_login: AppLogin, _app: AppTarget) -> None:
        raise OutsideAppAccessRefusedError

    monkeypatch.setattr(app_services.run_access, "require_run", refuse)
    monkeypatch.setattr(
        "controllers.openapi.auth.requirements.application_services", lambda: _RunServices(app_services)
    )
    subject = sso_subject()
    ctx = make_ctx(sqlite_session, subject, app_id=APP_ID)

    with app.test_request_context(f"/openapi/v1/apps/{APP_ID}:run", headers=_current_catalog(app)):
        with pytest.raises(HTTPException, match=message):
            _run(ExternalSsoPipeline(), subject, ctx, sqlite_session, requirements=requirements)

    assert ctx._caller is None


@pytest.mark.parametrize(
    ("signed_in_at", "last_change", "refusal"),
    [
        (SIGNED_IN_AT, SIGNED_IN_AT, None),
        (SIGNED_IN_AT, SIGNED_IN_AT + timedelta(seconds=1), (401, "sign in again")),
        (None, SIGNED_IN_AT, (401, "sign in again")),
        (SIGNED_IN_AT, WebAppAccessUnavailableError(), (503, "try again later")),
    ],
    ids=["unchanged since login", "changed since login", "unknown login time", "enterprise unavailable"],
)
def test_an_outside_login_ends_when_the_sso_settings_change(
    app: Flask,
    sqlite_session: Session,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    signed_in_at: datetime | None,
    last_change: datetime | Exception,
    refusal: tuple[int, str] | None,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    outside_sso_last_changed(monkeypatch, last_change)
    subject = sso_subject(signed_in_at=signed_in_at)
    ctx = make_ctx(sqlite_session, subject)

    with app.test_request_context("/openapi/v1/apps", headers=_current_catalog(app)):
        if refusal is None:
            _run(ExternalSsoPipeline(), subject, ctx, sqlite_session)
            return
        status, message = refusal
        with pytest.raises(HTTPException, match=message) as refused:
            _run(ExternalSsoPipeline(), subject, ctx, sqlite_session)
    assert refused.value.code == status


@pytest.mark.parametrize("status", [status for status in AccountStatus if status is not AccountStatus.ACTIVE])
def test_an_account_that_is_not_active_is_refused_even_without_a_workspace(
    app: Flask, sqlite_session: Session, status: AccountStatus
) -> None:
    persist(sqlite_session, make_account(status=status))
    subject = account_subject()

    with app.test_request_context("/openapi/v1/apps", headers=_current_catalog(app)):
        with pytest.raises(Unauthorized, match="account is not active"):
            _run(AccountPipeline(), subject, make_ctx(sqlite_session, subject), sqlite_session)


def test_every_registrable_subject_has_a_pipeline() -> None:
    assert set(_SUBJECT_CLASSES.values()) == set(_PIPELINES)


@pytest.mark.parametrize("handler_raises", [False, True])
@pytest.mark.parametrize("context_kind", ["orm", "workspace", "app", None])
def test_context_injection_and_admission_session_lifetime(
    app: Flask,
    sqlite_session: Session,
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    handler_raises: bool,
    context_kind: AdmissionContext | None,
) -> None:
    persist(sqlite_session, make_app(), make_tenant(), make_account(), make_membership())
    monkeypatch.setattr(MOUNT, lambda _user: None)
    subject = account_subject()
    connections: set[object] = set()
    checkouts: list[object] = []

    def checkout(connection: object, *_args: object) -> None:
        connections.add(connection)
        checkouts.append(connection)

    def checkin(connection: object, *_args: object) -> None:
        connections.discard(connection)

    def call(**kwargs: object) -> str:
        ctx = kwargs.get("ctx")
        if context_kind == "orm":
            assert isinstance(ctx, Context)
            assert ctx.app.id == APP_ID
        elif context_kind == "workspace":
            assert isinstance(ctx, RequestContext)
            assert (ctx.account_id, ctx.active_workspace_id) == (ACCOUNT_ID, TENANT_ID)
            assert (ctx.request_id, ctx.trace_id) == ("admission-request", "admission-trace")
        elif context_kind == "app":
            assert isinstance(ctx, AppRequestContext)
            assert (ctx.app_id, ctx.tenant_id) == (APP_ID, TENANT_ID)
        else:
            assert kwargs == {}
        assert checkouts
        assert bool(connections) is (context_kind == "orm")
        assert sqlite_session.in_transaction() is (context_kind == "orm")
        assert _published_auth() == subject.auth
        if handler_raises:
            raise RuntimeError("import failed")
        return "imported"

    event.listen(sqlite_engine, "checkout", checkout)
    event.listen(sqlite_engine, "checkin", checkin)

    def run() -> str:
        ctx = make_ctx(sqlite_session, subject, app_id=APP_ID)
        ctx.request_id = "admission-request"
        ctx.trace_id = "admission-trace"
        return AccountPipeline().run(
            subject=subject,
            auth=subject.auth,
            spec=EndpointSpec(
                context=context_kind,
                requirements=(CheckAppApiEnabled(), CheckWorkspaceMember()),
                catalog=CatalogMeta(op="test.context_injection", kind=Kind.OBJECT, summary="test"),
            ),
            ctx=ctx,
            session=sqlite_session,
            call=call,
        )

    try:
        with app.test_request_context(headers=_current_catalog(app)):
            if handler_raises:
                with pytest.raises(RuntimeError, match="import failed"):
                    run()
            else:
                assert run() == "imported"
        sqlite_session.close()
        assert not connections
        assert _published_auth() is None
    finally:
        event.remove(sqlite_engine, "checkout", checkout)
        event.remove(sqlite_engine, "checkin", checkin)


def test_every_pipeline_checks_the_catalog_before_anything_else() -> None:
    """Fixed first and in the first band, so nothing a route declares below
    `Rank.FIRST` - and nothing that mints a row - runs on a stale catalog.
    """
    assert all(isinstance(pipeline.fixed[0], _RequiresCurrentCatalog) for pipeline in _PIPELINES.values())
    assert _RequiresCurrentCatalog.rank is Rank.FIRST


@pytest.mark.parametrize("sent", ["not-the-current-catalog", ""], ids=["stale", "empty"])
def test_a_request_built_from_another_catalog_is_refused(
    app: Flask,
    sqlite_session: Session,
    sent: str,
) -> None:
    subject = account_subject()

    with app.test_request_context("/openapi/v1/account", headers={CATALOG_HEADER: sent}):
        with pytest.raises(CatalogStale):
            _RequiresCurrentCatalog().run(subject, make_ctx(sqlite_session, subject), sqlite_session)


def test_a_request_that_names_no_catalog_passes(app: Flask, sqlite_session: Session) -> None:
    subject = account_subject()

    with app.test_request_context("/openapi/v1/account"):
        _RequiresCurrentCatalog().run(subject, make_ctx(sqlite_session, subject), sqlite_session)


def test_a_request_built_from_the_current_catalog_passes(app: Flask, sqlite_session: Session) -> None:
    subject = account_subject()

    with app.test_request_context("/openapi/v1/account", headers=_current_catalog(app)):
        _RequiresCurrentCatalog().run(subject, make_ctx(sqlite_session, subject), sqlite_session)


@pytest.mark.parametrize("policy", [None, *PersonalAccessTokenPolicy])
def test_personal_access_check_skips_oauth_without_loading_resources(
    sqlite_session: Session, policy: PersonalAccessTokenPolicy | None
) -> None:
    subject = account_subject()
    ctx = Context(subject, sqlite_session, {}, pat_policy=policy, grant_scopes=frozenset())

    # No Flask request, account, or resource is needed for a non-PAT credential.
    CheckPersonalAccess().run(subject, ctx, sqlite_session)

    assert ctx.personal_workspace_ids is UNRESTRICTED
    assert ctx.personal_app_ids is UNRESTRICTED


def test_account_pipeline_denies_pat_without_policy_before_loading_resources(
    app: Flask, sqlite_session: Session
) -> None:
    subject = AccountSubject(make_auth(TokenType.PERSONAL_ACCESS))
    ctx = make_ctx(sqlite_session, subject)
    with app.test_request_context("/openapi/v1/account", headers=_current_catalog(app)):
        with pytest.raises(Forbidden, match="personal_access_token_not_supported"):
            _run(AccountPipeline(), subject, ctx, sqlite_session, call=never_reached)

    assert _published_auth() is None


def test_account_pipeline_rejects_disabled_workspace_member_for_pat_with_403(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from models.account import TenantAccountJoin

    disabled_join = TenantAccountJoin(
        tenant_id=TENANT_ID,
        account_id=ACCOUNT_ID,
        current=True,
        role=TenantAccountRole.EDITOR,
        status=TenantAccountJoinStatus.DISABLED,
    )
    persist(sqlite_session, make_app(), make_tenant(), make_account(), disabled_join)
    monkeypatch.setattr(MOUNT, never_reached)
    subject = AccountSubject(make_auth(TokenType.PERSONAL_ACCESS))
    ctx = Context(
        subject,
        sqlite_session,
        {"app_id": APP_ID},
        pat_policy=PersonalAccessTokenPolicy.RESOURCE_CALLS,
        grant_scopes=frozenset(),
    )

    with app.test_request_context(f"/openapi/v1/apps/{APP_ID}", headers=_current_catalog(app)):
        with pytest.raises(WorkspaceMemberDisabled) as caught:
            _run(
                AccountPipeline(),
                subject,
                ctx,
                sqlite_session,
                requirements=(CheckWorkspaceMember(),),
                call=never_reached,
            )

    assert caught.value.code == 403
    assert caught.value.error_code == OpenApiErrorCode.WORKSPACE_MEMBER_DISABLED
    assert _published_auth() is None


def test_account_app_guards_reject_disabled_member_before_service_api_disabled(
    app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """App-scoped account routes reject a disabled seat with 403 workspace_member_disabled
    even when the target app's Service API switch is turned off."""
    from constants.oauth_bearer import Scope
    from controllers.common.rbac import RBACPermission
    from controllers.openapi.auth.requirements import account_app_guards
    from models.account import TenantAccountJoin

    disabled_join = TenantAccountJoin(
        tenant_id=TENANT_ID,
        account_id=ACCOUNT_ID,
        current=True,
        role=TenantAccountRole.EDITOR,
        status=TenantAccountJoinStatus.DISABLED,
    )
    persist(sqlite_session, make_app(enable_api=False), make_tenant(), make_account(), disabled_join)
    monkeypatch.setattr(MOUNT, never_reached)
    subject = account_subject()
    ctx = make_ctx(sqlite_session, subject, app_id=APP_ID)
    guards = account_app_guards(RBACPermission.APP_VIEW_LAYOUT, scope=Scope.APPS_READ, roles=None)

    with app.test_request_context(f"/openapi/v1/apps/{APP_ID}", headers=_current_catalog(app)):
        with pytest.raises(WorkspaceMemberDisabled) as caught:
            _run(AccountPipeline(), subject, ctx, sqlite_session, requirements=guards, call=never_reached)

    assert caught.value.code == 403
    assert caught.value.error_code == OpenApiErrorCode.WORKSPACE_MEMBER_DISABLED
    assert _published_auth() is None
