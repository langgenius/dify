"""A new endpoint with files is an ordinary controller: these know nothing of MCP or its commands, and work there."""

from __future__ import annotations

import hashlib
from http import HTTPStatus
from io import BytesIO
from typing import Annotated, Final

import pytest
from flask import Flask, Response, send_file
from flask.views import MethodView
from pydantic import BaseModel

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.rbac import RBACPermission
from controllers.common.schema import register_schema_models
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Effect, Kind, endpoint
from controllers.openapi._mcp_tools import CallTool
from controllers.openapi._upload import UploadLimits, UploadPart, UploadParts, upload_limits
from controllers.openapi.auth.requirements import EDITOR_ROLES, account_app_guards
from machinery.context import RequestContext
from tests.helpers.unit.libs.zip_builder import zip_bytes
from tests.unit_tests.controllers.openapi.test_one_shot_calls import World
from tests.unit_tests.controllers.openapi.test_one_shot_calls import world as world  # noqa: PLC0414

SEND: Final = "upload.console_app.sample"
SEND_LIMITED: Final = "upload.console_app.limited_sample"
SEND_FOLDER: Final = "check.console_app.sample_folder"
SEND_NAMED: Final = "check.console_app.named_sample"
GET: Final = "export.console_app.sample"
_POLICY: Final = PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS
_GUARDS: Final = account_app_guards(RBACPermission.APP_IMPORT_EXPORT_DSL, scope=Scope.APPS_READ, roles=EDITOR_ROLES)


class Limits:
    files = 2
    size = 10


class SamplePayload(BaseModel):
    title: str
    cover: UploadPart
    pages: list[UploadPart] = []


class LimitedPayload(BaseModel):
    title: str
    pages: Annotated[list[UploadPart], UploadLimits(max_files=lambda: Limits.files, max_bytes=lambda: Limits.size)]


class SampleFolderPayload(BaseModel):
    bundle: Annotated[
        UploadParts, UploadLimits(max_files=lambda: Limits.files, max_bytes=lambda: Limits.size, folder=True)
    ]


class NamedPayload(BaseModel):
    variables: UploadParts


class Received(BaseModel):
    names: list[str]
    contents: list[str]


register_schema_models(openapi_ns, SamplePayload, LimitedPayload, SampleFolderPayload, NamedPayload, Received)


def _received(*parts: UploadPart) -> Received:
    return Received(
        names=[part.filename or "" for part in parts], contents=[part.stream.read().decode() for part in parts]
    )


def _of_mapping(parts: UploadParts) -> Received:
    single = {name: part for name, part in parts.items() if not isinstance(part, list)}
    return Received(names=[*single], contents=[part.stream.read().decode() for part in single.values()])


