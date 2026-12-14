"""Exercise authenticated Agent file requests with real persistence and signing."""

import inspect
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http import HTTPStatus
from typing import cast
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from redis import Redis
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from controllers.console.wraps import _is_setup_completed
from controllers.inner_api import bp
from controllers.inner_api.agent.errors import InvalidAgentRequestError
from controllers.inner_api.agent.files import (
    AgentFileDownloadRequestApi,
    AgentFileUploadRequestApi,
    AgentFileUploadRequestPayload,
)
from core.app.workflow.file_runtime import create_dify_workflow_file_runtime
from core.tools.signature import (
    verify_plugin_file_signature,
    verify_tool_file_signature,
)
from core.workflow.file_reference import build_file_reference
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from enums.creator import CreatorUserRole
from extensions.ext_application_services import build_application_services
from extensions.ext_database import db
from extensions.ext_redis import RedisClientWrapper
from models import DifySetup, TenantAccountJoin
from models.enums import DEFAULT_END_USER_SESSION_ID, EndUserType
from models.model import EndUser
from models.tools import ToolFile
from repositories.plugin_end_user_repository import PluginEndUserRepository
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind
from services.agent_calls.files import (
    CallFile,
    CallFileError,
    FileAuthority,
    RunFileOwner,
)
from services.plugin_file_upload_service import PluginUploadUserFrom
from tests.helpers.unit.config_override import (
    apply_config_overrides,
    config_overrides_context,
)
from tests.helpers.unit.model_factories import (
    make_account,
    make_end_user,
    make_tenant,
    make_upload_file,
)

_HEADERS = {"X-Inner-Api-Key": "agent-files-test"}
_FILES_URL = "https://files.example.com"
_FILENAME = "report.pdf"
_MIME_TYPE = "application/pdf"
_CONVERSATION_ID = "conversation-1"
_MAX_SIZE = 64 * 1024 * 1024
_UPLOAD_ROUTE = "/inner/api/agent/files/upload-request"
_DOWNLOAD_ROUTE = "/inner/api/agent/files/download-request"


@dataclass(frozen=True)
class _FileTargets:
    client: FlaskClient
    tenant_id: str
    account_id: str
    foreign_account_id: str
    end_user_id: str
    end_user_session: str
    foreign_end_user_id: str
    other_end_user_id: str
    tool_file_id: str
    foreign_tool_file_id: str
    upload_file_id: str

    def upload_payload(self, *, user_id: str, user_from: PluginUploadUserFrom) -> dict[str, object]:
        """Produce a valid upload request for the seeded tenant and specified identity."""
        payload: dict[str, object] = {
            "tenant_id": self.tenant_id,
            "user_id": user_id,
            "filename": _FILENAME,
            "mimetype": _MIME_TYPE,
            "conversation_id": _CONVERSATION_ID,
            "max_size": _MAX_SIZE,
        }
        if user_from is not None:
            payload["user_from"] = user_from
        return payload

    def download_payload(self, *, record_id: str, transfer_method: str) -> dict[str, object]:
        """Produce an account-scoped download request for a canonical file reference."""
        return {
            "tenant_id": self.tenant_id,
            "user_id": self.account_id,
            "user_from": "account",
            "invoke_from": "debugger",
            "file": {
                "transfer_method": transfer_method,
                "reference": build_file_reference(record_id=record_id),
            },
        }


