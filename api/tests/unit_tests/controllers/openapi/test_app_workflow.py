import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from io import BytesIO
from typing import Final, Protocol, cast, runtime_checkable

import pytest
from flask import Flask
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import BadRequest, HTTPException, NotFound

from constants.oauth_bearer import TokenType
from controllers.common.errors import PaidPlanRequiredError
from controllers.openapi import app_workflow
from controllers.openapi._errors import (
    DraftInvalid,
    DraftNotFound,
    EndUserAuthInTriggerWorkflow,
    EndUserAuthInWorkflowTool,
    EnvVariableNotFound,
    OpenApiError,
    RunNotFound,
    SecretMaskNotSecret,
    SecretMaskUnknownId,
    TestCredentialsNotReady,
    VersionNotFound,
)
from controllers.openapi._hints import cursor_after, next_page_hint
from controllers.openapi._models import (
    AdvancedChatNodeRunPayload,
    EnvVariableSetPayload,
    NodeRunPayload,
    PublishPayload,
    PublishResponse,
    RestoreResponse,
    RunListQuery,
    RunNodeListQuery,
    VersionListQuery,
    VersionListResponse,
)
from controllers.openapi._upload import UploadParts, file_fields
from controllers.openapi.app_workflow import (
    AppEnvItemApi,
    AppPublishApi,
    AppRunNodeListApi,
    AppVersionListApi,
    AppVersionRestoreApi,
    env_variable_rows,
    run_draft_node,
)
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.subjects import AccountSubject
from core.helper import encrypter
from extensions.ext_application_services import ApplicationServices
from fields.workflow_run_fields import WorkflowRunNodeExecutionListResponse
from graphon.variables import SecretVariable, StringVariable, VariableBase
from models.account import Account, Tenant
from models.enums import AppStatus
from models.model import App, AppMode, IconType
from models.workflow import Workflow, WorkflowRun, WorkflowType
from services.entities.upload_file import FileUploadActor
from services.errors.evaluation import EvaluationDisabledError, EvaluationPlanRequiredError
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow.graph_diff import draft_token
from services.workflow.tool_credentials import (
    WorkflowToolEndUserAuthError,
    WorkflowTriggerEndUserAuthError,
)
from services.workflow_service import WorkflowService
from services.workflow_test_credentials import (
    TestCredentialNotReadyError,
    TestCredentialReadiness,
    TestCredentialState,
    TestCredentialStatus,
)
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever

WORKSPACE_ID = "00000000-0000-4000-8000-000000000001"
APP_ID = "00000000-0000-4000-8000-000000000002"
ACCOUNT_ID = "00000000-0000-4000-8000-000000000003"
VERSION_ID = "00000000-0000-4000-8000-000000000004"


@runtime_checkable
class _EndpointView(Protocol):
    """Structural stand-in for a `view` carrying the attributes `@endpoint` attaches."""

    __handler__: Callable[..., object]