class SampleApi(MethodView):
    @endpoint(
        context="workspace",
        op=SEND,
        pat_policy=_POLICY,
        kind=Kind.OBJECT,
        summary="Send a cover and its pages",
        requirements=_GUARDS,
        body=SamplePayload,
        returns=(HTTPStatus.OK, Received, "Received"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: SamplePayload) -> Received:
        del ctx, app_id
        return _received(body.cover, *body.pages)

    @endpoint(
        context="workspace",
        op=GET,
        pat_policy=_POLICY,
        kind=Kind.FILE,
        summary="Get the sample",
        requirements=_GUARDS,
    )
    def get(self, ctx: RequestContext, app_id: str) -> Response:
        del ctx, app_id
        return send_file(BytesIO(b"a,b"), mimetype="text/csv", as_attachment=True, download_name="sample.csv")


class LimitedApi(MethodView):
    @endpoint(
        context="workspace",
        op=SEND_LIMITED,
        pat_policy=_POLICY,
        kind=Kind.OBJECT,
        effect=Effect.READ,
        summary="Send a few small pages",
        requirements=_GUARDS,
        body=LimitedPayload,
        returns=(HTTPStatus.OK, Received, "Received"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: LimitedPayload) -> Received:
        del ctx, app_id
        return _received(*body.pages)


class FolderApi(MethodView):
    @endpoint(
        context="workspace",
        op=SEND_FOLDER,
        pat_policy=_POLICY,
        kind=Kind.OBJECT,
        effect=Effect.READ,
        summary="Send a folder",
        requirements=_GUARDS,
        body=SampleFolderPayload,
        returns=(HTTPStatus.OK, Received, "Received"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: SampleFolderPayload) -> Received:
        del ctx, app_id
        return _of_mapping(body.bundle)


class NamedApi(MethodView):
    @endpoint(
        context="workspace",
        op=SEND_NAMED,
        pat_policy=_POLICY,
        kind=Kind.OBJECT,
        effect=Effect.READ,
        summary="Send files by name",
        requirements=_GUARDS,
        body=NamedPayload,
        returns=(HTTPStatus.OK, Received, "Received"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: NamedPayload) -> Received:
        del ctx, app_id
        return _of_mapping(body.variables)


@pytest.fixture
def openapi_app(openapi_app: Flask) -> Flask:
    """The server with the sample endpoints, added before anything reads its catalog."""
    for view in (SampleApi, LimitedApi, FolderApi, NamedApi):
        openapi_app.add_url_rule(
            f"/openapi/v1/apps/<string:app_id>/{view.__name__}", view_func=view.as_view(view.__name__)
        )
    return openapi_app


def _local(path: str, content: bytes) -> dict[str, str]:
    return {"file": path, "sha256": hashlib.sha256(content).hexdigest()}


def test_files_reach_an_endpoint_that_only_declares_them(world: World) -> None:
    command = world.command(
        CallTool.WRITE,
        SEND,
        title="T",
        cover=_local("./c.png", b"C"),
        pages=[_local("1.txt", b"one"), _local("2.txt", b"two")],
    )

    answer = world.use(command, b"C", b"one", b"two")

    assert answer.get_json() == {"names": ["c.png", "1.txt", "2.txt"], "contents": ["C", "one", "two"]}


def test_a_file_answer_reaches_the_agent(world: World) -> None:
    command = world.command(CallTool.READ, GET, save_as="./sample.csv")

    assert world.use(command).data == b"a,b"


def test_a_folder_reaches_an_endpoint_as_its_files(world: World) -> None:
    command = world.command(CallTool.READ, SEND_FOLDER, bundle={"folder": "./it"})

    answer = world.use(command, zip_bytes({"a.md": b"A", "sub/b.md": b"B"}))

    assert answer.get_json() == {"names": ["a.md", "sub/b.md"], "contents": ["A", "B"]}


def test_a_mapping_without_a_folder_takes_named_files_only(world: World) -> None:
    command = world.command(CallTool.READ, SEND_NAMED, variables={"doc": {"file": "./a.txt"}})

    assert world.use(command, b"A").get_json() == {"names": ["doc"], "contents": ["A"]}
    assert "not a folder" in world.error(CallTool.READ, SEND_NAMED, variables={"folder": "./it"})


@pytest.mark.parametrize(
    ("op", "files"),
    [(SEND_LIMITED, {"title": "T", "pages": [{"file": "1.txt"}]}), (SEND_FOLDER, {"bundle": {"folder": "./it"}})],
)
def test_the_limits_an_endpoint_declares_are_the_ones_told_and_read_at_each_call(
    world: World, monkeypatch: pytest.MonkeyPatch, op: str, files: dict[str, object]
) -> None:
    assert world.answer(CallTool.READ, op, **files)["file_limits"] == {"max_bytes": 10, "max_files": 2}

    monkeypatch.setattr(Limits, "size", 20)

    assert world.answer(CallTool.READ, op, **files)["file_limits"] == {"max_bytes": 20, "max_files": 2}


def test_files_over_the_declared_limits_are_refused_and_use_nothing_up(world: World) -> None:
    page = {"file": "1.txt"}
    command = world.command(CallTool.READ, SEND_LIMITED, title="T", pages=[page])

    assert "at most 2 files" in world.error(CallTool.READ, SEND_LIMITED, title="T", pages=[page] * 3)
    assert world.use(command, b"x" * 5000).status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert world.use(command, b"fits").get_json()["contents"] == ["fits"]


@pytest.mark.parametrize(
    ("pages", "size", "status"),
    [
        (2, 1, HTTPStatus.OK),
        (3, 1, HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
        (1, 5000, HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
    ],
)
def test_the_same_limits_hold_for_a_request_that_brings_its_files(
    world: World, pages: int, size: int, status: HTTPStatus
) -> None:
    data = {"title": '"T"', "pages[]": [(BytesIO(b"x" * size), f"{number}.txt") for number in range(pages)]}

    answer = world.caller.client.post(
        f"/openapi/v1/apps/{world.caller.app_id}/LimitedApi", data=data, headers=world.caller.headers
    )

    assert answer.status_code == status


def test_limits_that_cannot_hold_are_refused_when_the_endpoint_is_made() -> None:
    limits = UploadLimits(max_files=lambda: 1, max_bytes=lambda: 1, folder=True)

    class TwoFileFields(BaseModel):
        folder: Annotated[UploadParts, limits]
        cover: UploadPart

    class FolderOfOneFile(BaseModel):
        cover: Annotated[UploadPart, limits]

    with pytest.raises(TypeError, match="only file field"):
        upload_limits(TwoFileFields)
    with pytest.raises(TypeError, match="mapping"):
        upload_limits(FolderOfOneFile)