@pytest.fixture
def targets(sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session]) -> Iterator[_FileTargets]:
    """Compose the real inner API and seed independent workspace and file owners."""
    tenant = make_tenant(tenant_id=None, name="Workspace")
    foreign_tenant = make_tenant(tenant_id=None, name="Foreign Workspace")
    account = make_account(account_id=None, email="member@example.com")
    foreign_account = make_account(account_id=None, email="foreign@example.com")
    end_user = make_end_user(
        end_user_id=str(uuid4()),
        tenant_id=tenant.id,
        session_id="execution-user",
        is_anonymous=False,
    )
    other_end_user = make_end_user(
        end_user_id=str(uuid4()),
        tenant_id=tenant.id,
        session_id="other-user",
        is_anonymous=False,
    )
    foreign_end_user = make_end_user(
        end_user_id=str(uuid4()),
        tenant_id=foreign_tenant.id,
        session_id=end_user.session_id,
        is_anonymous=False,
    )
    tool_file = ToolFile(
        user_id=account.id,
        tenant_id=tenant.id,
        conversation_id=None,
        file_key="files/report.pdf",
        mimetype=_MIME_TYPE,
        name=_FILENAME,
        size=123,
    )
    foreign_tool_file = ToolFile(
        user_id=foreign_account.id,
        tenant_id=foreign_tenant.id,
        conversation_id=None,
        file_key="files/foreign.pdf",
        mimetype=_MIME_TYPE,
        name=_FILENAME,
        size=123,
    )
    upload_file = make_upload_file(
        tenant_id=tenant.id,
        name=_FILENAME,
        size=456,
        extension="pdf",
        mime_type=_MIME_TYPE,
        created_by_role=CreatorUserRole.END_USER,
        created_by=end_user.id,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                DifySetup(version="test"),
                tenant,
                foreign_tenant,
                account,
                foreign_account,
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                ),
                TenantAccountJoin(
                    tenant_id=foreign_tenant.id,
                    account_id=foreign_account.id,
                    role=TenantAccountRole.OWNER,
                ),
                end_user,
                foreign_end_user,
                other_end_user,
                tool_file,
                foreign_tool_file,
                upload_file,
            ]
        )
    with (
        Redis() as connection,
        config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
            INIT_PASSWORD="",
            PLUGIN_DAEMON_KEY="enabled",
            INNER_API_KEY_FOR_PLUGIN=_HEADERS["X-Inner-Api-Key"],
            FILES_URL=_FILES_URL,
            INTERNAL_FILES_URL="http://internal-files.example.com",
            SECRET_KEY="agent-file-requests-test-secret",
            FILES_ACCESS_TIMEOUT=300,
        ),
    ):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            RESTX_ERROR_404_HELP=False,
            SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url),
        )
        db.init_app(app)
        redis = RedisClientWrapper()
        redis.initialize(connection)
        app.extensions["application_services"] = build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=redis,
        )
        app.register_blueprint(bp)
        _is_setup_completed.reset_success()
        try:
            yield _FileTargets(
                client=app.test_client(),
                tenant_id=tenant.id,
                account_id=account.id,
                foreign_account_id=foreign_account.id,
                end_user_id=end_user.id,
                end_user_session=end_user.session_id,
                foreign_end_user_id=foreign_end_user.id,
                other_end_user_id=other_end_user.id,
                tool_file_id=tool_file.id,
                foreign_tool_file_id=foreign_tool_file.id,
                upload_file_id=upload_file.id,
            )
        finally:
            _is_setup_completed.reset_success()


def _assert_upload_uri(uri: str, *, tenant_id: str, user_id: str, user_from: PluginUploadUserFrom) -> None:
    """Verify the origin-free URI and its signed, canonical upload claims."""
    parsed = urlsplit(uri)
    query = parse_qs(parsed.query)
    assert not parsed.scheme
    assert not parsed.netloc
    assert parsed.path == "/files/upload/for-plugin"
    assert query["tenant_id"] == [tenant_id]
    assert query["user_id"] == [user_id]
    assert query["conversation_id"] == [_CONVERSATION_ID]
    assert query["max_size"] == [str(_MAX_SIZE)]
    assert query.get("user_from") == ([user_from] if user_from is not None else None)
    assert verify_plugin_file_signature(
        filename=_FILENAME,
        mimetype=_MIME_TYPE,
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=_CONVERSATION_ID,
        user_from=user_from,
        max_size=_MAX_SIZE,
        timestamp=query["timestamp"][0],
        nonce=query["nonce"][0],
        sign=query["sign"][0],
    )


@pytest.mark.parametrize("identity", ["id", "session", "legacy"])
def test_upload_request_returns_origin_free_uri(targets: _FileTargets, identity: str) -> None:
    """Use the tenant's canonical end-user identity even for session and legacy requests."""
    user_id = targets.end_user_id if identity == "id" else targets.end_user_session
    user_from = None if identity == "legacy" else "end-user"
    response = targets.client.post(
        _UPLOAD_ROUTE,
        headers=_HEADERS,
        json=targets.upload_payload(user_id=user_id, user_from=user_from),
    )
    assert response.status_code == HTTPStatus.OK
    result = response.get_json()
    assert set(result) == {"upload_uri"}
    _assert_upload_uri(
        result["upload_uri"],
        tenant_id=targets.tenant_id,
        user_id=targets.end_user_id,
        user_from=user_from,
    )