@pytest.fixture(autouse=True)
def _identity_secret_encryption(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep secret variables readable without the workspace key provider."""
    monkeypatch.setattr(encrypter, "encrypt_token", lambda **kwargs: kwargs["token"])
    monkeypatch.setattr(encrypter, "decrypt_token", lambda **kwargs: kwargs["token"])


@pytest.fixture
def knowledge_retrieval(
    monkeypatch: pytest.MonkeyPatch,
    account_application_services: ApplicationServices,
) -> KnowledgeRetriever:
    port = make_knowledge_retriever()
    services = replace(
        account_application_services,
        knowledge=replace(account_application_services.knowledge, retrieval=port),
    )
    monkeypatch.setattr(app_workflow, "application_services", lambda: services)
    return port


def _app_context(session: Session, **view_args: str) -> Context:
    auth = AuthContext(
        token_type=TokenType.OAUTH_ACCOUNT,
        subject_email="tester@example.com",
        subject_issuer="dify:account",
        account_id=uuid.UUID(ACCOUNT_ID),
        client_id="difyctl",
        token_id=uuid.uuid4(),
        expires_at=None,
    )
    ctx = Context(AccountSubject(auth), session, {"app_id": APP_ID, **view_args}, grant_scopes=frozenset())
    ctx._workspace = Tenant(name="w")
    ctx._workspace.id = WORKSPACE_ID
    ctx._app = App(
        id=APP_ID,
        tenant_id=WORKSPACE_ID,
        name="a",
        description="",
        mode=AppMode.WORKFLOW,
        icon_type=IconType.EMOJI,
        icon="robot",
        icon_background="#FFFFFF",
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
    )
    session.add(ctx._app)
    session.commit()
    account = Account(name="tester", email="tester@example.com")
    account.id = ACCOUNT_ID
    ctx._caller = account
    return ctx


def _workflow_service(monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker[Session]) -> WorkflowService:
    """`WorkflowService()` builds its sessions from db.engine, which the bare Flask app these tests run
    under does not have; hand the handlers the real service over the test database instead."""
    service = WorkflowService(session_factory)
    monkeypatch.setattr(app_workflow, "WorkflowService", lambda: service)
    return service


def _workflow(
    *, version: str = Workflow.VERSION_DRAFT, graph: str = "{}", environment_variables: Sequence[VariableBase] = ()
) -> Workflow:
    return Workflow.new(
        tenant_id=WORKSPACE_ID,
        app_id=APP_ID,
        type=WorkflowType.WORKFLOW,
        version=version,
        graph=graph,
        features="{}",
        created_by=ACCOUNT_ID,
        environment_variables=environment_variables,
        conversation_variables=[],
        rag_pipeline_variables=[],
    )


_PUBLISHABLE: Final = json.dumps(
    {"nodes": [{"id": "start", "data": {"type": "start", "title": "Start", "variables": []}}], "edges": []}
)


def _add_draft(session: Session, *, graph: str = "{}", environment_variables: Sequence[VariableBase] = ()) -> Workflow:
    draft = _workflow(graph=graph, environment_variables=environment_variables)
    session.add(draft)
    session.commit()
    return draft


def _env(draft: Workflow) -> list[tuple[str, object, type]]:
    return [(variable.id, variable.value, type(variable)) for variable in draft.environment_variables]


def test_env_variable_view_masks_only_secrets_that_have_a_value() -> None:
    """An empty secret reads back empty, not masked: masking it would claim a value that is not there."""
    secret = SecretVariable(id="s", name="KEY", value="plain", selector=["env", "KEY"])
    empty_secret = SecretVariable(id="e", name="BLANK", value="", selector=["env", "BLANK"])
    plain = StringVariable(id="p", name="URL", value="https://x", selector=["env", "URL"])
    rows = env_variable_rows([secret, empty_secret, plain])
    assert [row.value for row in rows] == [encrypter.full_mask_token(), "", "https://x"]


def test_run_list_hints_the_next_cursor() -> None:
    [hint] = next_page_hint(
        op="get.run",
        path_args={"app_id": "app-1"},
        query=RunListQuery(limit=1),
        page=cursor_after(last_id="run-1", has_more=True),
    )
    assert hint.input == {"app_id": "app-1", "limit": 1, "triggered_from": "debugging", "last_id": "run-1"}


def test_set_env_rejects_mask_for_unknown_id(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Sending the mask for an id that is not a stored secret must not encrypt the
    literal mask into the draft (the bug: it silently succeeded, storing `[__HIDDEN__]`)."""
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session, env_id="unknown-id")
    draft = _add_draft(sqlite_session)

    body = EnvVariableSetPayload(name="KEY", value_type="secret", value=encrypter.full_mask_token())
    api = AppEnvItemApi()
    with app.test_request_context("/openapi/v1/apps/app-1/env/unknown-id", method="PUT"):
        with pytest.raises(SecretMaskUnknownId):
            cast(_EndpointView, api.put).__handler__(api, ctx, "app-1", "unknown-id", body=body)

    assert _env(draft) == []


