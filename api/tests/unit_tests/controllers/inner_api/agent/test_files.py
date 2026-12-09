import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast
from unittest.mock import patch
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden

from controllers.inner_api.agent.files import (
    AgentFileDownloadRequestApi,
    AgentFileRequestHttpError,
    AgentFileUploadRequestApi,
    AgentFileUploadRequestPayload,
)
from core.workflow.file_reference import build_file_reference
from models.account import Account, Tenant
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind
from services.agent_calls.files import CallFile, CallFileError, FileAuthority, RunFileOwner
from services.file_request_service import DownloadFileRequestResult
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_tenant

MODULE = "controllers.inner_api.agent.files"


def _tenant() -> Tenant:
    return make_tenant(name="Test Workspace")


def _raw[R](method: Callable[..., R]) -> Callable[..., R]:
    return cast(Callable[..., R], inspect.unwrap(method))


def test_upload_request_returns_origin_free_uri(app: Flask, unbound_session: Session) -> None:
    payload = {
        "tenant_id": "tenant-1",
        "user_id": "execution-user-1",
        "filename": "report.pdf",
        "mimetype": "application/pdf",
        "conversation_id": "conversation-1",
        "max_size": 64 * 1024 * 1024,
    }
    tenant = _tenant()
    user = Account(name="Canonical user", email="canonical@example.com")
    user.id = "canonical-end-user-1"
    session = unbound_session
    with app.test_request_context("/", method="POST", json=payload):
        with (
            patch(f"{MODULE}.application_services") as service_provider,
            patch(f"{MODULE}.get_user", return_value=user),
            patch(f"{MODULE}.get_signed_file_uri_for_plugin", return_value="/files/upload/for-plugin?sign=1") as sign,
        ):
            tenant_service = service_provider.return_value.workspaces.management
            service_provider.return_value.workspaces.members = tenant_service
            tenant_service.get.return_value = tenant
            response = _raw(AgentFileUploadRequestApi.post)(AgentFileUploadRequestApi(), session)

    assert response == {"upload_uri": "/files/upload/for-plugin?sign=1"}
    tenant_service.get.assert_called_once_with("tenant-1")
    sign.assert_called_once_with(
        filename="report.pdf",
        mimetype="application/pdf",
        tenant_id="tenant-1",
        user_id="canonical-end-user-1",
        conversation_id="conversation-1",
        user_from=None,
        max_size=64 * 1024 * 1024,
    )


def test_upload_request_payload_requires_non_negative_max_size() -> None:
    """Given an upload payload, require max_size and accept zero as the lower boundary."""
    payload = {
        "tenant_id": "tenant-1",
        "user_id": "user-1",
        "filename": "report.pdf",
        "mimetype": "application/pdf",
    }

    with pytest.raises(ValueError, match="1 validation error for AgentFileUploadRequestPayload\\\nmax_size"):
        AgentFileUploadRequestPayload.model_validate(payload)

    assert AgentFileUploadRequestPayload.model_validate({**payload, "max_size": 0}).max_size == 0


def test_download_request_returns_origin_free_uri_for_sandbox(app: Flask, unbound_session: Session) -> None:
    reference = build_file_reference(record_id="tool-file-1")
    payload = {
        "tenant_id": "tenant-1",
        "user_id": "user-1",
        "user_from": "account",
        "invoke_from": "debugger",
        "file": {"transfer_method": "tool_file", "reference": reference},
        "for_frontend": False,
    }
    session = unbound_session
    with app.test_request_context("/", method="POST", json=payload):
        with (
            patch(f"{MODULE}.application_services") as service_provider,
            patch(f"{MODULE}.FileRequestService") as service,
        ):
            tenant_service = service_provider.return_value.workspaces.management
            service_provider.return_value.workspaces.members = tenant_service
            tenant_service.get.return_value = _tenant()
            service.return_value.request_download.return_value = DownloadFileRequestResult(
                filename="report.pdf",
                mime_type="application/pdf",
                size=123,
                download_uri="/files/tools/tool-file-1.pdf?sign=1",
            )
            response = _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi(), session)

    assert response == {
        "filename": "report.pdf",
        "mime_type": "application/pdf",
        "size": 123,
        "download_uri": "/files/tools/tool-file-1.pdf?sign=1",
    }
    service.return_value.request_download.assert_called_once_with(
        tenant_id="tenant-1",
        user_id="user-1",
        user_from="account",
        invoke_from="debugger",
        file_mapping={"transfer_method": "tool_file", "reference": reference},
    )