def test_upload_request_signs_member_account(targets: _FileTargets) -> None:
    response = targets.client.post(
        _UPLOAD_ROUTE,
        headers=_HEADERS,
        json=targets.upload_payload(user_id=targets.account_id, user_from="account"),
    )
    assert response.status_code == HTTPStatus.OK
    _assert_upload_uri(
        response.get_json()["upload_uri"],
        tenant_id=targets.tenant_id,
        user_id=targets.account_id,
        user_from="account",
    )


def test_upload_request_rejects_account_outside_workspace(
    targets: _FileTargets,
) -> None:
    response = targets.client.post(
        _UPLOAD_ROUTE,
        headers=_HEADERS,
        json=targets.upload_payload(user_id=targets.foreign_account_id, user_from="account"),
    )
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.get_json()["code"] == "user_not_found"
    assert response.get_json()["message"] == "account not found"


@pytest.mark.parametrize("identity", ["new", "foreign-id", "anonymous"])
def test_upload_request_creates_and_reuses_tenant_end_user(
    targets: _FileTargets, sqlite_session_factory: sessionmaker[Session], identity: str
) -> None:
    """Create missing tenant-scoped users once without resolving another tenant's identity."""
    user_id = {
        "new": "new-execution-user",
        "foreign-id": targets.foreign_end_user_id,
        "anonymous": "",
    }[identity]
    payload = targets.upload_payload(user_id=user_id, user_from="end-user")
    response = targets.client.post(_UPLOAD_ROUTE, headers=_HEADERS, json=payload)
    assert response.status_code == HTTPStatus.OK
    session_id = user_id or DEFAULT_END_USER_SESSION_ID
    with sqlite_session_factory() as session:
        created = session.scalars(
            select(EndUser).where(EndUser.tenant_id == targets.tenant_id, EndUser.session_id == session_id)
        ).one()
        canonical_user_id = created.id
        assert created.type == EndUserType.SERVICE_API
        assert created._is_anonymous == (identity == "anonymous")
    assert canonical_user_id != targets.foreign_end_user_id
    _assert_upload_uri(
        response.get_json()["upload_uri"],
        tenant_id=targets.tenant_id,
        user_id=canonical_user_id,
        user_from="end-user",
    )
    repeated = targets.client.post(_UPLOAD_ROUTE, headers=_HEADERS, json=payload)
    assert repeated.status_code == HTTPStatus.OK
    _assert_upload_uri(
        repeated.get_json()["upload_uri"],
        tenant_id=targets.tenant_id,
        user_id=canonical_user_id,
        user_from="end-user",
    )
    with sqlite_session_factory() as session:
        assert session.scalars(
            select(EndUser.id).where(EndUser.tenant_id == targets.tenant_id, EndUser.session_id == session_id)
        ).all() == [canonical_user_id]


