"""Draft-variable routes of apps, snippets and pipelines through real admission, composition and SQLite."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache
from http import HTTPStatus
from typing import override
from uuid import uuid4

import pytest
from Crypto.PublicKey import RSA
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from flask_restx import Resource
from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from constants import HEADER_NAME_CSRF_TOKEN
from controllers.console.app import workflow_draft_variable
from controllers.console.datasets.rag_pipeline import rag_pipeline_draft_variable
from controllers.console.snippets import snippet_workflow_draft_variable
from controllers.console.wraps import _is_setup_completed
from core.helper import encrypter
from enums import DeploymentEdition, WorkflowKind
from extensions.ext_application_services import build_application_services
from extensions.ext_key_provider import key_provider_manager
from extensions.ext_login import DifyLoginManager, bind_account_loader, load_user_from_request, unauthorized_handler
from extensions.ext_redis import RedisClientWrapper
from factories import variable_factory
from graphon.variables.segments import IntegerSegment, Segment, StringSegment
from libs import gmpy2_pkcs10aep_cipher
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.key_providers.rsa_key_provider import RSAKeyProvider
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models import Account, DifySetup, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole
from models.dataset import Pipeline
from models.engine import db
from models.model import App, AppMode
from models.snippet import CustomizedSnippet
from models.workflow import Workflow, WorkflowDraftVariable
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_workflow

_DRAFT = "workflows/draft"


@dataclass(frozen=True)
class _Owner:
    """One kind of draft owner: its route prefix, resources and the code of its not-found answer."""

    name: str
    prefix: str
    parameter: str
    not_found_code: str
    workflow_kind: WorkflowKind
    collection: type[Resource]
    node: type[Resource]
    variable: type[Resource]
    reset: type[Resource]
    system: type[Resource]
    environment: type[Resource]
    conversation: type[Resource] | None

    def routes(self) -> list[tuple[type[Resource], str]]:
        base = f"/{self.prefix}/<uuid:{self.parameter}>/{_DRAFT}"
        routes = [
            (self.collection, f"{base}/variables"),
            (self.node, f"{base}/nodes/<string:node_id>/variables"),
            (self.variable, f"{base}/variables/<uuid:variable_id>"),
            (self.reset, f"{base}/variables/<uuid:variable_id>/reset"),
            (self.system, f"{base}/system-variables"),
            (self.environment, f"{base}/environment-variables"),
        ]
        if self.conversation is not None:
            routes.append((self.conversation, f"{base}/conversation-variables"))
        return routes


_APP = _Owner(
    name="app",
    prefix="apps",
    parameter="app_id",
    not_found_code="app_not_found",
    workflow_kind=WorkflowKind.STANDARD,
    collection=workflow_draft_variable.WorkflowVariableCollectionApi,
    node=workflow_draft_variable.NodeVariableCollectionApi,
    variable=workflow_draft_variable.VariableApi,
    reset=workflow_draft_variable.VariableResetApi,
    system=workflow_draft_variable.SystemVariableCollectionApi,
    environment=workflow_draft_variable.EnvironmentVariableCollectionApi,
    conversation=workflow_draft_variable.ConversationVariableCollectionApi,
)
_SNIPPET = _Owner(
    name="snippet",
    prefix="snippets",
    parameter="snippet_id",
    not_found_code="not_found",
    workflow_kind=WorkflowKind.SNIPPET,
    collection=snippet_workflow_draft_variable.SnippetWorkflowVariableCollectionApi,
    node=snippet_workflow_draft_variable.SnippetNodeVariableCollectionApi,
    variable=snippet_workflow_draft_variable.SnippetVariableApi,
    reset=snippet_workflow_draft_variable.SnippetVariableResetApi,
    system=snippet_workflow_draft_variable.SnippetSystemVariableCollectionApi,
    environment=snippet_workflow_draft_variable.SnippetEnvironmentVariableCollectionApi,
    conversation=snippet_workflow_draft_variable.SnippetConversationVariableCollectionApi,
)
_PIPELINE = _Owner(
    name="pipeline",
    prefix="rag/pipelines",
    parameter="pipeline_id",
    not_found_code="pipeline_not_found",
    workflow_kind=WorkflowKind.STANDARD,
    collection=rag_pipeline_draft_variable.RagPipelineVariableCollectionApi,
    node=rag_pipeline_draft_variable.RagPipelineNodeVariableCollectionApi,
    variable=rag_pipeline_draft_variable.RagPipelineVariableApi,
    reset=rag_pipeline_draft_variable.RagPipelineVariableResetApi,
    system=rag_pipeline_draft_variable.RagPipelineSystemVariableCollectionApi,
    environment=rag_pipeline_draft_variable.RagPipelineEnvironmentVariableCollectionApi,
    conversation=None,
)
_OWNERS = (_APP, _SNIPPET, _PIPELINE)
_each_owner = pytest.mark.parametrize("owner", _OWNERS, ids=lambda owner: owner.name)


@dataclass(frozen=True)
class _Harness:
    client: FlaskClient
    session_factory: sessionmaker[Session]
    account_id: str
    tenant_id: str
    headers: dict[str, str]

    def create_owner(
        self, owner: _Owner, *, tenant_id: str | None = None, mode: AppMode = AppMode.ADVANCED_CHAT
    ) -> str:
        tenant = tenant_id or self.tenant_id
        with self.session_factory.begin() as session:
            row: App | CustomizedSnippet | Pipeline
            if owner is _APP:
                row = App(
                    tenant_id=tenant,
                    name="Draft app",
                    mode=mode,
                    created_by=self.account_id,
                    maintainer=self.account_id,
                    enable_api=True,
                    enable_site=True,
                )
            elif owner is _SNIPPET:
                row = CustomizedSnippet(tenant_id=tenant, name="Draft snippet", type="node")
            else:
                row = Pipeline(tenant_id=tenant, name="Draft pipeline")
            session.add(row)
            session.flush()
            return row.id

    def create_draft(self, owner: _Owner, owner_id: str) -> str:
        workflow_row = make_workflow(
            tenant_id=self.tenant_id,
            app_id=owner_id,
            kind=owner.workflow_kind,
            created_by=self.account_id,
            conversation_variables=[
                variable_factory.build_conversation_variable_from_mapping(
                    {"id": str(uuid4()), "name": "topic", "value_type": "string", "value": "default"}
                )
            ],
            environment_variables=[
                variable_factory.build_environment_variable_from_mapping(
                    {"id": str(uuid4()), "name": "region", "value_type": "string", "value": "eu"}
                )
            ],
        )
        with self.session_factory.begin() as session:
            session.add(workflow_row)
            session.flush()
            return workflow_row.id

    def add_variable(
        self,
        owner_id: str,
        value: Segment,
        *,
        name: str = "text",
        node_id: str = "llm",
        user_id: str | None = None,
        editable: bool = True,
        file_id: str | None = None,
    ) -> str:
        variable = WorkflowDraftVariable.new_node_variable(
            app_id=owner_id,
            user_id=user_id or self.account_id,
            node_id=node_id,
            name=name,
            value=value,
            node_execution_id=str(uuid4()),
            editable=editable,
            file_id=file_id,
        )
        return self._add(variable)

    def add_system_variable(self, owner_id: str, name: str = "query") -> str:
        return self._add(
            WorkflowDraftVariable.new_sys_variable(
                app_id=owner_id,
                user_id=self.account_id,
                name=name,
                value=StringSegment(value="hello"),
                node_execution_id=str(uuid4()),
                editable=True,
            )
        )

    def set_role(self, role: TenantAccountRole) -> None:
        with self.session_factory.begin() as session:
            membership = session.scalars(
                select(TenantAccountJoin).where(TenantAccountJoin.account_id == self.account_id)
            ).one()
            membership.role = role

    def request(
        self, method: str, owner: _Owner, owner_id: str, path: str, *, json: dict[str, object] | None = None
    ) -> TestResponse:
        return self.client.open(
            f"/console/api/{owner.prefix}/{owner_id}/{_DRAFT}/{path}", method=method, headers=self.headers, json=json
        )

    def variable_exists(self, variable_id: str) -> bool:
        with self.session_factory() as session:
            return session.get(WorkflowDraftVariable, variable_id) is not None

    def _add(self, variable: WorkflowDraftVariable) -> str:
        with self.session_factory.begin() as session:
            session.add(variable)
            session.flush()
            return variable.id


@pytest.fixture(scope="module")
def _draft_variable_app() -> Flask:
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    login_manager = DifyLoginManager()
    login_manager.request_loader(load_user_from_request)
    login_manager.unauthorized_handler(unauthorized_handler)
    login_manager.init_app(app)
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    for owner in _OWNERS:
        for resource, route in owner.routes():
            api.add_resource(resource, route)
    app.register_blueprint(blueprint)
    return app


@pytest.fixture
def harness(
    _draft_variable_app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_Harness]:
    with (
        Redis() as redis_client,
        config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
            RBAC_ENABLED=False,
            LOGIN_DISABLED=False,
            INIT_PASSWORD="",
            SECRET_KEY="draft-variable-http-test-secret-32-bytes",
        ),
    ):
        app = _draft_variable_app
        engine = sqlite_session_factory.kw["bind"]
        monkeypatch.setitem(app.config, "SQLALCHEMY_DATABASE_URI", str(engine.url))
        monkeypatch.setitem(db._app_engines, app, {None: engine})
        redis = RedisClientWrapper()
        redis.initialize(redis_client)
        services = build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=redis,
        )
        monkeypatch.setitem(app.extensions, "application_services", services)
        bind_account_loader(app, services.accounts.identity.load_user)

        now = naive_utc_now()
        with sqlite_session_factory.begin() as session:
            account = Account(
                email="drafts@example.com", name="Draft editor", status=AccountStatus.ACTIVE, initialized_at=now
            )
            account.last_active_at = now
            tenant = Tenant(name="Draft workspace")
            session.add_all([account, tenant, DifySetup(version="test")])
            session.flush()
            session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.EDITOR, current=True
                )
            )
            account_id, tenant_id = account.id, tenant.id

        with app.app_context():
            _is_setup_completed.reset_success()
            assert _is_setup_completed()
            db.session.remove()

        client = app.test_client()
        csrf_token = generate_csrf_token(account_id)
        client.set_cookie(_real_cookie_name("csrf_token"), csrf_token)
        headers = {
            "Authorization": f"Bearer {PassportService().issue({'user_id': account_id})}",
            HEADER_NAME_CSRF_TOKEN: csrf_token,
        }
        try:
            yield _Harness(client, sqlite_session_factory, account_id, tenant_id, headers)
        finally:
            _is_setup_completed.reset_success()
            with app.app_context():
                db.session.remove()


def _every_operation(harness: _Harness, owner: _Owner, owner_id: str) -> list[Callable[[], TestResponse]]:
    variable_id = str(uuid4())
    operations: list[Callable[[], TestResponse]] = [
        lambda: harness.request("GET", owner, owner_id, "variables"),
        lambda: harness.request("DELETE", owner, owner_id, "variables"),
        lambda: harness.request("GET", owner, owner_id, "nodes/llm/variables"),
        lambda: harness.request("DELETE", owner, owner_id, "nodes/llm/variables"),
        lambda: harness.request("GET", owner, owner_id, f"variables/{variable_id}"),
        lambda: harness.request("PATCH", owner, owner_id, f"variables/{variable_id}", json={"name": "renamed"}),
        lambda: harness.request("DELETE", owner, owner_id, f"variables/{variable_id}"),
        lambda: harness.request("PUT", owner, owner_id, f"variables/{variable_id}/reset"),
        lambda: harness.request("GET", owner, owner_id, "system-variables"),
        lambda: harness.request("GET", owner, owner_id, "environment-variables"),
    ]
    if owner.conversation is not None:
        operations.append(lambda: harness.request("GET", owner, owner_id, "conversation-variables"))
    return operations


@_each_owner
@pytest.mark.parametrize("visibility", ["missing", "other-workspace"])
def test_every_operation_reports_an_owner_outside_the_workspace(
    harness: _Harness, owner: _Owner, visibility: str
) -> None:
    owner_id = str(uuid4()) if visibility == "missing" else harness.create_owner(owner, tenant_id=str(uuid4()))

    for operation in _every_operation(harness, owner, owner_id):
        response = operation()
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.get_json()["code"] == owner.not_found_code


@_each_owner
@pytest.mark.parametrize("role", [TenantAccountRole.NORMAL, TenantAccountRole.DATASET_OPERATOR])
def test_non_editors_are_rejected_before_the_owner_is_looked_up(
    harness: _Harness, owner: _Owner, role: TenantAccountRole
) -> None:
    harness.set_role(role)

    for owner_id in (harness.create_owner(owner), str(uuid4())):
        for operation in _every_operation(harness, owner, owner_id):
            assert operation().status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize("mode", [AppMode.CHAT, AppMode.COMPLETION, AppMode.AGENT_CHAT])
def test_app_operations_only_serve_chatflow_and_workflow_apps(harness: _Harness, mode: AppMode) -> None:
    app_id = harness.create_owner(_APP, mode=mode)

    response = harness.request("GET", _APP, app_id, "system-variables")

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.get_json()["code"] == "app_not_found"
    assert "App mode is not in the supported list" in response.get_json()["message"]


@_each_owner
def test_listing_all_variables_needs_a_draft_workflow_and_pages_without_values(
    harness: _Harness, owner: _Owner
) -> None:
    owner_id = harness.create_owner(owner)
    variable_id = harness.add_variable(owner_id, StringSegment(value="mine"))
    harness.add_variable(owner_id, StringSegment(value="theirs"), user_id=str(uuid4()))

    missing = harness.request("GET", owner, owner_id, "variables")
    assert (missing.status_code, missing.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "draft_workflow_not_exist")

    harness.create_draft(owner, owner_id)
    response = harness.request("GET", owner, owner_id, "variables?page=1&limit=20")

    assert response.status_code == HTTPStatus.OK
    assert response.get_json() == {
        "items": [
            {
                "id": variable_id,
                "type": "node",
                "name": "text",
                "description": "",
                "selector": ["llm", "text"],
                "value_type": "string",
                "edited": False,
                "visible": True,
                "is_truncated": False,
            }
        ],
        "total": 1,
    }


@_each_owner
def test_node_operations_reject_the_reserved_node_identifiers(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    system_variable = harness.add_system_variable(owner_id)

    for method in ("GET", "DELETE"):
        for node_id in ("sys", "conversation"):
            response = harness.request(method, owner, owner_id, f"nodes/{node_id}/variables")
            assert (response.status_code, response.get_json()["code"]) == (HTTPStatus.BAD_REQUEST, "invalid_param")
            assert f"node_id={node_id}" in response.get_json()["message"]
    assert harness.variable_exists(system_variable)


@_each_owner
def test_a_member_reads_edits_and_deletes_a_node_variable(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    variable_id = harness.add_variable(owner_id, IntegerSegment(value=1), name="count")
    path = f"variables/{variable_id}"

    listed = harness.request("GET", owner, owner_id, "nodes/llm/variables").get_json()
    assert [(item["id"], item["value"]) for item in listed["items"]] == [(variable_id, 1)]

    unchanged = harness.request("PATCH", owner, owner_id, path, json={})
    assert (unchanged.status_code, unchanged.get_json()["edited"]) == (HTTPStatus.OK, False)

    edited = harness.request("PATCH", owner, owner_id, path, json={"name": "total", "value": 5})
    assert edited.status_code == HTTPStatus.OK
    body = edited.get_json()
    assert (body["name"], body["value"], body["edited"], body["full_content"]) == ("total", 5, True, None)
    assert harness.request("GET", owner, owner_id, path).get_json() == body

    mismatch = harness.request("PATCH", owner, owner_id, path, json={"value": "five"})
    assert (mismatch.status_code, mismatch.get_json()["code"]) == (HTTPStatus.BAD_REQUEST, "invalid_param")

    assert harness.request("DELETE", owner, owner_id, path).status_code == HTTPStatus.NO_CONTENT
    gone = harness.request("GET", owner, owner_id, path)
    assert (gone.status_code, gone.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "not_found")
    assert gone.get_json()["message"] == f"variable not found, id={variable_id}"


@_each_owner
def test_another_members_variable_is_not_found(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    harness.create_draft(owner, owner_id)
    variable_id = harness.add_variable(owner_id, StringSegment(value="theirs"), user_id=str(uuid4()))

    for method, suffix in (("GET", ""), ("PATCH", ""), ("DELETE", ""), ("PUT", "/reset")):
        response = harness.request(method, owner, owner_id, f"variables/{variable_id}{suffix}", json={"name": "x"})
        assert (response.status_code, response.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "not_found")
    assert harness.variable_exists(variable_id)


@_each_owner
def test_editing_a_read_only_variable_is_an_invalid_request(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    variable_id = harness.add_variable(owner_id, StringSegment(value="fixed"), editable=False)

    response = harness.request("PATCH", owner, owner_id, f"variables/{variable_id}", json={"value": "changed"})

    assert (response.status_code, response.get_json()["code"]) == (HTTPStatus.BAD_REQUEST, "invalid_param")
    assert response.get_json()["message"] == f"variable not support updating, id={variable_id}"


@_each_owner
def test_a_variable_whose_stored_full_content_is_gone_is_an_invalid_request(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    variable_id = harness.add_variable(owner_id, StringSegment(value="tr..."), file_id=str(uuid4()))

    response = harness.request("GET", owner, owner_id, f"variables/{variable_id}")

    assert (response.status_code, response.get_json()["code"]) == (HTTPStatus.BAD_REQUEST, "invalid_param")
    assert response.get_json()["message"] == (
        f"The stored value of the variable cannot be read, id={variable_id}: the record of its full content is missing"
    )


@_each_owner
def test_reset_needs_a_draft_and_removes_a_variable_without_a_source(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    variable_id = harness.add_variable(owner_id, StringSegment(value="orphan"))
    path = f"variables/{variable_id}/reset"

    missing = harness.request("PUT", owner, owner_id, path)
    assert (missing.status_code, missing.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "not_found")
    assert missing.get_json()["message"] == f"Draft workflow not found, {owner.parameter}={owner_id}"

    harness.create_draft(owner, owner_id)
    removed = harness.request("PUT", owner, owner_id, path)

    assert (removed.status_code, removed.data) == (HTTPStatus.NO_CONTENT, b"")
    assert not harness.variable_exists(variable_id)


@_each_owner
def test_delete_all_removes_only_the_members_variables(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    mine = harness.add_variable(owner_id, StringSegment(value="mine"))
    theirs = harness.add_variable(owner_id, StringSegment(value="theirs"), user_id=str(uuid4()))

    assert harness.request("DELETE", owner, owner_id, "variables").status_code == HTTPStatus.NO_CONTENT

    assert (harness.variable_exists(mine), harness.variable_exists(theirs)) == (False, True)


@_each_owner
def test_environment_variables_come_from_the_draft_definition(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)

    missing = harness.request("GET", owner, owner_id, "environment-variables")
    assert (missing.status_code, missing.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "draft_workflow_not_exist")

    harness.create_draft(owner, owner_id)
    (item,) = harness.request("GET", owner, owner_id, "environment-variables").get_json()["items"]

    assert {key: item[key] for key in ("type", "name", "selector", "value_type", "value")} == {
        "type": "env",
        "name": "region",
        "selector": ["env", "region"],
        "value_type": "string",
        "value": "eu",
    }
    assert (item["edited"], item["visible"], item["editable"]) == (False, True, True)


@_each_owner
def test_secret_environment_variables_are_masked_on_read(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    workflow_row = make_workflow(
        tenant_id=harness.tenant_id,
        app_id=owner_id,
        kind=owner.workflow_kind,
        created_by=harness.account_id,
    )
    workflow_row.set_environment_variables(
        [
            variable_factory.build_environment_variable_from_mapping(
                {"id": str(uuid4()), "name": "api_key", "value_type": "secret", "value": "plain-secret"}
            ),
            variable_factory.build_environment_variable_from_mapping(
                {"id": str(uuid4()), "name": "region", "value_type": "string", "value": "eu"}
            ),
        ],
        encrypt_secret=lambda token: f"ciphertext:{token}",
    )
    with harness.session_factory.begin() as session:
        session.add(workflow_row)

    response = harness.request("GET", owner, owner_id, "environment-variables")
    assert response.status_code == HTTPStatus.OK
    items = response.get_json()["items"]
    assert [(item["name"], item["value_type"], item["value"]) for item in items] == [
        ("api_key", "secret", encrypter.full_mask_token()),
        ("region", "string", "eu"),
    ]


@pytest.mark.parametrize("owner", [_APP, _PIPELINE], ids=lambda owner: owner.name)
def test_system_variables_are_listed_with_values(harness: _Harness, owner: _Owner) -> None:
    owner_id = harness.create_owner(owner)
    variable_id = harness.add_system_variable(owner_id)

    (item,) = harness.request("GET", owner, owner_id, "system-variables").get_json()["items"]

    assert (item["id"], item["type"], item["value"], item["selector"]) == (
        variable_id,
        "sys",
        "hello",
        ["sys", "query"],
    )


def test_snippets_never_expose_system_or_conversation_variables(harness: _Harness) -> None:
    owner_id = harness.create_owner(_SNIPPET)
    harness.create_draft(_SNIPPET, owner_id)
    node_variable = harness.add_variable(owner_id, StringSegment(value="kept"))
    system_variable = harness.add_system_variable(owner_id)

    page = harness.request("GET", _SNIPPET, owner_id, "variables").get_json()
    assert ([item["id"] for item in page["items"]], page["total"]) == ([node_variable], 1)
    for listing in ("system-variables", "conversation-variables"):
        assert harness.request("GET", _SNIPPET, owner_id, listing).get_json() == {"items": []}
    for method, suffix in (("GET", ""), ("PATCH", ""), ("DELETE", ""), ("PUT", "/reset")):
        response = harness.request(
            method, _SNIPPET, owner_id, f"variables/{system_variable}{suffix}", json={"name": "x"}
        )
        assert (response.status_code, response.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "not_found")
    assert harness.variable_exists(system_variable)


def test_app_conversation_listing_creates_draft_values_from_the_defined_defaults(harness: _Harness) -> None:
    app_id = harness.create_owner(_APP)

    missing = harness.request("GET", _APP, app_id, "conversation-variables")
    assert (missing.status_code, missing.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "not_found")
    assert missing.get_json()["message"].startswith(f"draft workflow not found, id={app_id}")

    harness.create_draft(_APP, app_id)
    first = harness.request("GET", _APP, app_id, "conversation-variables").get_json()["items"]
    second = harness.request("GET", _APP, app_id, "conversation-variables").get_json()["items"]

    assert [(item["type"], item["name"], item["value"]) for item in first] == [("conversation", "topic", "default")]
    assert [item["id"] for item in second] == [item["id"] for item in first]
    assert harness.variable_exists(first[0]["id"])


def _environment(harness: _Harness, app_id: str) -> list[tuple[str, str]]:
    items = harness.request("GET", _APP, app_id, "environment-variables").get_json()["items"]
    return [(item["name"], item["value"]) for item in items]


def _definition(name: str, value: str, *, variable_id: str | None = None) -> dict[str, object]:
    return {"id": variable_id or str(uuid4()), "name": name, "value_type": "string", "value": value}


def test_app_conversation_definitions_are_replaced_on_the_chatflow_draft(harness: _Harness) -> None:
    app_id = harness.create_owner(_APP)
    harness.create_draft(_APP, app_id)

    response = harness.request(
        "POST", _APP, app_id, "conversation-variables", json={"conversation_variables": [_definition("mood", "calm")]}
    )

    assert (response.status_code, response.get_json()) == (HTTPStatus.OK, {"result": "success"})
    listed = harness.request("GET", _APP, app_id, "conversation-variables").get_json()["items"]
    assert [(item["name"], item["value"]) for item in listed] == [("mood", "calm")]


def test_only_chatflows_define_conversation_variables(harness: _Harness) -> None:
    app_id = harness.create_owner(_APP, mode=AppMode.WORKFLOW)
    harness.create_draft(_APP, app_id)

    response = harness.request(
        "POST", _APP, app_id, "conversation-variables", json={"conversation_variables": [_definition("mood", "calm")]}
    )

    assert (response.status_code, response.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "app_not_found")
    assert response.get_json()["message"].startswith("App mode is not in the supported list: {'advanced-chat'}")


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("conversation-variables", {"conversation_variables": []}),
        ("environment-variables", {"environment_variables": []}),
        ("environment-variables", {"environment_variables": [], "patch": True}),
    ],
)
def test_definition_edits_need_a_draft_workflow_and_a_visible_app(
    harness: _Harness, path: str, body: dict[str, object]
) -> None:
    without_draft = harness.request("POST", _APP, harness.create_owner(_APP), path, json=body)
    unknown_app = harness.request("POST", _APP, str(uuid4()), path, json=body)

    assert (without_draft.status_code, without_draft.get_json()["code"]) == (HTTPStatus.BAD_REQUEST, "invalid_param")
    assert without_draft.get_json()["message"] == "No draft workflow found."
    assert (unknown_app.status_code, unknown_app.get_json()["code"]) == (HTTPStatus.NOT_FOUND, "app_not_found")


def test_app_environment_definitions_are_replaced_for_chatflows_and_workflows(harness: _Harness) -> None:
    for mode in (AppMode.ADVANCED_CHAT, AppMode.WORKFLOW):
        app_id = harness.create_owner(_APP, mode=mode)
        harness.create_draft(_APP, app_id)

        response = harness.request(
            "POST", _APP, app_id, "environment-variables", json={"environment_variables": [_definition("zone", "b")]}
        )

        assert (response.status_code, response.get_json()) == (HTTPStatus.OK, {"result": "success"})
        assert _environment(harness, app_id) == [("zone", "b")]


def test_an_environment_patch_upserts_and_deletes_by_identifier_and_keeps_the_rest(harness: _Harness) -> None:
    app_id = harness.create_owner(_APP)
    harness.create_draft(_APP, app_id)
    kept, changed, removed = (str(uuid4()) for _ in range(3))
    seeded = [
        _definition("kept", "1", variable_id=kept),
        _definition("changed", "2", variable_id=changed),
        _definition("removed", "3", variable_id=removed),
    ]
    harness.request("POST", _APP, app_id, "environment-variables", json={"environment_variables": seeded})

    response = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={
            "environment_variables": [_definition("changed", "20", variable_id=changed), _definition("added", "4")],
            "patch": True,
            "deleted_environment_variable_ids": [removed],
        },
    )

    assert response.status_code == HTTPStatus.OK
    assert _environment(harness, app_id) == [("kept", "1"), ("changed", "20"), ("added", "4")]


def test_rejected_definitions_are_invalid_requests_and_change_nothing(harness: _Harness) -> None:
    app_id = harness.create_owner(_APP)
    harness.create_draft(_APP, app_id)

    nameless = harness.request(
        "POST", _APP, app_id, "environment-variables", json={"environment_variables": [{"value_type": "string"}]}
    )
    duplicate_name = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={"environment_variables": [_definition("region", "us")], "patch": True},
    )

    assert (nameless.status_code, nameless.get_json()["message"]) == (HTTPStatus.BAD_REQUEST, "missing name")
    assert duplicate_name.status_code == HTTPStatus.BAD_REQUEST
    assert duplicate_name.get_json()["message"] == "Environment variable names must be unique."
    assert _environment(harness, app_id) == [("region", "eu")]


def test_definition_edits_are_for_editors_only(harness: _Harness) -> None:
    app_id = harness.create_owner(_APP)
    harness.create_draft(_APP, app_id)
    harness.set_role(TenantAccountRole.NORMAL)

    responses = [
        harness.request("POST", _APP, app_id, "conversation-variables", json={"conversation_variables": []}),
        harness.request("POST", _APP, app_id, "environment-variables", json={"environment_variables": []}),
    ]

    assert [response.status_code for response in responses] == [HTTPStatus.FORBIDDEN, HTTPStatus.FORBIDDEN]
    assert _environment_as_stored(harness, app_id) == ["region"]


def _environment_as_stored(harness: _Harness, app_id: str) -> list[str]:
    with harness.session_factory() as session:
        draft = session.scalars(select(Workflow).where(Workflow.app_id == app_id)).one()
        return [variable.name for variable in draft.environment_variables]


class _InMemoryRSAKeyProvider(RSAKeyProvider):
    """RSA key provider that decrypts with an in-memory private key instead of reading storage."""

    def __init__(self, private_key: RSA.RsaKey) -> None:
        self._private_key = private_key

    @override
    def get_decrypt_decoding(self, tenant_id: str) -> tuple[RSA.RsaKey, object]:
        del tenant_id
        return self._private_key, gmpy2_pkcs10aep_cipher.new(self._private_key)

    @override
    def decrypt(self, tenant_id: str, encrypted_text: bytes) -> str:
        return self.decrypt_with_decoding(encrypted_text, self.get_decrypt_decoding(tenant_id))


@cache
def _cached_rsa_private_key() -> tuple[RSA.RsaKey, str]:
    private_key = RSA.generate(2048)
    return private_key, private_key.publickey().export_key().decode()


def _configure_secret_key_provider(harness: _Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    private_key, public_key = _cached_rsa_private_key()
    with harness.session_factory.begin() as session:
        tenant = session.get(Tenant, harness.tenant_id)
        assert tenant is not None
        tenant.encrypt_public_key = public_key
    monkeypatch.setattr(key_provider_manager, "_provider", _InMemoryRSAKeyProvider(private_key))


def _stored_environment_json(harness: _Harness, app_id: str) -> dict[str, dict[str, object]]:
    with harness.session_factory() as session:
        draft = session.scalars(select(Workflow).where(Workflow.app_id == app_id)).one()
        return json.loads(draft._environment_variables)


def _decrypted_environment(harness: _Harness, app_id: str) -> list[tuple[str, str, object]]:
    with harness.session_factory() as session:
        draft = session.scalars(select(Workflow).where(Workflow.app_id == app_id)).one()
        return [(variable.name, variable.description, variable.value) for variable in draft.environment_variables]


def test_secret_environment_variable_survives_full_replace_round_trip(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_secret_key_provider(harness, monkeypatch)
    app_id = harness.create_owner(_APP)
    harness.create_draft(_APP, app_id)
    secret_id, region_id = str(uuid4()), str(uuid4())

    seed = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={
            "environment_variables": [
                {
                    "id": secret_id,
                    "name": "api_key",
                    "description": "v1",
                    "value_type": "secret",
                    "value": "sk-original-secret",
                },
                _definition("region", "eu", variable_id=region_id),
            ]
        },
    )
    assert seed.status_code == HTTPStatus.OK
    original_ciphertext = _stored_environment_json(harness, app_id)["api_key"]["value"]

    fetched = harness.request("GET", _APP, app_id, "environment-variables").get_json()["items"]
    assert [(item["name"], item["value_type"], item["value"]) for item in fetched] == [
        ("api_key", "secret", encrypter.full_mask_token()),
        ("region", "string", "eu"),
    ]

    roundtrip = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={
            "environment_variables": [
                {**fetched[0], "name": "openai_api_key", "description": "v2"},
                fetched[1],
                _definition("stage", "prod"),
            ]
        },
    )
    assert roundtrip.status_code == HTTPStatus.OK
    assert _stored_environment_json(harness, app_id)["openai_api_key"]["value"] == original_ciphertext
    assert _decrypted_environment(harness, app_id) == [
        ("openai_api_key", "v2", "sk-original-secret"),
        ("region", "", "eu"),
        ("stage", "", "prod"),
    ]

    rotated = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={
            "environment_variables": [
                {
                    "id": secret_id,
                    "name": "openai_api_key",
                    "description": "v3",
                    "value_type": "secret",
                    "value": "sk-rotated-secret",
                },
                fetched[1],
            ]
        },
    )
    assert rotated.status_code == HTTPStatus.OK
    assert _decrypted_environment(harness, app_id) == [
        ("openai_api_key", "v3", "sk-rotated-secret"),
        ("region", "", "eu"),
    ]


def test_secret_environment_variable_survives_patch_round_trip(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_secret_key_provider(harness, monkeypatch)
    app_id = harness.create_owner(_APP)
    harness.create_draft(_APP, app_id)
    secret_a, secret_b, region_id = str(uuid4()), str(uuid4()), str(uuid4())

    seed = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={
            "environment_variables": [
                {"id": secret_a, "name": "api_key", "description": "v1", "value_type": "secret", "value": "secret-a"},
                {
                    "id": secret_b,
                    "name": "webhook_secret",
                    "description": "v1",
                    "value_type": "secret",
                    "value": "secret-b",
                },
                _definition("region", "eu", variable_id=region_id),
            ]
        },
    )
    assert seed.status_code == HTTPStatus.OK
    cipher_a = _stored_environment_json(harness, app_id)["api_key"]["value"]
    cipher_b = _stored_environment_json(harness, app_id)["webhook_secret"]["value"]

    fetched = harness.request("GET", _APP, app_id, "environment-variables").get_json()["items"]
    assert fetched[0]["value"] == encrypter.full_mask_token()

    patched = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={
            "environment_variables": [
                {**fetched[0], "description": "v2"},
                _definition("stage", "prod"),
            ],
            "patch": True,
        },
    )
    assert patched.status_code == HTTPStatus.OK
    stored = _stored_environment_json(harness, app_id)
    assert stored["api_key"]["value"] == cipher_a
    assert stored["webhook_secret"]["value"] == cipher_b
    assert _decrypted_environment(harness, app_id) == [
        ("api_key", "v2", "secret-a"),
        ("webhook_secret", "v1", "secret-b"),
        ("region", "", "eu"),
        ("stage", "", "prod"),
    ]

    rotated = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={
            "environment_variables": [
                {"id": secret_a, "name": "api_key", "value_type": "secret", "value": "secret-a-new"}
            ],
            "patch": True,
        },
    )
    assert rotated.status_code == HTTPStatus.OK
    assert _decrypted_environment(harness, app_id) == [
        ("api_key", "", "secret-a-new"),
        ("webhook_secret", "v1", "secret-b"),
        ("region", "", "eu"),
        ("stage", "", "prod"),
    ]


def test_non_secret_environment_variable_keeps_literal_mask_value(harness: _Harness) -> None:
    app_id = harness.create_owner(_APP)
    harness.create_draft(_APP, app_id)
    mask = encrypter.full_mask_token()
    stars_id = str(uuid4())

    replaced = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={"environment_variables": [_definition("stars", mask, variable_id=stars_id)]},
    )
    assert replaced.status_code == HTTPStatus.OK
    assert _environment(harness, app_id) == [("stars", mask)]

    patched = harness.request(
        "POST",
        _APP,
        app_id,
        "environment-variables",
        json={"environment_variables": [_definition("more_stars", mask)], "patch": True},
    )
    assert patched.status_code == HTTPStatus.OK
    assert _environment(harness, app_id) == [("stars", mask), ("more_stars", mask)]
