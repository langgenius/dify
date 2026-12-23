"""One-shot calls, from the MCP answer that carries a command to the operation the command runs."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import logging
import re
import uuid
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse
from werkzeug.wrappers import Response as RawResponse

from constants import HEADER_NAME_ONE_SHOT_SECRET
from controllers.openapi import _catalog, _files, _local_files, app_package, one_shot_calls
from controllers.openapi._inner_call import ArrivedFile
from controllers.openapi._local_files import SAVE_AS_KEY
from controllers.openapi._mcp_call import OpCall
from controllers.openapi._mcp_tools import CallTool
from controllers.openapi.auth import pipelines
from controllers.openapi.auth.requirements import ResolveCaller
from extensions import ext_request_logging
from extensions.ext_application_services import ApplicationServices
from machinery.context import RequestContext
from models import TenantAccountJoin
from services.app.package_folder import Folder
from services.app.package_folder_service import FolderCheck, FolderExport, FolderImport
from services.authorization_server.contracts import AuthorizationUrlSettings
from services.errors.app import DraftChangedError
from services.file_service import FileUploadActor
from services.one_shot_call import OneShotCallService, PlannedCall
from tests.helpers.unit.libs.zip_builder import zip_bytes
from tests.helpers.unit.one_shot_calls import MemoryOneShotCallStore
from tests.unit_tests.controllers.openapi.conftest import AdmittedWorld
from tests.unit_tests.controllers.openapi.test__stream_result import STREAMED_RUN_ID, WORKFLOW_ROUTE
from tests.unit_tests.controllers.openapi.test__stream_result import _world as job_world

CHECK = "check.console_app.package"
IMPORT = "import.console_app.package"
EXPORT = "export.console_app.package"
FOLDER = {"app.yaml": b"app: {}\n", "agents/helper/prompt.md": b"hi", "skills/测试 é.md": b"x"}
EXPORTED = b"PK the exported zip"
_ADDRESS = re.compile(r"http://localhost/openapi/v1/one-shot-calls/[\w-]+")
_SECRET = re.compile(rf"{HEADER_NAME_ONE_SHOT_SECRET}: ([\w-]+)")


@dataclass
class RecordingFolders:
    """The app folder service as the routes call it."""

    checked: list[Folder] = field(default_factory=list)
    imported: list[Folder] = field(default_factory=list)
    exports: int = 0
    during_import: Callable[[], None] = lambda: None

    def check_folder(self, _context: RequestContext, _app_id: str, folder: Folder) -> FolderCheck:
        self.checked.append(folder)
        return FolderCheck(changes=[], issues=[])

    def import_folder(self, _context: RequestContext, _app_id: str, folder: Folder) -> FolderImport:
        self.imported.append(folder)
        self.during_import()
        return FolderImport(check=FolderCheck(changes=[], issues=[]), saved=True)

    def export_folder(self, _context: RequestContext, _app_id: str) -> FolderExport:
        self.exports += 1
        return FolderExport(filename="app.zip", content=EXPORTED)


@dataclass(frozen=True)
class _Apps:
    package_folders: RecordingFolders


@dataclass(frozen=True)
class _FolderServices:
    apps: _Apps


@dataclass(frozen=True)
class Command:
    url: str
    secret: str


@dataclass
class World:
    caller: AdmittedWorld
    store: MemoryOneShotCallStore
    calls: OneShotCallService
    folders: RecordingFolders
    host: str = "http://localhost"

    def ask(self, tool: CallTool, op: str, **input: object) -> TestResponse:
        address = {} if "workspace_id" in input else {"app_id": self.caller.app_id}
        arguments = {"op": op, "input": {**address, **input}}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
        return self.caller.client.post(
            "/openapi/v1/mcp",
            json=body,
            base_url=self.host,
            headers={"Authorization": self.caller.headers["Authorization"]},
        )

    def answer(self, tool: CallTool, op: str, **input: object) -> dict[str, object]:
        result = self.ask(tool, op, **input).get_json()["result"]
        assert not result["isError"], result
        return json.loads(result["content"][0]["text"])

    def error(self, tool: CallTool, op: str, **input: object) -> str:
        result = self.ask(tool, op, **input).get_json()["result"]
        assert result["isError"]
        return result["content"][0]["text"]

    def command(self, tool: CallTool, op: str, **input: object) -> Command:
        lines = json.dumps(self.answer(tool, op, **input)["run_this"])
        address, secret = _ADDRESS.search(lines), _SECRET.search(lines)
        assert address is not None
        assert secret is not None
        return Command(url=address.group(), secret=secret.group(1))

    def import_command(self, content: bytes) -> Command:
        files = {"folder_zip": "/tmp/app.zip", "sha256": hashlib.sha256(content).hexdigest()}
        return self.command(CallTool.WRITE, IMPORT, files=files)

    def use(self, command: Command, *parts: bytes, extra: Mapping[str, object] | None = None) -> TestResponse:
        data = {f"p{index}": (io.BytesIO(content), "x") for index, content in enumerate(parts)}
        headers = {HEADER_NAME_ONE_SHOT_SECRET: command.secret}
        return self.caller.client.post(command.url, data={**data, **(extra or {})}, headers=headers, buffered=True)


@pytest.fixture
def world(
    admitted_bearer: AdmittedWorld,
    account_application_services: ApplicationServices,
    monkeypatch: pytest.MonkeyPatch,
) -> World:
    store = MemoryOneShotCallStore()
    calls = OneShotCallService(store=store, secret_key="server-key", max_active=1)
    folders = RecordingFolders()
    services = dataclasses.replace(account_application_services, one_shot_calls=calls)
    monkeypatch.setattr(one_shot_calls, "application_services", lambda: services)
    monkeypatch.setattr(_local_files, "application_services", lambda: services)
    monkeypatch.setattr(app_package, "application_services", lambda: _FolderServices(_Apps(folders)))
    return World(caller=admitted_bearer, store=store, calls=calls, folders=folders)


ZIP = zip_bytes(FOLDER)


def test_a_check_is_answered_with_a_command_that_runs_it_once(world: World) -> None:
    command = world.command(CallTool.READ, CHECK, files={"folder": "./my-app"})
    assert world.folders.checked == []

    first, second = world.use(command, ZIP), world.use(command, ZIP)

    assert (first.status_code, first.get_json()["valid"]) == (200, True)
    assert world.folders.checked == [FOLDER]
    assert (second.status_code, second.get_json()["code"]) == (404, "one_shot_call_gone")


def test_the_command_uses_the_configured_public_address_not_the_one_a_proxy_forwarded(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = one_shot_calls.application_services()
    urls = AuthorizationUrlSettings(service_api_url="https://api.example.com/", console_web_url="")
    public = dataclasses.replace(
        services, authorization_server=dataclasses.replace(services.authorization_server, urls=urls)
    )
    monkeypatch.setattr(one_shot_calls, "application_services", lambda: public)

    lines = json.dumps(world.answer(CallTool.READ, CHECK, files={"folder": "./my-app"})["run_this"])

    assert "https://api.example.com/openapi/v1/one-shot-calls/" in lines
    assert "http://" not in lines


def test_an_import_runs_once_and_the_same_command_again_gets_the_same_answer(world: World) -> None:
    command = world.import_command(ZIP)

    first, second = world.use(command, ZIP), world.use(command, ZIP)

    assert first.get_json()["saved"] is True
    assert (second.status_code, second.get_json()) == (first.status_code, first.get_json())
    assert world.folders.imported == [FOLDER]


def test_a_change_without_a_sha256_answers_the_lines_that_print_it(world: World) -> None:
    answer = world.answer(CallTool.WRITE, IMPORT, files={"folder": "./my-app"})

    assert world.store.records == {}
    assert "run_this" not in answer
    lines = answer["get_sha256"]
    assert isinstance(lines, list)
    assert lines[0]["field"] == "files"
    assert set(lines[0]["write"]) == {"folder_zip", "sha256"}


def test_an_export_takes_save_as_and_streams_the_file(world: World) -> None:
    command = world.command(CallTool.READ, EXPORT, save_as="./app.zip")
    assert world.folders.exports == 0

    response = world.use(command)

    assert response.data == EXPORTED
    assert response.headers["Content-Type"] == "application/octet-stream"
    assert "give a path" in world.error(CallTool.READ, EXPORT)


def test_the_wrong_files_use_nothing_up(world: World) -> None:
    command = world.import_command(ZIP)

    refused = [
        world.use(command, zip_bytes({"app.yaml": b"other"})),
        world.use(command),
        world.use(command, ZIP, ZIP),
        world.use(command, ZIP, extra={"note": "x"}),
    ]

    codes = {response.get_json()["code"] for response in refused}
    assert codes <= {"one_shot_call_files_differ", "request_entity_too_large"}
    assert world.folders.imported == []
    assert world.use(command, ZIP).get_json()["saved"] is True


@pytest.mark.parametrize(
    "members",
    [
        {"app.yaml": b"a", "APP.yaml": b"b"},
        {"../app.yaml": b"a"},
        {},
    ],
    ids=["two names that differ in case", "a path out of the folder", "no files"],
)
def test_a_zip_no_folder_can_come_from_is_refused_before_the_call_is_used(
    world: World, members: dict[str, bytes]
) -> None:
    content = zip_bytes(members)
    command = world.import_command(content)

    first, second = world.use(command, content), world.use(command, content)

    assert first.status_code == second.status_code == 400
    assert first.get_json()["code"] == "upload_archive_invalid"
    assert world.folders.imported == []


def test_unknown_wrong_secret_and_expired_answer_the_same(world: World) -> None:
    command = world.import_command(ZIP)
    unknown = world.use(Command(url=command.url + "x", secret=command.secret), ZIP)
    wrong = world.use(Command(url=command.url, secret="wrong"), ZIP)
    world.store.records.clear()
    expired = world.use(command, ZIP)

    assert unknown.status_code == 404
    assert unknown.get_json() == wrong.get_json() == expired.get_json()


def test_a_second_use_while_the_first_runs_does_not_run_it(world: World) -> None:
    command = world.import_command(ZIP)
    meanwhile: list[TestResponse] = []
    world.folders.during_import = lambda: meanwhile.append(world.use(command, ZIP))

    assert world.use(command, ZIP).status_code == 200

    assert [response.get_json()["code"] for response in meanwhile] == ["one_shot_call_unfinished"]
    assert len(world.folders.imported) == 1


def test_a_call_whose_server_died_in_it_never_runs_again(world: World) -> None:
    command = world.import_command(ZIP)
    call_id = command.url.rsplit("/", 1)[1]
    world.calls.claim(world.calls.open(call_id, command.secret))

    assert world.use(command, ZIP).status_code == 409
    assert world.folders.imported == []


def test_an_operation_that_fails_is_not_run_again_either(world: World) -> None:
    def fail() -> None:
        raise DraftChangedError()

    world.folders.during_import = fail
    command = world.import_command(ZIP)

    first, second = world.use(command, ZIP), world.use(command, ZIP)

    assert (first.status_code, first.get_json()) == (second.status_code, second.get_json())
    assert first.status_code == 409
    assert len(world.folders.imported) == 1


def test_lost_access_is_refused_at_use_and_when_the_answer_is_given_again(
    world: World, sqlite_session: Session
) -> None:
    used, unused = world.import_command(ZIP), world.import_command(ZIP)
    assert world.use(used, ZIP).status_code == 200
    sqlite_session.query(TenantAccountJoin).delete()
    sqlite_session.commit()

    assert world.use(used, ZIP).status_code == 404
    assert world.use(unused, ZIP).status_code == 404
    assert len(world.folders.imported) == 1


def test_a_command_from_before_the_server_changed_runs_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    command = world.import_command(ZIP)
    monkeypatch.setattr(one_shot_calls, "current_catalog", lambda: (_catalog.current_catalog()[0], "newer"))

    response = world.use(command, ZIP)

    assert (response.status_code, response.get_json()["code"]) == (412, "one_shot_call_outdated")
    assert world.folders.imported == []


def test_an_answer_from_before_the_server_changed_is_not_given_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = world.import_command(ZIP)
    world.use(command, ZIP)
    monkeypatch.setattr(one_shot_calls, "current_catalog", lambda: (_catalog.current_catalog()[0], "newer"))

    response = world.use(command, ZIP)

    assert (response.status_code, response.get_json()["code"]) == (412, "one_shot_call_outdated")
    assert "ran before" in response.get_json()["message"]


def test_a_call_that_moved_on_while_its_files_arrived_answers_for_the_state_it_is_in(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    arrived_files = one_shot_calls._arrived_files
    meanwhile: list[Callable[[], object]] = []

    def slow(call: PlannedCall) -> dict[str, ArrivedFile]:
        files = arrived_files(call)
        meanwhile.pop()()
        return files

    monkeypatch.setattr(one_shot_calls, "_arrived_files", slow)
    expired = world.import_command(ZIP)

    meanwhile.append(world.store.records.clear)
    gone = world.use(expired, ZIP)
    taken = world.import_command(ZIP)
    taken_id = taken.url.rsplit("/", 1)[1]
    meanwhile.append(lambda: world.calls.claim(world.calls.open(taken_id, taken.secret)))
    unfinished = world.use(taken, ZIP)

    assert gone.get_json()["code"] == "one_shot_call_gone"
    assert unfinished.get_json()["code"] == "one_shot_call_unfinished"
    assert world.folders.imported == []
    assert world.calls.take_slot()


def test_the_slot_comes_back_when_the_answer_cannot_be_closed(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    open_op = one_shot_calls.open_op

    def opened(call: OpCall) -> RawResponse:
        answer = open_op(call)
        answer.call_on_close(_cannot_close)
        return answer

    monkeypatch.setattr(one_shot_calls, "open_op", opened)

    assert world.use(world.command(CallTool.READ, EXPORT, save_as="./app.zip")).data == EXPORTED
    assert world.calls.take_slot()


def _cannot_close() -> None:
    raise OSError("the stream is gone")


def test_the_answer_reaches_the_agent_when_it_cannot_be_kept(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    command = world.import_command(ZIP)

    def down() -> None:
        def refuse(*_args: object, **_kwargs: object) -> bool:
            raise RedisConnectionError()

        monkeypatch.setattr(world.store, "replace", refuse)

    world.folders.during_import = down

    assert world.use(command, ZIP).get_json()["saved"] is True


def test_a_busy_process_says_when_to_try_again_and_the_slot_comes_back(world: World) -> None:
    command = world.import_command(ZIP)
    assert world.calls.take_slot()

    busy = world.use(command, ZIP)
    world.calls.free_slot()

    assert (busy.status_code, busy.headers["Retry-After"]) == (429, "5")
    assert world.use(command, ZIP).status_code == 200
    assert world.calls.take_slot()


def test_asking_for_a_command_resolves_no_caller_and_checks_access(
    world: World, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    def must_not_run(*_args: object) -> None:
        raise AssertionError("a caller was resolved")

    monkeypatch.setattr(ResolveCaller, "run", must_not_run)
    monkeypatch.setattr(pipelines, "mounted", must_not_run)
    world.import_command(ZIP)

    sqlite_session.query(TenantAccountJoin).delete()
    sqlite_session.commit()

    assert json.loads(world.error(CallTool.WRITE, IMPORT, files={"folder": "x"}))["code"] == "not_found"


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ("./my-app", "write a local file as"),
        ({"folder": "a\nb"}, "line breaks"),
        ({"folder": "~/my-app"}, "whole path"),
        ({"folder_zip": "a.zip", "sha256": "abc"}, "64 hexadecimal"),
        ({"folder_zip": "a.zip", "sha256": "a" * 64 + "\n"}, "64 hexadecimal"),
        ({"folder": "x", "sha256": "a" * 64}, "a folder has no sha256"),
        ({"docs": {"folder": "x"}}, "one file, not a folder"),
    ],
)
def test_a_local_file_written_wrong_is_refused_with_what_to_write(world: World, files: object, message: str) -> None:
    assert message in world.error(CallTool.WRITE, IMPORT, files=files)
    assert world.store.records == {}


def test_nothing_a_command_holds_reaches_the_debug_log(world: World, caplog: pytest.LogCaptureFixture) -> None:
    app = world.caller.client.application
    ext_request_logging.request_started.connect(ext_request_logging._log_request_started, app)
    ext_request_logging.request_finished.connect(ext_request_logging._log_request_finished, app)

    with caplog.at_level(logging.DEBUG):
        command = world.import_command(ZIP)
        world.use(command, ZIP)

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "/openapi/v1/one-shot-calls/" in logged
    for text in (command.secret, "app.zip", '"saved"'):
        assert text not in logged


def test_a_token_in_the_path_of_an_operation_reaches_no_log(world: World, caplog: pytest.LogCaptureFixture) -> None:
    app = world.caller.client.application
    ext_request_logging.request_finished.connect(ext_request_logging._log_request_finished, app)
    form = {"form_token": "secret-form-token", "action": "submit", "inputs": {"a": "b"}}

    with caplog.at_level(logging.DEBUG):
        world.command(CallTool.WRITE, "submit.run.form", **form, files={"doc": {"file": "a.pdf", "sha256": "a" * 64}})

    logged = [record.getMessage() for record in caplog.records]
    assert any("<string:form_token>" in line for line in logged)
    assert not any("secret-form-token" in line for line in logged)


def test_with_mcp_off_no_command_works(world: World, config_overrides: Callable[..., None]) -> None:
    command = world.import_command(ZIP)
    config_overrides(OPENAPI_MCP_ENABLED=False)

    assert world.use(command, ZIP).status_code == 404
    assert world.folders.imported == []


def test_save_as_is_no_input_of_any_operation() -> None:
    names = {name for registered in _catalog.op_registry().values() for name in registered.entry["bind"]}
    assert SAVE_AS_KEY not in names


# A run with a file: the command goes to a stream operation, which answers its job.

RUN = "run.console_app.workflow"
PDF = b"%PDF"


@dataclass(frozen=True)
class _StoredUpload:
    id: str
    name: str
    size: int
    mime_type: str

    @property
    def extension(self) -> str:
        return self.name.rpartition(".")[2]


@dataclass
class RecordingFiles:
    received: list[tuple[str, bytes, str]] = field(default_factory=list)
    uploader: tuple[str, str] | None = None

    def upload_file(
        self, *, filename: str, content: bytes, mimetype: str, actor: FileUploadActor, tenant_id: str
    ) -> _StoredUpload:
        self.received.append((filename, content, mimetype))
        self.uploader = (actor.id, tenant_id)
        return _StoredUpload(id=str(uuid.UUID(int=9)), name=filename, size=len(content), mime_type=mimetype)


@dataclass(frozen=True)
class _FilesOnly:
    files: RecordingFiles


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch) -> RecordingFiles:
    files = RecordingFiles()
    monkeypatch.setattr(_files, "application_services", lambda: _FilesOnly(files))
    return files


def test_a_run_gets_its_file_and_frees_the_slot_before_it_is_read(
    world: World,
    files: RecordingFiles,
    account_application_services: ApplicationServices,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jobs = job_world(world.caller, account_application_services, sqlite_session, sqlite_session_factory, monkeypatch)
    jobs.set_mode(WORKFLOW_ROUTE.mode)
    slot_free_when_read: list[bool] = []

    def frames(kwargs: Mapping[str, object]) -> Iterator[str]:
        slot_free_when_read.append(world.calls.take_slot())
        world.calls.free_slot()
        yield from WORKFLOW_ROUTE.frames(str(kwargs.get("workflow_run_id", STREAMED_RUN_ID)))

    jobs.generator.stream = frames
    doc = {"file": "/home/me/r.pdf", "sha256": hashlib.sha256(PDF).hexdigest()}
    command = world.command(CallTool.WRITE, RUN, inputs={}, files={"doc": doc})

    first, second = world.use(command, PDF), world.use(command, PDF)

    assert first.status_code == 200
    assert second.get_json() == first.get_json()
    assert files.received == [("r.pdf", PDF, "application/pdf")]
    assert slot_free_when_read == [True]
    assert len(jobs.generator.calls) == 1
    assert world.calls.take_slot()
    assert not world.calls.take_slot()


def test_an_app_file_needs_the_name_of_its_variable(world: World) -> None:
    text = world.error(CallTool.WRITE, RUN, inputs={}, files={"file": "r.pdf"})

    assert text == 'Nothing ran: files: give each file its name: {"<name>": {"file": "<path>"}}.'


def test_an_app_file_variable_takes_no_folder(world: World) -> None:
    text = world.error(CallTool.WRITE, RUN, inputs={}, files={"folder": "./docs"})

    assert "one file, not a folder" in text
