"""Admission regression tests for workspace role and RBAC checks on Console endpoints."""

from collections.abc import Callable, Sequence
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from werkzeug.exceptions import Forbidden

from controllers.common.rbac import PlainApp, RBACCheck, Workspace
from controllers.common.rbac.checks import RBAC_CHECKS_ATTR
from controllers.console import flask_admission, wraps
from controllers.console.agent.composer import (
    SnippetAgentComposerApi,
    SnippetAgentComposerCandidatesApi,
    SnippetAgentComposerImpactApi,
    SnippetAgentComposerValidateApi,
    WorkflowAgentComposerApi,
    WorkflowAgentComposerCandidatesApi,
    WorkflowAgentComposerImpactApi,
    WorkflowAgentComposerValidateApi,
)
from controllers.console.datasets.website import WebsiteCrawlApi, WebsiteCrawlStatusApi
from controllers.console.extension import APIBasedExtensionAPI, APIBasedExtensionDetailAPI
from controllers.console.workspace.workspace import (
    CustomConfigWorkspaceApi,
    WebappLogoWorkspaceApi,
    WorkspaceInfoApi,
)
from core.rbac import RBACPermission
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from libs.login import AccountWithTenant
from models.account import AccountStatus

_ADMIN_ONLY_DENIED_ROLES = (
    TenantAccountRole.NORMAL,
    TenantAccountRole.EDITOR,
    TenantAccountRole.DATASET_OPERATOR,
)
_EDITOR_ONLY_DENIED_ROLES = (
    TenantAccountRole.NORMAL,
    TenantAccountRole.DATASET_OPERATOR,
)
_DATASET_EDIT_DENIED_ROLES = (TenantAccountRole.NORMAL,)


def _find_declared_rbac_checks(view: Callable[..., object]) -> tuple[RBACCheck, ...]:
    """Walk the decorator chain and return the RBAC checks declared on the view."""
    current: object = view
    while current is not None:
        checks = getattr(current, RBAC_CHECKS_ATTR, None)
        if checks is not None:
            return tuple(checks)
        current = getattr(current, "__wrapped__", None)
    return ()


def _stub_account(role: TenantAccountRole) -> SimpleNamespace:
    return SimpleNamespace(
        id="account-1",
        status=AccountStatus.ACTIVE,
        role=role,
        is_authenticated=True,
    )


def _configure_admission_env(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    *,
    role: TenantAccountRole,
    rbac_enabled: bool,
) -> None:
    account = _stub_account(role)
    identity = AccountWithTenant(account, "tenant-1")  # type: ignore[arg-type]
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        INIT_PASSWORD="",
        LOGIN_DISABLED=True,
        RBAC_ENABLED=rbac_enabled,
    )
    monkeypatch.setattr(wraps, "_is_setup_completed", lambda: True)
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: identity)
    monkeypatch.setattr("libs.login.current_user", account)
    monkeypatch.setattr("libs.login.check_csrf_token", lambda *_, **__: None)