def test_download_request_binds_frontend_url(
    app: Flask, monkeypatch: pytest.MonkeyPatch, unbound_session: Session
) -> None:
    reference = build_file_reference(record_id="tool-file-1")
    payload = {
        "tenant_id": "tenant-1",
        "user_id": "user-1",
        "user_from": "account",
        "invoke_from": "debugger",
        "file": {"transfer_method": "tool_file", "reference": reference},
        "for_frontend": True,
    }
    apply_config_overrides(monkeypatch, FILES_URL="https://files.example.com")
    session = unbound_session
    with app.test_request_context("/", method="POST", json=payload):
        with (
            patch(f"{MODULE}.application_services") as service_provider,
            patch(f"{MODULE}.FileRequestService") as service,
        ):
            tenant_service = service_provider.return_value.workspaces.management
            service_provider.return_value.workspaces.members = tenant_service
            tenant_service.get.return_value = _tenant()
            service.return_value.request_download.return_value = DownloadFileRequestResult(
                filename="report.pdf",
                mime_type="application/pdf",
                size=123,
                download_uri="/files/tools/tool-file-1.pdf?sign=1",
            )
            response = _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi(), session)

    assert response["download_uri"] == "https://files.example.com/files/tools/tool-file-1.pdf?sign=1"


class _FakeCallFiles:
    def __init__(self, *, owner: RunFileOwner, allow_media: bool = True, fail_error: str | None = None) -> None:
        self._owner = owner
        self._allow_media = allow_media
        self._fail_error = fail_error
        self.calls: list[tuple[object, ...]] = []

    def open(self, authority: FileAuthority) -> RunFileOwner:
        self.calls.append(("open", authority.run_id))
        if self._fail_error is not None:
            raise CallFileError(self._fail_error)
        return self._owner

    def upload_uri(self, owner: RunFileOwner, name: str, mime_type: str, max_size: int) -> str:
        self.calls.append(("upload_uri", owner.run_id, name, mime_type, max_size))
        return f"/files/agent-call/upload?ticket={owner.run_id}"

    def uses_scoped_download(self, owner: RunFileOwner, reference: str, *, local_file: bool) -> bool:
        self.calls.append(("uses_scoped_download", owner.run_id, reference, local_file))
        return True

    def download_uri(self, owner: RunFileOwner, reference: str, *, local_file: bool) -> tuple[CallFile, str]:
        self.calls.append(("download_uri", owner.run_id, reference, local_file))
        return (
            CallFile(id="file-1", reference=reference, name="granted.png", mime_type="image/png", size=12),
            "/files/agent-call/download?ticket=signed",
        )

    def can_use_model_media(self, owner: RunFileOwner, reference: str, *, local_file: bool) -> bool:
        self.calls.append(("can_use_model_media", owner.run_id, reference, local_file))
        return self._allow_media


@dataclass(frozen=True)
class _FakeServices:
    agent_call_files: _FakeCallFiles


def _owner(*, child_call_id: str | None = None) -> RunFileOwner:
    return RunFileOwner(
        scope=ParentScope(
            tenant_id=str(uuid4()),
            app_id=str(uuid4()),
            root_run_id=str(uuid4()),
            parent_run_id=str(uuid4()),
            parent_agent_id=str(uuid4()),
            principal_kind=PrincipalKind.ACCOUNT,
            principal_id=str(uuid4()),
            surface=ParentSurface.AGENT_APP,
            conversation_id=str(uuid4()),
        ),
        run_id=str(uuid4()),
        child_call_id=child_call_id,
    )


