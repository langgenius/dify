import io
from collections.abc import Callable, Mapping, Sequence

import pytest
from flask import Flask
from flask_restx import Resource
from werkzeug.datastructures import FileStorage

from configs import dify_config
from controllers.openapi import app_package
from controllers.openapi._errors import (
    AppFolderInvalid,
    AppFolderNotExportable,
    AppFolderTooLarge,
)
from controllers.openapi._models import AppFolderPayload, AppPackageCheckResponse, AppPackageImportResponse, Hint
from controllers.openapi.app_package import AppPackageCheckApi, AppPackageExportApi, AppPackageImportApi
from domain.app_folder.comparison import ChangeKind, FolderChange
from domain.app_folder.document import FolderProblem
from machinery.context import RequestContext
from services.app.package_folder import Folder
from services.app.package_folder_service import (
    FolderCheck,
    FolderImport,
    FolderIssue,
    FolderIssueCode,
    FolderNotExportableError,
)
from services.workflow.graph_check import IssueCode
from tests.unit_tests.controllers.conftest import ControllerTestServices
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_APP_ID = "app-1"


def _call(api: Resource, view: Callable[..., object], **kwargs: object) -> object:
    return openapi_handler(view)(api, _CONTEXT, app_id=_APP_ID, **kwargs)


def _check(app: Flask, files: Mapping[str, bytes]) -> AppPackageCheckResponse:
    body = AppFolderPayload(files={path: FileStorage(stream=io.BytesIO(data)) for path, data in files.items()})
    with app.test_request_context(method="POST"):
        result = _call(AppPackageCheckApi(), AppPackageCheckApi.post, body=body)
    assert isinstance(result, tuple)
    response, status = result
    assert isinstance(response, AppPackageCheckResponse)
    assert status == 200
    return response


def _import(app: Flask, files: Mapping[str, bytes]) -> AppPackageImportResponse:
    body = AppFolderPayload(files={path: FileStorage(stream=io.BytesIO(data)) for path, data in files.items()})
    with app.test_request_context(method="POST"):
        result = _call(AppPackageImportApi(), AppPackageImportApi.post, body=body)
    assert isinstance(result, tuple)
    response, status = result
    assert isinstance(response, AppPackageImportResponse)
    assert status == 200
    return response


def test_check_hands_the_folder_to_the_service_and_answers_with_its_report(
    app: Flask, app_query_services: ControllerTestServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Folder] = []

    def check_folder(context: RequestContext, app_id: str, folder: Folder) -> FolderCheck:
        assert (context, app_id) == (_CONTEXT, _APP_ID)
        seen.append(folder)
        return FolderCheck(
            changes=[FolderChange(ChangeKind.CHANGED, "step Helper")],
            issues=[
                FolderIssue(FolderIssueCode.FOLDER_INVALID, "is not listed in app.yaml", "agents/helper/files/a.txt"),
                FolderIssue(IssueCode.RESOURCE_UNAVAILABLE, "No account", "app.yaml", "step-1", ("data", "tool")),
            ],
        )

    monkeypatch.setattr(app_query_services.apps.package_folders, "check_folder", check_folder)

    response = _check(app, {"app.yaml": b"app: {}\n", "agents/helper/files/a.txt": b"a", ".DS_Store": b"junk"})

    assert seen == [{"app.yaml": b"app: {}\n", "agents/helper/files/a.txt": b"a"}]
    assert response.model_dump(mode="json") == {
        "hints": [],
        "valid": False,
        "savable": False,
        "changes": [{"kind": "changed", "subject": "step Helper"}],
        "issues": [
            {
                "code": "folder_invalid",
                "severity": "error",
                "path": "agents/helper/files/a.txt",
                "node_id": None,
                "loc": [],
                "message": "is not listed in app.yaml",
            },
            {
                "code": "resource_unavailable",
                "severity": "warning",
                "path": "app.yaml",
                "node_id": "step-1",
                "loc": ["data", "tool"],
                "message": "No account",
            },
        ],
    }


@pytest.mark.usefixtures("app_query_services")
def test_a_path_outside_the_folder_is_refused_before_the_service(app: Flask) -> None:
    with pytest.raises(AppFolderInvalid) as caught:
        _check(app, {"app.yaml": b"app: {}\n", "../escape.txt": b"x"})

    assert caught.value.details is not None
    assert [(detail.type, detail.loc) for detail in caught.value.details] == [("unsafe_segment", ["../escape.txt"])]


@pytest.mark.usefixtures("app_query_services")
def test_a_folder_over_the_file_limit_is_refused(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dify_config, "AGENT_PACKAGE_MAX_ENTRIES", 1)

    with pytest.raises(AppFolderTooLarge) as caught:
        _check(app, {"app.yaml": b"app: {}\n", "icons/i_000001.png": b"png"})

    assert (caught.value.code, caught.value.description) == (413, "The app folder has more than 1 files")


def test_an_app_that_cannot_be_a_folder_answers_409_with_each_reason(
    app: Flask, app_query_services: ControllerTestServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    def export_folder(*_args: object) -> object:
        raise FolderNotExportableError(
            [FolderProblem("app.yaml", "the folder would have 6000 files; the limit is 5000")]
        )

    monkeypatch.setattr(app_query_services.apps.package_folders, "export_folder", export_folder)

    with app.test_request_context(), pytest.raises(AppFolderNotExportable) as caught:
        _call(AppPackageExportApi(), AppPackageExportApi.get)

    assert caught.value.code == 409
    assert caught.value.details is not None
    assert [(detail.loc, detail.msg) for detail in caught.value.details] == [
        (["app.yaml"], "the folder would have 6000 files; the limit is 5000")
    ]


def test_check_and_import_say_how_to_install_what_is_missing(
    app: Flask, app_query_services: ControllerTestServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = FolderCheck(changes=[], issues=[], missing_plugins=("acme/search",))
    hint = Hint(summary="Install", op="install.plugin", input={"identifiers": ["acme/search:1.0.0@x"]})

    def check_folder(context: RequestContext, app_id: str, folder: Folder) -> FolderCheck:
        assert (context, app_id, [*folder]) == (_CONTEXT, _APP_ID, ["app.yaml"])
        return check

    def import_folder(context: RequestContext, app_id: str, folder: Folder) -> FolderImport:
        return FolderImport(check=check_folder(context, app_id, folder), saved=True)

    def hints(workspace_id: str, plugin_ids: Sequence[str]) -> list[Hint]:
        assert (workspace_id, plugin_ids) == ("workspace-1", ("acme/search",))
        return [hint]

    monkeypatch.setattr(app_query_services.apps.package_folders, "check_folder", check_folder)
    monkeypatch.setattr(app_query_services.apps.package_folders, "import_folder", import_folder)
    monkeypatch.setattr(app_package, "missing_plugin_hints", hints)

    assert _check(app, {"app.yaml": b"app: {}"}).hints == [hint]
    assert _import(app, {"app.yaml": b"app: {}"}).hints == [hint]