_ENDPOINT_CASES: list[
    tuple[
        str,
        Callable[[], object],
        tuple[TenantAccountRole, ...],
        tuple[RBACCheck, ...],
    ]
] = [
    # API-Based Extensions (OWNER / ADMIN)
    (
        "APIBasedExtensionAPI.get",
        lambda: APIBasedExtensionAPI().get(),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionAPI.post",
        lambda: APIBasedExtensionAPI().post(),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionDetailAPI.get",
        lambda: APIBasedExtensionDetailAPI().get(id=uuid4()),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionDetailAPI.post",
        lambda: APIBasedExtensionDetailAPI().post(id=uuid4()),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionDetailAPI.delete",
        lambda: APIBasedExtensionDetailAPI().delete(id=uuid4()),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    # Workspace Customization & Info (OWNER / ADMIN)
    (
        "CustomConfigWorkspaceApi.post",
        lambda: CustomConfigWorkspaceApi().post(),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.CUSTOMIZATION_MANAGE, Workspace()),),
    ),
    (
        "WebappLogoWorkspaceApi.post",
        lambda: WebappLogoWorkspaceApi().post(),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.CUSTOMIZATION_MANAGE, Workspace()),),
    ),
    (
        "WorkspaceInfoApi.post",
        lambda: WorkspaceInfoApi().post(),
        _ADMIN_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.CUSTOMIZATION_MANAGE, Workspace()),),
    ),
    # Website Crawl (OWNER / ADMIN / EDITOR / DATASET_OPERATOR)
    (
        "WebsiteCrawlApi.post",
        lambda: WebsiteCrawlApi().post(),
        _DATASET_EDIT_DENIED_ROLES,
        (RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
    ),
    (
        "WebsiteCrawlStatusApi.get",
        lambda: WebsiteCrawlStatusApi().get(job_id="job-1"),
        _DATASET_EDIT_DENIED_ROLES,
        (RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
    ),
    # Workflow Agent Composer (OWNER / ADMIN / EDITOR)
    (
        "WorkflowAgentComposerApi.get",
        lambda: WorkflowAgentComposerApi().get(app_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    (
        "WorkflowAgentComposerValidateApi.post",
        lambda: WorkflowAgentComposerValidateApi().post(app_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    (
        "WorkflowAgentComposerCandidatesApi.get",
        lambda: WorkflowAgentComposerCandidatesApi().get(app_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    (
        "WorkflowAgentComposerImpactApi.post",
        lambda: WorkflowAgentComposerImpactApi().post(app_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    # Snippet Agent Composer (OWNER / ADMIN / EDITOR)
    (
        "SnippetAgentComposerApi.get",
        lambda: SnippetAgentComposerApi().get(snippet_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
    (
        "SnippetAgentComposerValidateApi.post",
        lambda: SnippetAgentComposerValidateApi().post(snippet_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
    (
        "SnippetAgentComposerCandidatesApi.get",
        lambda: SnippetAgentComposerCandidatesApi().get(snippet_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
    (
        "SnippetAgentComposerImpactApi.post",
        lambda: SnippetAgentComposerImpactApi().post(snippet_id=uuid4(), node_id="node-1"),
        _EDITOR_ONLY_DENIED_ROLES,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
]

_DECLARED_VIEWS: list[tuple[str, Callable[..., object], tuple[RBACCheck, ...]]] = [
    (
        "APIBasedExtensionAPI.get",
        APIBasedExtensionAPI.get,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionAPI.post",
        APIBasedExtensionAPI.post,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionDetailAPI.get",
        APIBasedExtensionDetailAPI.get,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionDetailAPI.post",
        APIBasedExtensionDetailAPI.post,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "APIBasedExtensionDetailAPI.delete",
        APIBasedExtensionDetailAPI.delete,
        (RBACCheck(RBACPermission.API_EXTENSION_MANAGE, Workspace()),),
    ),
    (
        "CustomConfigWorkspaceApi.post",
        CustomConfigWorkspaceApi.post,
        (RBACCheck(RBACPermission.CUSTOMIZATION_MANAGE, Workspace()),),
    ),
    (
        "WebappLogoWorkspaceApi.post",
        WebappLogoWorkspaceApi.post,
        (RBACCheck(RBACPermission.CUSTOMIZATION_MANAGE, Workspace()),),
    ),
    (
        "WorkspaceInfoApi.post",
        WorkspaceInfoApi.post,
        (RBACCheck(RBACPermission.CUSTOMIZATION_MANAGE, Workspace()),),
    ),
    (
        "WebsiteCrawlApi.post",
        WebsiteCrawlApi.post,
        (RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
    ),
    (
        "WebsiteCrawlStatusApi.get",
        WebsiteCrawlStatusApi.get,
        (RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
    ),
    (
        "WorkflowAgentComposerApi.get",
        WorkflowAgentComposerApi.get,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    (
        "WorkflowAgentComposerValidateApi.post",
        WorkflowAgentComposerValidateApi.post,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    (
        "WorkflowAgentComposerCandidatesApi.get",
        WorkflowAgentComposerCandidatesApi.get,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    (
        "WorkflowAgentComposerImpactApi.post",
        WorkflowAgentComposerImpactApi.post,
        (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    ),
    (
        "SnippetAgentComposerApi.get",
        SnippetAgentComposerApi.get,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
    (
        "SnippetAgentComposerValidateApi.post",
        SnippetAgentComposerValidateApi.post,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
    (
        "SnippetAgentComposerCandidatesApi.get",
        SnippetAgentComposerCandidatesApi.get,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
    (
        "SnippetAgentComposerImpactApi.post",
        SnippetAgentComposerImpactApi.post,
        (RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()),),
    ),
]


def _check_signatures(checks: Sequence[RBACCheck]) -> tuple[tuple[RBACPermission, type[object]], ...]:
    """Normalize RBACCheck objects to comparable (scene, locator_type) pairs."""
    return tuple((check.scene, type(check.locator)) for check in checks)


@pytest.mark.parametrize(
    ("endpoint_name", "view", "expected_checks"), _DECLARED_VIEWS, ids=[c[0] for c in _DECLARED_VIEWS]
)
def test_console_endpoints_declare_expected_rbac_checks(
    endpoint_name: str,
    view: Callable[..., object],
    expected_checks: tuple[RBACCheck, ...],
) -> None:
    """Every protected Console endpoint must expose its RBAC checks for enforcement and auditing."""
    assert _check_signatures(_find_declared_rbac_checks(view)) == _check_signatures(expected_checks), endpoint_name


@pytest.mark.parametrize(
    ("_endpoint_name", "invoke", "denied_roles", "_expected_checks"),
    _ENDPOINT_CASES,
    ids=[c[0] for c in _ENDPOINT_CASES],
)
def test_console_endpoints_reject_disallowed_workspace_roles(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    _endpoint_name: str,
    invoke: Callable[[], object],
    denied_roles: Sequence[TenantAccountRole],
    _expected_checks: tuple[RBACCheck, ...],
) -> None:
    """When RBAC is disabled, legacy workspace roles outside allowed_roles must receive 403 Forbidden."""
    for role in denied_roles:
        _configure_admission_env(monkeypatch, config_overrides, role=role, rbac_enabled=False)
        with app.test_request_context("/"), pytest.raises(Forbidden, match=".*"):
            invoke()


@pytest.mark.parametrize(
    ("_endpoint_name", "invoke", "_denied_roles", "expected_checks"),
    _ENDPOINT_CASES,
    ids=[c[0] for c in _ENDPOINT_CASES],
)
def test_console_endpoints_enforce_rbac_checks_when_rbac_enabled(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    _endpoint_name: str,
    invoke: Callable[[], object],
    _denied_roles: Sequence[TenantAccountRole],
    expected_checks: tuple[RBACCheck, ...],
) -> None:
    """When RBAC is enabled, admission must delegate to enforce_rbac_checks with the declared checks."""
    _configure_admission_env(monkeypatch, config_overrides, role=TenantAccountRole.NORMAL, rbac_enabled=True)
    enforce_mock = MagicMock(side_effect=Forbidden("RBAC denied"))
    monkeypatch.setattr(flask_admission, "enforce_rbac_checks", enforce_mock)

    with app.test_request_context("/"), pytest.raises(Forbidden, match="RBAC denied"):
        invoke()

    enforce_mock.assert_called_once()
    call_kwargs = enforce_mock.call_args.kwargs
    assert call_kwargs["tenant_id"] == "tenant-1"
    assert call_kwargs["account_id"] == "account-1"
    assert _check_signatures(call_kwargs["checks"]) == _check_signatures(expected_checks)
