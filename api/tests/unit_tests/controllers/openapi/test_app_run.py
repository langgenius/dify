from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from inspect import unwrap
from io import BytesIO

import pytest
from flask import Flask
from flask_restx import Resource
from pydantic import BaseModel, ValidationError
from sqlalchemy import event
from sqlalchemy.orm import Session
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import BadRequest, NotFound, TooManyRequests

from constants import UUID_NIL
from constants.oauth_bearer import TokenType
from controllers.openapi import app_run
from controllers.openapi._errors import AppModeMismatch, AppNotPublished, TestCredentialsNotReady
from controllers.openapi._models import (
    AdvancedChatRunPayload,
    ChatRunPayload,
    CompletionRunPayload,
    TaskStopResponse,
    WorkflowRunPayload,
)
from controllers.openapi.app_run import (
    AdvancedChatDraftRunApi,
    AdvancedChatRunApi,
    AppTaskStopApi,
    ChatRunApi,
    CompletionRunApi,
    _translate_service_errors,
)
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.subjects import Subject, subject_from_auth
from controllers.service_api.app.error import (
    TriggerWorkflowServiceModeUnavailableError,
    WorkflowVersionExecutionNotAllowedError,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.entities.app_invoke_entities import InvokeFrom
from core.errors.error import AppInvokeQuotaExceededError
from extensions.ext_application_services import ApplicationServices
from graphon.file import FileType
from graphon.nodes.llm.exc import ModelNotExistError
from models import Account
from models.enums import CreatorUserRole
from models.model import App, AppMode, EndUser, UploadFile
from services.app_task_service import AppTaskControlService
from services.entities.upload_file import FileUploadActor
from services.errors.app import PinnedWorkflowVersionNotAllowedError, WorkflowNotPublishedError
from services.errors.app import (
    TriggerWorkflowServiceModeUnavailableError as TriggerWorkflowServiceModeUnavailableServiceError,
)
from services.errors.llm import InvokeRateLimitError
from services.workflow.graph_check import GRAPH_MODES
from services.workflow_test_credentials import (
    TestCredentialNotReadyError,
    TestCredentialReadiness,
    TestCredentialState,
)
from tests.helpers.unit.model_factories import make_upload_file
from tests.unit_tests.services.test_app_task_service import _AppTaskServiceStopredis as _StopRedis

"""The openapi run boundary maps internal rate-limit exceptions to canonical 429s.

Both render through the ErrorBody formatter: TooManyRequests -> code "too_many_requests"
(retryable throttle), InvokeRateLimitError -> code "rate_limit_error" (quota).
"""


def test_translate_maps_app_concurrency_to_too_many_requests() -> None:
    # Regression guard: this used to fall through to a 500 (it was not caught here).
    with pytest.raises(TooManyRequests) as exc:
        with _translate_service_errors():
            raise AppInvokeQuotaExceededError("internal: client_id=abc max=10")
    assert exc.value.code == 429


def test_translate_maps_workflow_quota_to_rate_limit_error() -> None:
    with pytest.raises(InvokeRateLimitHttpError) as exc:
        with _translate_service_errors():
            raise InvokeRateLimitError("workflow quota exhausted")
    assert exc.value.error_code == "rate_limit_error"
    assert exc.value.code == 429


def test_translate_maps_trigger_workflow_to_stable_unavailable_error() -> None:
    with pytest.raises(TriggerWorkflowServiceModeUnavailableError) as exc:
        with _translate_service_errors():
            raise TriggerWorkflowServiceModeUnavailableServiceError()
    assert exc.value.error_code == "trigger_workflow_service_mode_unavailable"
    assert exc.value.code == 403


def test_translate_maps_a_version_the_plan_does_not_allow_to_the_upgrade_error() -> None:
    with pytest.raises(WorkflowVersionExecutionNotAllowedError) as exc:
        with _translate_service_errors():
            raise PinnedWorkflowVersionNotAllowedError()
    assert (exc.value.code, exc.value.error_code) == (403, "workflow_version_execution_not_allowed")


def test_translate_maps_value_error_to_a_fixed_bad_request() -> None:
    # Regression guard: an unpublished workflow used to surface as a detail-less 500.
    # The service message names internals, so the client gets a fixed text.
    with pytest.raises(BadRequest) as exc:
        with _translate_service_errors():
            raise ValueError("variable 'secret_key' of node 42 is missing")
    assert exc.value.code == 400
    assert exc.value.description == "invalid run input"


def test_translate_maps_an_unpublished_app_to_its_own_error_with_the_publish_step() -> None:
    # Collapsing it into "invalid run input" hid the one action that fixes it.
    with pytest.raises(AppNotPublished) as exc:
        with _translate_service_errors():
            raise WorkflowNotPublishedError()

    assert exc.value.code == 409
    assert exc.value.error_code == "app_not_published"
    assert exc.value.hint is not None
    assert "publish.console_app" in exc.value.hint


def test_translate_keeps_unready_test_credentials_out_of_the_generic_rejection() -> None:
    # An unselected builder test credential is a state of the draft, not a malformed
    # body: collapsing it into "invalid run input" hides the one action that fixes it.
    readiness = TestCredentialReadiness(
        credentials=(
            TestCredentialState(
                node_id="node-a", node_ids=("node-a",), credential_id=None, check=None, status="disconnected"
            ),
            TestCredentialState(
                node_id="node-b", node_ids=("node-b",), credential_id="cred", check=None, status="connected"
            ),
        )
    )

    with pytest.raises(TestCredentialsNotReady) as exc:
        with _translate_service_errors():
            raise TestCredentialNotReadyError(readiness)

    assert exc.value.code == 400
    assert exc.value.error_code == "test_credentials_not_ready"
    assert exc.value.hint is not None
    assert [(detail.type, detail.loc) for detail in exc.value.details or []] == [
        ("disconnected", ["credentials", "node-a"])
    ]


"""Tests for the /openapi/v1 run routes: per-mode bodies and handlers, task stop."""


_TEST_APP_ID = str(uuid.uuid4())
_TEST_TENANT_ID = str(uuid.uuid4())
_TEST_ACCOUNT_ID = str(uuid.uuid4())


def _make_app() -> App:
    app = App()
    app.id = _TEST_APP_ID
    app.tenant_id = _TEST_TENANT_ID
    app.name = "Streaming app"
    app.mode = AppMode.CHAT
    app.enable_site = False
    app.enable_api = True
    return app


def _make_account() -> Account:
    account = Account(name="OpenAPI caller", email="caller@example.com")
    account.id = _TEST_ACCOUNT_ID
    return account


def _post_handler(api: Resource) -> Callable[..., Iterable[str]]:
    # The per-mode run resources are created dynamically, so pyrefly only sees `Resource`.
    return unwrap(api.post)  # pyrefly: ignore[missing-attribute]


def _subject(token_type: TokenType = TokenType.OAUTH_ACCOUNT) -> Subject:
    return subject_from_auth(
        AuthContext(
            token_type=token_type,
            subject_email="sso@example.com" if token_type == TokenType.OAUTH_EXTERNAL_SSO else None,
            subject_issuer=None,
            account_id=uuid.UUID(_TEST_ACCOUNT_ID) if token_type == TokenType.OAUTH_ACCOUNT else None,
            client_id=None,
            token_id=uuid.uuid4(),
            expires_at=None,
        )
    )


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        pytest.param(ChatRunPayload, {"inputs": {}, "query": "   "}, id="chat.blank_query"),
        pytest.param(WorkflowRunPayload, {"inputs": {}, "query": "x"}, id="workflow.query_is_foreign"),
        pytest.param(CompletionRunPayload, {"inputs": {}, "conversation_id": "x"}, id="completion.conversation_id"),
        pytest.param(ChatRunPayload, {"inputs": {}, "query": "hi", "response_mode": "blocking"}, id="chat.foreign"),
        pytest.param(ChatRunPayload, {"inputs": {}, "query": "hi", "conversation_id": "not-a-uuid"}, id="chat.bad_cid"),
    ],
)
def test_per_mode_payloads_reject_what_the_mode_does_not_take(
    model: type[BaseModel], payload: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def test_chat_payload_normalizes_conversation_id() -> None:
    assert ChatRunPayload(inputs={}, query="hi", conversation_id="   ").conversation_id is None
    cid = str(uuid.uuid4())
    assert ChatRunPayload(inputs={}, query="hi", conversation_id=cid).conversation_id == cid


@pytest.mark.parametrize(
    "token_type", [TokenType.OAUTH_ACCOUNT, TokenType.OAUTH_EXTERNAL_SSO, TokenType.RESOURCE_ACCESS]
)
@pytest.mark.parametrize("mode", [AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.COMPLETION])
@pytest.mark.parametrize("owns_task", [False, True])
def test_stop_task_enforces_resolved_caller_ownership(
    app: Flask,
    account_application_services: ApplicationServices,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    token_type: TokenType,
    mode: AppMode,
    owns_task: bool,
) -> None:
    import services.app_task_service as task_module

    subject = _subject(token_type)
    caller = _make_account() if subject.caller_role == CreatorUserRole.ACCOUNT else EndUser(id="user-1")
    owner_id = caller.id if owns_task else "another-user"
    task_id = str(uuid.uuid4())
    redis = _StopRedis(values={f"generate_task_belong:{task_id}": f"end-user-{owner_id}".encode()})
    monkeypatch.setattr(type(task_module.db), "engine", property(lambda _: sqlite_session.get_bind()))
    monkeypatch.setattr(
        sys.modules["controllers.openapi.app_run"],
        "application_services",
        lambda: replace(account_application_services, app_tasks=AppTaskControlService(redis_client=redis)),
    )
    ctx = _SealableContext(
        subject=subject,
        caller=caller,
        app=App(id="app-1", tenant_id="tenant-1", mode=mode),
    )
    api = AppTaskStopApi()
    with app.test_request_context(f"/openapi/v1/apps/app-1/tasks/{task_id}:stop", method="POST"):
        if owns_task:
            assert unwrap(api.post)(api, ctx, app_id="app-1", task_id=task_id) == TaskStopResponse(result="success")
        else:
            with pytest.raises(NotFound, match="Task not found"):
                unwrap(api.post)(api, ctx, app_id="app-1", task_id=task_id)
    if owns_task:
        assert redis.values[f"generate_task_stopped:{task_id}"] == b"1"
    else:
        assert redis.operations == []
    assert redis.commands == {}


class _SealableContext:
    """A `Context` stand-in that refuses reads once `seal()` is called.

    The router's session closes when the handler returns, so anything the SSE
    body still needs off `ctx` would be read through a closed session.
    """

    def __init__(self, **values: object) -> None:
        self._values = values
        self._sealed = False

    def seal(self) -> None:
        self._sealed = True

    def __getattr__(self, name: str) -> object:
        if self._sealed:
            raise AssertionError(f"ctx.{name} was read after the handler returned")
        return self._values[name]


@dataclass
class _GenerationRecorder:
    chunks: list[str]
    calls: list[dict[str, object]] = field(default_factory=list)

    def generate(self, **kwargs: object) -> Iterator[str]:
        self.calls.append(kwargs)
        return iter(self.chunks)


@dataclass(frozen=True)
class _GenerationServices:
    app_generation: _GenerationRecorder


@dataclass(frozen=True)
class _WorkspaceRef:
    id: str


@dataclass
class _UploadFileRecorder:
    session: Session
    operations: list[str]

    def upload_file(
        self,
        *,
        filename: str,
        content: bytes,
        mimetype: str,
        actor: FileUploadActor,
        tenant_id: str,
    ) -> UploadFile:
        assert not self.session.in_transaction()
        assert content in {b"pdf", b"jpg"}
        assert actor.id == _TEST_ACCOUNT_ID
        assert tenant_id == _TEST_TENANT_ID
        self.operations.append("upload")
        return make_upload_file(
            file_id=f"uf-{filename}",
            extension=filename.rsplit(".", 1)[-1],
            mime_type=mimetype,
        )


@dataclass(frozen=True)
class _FileServices:
    files: _UploadFileRecorder


def _generate_stub(monkeypatch: pytest.MonkeyPatch, chunks: list[str]) -> _GenerationRecorder:
    generation = _GenerationRecorder(chunks)
    services = _GenerationServices(app_generation=generation)
    monkeypatch.setattr(sys.modules["controllers.openapi.app_run"], "application_services", lambda: services)
    return generation


def _ctx(mode: AppMode, session: Session | None = None) -> _SealableContext:
    app_model = _make_app()
    app_model.mode = mode
    return _SealableContext(
        app=app_model,
        caller=_make_account(),
        session=session or Session(),
        subject=_subject(),
        workspace=_WorkspaceRef(id=_TEST_TENANT_ID),
        run_plan=None,
    )


def test_run_reads_everything_off_the_context_before_streaming(
    app: Flask, monkeypatch: pytest.MonkeyPatch, unbound_session: Session
) -> None:
    generation = _generate_stub(monkeypatch, ["event: a\n\n", "event: b\n\n"])
    commits: list[Session] = []
    event.listen(unbound_session, "after_commit", commits.append)
    transaction = unbound_session.begin()
    ctx = _ctx(AppMode.ADVANCED_CHAT, unbound_session)
    api = AdvancedChatRunApi()
    body = AdvancedChatRunPayload(inputs={}, query="hi")
    with app.test_request_context(f"/openapi/v1/apps/{_TEST_APP_ID}/advanced-chat:run", method="POST"):
        response = _post_handler(api)(api, ctx, app_id=_TEST_APP_ID, body=body)
        ctx.seal()
        body = "".join(response)

    assert body == "event: a\n\nevent: b\n\n"
    assert generation.calls[0]["streaming"] is True
    assert commits == []
    assert unbound_session.get_transaction() is transaction


def test_per_mode_route_refuses_an_app_of_another_mode(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    generation = _generate_stub(monkeypatch, [])
    api = ChatRunApi()
    body = ChatRunPayload(inputs={}, query="hi")
    with app.test_request_context(f"/openapi/v1/apps/{_TEST_APP_ID}/chat:run", method="POST"):
        with pytest.raises(AppModeMismatch):
            _post_handler(api)(api, _ctx(AppMode.WORKFLOW), app_id=_TEST_APP_ID, body=body)
    assert generation.calls == []


def test_run_hands_the_generator_file_mappings_for_inputs_and_attachments(
    app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    generation = _generate_stub(monkeypatch, [])
    operations: list[str] = []
    sqlite_session.begin()
    event.listen(sqlite_session, "after_commit", lambda _session: operations.append("commit"))
    upload_service = _UploadFileRecorder(session=sqlite_session, operations=operations)
    monkeypatch.setattr(
        sys.modules["controllers.openapi._files"], "application_services", lambda: _FileServices(files=upload_service)
    )
    body = CompletionRunPayload(
        inputs={},
        files={"doc": FileStorage(stream=BytesIO(b"pdf"), filename="r.pdf", content_type="application/pdf")},
        attachments=[FileStorage(stream=BytesIO(b"jpg"), filename="p.jpg", content_type="image/jpeg")],
    )
    api = CompletionRunApi()
    with app.test_request_context(f"/openapi/v1/apps/{_TEST_APP_ID}/completion:run", method="POST"):
        _post_handler(api)(api, _ctx(AppMode.COMPLETION, sqlite_session), app_id=_TEST_APP_ID, body=body)

    # The read transaction ends before the first object-storage write (api/AGENTS.md).
    assert operations == ["commit", "upload", "upload"]
    args = generation.calls[0]["args"]
    assert isinstance(args, dict)
    assert args["inputs"]["doc"] == {
        "transfer_method": "local_file",
        "upload_file_id": "uf-r.pdf",
        "type": FileType.DOCUMENT,
    }
    assert args["files"] == [{"transfer_method": "local_file", "upload_file_id": "uf-p.jpg", "type": FileType.IMAGE}]
    assert args["query"] == ""
    assert {"attachments", "auto_generate_name"}.isdisjoint(args)


def test_chat_route_hints_the_reply_on_message_end(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    message = 'data: {"event": "message", "answer": "hi"}\n\n'
    end = {"event": "message_end", "conversation_id": "c1", "message_id": "m1", "created_at": 1, "id": "m1"}
    end["task_id"] = "t1"
    _generate_stub(monkeypatch, [message, f"data: {json.dumps(end)}\n\n"])
    api = ChatRunApi()
    body = ChatRunPayload(inputs={}, query="hi")
    with app.test_request_context(f"/openapi/v1/apps/{_TEST_APP_ID}/chat:run", method="POST"):
        response = _post_handler(api)(api, _ctx(AppMode.CHAT), app_id=_TEST_APP_ID, body=body)
        chunks = list(response)
    assert chunks[0] == message
    assert json.loads(chunks[1][len("data: ") :])["hints"] == [
        {
            "summary": "Reply in this conversation",
            "op": "run.console_app.chat",
            "input": {"app_id": _TEST_APP_ID, "conversation_id": "c1", "query": None, "inputs": {}},
        }
    ]


def test_chat_route_passes_a_message_end_without_conversation_through(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    end = 'data: {"event": "message_end", "message_id": "m1", "created_at": 1, "id": "m1", "task_id": "t1"}\n\n'
    _generate_stub(monkeypatch, [end])
    api = ChatRunApi()
    body = ChatRunPayload(inputs={}, query="hi")
    with app.test_request_context(f"/openapi/v1/apps/{_TEST_APP_ID}/chat:run", method="POST"):
        response = _post_handler(api)(api, _ctx(AppMode.CHAT), app_id=_TEST_APP_ID, body=body)
        assert list(response) == [end]


def test_draft_runs_do_not_hint_the_form_submit_op() -> None:
    """A draft run's human-input form is a debugger form; the submit op only takes web-app
    forms, so hinting it would send the agent straight into a 403."""
    draft_routes = [
        route
        for route in app_run._RUN_ROUTES
        if route.invoke_from == InvokeFrom.DEBUGGER and not GRAPH_MODES.isdisjoint(route.modes)
    ]
    assert draft_routes
    for route in draft_routes:
        assert app_run._form_layer not in route.hints
        assert "the hints say how to answer the form" in route.summary


def test_translate_names_a_model_that_is_gone() -> None:
    with pytest.raises(BadRequest) as exc:
        with _translate_service_errors():
            raise ModelNotExistError("Model deepseek-chat not exist.")
    assert exc.value.description == "Model deepseek-chat not exist."


@pytest.mark.parametrize(("api", "follows"), [(AdvancedChatDraftRunApi(), UUID_NIL), (AdvancedChatRunApi(), None)])
def test_a_draft_chat_follows_every_earlier_message_of_its_conversation(
    app: Flask, monkeypatch: pytest.MonkeyPatch, unbound_session: Session, api: Resource, follows: str | None
) -> None:
    generation = _generate_stub(monkeypatch, [])
    body = AdvancedChatRunPayload(inputs={}, query="And now?")

    with app.test_request_context("/openapi/v1/apps/app-1/run", method="POST"):
        _post_handler(api)(api, _ctx(AppMode.ADVANCED_CHAT, unbound_session), app_id=_TEST_APP_ID, body=body)

    args = generation.calls[0]["args"]
    assert isinstance(args, dict)
    assert (args["query"], args.get("parent_message_id")) == ("And now?", follows)