def test_upload_request_returns_user_not_found_when_end_user_insert_fails(
    targets: _FileTargets, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Fail a flushed EndUser insert; both entry points roll it back and preserve the public error."""
    user_id = "failed-execution-user"
    failure = RuntimeError("EndUser write failed")
    failed_writes: list[str] = []

    def reject_insert(session: Session, _flush_context: object) -> None:
        """Raise after SQL for the requested EndUser was emitted, before the transaction commits."""
        if any(isinstance(row, EndUser) and row.session_id == user_id for row in session.new):
            failed_writes.append(user_id)
            raise failure

    event.listen(sqlite_session_factory, "after_flush", reject_insert)
    try:
        payload = targets.upload_payload(user_id=user_id, user_from="end-user")
        response = targets.client.post(_UPLOAD_ROUTE, headers=_HEADERS, json=payload)
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.get_json() == {
            "code": "user_not_found",
            "message": "user not found",
            "status": HTTPStatus.NOT_FOUND,
        }
        with sqlite_session_factory() as session:
            assert (
                session.scalar(
                    select(EndUser.id).where(
                        EndUser.tenant_id == targets.tenant_id,
                        EndUser.session_id == user_id,
                    )
                )
                is None
            )
        with pytest.raises(ValueError, match="^user not found$") as exc:
            PluginEndUserRepository(session_factory=sqlite_session_factory).resolve_id(targets.tenant_id, user_id)
        assert exc.value.__cause__ is failure
    finally:
        event.remove(sqlite_session_factory, "after_flush", reject_insert)

    assert failed_writes == [user_id, user_id]
    with sqlite_session_factory() as session:
        assert (
            session.scalar(
                select(EndUser.id).where(
                    EndUser.tenant_id == targets.tenant_id,
                    EndUser.session_id == user_id,
                )
            )
            is None
        )


def test_upload_request_payload_requires_non_negative_max_size() -> None:
    """Given an upload payload, require max_size and accept zero as the lower boundary."""
    payload = {
        "tenant_id": "tenant-1",
        "user_id": "user-1",
        "filename": _FILENAME,
        "mimetype": _MIME_TYPE,
    }

    with pytest.raises(
        ValueError,
        match="1 validation error for AgentFileUploadRequestPayload\\\nmax_size",
    ):
        AgentFileUploadRequestPayload.model_validate(payload)

    assert AgentFileUploadRequestPayload.model_validate({**payload, "max_size": 0}).max_size == 0


def test_upload_request_reports_invalid_size(targets: _FileTargets) -> None:
    payload = targets.upload_payload(user_id=targets.account_id, user_from="account")
    response = targets.client.post(_UPLOAD_ROUTE, headers=_HEADERS, json={**payload, "max_size": -1})
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == "invalid_request"


@pytest.mark.parametrize("route", [_UPLOAD_ROUTE, _DOWNLOAD_ROUTE])
def test_file_request_rejects_missing_tenant(targets: _FileTargets, route: str) -> None:
    payload = (
        targets.upload_payload(user_id=targets.account_id, user_from="account")
        if route == _UPLOAD_ROUTE
        else targets.download_payload(record_id=targets.tool_file_id, transfer_method="tool_file")
    )
    response = targets.client.post(route, headers=_HEADERS, json={**payload, "tenant_id": str(uuid4())})
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.get_json()["code"] == "tenant_not_found"
    assert response.get_json()["message"] == "tenant not found"


@pytest.mark.parametrize("route", [_UPLOAD_ROUTE, _DOWNLOAD_ROUTE])
def test_file_request_requires_inner_auth(targets: _FileTargets, route: str) -> None:
    response = targets.client.post(route, json={})
    assert response.status_code == HTTPStatus.NOT_FOUND


def test_download_request_reports_malformed_file_reference(
    targets: _FileTargets,
) -> None:
    """Reject a missing file locator before attempting a signed download."""
    payload = targets.download_payload(record_id=targets.tool_file_id, transfer_method="tool_file")
    payload["file"] = {"transfer_method": "tool_file"}
    response = targets.client.post(_DOWNLOAD_ROUTE, headers=_HEADERS, json=payload)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == "invalid_request"
    assert "reference is required for non-remote file mappings" in response.get_json()["message"]
    assert "download_uri" not in response.get_json()


@pytest.mark.parametrize("for_frontend", [False, True, None])
def test_download_request_binds_frontend_url_only_when_requested(
    targets: _FileTargets, for_frontend: bool | None
) -> None:
    """Return canonical ToolFile metadata and a signed URI with the requested origin."""
    payload = targets.download_payload(record_id=targets.tool_file_id, transfer_method="tool_file")
    if for_frontend is not None:
        payload["for_frontend"] = for_frontend
    response = targets.client.post(_DOWNLOAD_ROUTE, headers=_HEADERS, json=payload)
    assert response.status_code == HTTPStatus.OK
    data = response.get_json()
    parsed = urlsplit(data["download_uri"])
    query = parse_qs(parsed.query)
    assert data == {
        "filename": _FILENAME,
        "mime_type": _MIME_TYPE,
        "size": 123,
        "download_uri": data["download_uri"],
    }
    assert parsed.path == f"/files/tools/{targets.tool_file_id}.pdf"
    if for_frontend is False:
        assert not parsed.scheme
        assert not parsed.netloc
    else:
        assert f"{parsed.scheme}://{parsed.netloc}" == _FILES_URL
    assert verify_tool_file_signature(targets.tool_file_id, query["timestamp"][0], query["nonce"][0], query["sign"][0])


def test_download_request_resolves_owned_upload_for_end_user(
    targets: _FileTargets,
) -> None:
    payload = targets.download_payload(record_id=targets.upload_file_id, transfer_method="local_file")
    response = targets.client.post(
        _DOWNLOAD_ROUTE,
        headers=_HEADERS,
        json={
            **payload,
            "user_id": targets.end_user_id,
            "user_from": "end-user",
            "invoke_from": "service-api",
        },
    )
    assert response.status_code == HTTPStatus.OK
    data = response.get_json()
    assert data == {
        "filename": _FILENAME,
        "mime_type": _MIME_TYPE,
        "size": 456,
        "download_uri": data["download_uri"],
    }
    parsed = urlsplit(data["download_uri"])
    query = parse_qs(parsed.query)
    assert f"{parsed.scheme}://{parsed.netloc}" == _FILES_URL
    assert parsed.path == f"/files/{targets.upload_file_id}/file-preview"
    assert create_dify_workflow_file_runtime().verify_preview_signature(
        preview_kind="file",
        file_id=targets.upload_file_id,
        timestamp=query["timestamp"][0],
        nonce=query["nonce"][0],
        sign=query["sign"][0],
    )


@pytest.mark.parametrize("file_case", ["missing", "foreign", "other-owner"])
def test_download_request_rejects_inaccessible_file(targets: _FileTargets, file_case: str) -> None:
    if file_case == "other-owner":
        payload = targets.download_payload(record_id=targets.upload_file_id, transfer_method="local_file")
        payload.update(
            user_id=targets.other_end_user_id,
            user_from="end-user",
            invoke_from="service-api",
        )
        message = "Invalid upload file"
    else:
        file_id = targets.foreign_tool_file_id if file_case == "foreign" else str(uuid4())
        payload = targets.download_payload(record_id=file_id, transfer_method="tool_file")
        message = f"ToolFile {file_id} not found"
    response = targets.client.post(_DOWNLOAD_ROUTE, headers=_HEADERS, json=payload)
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.get_json()["code"] == "file_not_accessible"
    assert response.get_json()["message"] == message


def _raw[R](method: Callable[..., R]) -> Callable[..., R]:
    return cast(Callable[..., R], inspect.unwrap(method))


class _FakeCallFiles:
    def __init__(
        self,
        *,
        owner: RunFileOwner,
        allow_media: bool = True,
        fail_error: str | None = None,
    ) -> None:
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
            CallFile(
                id="file-1",
                reference=reference,
                name="granted.png",
                mime_type="image/png",
                size=12,
            ),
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


def test_agent_call_authority_upload_and_download_paths(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, FILES_URL="https://files.example.com")
    reference = build_file_reference(record_id=str(uuid4()))
    parent_owner = _owner()
    child_owner = _owner(child_call_id=str(uuid4()))
    authority = {
        "run_id": parent_owner.run_id,
        "capability": f"{parent_owner.scope.parent_run_id}.sig",
    }

    # Invalid upload & download payloads -> 400 InvalidAgentRequestError
    with app.test_request_context("/", method="POST", json={"bad": True}):
        with pytest.raises(InvalidAgentRequestError) as exc_up:
            _raw(AgentFileUploadRequestApi.post)(AgentFileUploadRequestApi())
        assert exc_up.value.code == 400
        with pytest.raises(InvalidAgentRequestError) as exc_dl:
            _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi())
        assert exc_dl.value.code == 400

    # Scoped upload succeeds with agent_call_authority and maps CallFileError to HTTP 403
    monkeypatch.setattr(
        "controllers.inner_api.agent.files.application_services",
        lambda: _FakeServices(_FakeCallFiles(owner=parent_owner)),
    )
    upload_payload = {
        "tenant_id": parent_owner.scope.tenant_id,
        "user_id": parent_owner.scope.principal_id,
        "filename": "out.txt",
        "mimetype": "text/plain",
        "max_size": 1024,
        "agent_call_authority": authority,
    }
    with app.test_request_context("/", method="POST", json=upload_payload):
        res = _raw(AgentFileUploadRequestApi.post)(AgentFileUploadRequestApi())
    assert res == {"upload_uri": f"/files/agent-call/upload?ticket={parent_owner.run_id}"}

    monkeypatch.setattr(
        "controllers.inner_api.agent.files.application_services",
        lambda: _FakeServices(_FakeCallFiles(owner=parent_owner, fail_error="permission_denied")),
    )
    with (
        app.test_request_context("/", method="POST", json=upload_payload),
        pytest.raises(Forbidden),
    ):
        _raw(AgentFileUploadRequestApi.post)(AgentFileUploadRequestApi())

    # Scoped parent local_file and datasource_file return allow_model_media=True with bound frontend URL
    monkeypatch.setattr(
        "controllers.inner_api.agent.files.application_services",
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
            dl_res = _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi())
        assert dl_res["allow_model_media"] is True
        assert dl_res["download_uri"] == "https://files.example.com/files/agent-call/download?ticket=signed"

    # Child authority is blocked on datasource_file and remote_url (P0-1)
    monkeypatch.setattr(
        "controllers.inner_api.agent.files.application_services",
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
        with (
            app.test_request_context(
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
            ),
            pytest.raises(Forbidden),
        ):
            _raw(AgentFileDownloadRequestApi.post)(AgentFileDownloadRequestApi())