def test_set_env_accepts_mask_for_a_stored_secret(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """The same mask for an id that *is* a stored secret keeps the existing flow working."""
    stored = SecretVariable(id="s-1", name="KEY", value="plain", selector=["env", "KEY"])
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session, env_id="s-1")
    draft = _add_draft(sqlite_session, environment_variables=[stored])

    body = EnvVariableSetPayload(name="KEY", value_type="secret", value=encrypter.full_mask_token())
    api = AppEnvItemApi()
    with app.test_request_context("/openapi/v1/apps/app-1/env/s-1", method="PUT"):
        cast(_EndpointView, api.put).__handler__(api, ctx, "app-1", "s-1", body=body)

    assert _env(draft) == [("s-1", "plain", SecretVariable)]
    assert draft.updated_by == ACCOUNT_ID


def test_set_env_rejects_the_mask_as_a_plain_value(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Re-typing a stored secret as a string while sending the mask would store the mask text
    and destroy the secret."""
    stored = SecretVariable(id="s-1", name="KEY", value="plain", selector=["env", "KEY"])
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session, env_id="s-1")
    draft = _add_draft(sqlite_session, environment_variables=[stored])

    body = EnvVariableSetPayload(name="KEY", value_type="string", value=encrypter.full_mask_token())
    api = AppEnvItemApi()
    with app.test_request_context("/openapi/v1/apps/app-1/env/s-1", method="PUT"):
        with pytest.raises(SecretMaskNotSecret):
            cast(_EndpointView, api.put).__handler__(api, ctx, "app-1", "s-1", body=body)

    assert _env(draft) == [("s-1", "plain", SecretVariable)]


def test_set_env_without_a_draft_is_not_found(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session, env_id="e-1")

    body = EnvVariableSetPayload(name="KEY", value_type="string", value="v")
    api = AppEnvItemApi()
    with app.test_request_context("/openapi/v1/apps/app-1/env/e-1", method="PUT"):
        with pytest.raises(DraftNotFound):
            cast(_EndpointView, api.put).__handler__(api, ctx, "app-1", "e-1", body=body)

    assert sqlite_session.scalars(select(Workflow)).all() == []


def test_delete_env_without_a_draft_is_not_found(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session, env_id="e-1")

    api = AppEnvItemApi()
    with app.test_request_context("/openapi/v1/apps/app-1/env/e-1", method="DELETE"):
        with pytest.raises(DraftNotFound):
            cast(_EndpointView, api.delete).__handler__(api, ctx, "app-1", "e-1")

    assert sqlite_session.scalars(select(Workflow)).all() == []


def test_delete_env_with_an_unknown_id_is_not_found(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """An unknown id must not report success while deleting nothing."""
    stored = StringVariable(id="e-1", name="KEY", value="v", selector=["env", "KEY"])
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session, env_id="typo")
    draft = _add_draft(sqlite_session, environment_variables=[stored])

    api = AppEnvItemApi()
    with app.test_request_context("/openapi/v1/apps/app-1/env/typo", method="DELETE"):
        with pytest.raises(EnvVariableNotFound):
            cast(_EndpointView, api.delete).__handler__(api, ctx, "app-1", "typo")

    assert _env(draft) == [("e-1", "v", StringVariable)]


def test_delete_env_removes_a_stored_variable(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    stored = StringVariable(id="e-1", name="KEY", value="v", selector=["env", "KEY"])
    kept = StringVariable(id="e-2", name="URL", value="https://x", selector=["env", "URL"])
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session, env_id="e-1")
    draft = _add_draft(sqlite_session, environment_variables=[stored, kept])

    api = AppEnvItemApi()
    with app.test_request_context("/openapi/v1/apps/app-1/env/e-1", method="DELETE"):
        cast(_EndpointView, api.delete).__handler__(api, ctx, "app-1", "e-1")

    assert _env(draft) == [("e-2", "https://x", StringVariable)]


def test_set_env_payload_rejects_a_value_type_the_console_does_not_allow() -> None:
    with pytest.raises(ValidationError):
        EnvVariableSetPayload(name="KEY", value_type="boolean", value=True)


def test_restore_rejects_a_garbage_version_id(app: Flask, sqlite_session: Session) -> None:
    api = AppVersionRestoreApi()
    ctx = _app_context(sqlite_session, version_id="not-a-uuid")
    with app.test_request_context("/openapi/v1/apps/app-1/versions/not-a-uuid:restore", method="POST"):
        with pytest.raises(VersionNotFound):
            cast(_EndpointView, api.post).__handler__(api, ctx, "app-1", "not-a-uuid")


def test_version_list_excludes_the_draft(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session)
    _add_draft(sqlite_session)
    published = _workflow(version=Workflow.version_from_datetime(datetime(2026, 10, 1, 12, 0, 0)))
    sqlite_session.add(published)
    sqlite_session.commit()
    ctx.app.workflow_id = published.id

    api = AppVersionListApi()
    with app.test_request_context("/openapi/v1/apps/app-1/versions"):
        response = cast(_EndpointView, api.get).__handler__(api, ctx, "app-1", query=VersionListQuery())

    assert [row.id for row in cast(VersionListResponse, response).data] == [published.id]


def test_restore_returns_the_hash_an_import_checks(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)
    restored = _workflow(graph=_branch_skipping_graph())
    monkeypatch.setattr(service, "restore_published_workflow_to_draft", lambda **_kwargs: restored)
    version_id = "11111111-1111-4111-8111-111111111111"
    ctx = _app_context(sqlite_session, version_id=version_id)

    api = AppVersionRestoreApi()
    with app.test_request_context(f"/openapi/v1/apps/app-1/versions/{version_id}:restore", method="POST"):
        response = cast(_EndpointView, api.post).__handler__(api, ctx, "app-1", version_id)

    assert cast(RestoreResponse, response).draft_hash == draft_token(restored)


def _run_nodes(ctx: Context, run_id: str, query: RunNodeListQuery) -> object:
    api = AppRunNodeListApi()
    return cast(_EndpointView, api.get).__handler__(api, ctx, "app-1", run_id, query=query)


def test_run_node_list_is_not_found_for_a_run_of_another_app(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    account_application_services: ApplicationServices,
) -> None:
    """Match describe: an unknown run is a 404, not an empty step list."""
    monkeypatch.setattr(app_workflow, "application_services", lambda: account_application_services)
    step_reads: list[object] = []
    monkeypatch.setattr(
        account_application_services.workflow_runs,
        "get_workflow_run_node_executions",
        lambda *args, **kwargs: step_reads.append((args, kwargs)),
    )
    run_id = "11111111-1111-4111-8111-111111111111"
    ctx = _app_context(sqlite_session, run_id=run_id)

    with app.test_request_context(f"/openapi/v1/apps/app-1/runs/{run_id}/nodes"):
        with pytest.raises(RunNotFound):
            _run_nodes(ctx, run_id, RunNodeListQuery())

    assert step_reads == []


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        pytest.param({}, [("ask", {"q": "a"}, None), ("send", {"q": "b"}, None)], id="everything"),
        pytest.param({"node_id": "send"}, [("send", {"q": "b"}, None)], id="one step"),
        pytest.param({"brief": True}, [("ask", None, True), ("send", None, True)], id="brief"),
        pytest.param({"node_id": "other"}, [], id="a step that did not run"),
    ],
)
def test_run_node_list_narrows_a_long_run(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    account_application_services: ApplicationServices,
    query: dict[str, object],
    expected: list[tuple[str, dict[str, str] | None, bool | None]],
) -> None:
    @dataclass
    class _Step:
        id: str
        node_id: str
        inputs_dict: dict[str, str]
        status: str = "succeeded"

    steps = [_Step("1", "ask", {"q": "a"}), _Step("2", "send", {"q": "b"})]
    monkeypatch.setattr(app_workflow, "application_services", lambda: account_application_services)
    monkeypatch.setattr(app_workflow, "_require_run", lambda _ctx, _run_id: WorkflowRun(id="run-1"))
    monkeypatch.setattr(
        account_application_services.workflow_runs, "get_workflow_run_node_executions", lambda *_args, **_kwargs: steps
    )
    ctx = _app_context(sqlite_session, run_id="run-1")

    with app.test_request_context("/openapi/v1/apps/app-1/runs/run-1/nodes"):
        response = _run_nodes(ctx, "run-1", RunNodeListQuery.model_validate(query))

    assert isinstance(response, WorkflowRunNodeExecutionListResponse)
    rows = response.data
    assert [(row.node_id, row.inputs, row.inputs_truncated) for row in rows] == expected
    assert {row.status for row in rows} <= {"succeeded"}


@pytest.mark.parametrize("payload_cls", [NodeRunPayload, AdvancedChatNodeRunPayload])
def test_node_run_payload_accepts_files_and_forbids_attachments(payload_cls: type[NodeRunPayload]) -> None:
    assert payload_cls.model_validate({"inputs": {}, "files": None}).files is None
    with pytest.raises(ValidationError):
        payload_cls.model_validate({"attachments": []})


def _code_node_graph(node_id: str) -> str:
    return json.dumps({"nodes": [{"id": node_id, "data": {"type": "code"}}], "edges": []})


def _upload_part() -> FileStorage:
    return FileStorage(stream=BytesIO(b"doc"), filename="doc.txt", content_type="text/plain")


def test_run_draft_node_merges_local_files_into_the_inputs(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session)
    _add_draft(sqlite_session, graph=_code_node_graph("n1"))
    merges: list[tuple[object, ...]] = []

    def merge_files(
        inputs: object,
        files: object,
        *,
        actor: FileUploadActor,
        tenant_id: str,
    ) -> dict[str, object]:
        merges.append((inputs, files, actor, tenant_id))
        return {"x": 1, "doc": {"id": "file-1"}}

    node_runs: list[dict[str, object]] = []
    monkeypatch.setattr(app_workflow, "merge_files", merge_files)
    monkeypatch.setattr(service, "run_draft_workflow_node", lambda **kwargs: node_runs.append(kwargs))
    monkeypatch.setattr(app_workflow, "node_execution_response_source", lambda *_args, **_kwargs: {"id": "e-1"})
    parts: UploadParts = {"doc": _upload_part()}

    run_draft_node(ctx, "n1", inputs={"x": 1}, query="", files=parts)

    assert merges == [
        (
            {"x": 1},
            parts,
            FileUploadActor(id=ctx.caller.id, creator_role=ctx.subject.caller_role),
            ctx.workspace.id,
        )
    ]
    assert [run["user_inputs"] for run in node_runs] == [{"x": 1, "doc": {"id": "file-1"}}]
    assert node_runs[0]["knowledge_retrieval"] is knowledge_retrieval
    assert node_runs[0]["reject_unread_inputs"] is True


@pytest.mark.usefixtures("knowledge_retrieval")
def test_run_draft_node_lists_unready_test_credentials(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session)
    _add_draft(sqlite_session, graph=_code_node_graph("n1"))
    readiness = TestCredentialReadiness(
        credentials=(
            TestCredentialState(
                node_id="n1", node_ids=("n1",), credential_id=None, check=None, status=TestCredentialStatus.DISCONNECTED
            ),
        )
    )

    def run(**_kwargs: object) -> None:
        raise TestCredentialNotReadyError(readiness)

    monkeypatch.setattr(service, "run_draft_workflow_node", run)

    with pytest.raises(TestCredentialsNotReady) as exc:
        run_draft_node(ctx, "n1", inputs={}, query="")

    assert [(detail.type, detail.loc) for detail in exc.value.details or []] == [
        ("disconnected", ["credentials", "n1"])
    ]


def test_node_run_payloads_take_files_as_multipart_parts() -> None:
    assert file_fields(NodeRunPayload) == {"files"}
    assert file_fields(AdvancedChatNodeRunPayload) == {"files"}


@pytest.mark.parametrize(("with_files", "ends_transaction"), [(True, True), (False, False)])
def test_run_draft_node_ends_the_read_transaction_before_uploading(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    with_files: bool,
    ends_transaction: bool,
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)
    ctx = _app_context(sqlite_session)
    _add_draft(sqlite_session, graph=_code_node_graph("n1"))
    names: list[str] = []
    monkeypatch.setattr(app_workflow, "end_read_transaction", lambda _session: names.append("end"))

    def merge_files(inputs: dict[str, object], *_args: object, **_kwargs: object) -> dict[str, object]:
        names.append("merge")
        return inputs

    monkeypatch.setattr(app_workflow, "merge_files", merge_files)
    node_runs: list[dict[str, object]] = []
    monkeypatch.setattr(service, "run_draft_workflow_node", lambda **kwargs: node_runs.append(kwargs))
    monkeypatch.setattr(app_workflow, "node_execution_response_source", lambda *_args, **_kwargs: {"id": "e-1"})
    files: UploadParts | None = {"doc": _upload_part()} if with_files else None

    run_draft_node(ctx, "n1", inputs={}, query="", files=files)

    assert names == (["end", "merge"] if ends_transaction else ["merge"])
    assert node_runs[0]["knowledge_retrieval"] is knowledge_retrieval


def _branch_skipping_graph() -> str:
    return json.dumps(
        {
            "nodes": [
                {"id": "start", "data": {"type": "start"}},
                {"id": "branch", "data": {"type": "if-else"}},
                {"id": "producer", "data": {"type": "code", "title": "Producer"}},
                {"id": "consumer", "data": {"type": "answer", "title": "Consumer", "answer": "{{#producer.text#}}"}},
            ],
            "edges": [
                {"source": "start", "target": "branch"},
                {"source": "branch", "target": "producer", "sourceHandle": "true"},
                {"source": "branch", "target": "consumer", "sourceHandle": "false"},
            ],
        }
    )


def _published_version(graph: str) -> Workflow:
    version = _workflow(version=Workflow.version_from_datetime(datetime(2026, 10, 1, 12, 0, 0)), graph=graph)
    version.id = VERSION_ID
    version.created_at = datetime(2026, 10, 1, 12, 0, 0)
    return version


@pytest.mark.parametrize("graph", ["{}", "{", ""], ids=["clean", "invalid-json", "empty"])
def test_publish_points_the_app_at_the_new_version(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    graph: str,
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)
    publishes: list[dict[str, object]] = []

    def publish_workflow(**kwargs: object) -> Workflow:
        publishes.append(kwargs)
        return _published_version(graph)

    monkeypatch.setattr(service, "publish_workflow", publish_workflow)
    _add_draft(sqlite_session, graph=_PUBLISHABLE)
    ctx = _app_context(sqlite_session)

    api = AppPublishApi()
    with app.test_request_context("/openapi/v1/apps/app-1:publish", method="POST"):
        response = cast(_EndpointView, api.post).__handler__(api, ctx, "app-1", body=PublishPayload(marked_name="v2"))

    stored_app = sqlite_session.get(App, APP_ID)
    assert stored_app is not None
    assert [publish["marked_name"] for publish in publishes] == ["v2"]
    assert (stored_app.workflow_id, stored_app.updated_by) == (VERSION_ID, ACCOUNT_ID)
    assert stored_app.updated_at is not None
    assert cast(PublishResponse, response).version_id == VERSION_ID
    assert cast(PublishResponse, response).warning is None


def test_publish_warns_about_references_to_a_skipped_branch(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)
    monkeypatch.setattr(service, "publish_workflow", lambda **_kwargs: _published_version(_branch_skipping_graph()))
    _add_draft(sqlite_session, graph=_PUBLISHABLE)
    ctx = _app_context(sqlite_session)

    api = AppPublishApi()
    with app.test_request_context("/openapi/v1/apps/app-1:publish", method="POST"):
        response = cast(_EndpointView, api.post).__handler__(api, ctx, "app-1", body=PublishPayload())

    warning = cast(PublishResponse, response).warning
    assert warning is not None
    assert "Consumer" in warning
    assert "Producer" in warning


def test_publish_refusal_is_a_bad_request(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)

    def publish_workflow(**_kwargs: object) -> Workflow:
        raise ValueError("Node l (llm): Missing provider or model configuration")

    monkeypatch.setattr(service, "publish_workflow", publish_workflow)
    _add_draft(sqlite_session, graph=_PUBLISHABLE)
    ctx = _app_context(sqlite_session)

    api = AppPublishApi()
    with app.test_request_context("/openapi/v1/apps/app-1:publish", method="POST"):
        with pytest.raises(BadRequest, match="Missing provider"):
            cast(_EndpointView, api.post).__handler__(api, ctx, "app-1", body=PublishPayload())

    stored_app = sqlite_session.get(App, APP_ID)
    assert stored_app is not None
    assert stored_app.workflow_id is None


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (WorkflowTriggerEndUserAuthError("node-a"), EndUserAuthInTriggerWorkflow),
        (WorkflowToolEndUserAuthError("node-a"), EndUserAuthInWorkflowTool),
    ],
)
def test_publish_refusal_names_the_end_user_auth_mutual_exclusion(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    raised: ValueError,
    expected: type[OpenApiError],
) -> None:
    """Both publish-time EndUser restrictions answer with their own code and a way out."""
    service = _workflow_service(monkeypatch, sqlite_session_factory)

    def publish_workflow(**_kwargs: object) -> Workflow:
        raise raised

    monkeypatch.setattr(service, "publish_workflow", publish_workflow)
    _add_draft(sqlite_session, graph=_PUBLISHABLE)
    ctx = _app_context(sqlite_session)
    api = AppPublishApi()

    endpoint_view: object = type(api).post
    assert isinstance(endpoint_view, _EndpointView)
    with app.test_request_context("/openapi/v1/apps/app-1:publish", method="POST"):
        with pytest.raises(expected) as exc:
            endpoint_view.__handler__(api, ctx, "app-1", body=PublishPayload())

    assert str(raised) in str(exc.value.description)
    assert exc.value.hint is not None


@pytest.mark.parametrize(
    ("service_error", "http_error"),
    [(EvaluationPlanRequiredError, PaidPlanRequiredError), (EvaluationDisabledError, NotFound)],
)
def test_publish_evaluator_maps_evaluation_denial(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    service_error: type[Exception],
    http_error: type[HTTPException],
) -> None:
    service = _workflow_service(monkeypatch, sqlite_session_factory)

    def publish_workflow(**_kwargs: object) -> Workflow:
        raise service_error()

    monkeypatch.setattr(service, "publish_workflow", publish_workflow)
    _add_draft(sqlite_session, graph=_PUBLISHABLE)
    ctx = _app_context(sqlite_session)
    api = AppPublishApi()

    endpoint_view: object = type(api).post
    assert isinstance(endpoint_view, _EndpointView)
    with app.test_request_context("/openapi/v1/apps/app-1:publish", method="POST"):
        with pytest.raises(http_error):
            endpoint_view.__handler__(api, ctx, "app-1", body=PublishPayload())


def test_publish_refuses_a_draft_with_errors_and_lists_them(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _workflow_service(monkeypatch, sqlite_session_factory)
    nodes = [{"id": "ask", "data": {"type": "llm", "title": "Ask"}}]
    _add_draft(sqlite_session, graph=json.dumps({"nodes": nodes, "edges": []}))
    ctx = _app_context(sqlite_session)

    api = AppPublishApi()
    endpoint_view: object = type(api).post
    assert isinstance(endpoint_view, _EndpointView)
    with app.test_request_context("/openapi/v1/apps/app-1:publish", method="POST"):
        with pytest.raises(DraftInvalid) as refused:
            endpoint_view.__handler__(api, ctx, "app-1", body=PublishPayload())

    assert refused.value.details
    assert [hint.op for hint in refused.value.hints or []] == ["check.console_app.release"]
    stored_app = sqlite_session.get(App, APP_ID)
    assert stored_app is not None
    assert stored_app.workflow_id is None
