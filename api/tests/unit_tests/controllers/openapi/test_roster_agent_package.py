"""The standalone Agent's folder endpoints use the Agent's own folder service and the shared answers."""

import io
from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
from flask import Flask, Response
from flask_restx import Resource
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import NotFound

from controllers.openapi import roster_agent_package
from controllers.openapi._errors import DraftChanged
from controllers.openapi._models import AppFolderPayload, AppPackageCheckResponse, AppPackageImportResponse
from controllers.openapi.roster_agent_package import (
    RosterAgentPackageCheckApi,
    RosterAgentPackageExportApi,
    RosterAgentPackageImportApi,
)
from domain.app_folder.comparison import ChangeKind, FolderChange
from machinery.context import RequestContext
from services.agent.errors import AgentNotFoundError
from services.app.package_folder import Folder
from services.app.package_folder_service import FolderCheck, FolderExport, FolderImport, FolderIssue, FolderIssueCode
from services.errors.app import DraftChangedError
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_APP_ID = "app-1"
_FOLDER = {"app.yaml": b"app: {}\n"}
_CHECK = FolderCheck(
    changes=[FolderChange(ChangeKind.CHANGED, "agent prompt")],
    issues=[FolderIssue(FolderIssueCode.NOT_PUBLISHABLE, "The Agent has no model.", "app.yaml")],
)


@dataclass
class _Folders:
    error: Exception | None = None
    seen: list[Folder] = field(default_factory=list)

    def _admit(self, context: RequestContext, app_id: str) -> None:
        assert (context, app_id) == (_CONTEXT, _APP_ID)
        if self.error is not None:
            raise self.error

    def export_folder(self, context: RequestContext, app_id: str) -> FolderExport:
        self._admit(context, app_id)
        return FolderExport(filename="market-watch.zip", content=b"PK zip bytes")

    def check_folder(self, context: RequestContext, app_id: str, folder: Folder) -> FolderCheck:
        self._admit(context, app_id)
        self.seen.append(folder)
        return _CHECK

    def import_folder(self, context: RequestContext, app_id: str, folder: Folder) -> FolderImport:
        return FolderImport(check=self.check_folder(context, app_id, folder), saved=True)


@dataclass
class _AgentApps:
    package_folders: _Folders


@dataclass
class _Services:
    agent_apps: _AgentApps


@pytest.fixture
def folders(monkeypatch: pytest.MonkeyPatch) -> _Folders:
    folders = _Folders()
    monkeypatch.setattr(roster_agent_package, "application_services", lambda: _Services(_AgentApps(folders)))
    return folders


def _call(app: Flask, api: Resource, view: Callable[..., object], **body: object) -> object:
    with app.test_request_context():
        return openapi_handler(view)(api, _CONTEXT, app_id=_APP_ID, **body)


def _payload() -> AppFolderPayload:
    return AppFolderPayload(files={path: FileStorage(stream=io.BytesIO(data)) for path, data in _FOLDER.items()})


def _export(app: Flask) -> object:
    return _call(app, RosterAgentPackageExportApi(), RosterAgentPackageExportApi.get)


def _check(app: Flask) -> object:
    return _call(app, RosterAgentPackageCheckApi(), RosterAgentPackageCheckApi.post, body=_payload())


def _import(app: Flask) -> object:
    return _call(app, RosterAgentPackageImportApi(), RosterAgentPackageImportApi.post, body=_payload())


@pytest.mark.usefixtures("folders")
def test_export_sends_the_agents_folder_as_a_zip(app: Flask) -> None:
    response = _export(app)

    assert isinstance(response, Response)
    assert response.mimetype == "application/zip"
    assert response.headers["Content-Disposition"] == "attachment; filename=market-watch.zip"


def test_check_reports_an_unfinished_agent_as_savable_and_not_valid(app: Flask, folders: _Folders) -> None:
    result = _check(app)

    assert isinstance(result, tuple)
    response = result[0]
    assert isinstance(response, AppPackageCheckResponse)
    assert folders.seen == [_FOLDER]
    assert (response.valid, response.savable) == (False, True)
    assert [issue.code for issue in response.issues] == ["not_publishable"]


def test_import_says_whether_it_saved(app: Flask, folders: _Folders) -> None:
    result = _import(app)

    assert isinstance(result, tuple)
    response = result[0]
    assert isinstance(response, AppPackageImportResponse)
    assert folders.seen == [_FOLDER]
    assert response.saved


@pytest.mark.parametrize("call", [_export, _check, _import])
@pytest.mark.parametrize(("error", "answer"), [(AgentNotFoundError(), NotFound), (DraftChangedError(), DraftChanged)])
def test_a_missing_agent_and_an_overtaken_save_have_their_own_answers(
    app: Flask, folders: _Folders, call: Callable[[Flask], object], error: Exception, answer: type[Exception]
) -> None:
    folders.error = error

    with pytest.raises(answer):
        call(app)