def test_agent_call_authority_upload_and_download_paths(
    app: Flask, monkeypatch: pytest.MonkeyPatch, unbound_session: Session
) -> None:
    apply_config_overrides(monkeypatch, FILES_URL="https://files.example.com")
    reference = build_file_reference(record_id=str(uuid4()))
    parent_owner = _owner()
    child_owner = _owner(child_call_id=str(uuid4()))
    authority = {"run_id": parent_owner.run_id, "capability": f"{parent_owner.scope.parent_run_id}.sig"}

    # Invalid upload & download payloads -> 400 AgentFileRequestHttpError
    with app.test_request_context("/", method="POST", json={"bad": True}):
        with pytest.raises(AgentFileRequestHttpError) as exc_up:
            _raw(AgentFileUploadRequestApi.post)(AgentFileUploadRequestApi(), unbound_session)
        assert exc_up.value.code == 400
        with pytest.raises(AgentFileRequestHttpError) as exc_dl:
            _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi(), unbound_session)
        assert exc_dl.value.code == 400

    # Scoped upload succeeds with agent_call_authority and maps CallFileError to HTTP 403
    monkeypatch.setattr(f"{MODULE}.application_services", lambda: _FakeServices(_FakeCallFiles(owner=parent_owner)))
    upload_payload = {
        "tenant_id": parent_owner.scope.tenant_id,
        "user_id": parent_owner.scope.principal_id,
        "filename": "out.txt",
        "mimetype": "text/plain",
        "max_size": 1024,
        "agent_call_authority": authority,
    }
    with app.test_request_context("/", method="POST", json=upload_payload):
        res = _raw(AgentFileUploadRequestApi.post)(AgentFileUploadRequestApi(), unbound_session)
    assert res == {"upload_uri": f"/files/agent-call/upload?ticket={parent_owner.run_id}"}

    monkeypatch.setattr(
        f"{MODULE}.application_services",
        lambda: _FakeServices(_FakeCallFiles(owner=parent_owner, fail_error="permission_denied")),
    )
    with app.test_request_context("/", method="POST", json=upload_payload):
        with pytest.raises(Forbidden):
            _raw(AgentFileUploadRequestApi.post)(AgentFileUploadRequestApi(), unbound_session)

    # Scoped parent local_file and datasource_file return allow_model_media=True with bound frontend URL
    monkeypatch.setattr(
        f"{MODULE}.application_services",
        lambda: _FakeServices(_FakeCallFiles(owner=parent_owner, allow_media=True)),
    )
    for method in ("local_file", "datasource_file"):
        dl_payload = {
            "tenant_id": parent_owner.scope.tenant_id,
            "user_id": parent_owner.scope.principal_id,
            "user_from": "account",
            "invoke_from": "debugger",
            "file": {"transfer_method": method, "reference": reference},
            "for_frontend": True,
            "agent_call_authority": authority,
        }
        with app.test_request_context("/", method="POST", json=dl_payload):
            dl_res = _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi(), unbound_session)
        assert dl_res["allow_model_media"] is True
        assert dl_res["download_uri"] == "https://files.example.com/files/agent-call/download?ticket=signed"

    # Child authority is blocked on datasource_file and remote_url (P0-1)
    monkeypatch.setattr(
        f"{MODULE}.application_services",
        lambda: _FakeServices(_FakeCallFiles(owner=child_owner, allow_media=False)),
    )
    child_authority = {
        "run_id": child_owner.run_id,
        "call_id": child_owner.child_call_id,
        "dispatch_token": str(uuid4()),
    }
    for file_mapping in (
        {"transfer_method": "datasource_file", "reference": reference},
        {"transfer_method": "remote_url", "url": "https://example.com/secret.pdf"},
    ):
        with app.test_request_context(
            "/",
            method="POST",
            json={
                "tenant_id": child_owner.scope.tenant_id,
                "user_id": child_owner.scope.principal_id,
                "user_from": "account",
                "invoke_from": "debugger",
                "file": file_mapping,
                "agent_call_authority": child_authority,
            },
        ):
            with pytest.raises(Forbidden):
                _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi(), unbound_session)
