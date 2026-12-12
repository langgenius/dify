from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from flask import Flask
from pydantic import ValidationError
from sqlalchemy.orm import Session
from werkzeug.datastructures import FileStorage

from controllers.openapi import plugins as module
from controllers.openapi._contract import op_of
from controllers.openapi._errors import (
    MarketplaceDisabled,
    MarketplaceUnavailable,
    PluginInstallForbidden,
    PluginPackageTooLarge,
)
from controllers.openapi._models import PluginInstallPayload, PluginTaskStartResponse
from controllers.openapi._multipart import body_from_request
from controllers.openapi._upload import file_fields
from controllers.openapi.auth.context import Context
from controllers.openapi.plugins import PluginInstallApi, PluginTaskApi, _plugin_errors
from services.errors.plugin import PluginInstallationForbiddenError
from tests.helpers.unit.controllers.openapi.auth._world import account_subject, make_tenant

_IDENTIFIER = "acme/air_gapped:0.0.1@" + "a" * 64
_PACKAGE = b"difypkg-bytes"


def test_marketplace_network_failure_is_marketplace_unavailable() -> None:
    with pytest.raises(MarketplaceUnavailable):
        with _plugin_errors():
            raise httpx.ConnectError("marketplace unreachable")


def _context(session: Session) -> Context:
    context = Context(account_subject(), session, {})
    context._workspace = make_tenant(tenant_id="tenant-1")
    return context


def _install(app: Flask, session: Session, **request: object) -> PluginTaskStartResponse:
    with app.test_request_context("/openapi/v1/workspaces/tenant-1/plugins:install", method="POST", **request):
        body = PluginInstallPayload.model_validate(body_from_request(file_fields=file_fields(PluginInstallPayload)))
        handler = vars(PluginInstallApi.post)["__handler__"]
        return handler(PluginInstallApi(), _context(session), workspace_id="tenant-1", body=body)


def _package_upload() -> dict[str, object]:
    return {
        "data": {"package": (BytesIO(_PACKAGE), "air_gapped.difypkg", "application/octet-stream")},
        "content_type": "multipart/form-data",
    }


def _plugin_service(monkeypatch: pytest.MonkeyPatch) -> Mock:
    service = Mock()
    service.upload_pkg.return_value = SimpleNamespace(unique_identifier=_IDENTIFIER)
    service.install_from_local_pkg.return_value = SimpleNamespace(task_id="task-1", all_installed=False)
    monkeypatch.setattr(module, "PluginService", service)
    return service


def test_install_package_uploads_and_installs_without_marketplace(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    service = _plugin_service(monkeypatch)
    monkeypatch.setattr(module.dify_config, "MARKETPLACE_ENABLED", False)

    result = _install(app, sqlite_session, **_package_upload())

    service.upload_pkg.assert_called_once_with("tenant-1", _PACKAGE)
    service.install_from_local_pkg.assert_called_once_with("tenant-1", [_IDENTIFIER])
    service.install_from_marketplace_pkg.assert_not_called()
    assert result.task_id == "task-1"
    assert result.all_installed is False
    [hint] = result.hints
    assert hint.op == op_of(PluginTaskApi.get)
    assert hint.input == {"workspace_id": "tenant-1", "task_id": "task-1"}


def test_install_package_over_size_limit_is_refused_before_upload(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    service = _plugin_service(monkeypatch)
    monkeypatch.setattr(module.dify_config, "PLUGIN_MAX_PACKAGE_SIZE", len(_PACKAGE) - 1)

    with pytest.raises(PluginPackageTooLarge) as raised:
        _install(app, sqlite_session, **_package_upload())

    assert raised.value.code == 413
    service.upload_pkg.assert_not_called()
    service.install_from_local_pkg.assert_not_called()


def test_install_package_follows_the_install_permission_setting(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    service = _plugin_service(monkeypatch)
    service.upload_pkg.side_effect = PluginInstallationForbiddenError(
        "Plugin installation is restricted to marketplace only"
    )

    with pytest.raises(PluginInstallForbidden):
        _install(app, sqlite_session, **_package_upload())

    service.install_from_local_pkg.assert_not_called()


def test_install_identifiers_still_needs_the_marketplace(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    service = _plugin_service(monkeypatch)
    monkeypatch.setattr(module.dify_config, "MARKETPLACE_ENABLED", False)

    with pytest.raises(MarketplaceDisabled):
        _install(app, sqlite_session, json={"identifiers": [_IDENTIFIER]})

    service.install_from_marketplace_pkg.assert_not_called()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"identifiers": [_IDENTIFIER], "package": FileStorage(BytesIO(_PACKAGE), "air_gapped.difypkg")},
    ],
)
def test_install_takes_identifiers_or_a_package(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="exactly one of identifiers or package"):
        PluginInstallPayload.model_validate(body)
