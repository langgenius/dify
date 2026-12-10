"""Native webhook HTTP requests use real admission, SQL, quota HTTP and task publishing."""

import base64
import json
from collections.abc import Iterator, Sequence
from contextvars import Context
from dataclasses import dataclass, field
from datetime import timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from threading import Thread
from typing import TypedDict, override
from uuid import uuid4

import pytest
from celery import Celery
from kombu.simple import SimpleQueue
from sqlalchemy import Engine, delete, select
from sqlalchemy.pool import QueuePool
from werkzeug.test import TestResponse

from controllers.trigger import bp
from core.app.workflow.file_runtime import create_dify_workflow_file_runtime
from enums import DeploymentEdition
from extensions.ext_application_services import application_services
from extensions.ext_storage import storage
from graphon.file.runtime import use_workflow_file_runtime
from libs.datetime_utils import naive_utc_now
from machinery.context import RequestContext
from models.enums import AppTriggerStatus, AppTriggerType, EndUserType, WorkflowTriggerStatus
from models.model import AppMode, EndUser
from models.tools import ToolFile
from models.trigger import AppTrigger, WebhookDelivery, WebhookReceipt, WorkflowTriggerLog, WorkflowWebhookTrigger
from models.workflow import Workflow
from repositories.sqlalchemy_workflow_trigger_log_repository import (
    SQLAlchemyWorkflowTriggerExecutionRepository,
    SQLAlchemyWorkflowTriggerLogRepository,
)
from repositories.trigger.app_repository import SQLAlchemyAppTriggerRepository
from repositories.trigger.webhook_broadcast_repository import SQLAlchemyWebhookBroadcastRepository
from services.enterprise.base import EnterpriseRequest
from services.quota_service import QuotaService
from services.trigger.webhook_broadcast_gateway import WebhookBroadcastGateway
from services.trigger.webhook_broadcast_service import WebhookEnvelope, WebhookTarget
from services.trigger.webhook_service import WebhookContext
from services.workflow.queue_dispatcher import CeleryWorkflowQueuePublisher
from tasks.app_deploy_trigger_tasks import deliver_webhook_target, recover_webhook_deliveries
from tasks.async_workflow_tasks import _SANDBOX_QUEUE, execute_workflow_sandbox
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_workflow
from tests.unit_tests.controllers.console.workspace import test_trigger_oauth_client
from tests.unit_tests.controllers.console.workspace.test_trigger_oauth_client import _Harness

application_redis = test_trigger_oauth_client.application_redis
harness = test_trigger_oauth_client.harness


@dataclass(frozen=True)
class _Webhook:
    app_id: str
    webhook_id: str
    workflow_id: str
    draft_id: str
    trigger_id: str
    node_id: str = "webhook-node"

    @property
    def url(self) -> str:
        return f"/triggers/webhook/{self.webhook_id}"

    @property
    def debug_url(self) -> str:
        return f"/triggers/webhook-debug/{self.webhook_id}"


@pytest.fixture
def webhook(harness: _Harness) -> _Webhook:
    harness.app.register_blueprint(bp)
    app_id, webhook_id = str(uuid4()), uuid4().hex[:24]
    graph: dict[str, object] = {
        "nodes": [
            {
                "id": "webhook-node",
                "data": {
                    "type": "trigger-webhook",
                    "title": "Incoming webhook",
                    "method": "post",
                    "content_type": "application/json",
                    "headers": [],
                    "params": [],
                    "body": [],
                },
            }
        ],
        "edges": [],
    }
    published, draft = [
        make_workflow(
            tenant_id=harness.tenant_id,
            app_id=app_id,
            version=version,
            graph=graph,
            created_by=harness.account_id,
        )
        for version in ("published", Workflow.VERSION_DRAFT)
    ]
    with harness.session_factory.begin() as session:
        trigger = AppTrigger(
            tenant_id=harness.tenant_id,
            app_id=app_id,
            node_id="webhook-node",
            title="Incoming webhook",
            trigger_type=AppTriggerType.TRIGGER_WEBHOOK,
            status=AppTriggerStatus.ENABLED,
        )
        session.add_all(
            [
                published,
                draft,
                make_app(app_id=app_id, tenant_id=harness.tenant_id, workflow_id=published.id, mode=AppMode.WORKFLOW),
                trigger,
                WorkflowWebhookTrigger(
                    tenant_id=harness.tenant_id,
                    app_id=app_id,
                    webhook_id=webhook_id,
                    node_id="webhook-node",
                    created_by=harness.account_id,
                ),
            ]
        )
        session.flush()
        return _Webhook(app_id, webhook_id, published.id, draft.id, trigger.id)


def _configure(harness: _Harness, webhook: _Webhook, **values: object) -> None:
    with harness.session_factory.begin() as session:
        for workflow_id in (webhook.workflow_id, webhook.draft_id):
            workflow = session.get(Workflow, workflow_id)
            assert workflow is not None
            graph = json.loads(workflow.graph)
            graph["nodes"][0]["data"].update(values)
            workflow.graph = json.dumps(graph)


@pytest.fixture
def broker() -> Iterator[SimpleQueue]:
    previous_app = execute_workflow_sandbox.app
    app = Celery("native-webhook-http-test", broker="memory://", set_as_current=False)
    app.conf.update(task_always_eager=False, task_serializer="json")
    app.set_current()
    try:
        with app.connection_for_write() as connection:
            with SimpleQueue(connection.channel(), _SANDBOX_QUEUE) as queue:
                queue.clear()
                try:
                    yield queue
                finally:
                    queue.clear()
    finally:
        previous_app.set_current()
        app.close()


@dataclass
class _Billing:
    requests: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    open_connections: list[int] = field(default_factory=list)
    exhausted_feature: str | None = None


@pytest.fixture
def billing(sqlite_engine: Engine) -> Iterator[_Billing]:
    billing = _Billing()
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.respond(
                {
                    "enabled": True,
                    "subscription": {
                        "plan": "sandbox",
                        "interval": "month",
                        "education": False,
                        "status": "active",
                        "cancel_at_period_end": False,
                        "paid_period_end": 0,
                    },
                    "members": {"size": 1, "limit": 10},
                    "apps": {"size": 1, "limit": 10},
                    "vector_space": None,
                    "knowledge_rate_limit": {"size": 0, "limit": 10},
                    "documents_upload_quota": {"size": 0, "limit": 10},
                    "annotation_quota_limit": {"size": 0, "limit": 10},
                    "docs_processing": "standard",
                    "can_replace_logo": False,
                    "model_load_balancing_enabled": False,
                    "knowledge_pipeline_publish_enabled": False,
                    "next_credit_reset_date": 0,
                    "workflow_max_tree_depth": 30,
                }
            )

        def do_POST(self) -> None:
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            billing.requests.append((self.path, payload))
            billing.open_connections.append(pool.checkedout())
            if self.path == "/quota/reserve":
                exhausted = payload["feature_key"] == billing.exhausted_feature
                self.respond(
                    {
                        "reservation_id": "" if exhausted else str(uuid4()),
                        "available": 0 if exhausted else 10,
                        "reserved": 0 if exhausted else 1,
                    }
                )
            elif self.path == "/quota/commit":
                self.respond({"available": 9, "reserved": 0, "refunded": 0})
            else:
                assert self.path == "/quota/release"
                self.respond({"available": 10, "reserved": 0, "released": 1})

        def respond(self, data: dict[str, object]) -> None:
            body = json.dumps(data).encode()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        with config_overrides_context(BILLING_API_URL=url, BILLING_QUOTA_API_URL=url):
            yield billing
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_success_publishes_actual_workflow_task_and_preserves_actor_and_inputs(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, billing: _Billing
) -> None:
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        response = Context().run(harness.client.post, webhook.url + "?attempt=2", json={"ref": "main"})

    assert response.status_code == HTTPStatus.OK
    assert response.get_json() == {"status": "success", "message": "Webhook processed successfully"}
    assert response.headers["Content-Type"] == "application/json"
    message = broker.get(block=False)
    with harness.session_factory() as session:
        log = session.scalar(select(WorkflowTriggerLog).where(WorkflowTriggerLog.app_id == webhook.app_id))
        actor = session.scalar(select(EndUser).where(EndUser.app_id == webhook.app_id))
        assert log is not None
        assert actor is not None
        assert actor.tenant_id == harness.tenant_id
        assert actor.type == EndUserType.TRIGGER
        assert log.created_by == actor.id
        assert log.tenant_id == harness.tenant_id
        assert log.workflow_id == webhook.workflow_id
        assert log.root_node_id == webhook.node_id
        assert log.status == WorkflowTriggerStatus.QUEUED
        inputs = json.loads(log.inputs)
        assert inputs["webhook_body"] == {"ref": "main"}
        assert inputs["webhook_query_params"] == {"attempt": "2"}
        assert inputs["webhook_data"]["method"] == "POST"
        assert message.payload[0] == [{"workflow_trigger_log_id": log.id}]
        assert message.headers["id"] == log.celery_task_id
    assert message.headers["task"] == execute_workflow_sandbox.name
    message.ack()
    assert broker.qsize() == 0
    assert billing.open_connections
    assert not any(billing.open_connections)


@pytest.mark.parametrize(
    ("body", "status", "expected"),
    [
        ('{"accepted":true}', 202, {"accepted": True}),
        ('["one",2]', 201, ["one", 2]),
        ("accepted", 200, {"message": "accepted"}),
    ],
)
def test_configured_response_preserves_status_and_json_shape(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, body: str, status: int, expected: object
) -> None:
    _configure(harness, webhook, response_body=body, status_code=status)
    response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == status
    assert response.get_json() == expected
    assert broker.qsize() == 1


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("problem", ["method", "json", "required"])
def test_request_errors_are_400_before_execution(
    harness: _Harness, webhook: _Webhook, debug: bool, problem: str
) -> None:
    url = webhook.debug_url if debug else webhook.url
    if problem == "method":
        response = Context().run(harness.client.get, url)
    elif problem == "json":
        response = Context().run(harness.client.post, url, data="{bad", content_type="application/json")
    else:
        _configure(harness, webhook, body=[{"name": "required", "type": "string", "required": True}])
        response = Context().run(harness.client.post, url, json={})
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["error"] == "Bad Request"
    assert response.get_json()["message"]
    with harness.session_factory() as session:
        assert session.scalar(select(WorkflowTriggerLog)) is None
        assert session.scalar(select(EndUser)) is None


@pytest.mark.parametrize("debug", [False, True])
def test_invalid_stored_webhook_configuration_does_not_expose_details(
    harness: _Harness, webhook: _Webhook, debug: bool
) -> None:
    _configure(harness, webhook, body=[{"name": "amount", "type": "private-config-value", "required": True}])

    response = Context().run(harness.client.post, webhook.debug_url if debug else webhook.url, json={"amount": 1})

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert response.get_json() == {"error": "Internal server error", "message": "An internal error has occurred."}
    assert b"private-config-value" not in response.data
    with harness.session_factory() as session:
        assert session.scalar(select(WorkflowTriggerLog)) is None
        assert session.scalar(select(EndUser)) is None


@pytest.mark.parametrize("debug", [False, True])
def test_unknown_webhook_is_opaque_noncacheable_404(harness: _Harness, webhook: _Webhook, debug: bool) -> None:
    url = webhook.debug_url if debug else webhook.url
    with harness.session_factory.begin() as session:
        session.execute(delete(WorkflowWebhookTrigger))
    response = Context().run(harness.client.post, url, json={})
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.content_type == "text/html; charset=utf-8"
    assert response.headers["Cache-Control"] == "no-store"
    assert webhook.webhook_id not in response.get_data(as_text=True)


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("broken_graph", ["missing-node", "empty-nodes", "malformed"])
def test_webhook_distinguishes_missing_node_from_corrupt_workflow(
    harness: _Harness, webhook: _Webhook, debug: bool, broken_graph: str
) -> None:
    workflow_id = webhook.draft_id if debug else webhook.workflow_id
    with harness.session_factory.begin() as session:
        workflow = session.get(Workflow, workflow_id)
        assert workflow is not None
        if broken_graph == "missing-node":
            graph = json.loads(workflow.graph)
            graph["nodes"][0]["id"] = "different-node"
            workflow.graph = json.dumps(graph)
        elif broken_graph == "empty-nodes":
            workflow.graph = '{"nodes": [], "edges": []}'
        else:
            workflow.graph = "{malformed"

    response = Context().run(harness.client.post, webhook.debug_url if debug else webhook.url, json={})

    if broken_graph == "missing-node":
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.headers["Cache-Control"] == "no-store"
    else:
        assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
        assert response.get_json() == {"error": "Internal server error", "message": "An internal error has occurred."}
    with harness.session_factory() as session:
        assert session.scalar(select(WorkflowTriggerLog)) is None
        assert session.scalar(select(EndUser)) is None


@pytest.mark.parametrize("debug", [False, True])
def test_body_limit_remains_413(harness: _Harness, webhook: _Webhook, debug: bool) -> None:
    with config_overrides_context(WEBHOOK_REQUEST_BODY_MAX_SIZE=4):
        response = Context().run(harness.client.post, webhook.debug_url if debug else webhook.url, json={"large": True})
    assert response.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE


@pytest.mark.parametrize("status", [AppTriggerStatus.DISABLED, AppTriggerStatus.RATE_LIMITED])
def test_published_status_blocks_execution_but_draft_still_reaches_request_validation(
    harness: _Harness, webhook: _Webhook, status: AppTriggerStatus
) -> None:
    with harness.session_factory.begin() as session:
        trigger = session.get(AppTrigger, webhook.trigger_id)
        assert trigger is not None
        trigger.status = status
    response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == (
        HTTPStatus.NOT_FOUND if status == AppTriggerStatus.DISABLED else HTTPStatus.TOO_MANY_REQUESTS
    )
    if status == AppTriggerStatus.RATE_LIMITED:
        assert response.get_json() == {
            "error": "Too Many Requests",
            "message": "Trigger event quota exceeded. Please upgrade your plan.",
        }
    debug = Context().run(harness.client.post, webhook.debug_url, data="{bad", content_type="application/json")
    assert debug.status_code == HTTPStatus.BAD_REQUEST


@pytest.mark.parametrize("status", [AppTriggerStatus.DISABLED, AppTriggerStatus.RATE_LIMITED])
@pytest.mark.parametrize("broken_workflow", ["missing", "empty-nodes", "malformed-graph"])
def test_unavailable_trigger_status_precedes_published_workflow_lookup_and_parsing(
    harness: _Harness, webhook: _Webhook, status: AppTriggerStatus, broken_workflow: str
) -> None:
    with harness.session_factory.begin() as session:
        trigger = session.get(AppTrigger, webhook.trigger_id)
        workflow = session.get(Workflow, webhook.workflow_id)
        assert trigger is not None
        assert workflow is not None
        trigger.status = status
        if broken_workflow == "missing":
            session.delete(workflow)
        elif broken_workflow == "empty-nodes":
            workflow.graph = '{"nodes": [], "edges": []}'
        else:
            workflow.graph = "{malformed"

    response = Context().run(harness.client.post, webhook.url, json={})

    if status == AppTriggerStatus.RATE_LIMITED:
        assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
        assert response.get_json() == {
            "error": "Too Many Requests",
            "message": "Trigger event quota exceeded. Please upgrade your plan.",
        }
    else:
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.content_type == "text/html; charset=utf-8"
        assert response.headers["Cache-Control"] == "no-store"
    # The intact draft continues to use its own config despite the published status and corruption.
    debug = Context().run(harness.client.post, webhook.debug_url, data="{bad", content_type="application/json")
    assert debug.status_code == HTTPStatus.BAD_REQUEST
    with harness.session_factory() as session:
        assert session.scalar(select(WorkflowTriggerLog)) is None
        assert session.scalar(select(EndUser)) is None


@pytest.mark.parametrize(
    ("feature", "message"),
    [
        ("trigger_event", "Trigger event quota exceeded. Please upgrade your plan."),
        ("api_rate_limit", "Workflow execution quota exceeded. Please upgrade your plan."),
    ],
)
def test_real_quota_denial_returns_specific_429_without_publishing(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, billing: _Billing, feature: str, message: str
) -> None:
    billing.exhausted_feature = feature
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert response.get_json() == {"error": "Too Many Requests", "message": message}
    assert broker.qsize() == 0
    with harness.session_factory() as session:
        log = session.scalar(select(WorkflowTriggerLog))
        if feature == "trigger_event":
            assert log is None
        else:
            assert log is not None
            assert log.status == WorkflowTriggerStatus.RATE_LIMITED
            assert log.celery_task_id is None
        trigger = session.get(AppTrigger, webhook.trigger_id)
        assert trigger is not None
        assert trigger.status == (
            AppTriggerStatus.RATE_LIMITED if feature == "trigger_event" else AppTriggerStatus.ENABLED
        )
    assert not any(billing.open_connections)


def test_corrupt_stored_workflow_returns_500_instead_of_client_validation_error(
    harness: _Harness, webhook: _Webhook
) -> None:
    with harness.session_factory.begin() as session:
        workflow = session.get(Workflow, webhook.workflow_id)
        assert workflow is not None
        workflow.graph = '{"nodes": [], "edges": []}'
    response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert response.get_json() == {"error": "Internal server error", "message": "An internal error has occurred."}


@pytest.mark.parametrize("content_type", ["multipart/form-data", "application/octet-stream"])
def test_uploaded_files_use_real_tool_file_storage_and_detached_workflow_inputs(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, content_type: str
) -> None:
    _configure(harness, webhook, content_type=content_type)
    content = b"webhook upload bytes"
    data = (
        {"upload": (BytesIO(content), "sample.txt"), "caption": "incoming"}
        if content_type == "multipart/form-data"
        else content
    )

    def send() -> TestResponse:
        # The minimal Flask harness binds the same concrete file runtime as production DifyAppContext.
        with use_workflow_file_runtime(create_dify_workflow_file_runtime()):
            return harness.client.post(webhook.url, data=data, content_type=content_type)

    response = Context().run(send)
    assert response.status_code == HTTPStatus.OK
    assert broker.qsize() == 1
    with harness.session_factory() as session:
        tool_file = session.scalar(select(ToolFile))
        actor = session.scalar(select(EndUser).where(EndUser.app_id == webhook.app_id))
        assert tool_file is not None
        assert actor is not None
        assert tool_file.tenant_id == harness.tenant_id
        assert tool_file.user_id == actor.id
        assert tool_file.size == len(content)
        file_key = tool_file.file_key
        log = session.scalar(select(WorkflowTriggerLog).where(WorkflowTriggerLog.app_id == webhook.app_id))
        assert log is not None
        assert log.created_by == actor.id
        inputs = json.loads(log.inputs)
        saved_file = (
            inputs["webhook_data"]["files"]["upload"]
            if content_type == "multipart/form-data"
            else inputs["webhook_body"]["raw"]
        )
        assert saved_file["transfer_method"] == "tool_file"
        assert saved_file["size"] == len(content)
        assert saved_file["mime_type"] == tool_file.mimetype
    assert storage.load_once(file_key) == content


class _WebhookControlEvent(TypedDict):
    tenant_id: str
    trigger_id: str
    trigger_admission_epoch: str
    event_id: str
    headers: dict[str, str]
    query_string: str
    body: str


@dataclass
class _WebhookControlPlane:
    targets: list[dict[str, str]] = field(
        default_factory=lambda: [
            {
                "trigger_id": str(uuid4()),
                "revision_id": str(uuid4()),
                "admission_epoch": "7",
                "trigger_admission_epoch": "1",
            },
            {
                "trigger_id": str(uuid4()),
                "revision_id": str(uuid4()),
                "admission_epoch": "8",
                "trigger_admission_epoch": "2",
            },
        ]
    )
    discoveries: int = 0
    events: list[_WebhookControlEvent] = field(default_factory=list)
    suspended: bool = False
    reject_status: int | None = None
    transient_target: str | None = None
    accepted: set[tuple[str, str]] = field(default_factory=set)


@pytest.fixture
def control_plane(monkeypatch: pytest.MonkeyPatch) -> Iterator[_WebhookControlPlane]:
    """Use real trusted-inner HTTP, including an ambiguous post-acceptance server error."""
    state = _WebhookControlPlane()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.respond(200, {"suspended": state.suspended})

        def do_POST(self) -> None:
            assert self.headers[EnterpriseRequest.secret_key_header] == EnterpriseRequest.secret_key
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path.endswith("/targets"):
                state.discoveries += 1
                self.respond(200, {"data": state.targets} if state.targets else {})
            else:
                assert self.path.endswith("/events")
                state.events.append(payload)
                if state.reject_status:
                    self.respond(state.reject_status, {"message": "target unavailable"})
                else:
                    state.accepted.add((payload["trigger_id"], payload["event_id"]))
                    if payload["trigger_id"] == state.transient_target:
                        state.transient_target = None
                        self.respond(503, {"message": "reply lost after accept"})
                    else:
                        self.respond(200, {})

        def respond(self, status: int, data: dict[str, object]) -> None:
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    monkeypatch.setattr(EnterpriseRequest, "base_url", f"http://127.0.0.1:{server.server_port}")
    try:
        with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE):
            yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _publish_webhook_snapshot(harness: _Harness, webhook: _Webhook) -> None:
    repository = SQLAlchemyAppTriggerRepository(session_factory=harness.session_factory)
    with harness.session_factory.begin() as session:
        repository.sync_webhooks(
            session=session,
            tenant_id=harness.tenant_id,
            app_id=webhook.app_id,
            created_by=harness.account_id,
            node_ids=[webhook.node_id],
            workflow_id=webhook.workflow_id,
        )


def _deliver_webhook_plan(harness: _Harness) -> None:
    with harness.session_factory() as session:
        delivery_ids = list(session.scalars(select(WebhookDelivery.id)))
    with harness.app.app_context(), use_workflow_file_runtime(create_dify_workflow_file_runtime()):
        for delivery_id in delivery_ids:
            deliver_webhook_target.run(delivery_id)


@pytest.mark.parametrize("builtin", ["disabled", "suspended", "enabled"])
def test_single_url_broadcast_has_independent_builtin_and_two_remote_targets(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane, builtin: str
) -> None:
    _configure(harness, webhook, status_code=202, response_body='{"canonical":true}')
    _publish_webhook_snapshot(harness, webhook)
    with harness.session_factory.begin() as session:
        trigger = session.get_one(AppTrigger, webhook.trigger_id)
        trigger.status = AppTriggerStatus.DISABLED if builtin == "disabled" else AppTriggerStatus.ENABLED
    control_plane.suspended = builtin == "suspended"
    response = Context().run(
        harness.client.post,
        webhook.url + "?a=%2F&a=%20",
        data=b'{ "raw": 1 }',
        headers={"Host": "original.example:8080", "Idempotency-Key": "not-an-event-id"},
        content_type="application/json",
    )
    assert response.status_code == 202
    assert response.get_json() == {"canonical": True}
    with harness.session_factory() as session:
        assert len(session.scalars(select(WebhookReceipt)).all()) == 1
        assert len(session.scalars(select(WebhookDelivery)).all()) == (3 if builtin == "enabled" else 2)
    _deliver_webhook_plan(harness)
    _deliver_webhook_plan(harness)
    assert len(control_plane.events) == 2
    assert control_plane.discoveries == 1
    assert len(control_plane.accepted) == 2
    for event in control_plane.events:
        assert event["body"] == base64.b64encode(b'{ "raw": 1 }').decode()
        assert event["query_string"] == "a=%2F&a=%20"
        assert event["headers"]["Host"] == "original.example:8080"
        assert event["headers"]["Idempotency-Key"] == "not-an-event-id"
        assert event["tenant_id"] == harness.tenant_id
    assert broker.qsize() == (1 if builtin == "enabled" else 0)


@pytest.mark.parametrize("remote", [False, True])
def test_disable_before_receipt_commit_excludes_builtin_from_stale_context(
    harness: _Harness,
    webhook: _Webhook,
    broker: SimpleQueue,
    control_plane: _WebhookControlPlane,
    monkeypatch: pytest.MonkeyPatch,
    remote: bool,
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    if not remote:
        control_plane.targets = []
    repository = SQLAlchemyAppTriggerRepository(session_factory=harness.session_factory)
    actor = RequestContext("toggle", None, harness.account_id, harness.tenant_id)
    create_receipt = SQLAlchemyWebhookBroadcastRepository.create_receipt

    def receive_after_disable(
        self: SQLAlchemyWebhookBroadcastRepository,
        *,
        context: WebhookContext,
        event_id: str,
        envelope: WebhookEnvelope,
        targets: Sequence[WebhookTarget],
    ) -> Sequence[str]:
        repository.set_enabled(actor, webhook.app_id, webhook.trigger_id, enabled=False)
        return create_receipt(self, context=context, event_id=event_id, envelope=envelope, targets=targets)

    monkeypatch.setattr(SQLAlchemyWebhookBroadcastRepository, "create_receipt", receive_after_disable)
    response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == (200 if remote else 404)
    repository.set_enabled(actor, webhook.app_id, webhook.trigger_id, enabled=True)
    _deliver_webhook_plan(harness)
    assert broker.qsize() == 0
    assert len(control_plane.accepted) == (2 if remote else 0)
    with harness.session_factory() as session:
        deliveries = session.scalars(select(WebhookDelivery)).all()
        assert len(deliveries) == (2 if remote else 0)
        assert all(delivery.target_key != "builtin" for delivery in deliveries)
        assert len(session.scalars(select(WebhookReceipt)).all()) == (1 if remote else 0)


def test_app_deleted_and_cleaned_before_receipt_commit_cannot_regain_raw_payload(
    harness: _Harness,
    webhook: _Webhook,
    broker: SimpleQueue,
    control_plane: _WebhookControlPlane,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from models.model import App
    from tasks.remove_app_and_related_data_task import _delete_webhook_deliveries, _delete_webhook_receipts

    _publish_webhook_snapshot(harness, webhook)
    assert Context().run(harness.client.post, webhook.url, json={}).status_code == 200
    create_receipt = SQLAlchemyWebhookBroadcastRepository.create_receipt

    def receive_after_cleanup(
        self: SQLAlchemyWebhookBroadcastRepository,
        *,
        context: WebhookContext,
        event_id: str,
        envelope: WebhookEnvelope,
        targets: Sequence[WebhookTarget],
    ) -> Sequence[str]:
        with harness.session_factory.begin() as session:
            session.delete(session.get_one(App, webhook.app_id))
        _delete_webhook_deliveries(harness.tenant_id, webhook.app_id)
        _delete_webhook_receipts(harness.tenant_id, webhook.app_id)
        return create_receipt(self, context=context, event_id=event_id, envelope=envelope, targets=targets)

    monkeypatch.setattr(SQLAlchemyWebhookBroadcastRepository, "create_receipt", receive_after_cleanup)
    assert Context().run(harness.client.post, webhook.url, json={}).status_code == 404
    with harness.session_factory() as session:
        assert session.get(App, webhook.app_id) is None
        assert session.scalar(select(WebhookReceipt)) is None
        assert session.scalar(select(WebhookDelivery)) is None
    _deliver_webhook_plan(harness)
    assert not control_plane.accepted
    assert broker.qsize() == 0


@pytest.mark.parametrize("body", [b"[]", b"null"])
def test_non_object_json_is_terminal_for_builtin_without_blocking_remote_targets(
    harness: _Harness,
    webhook: _Webhook,
    broker: SimpleQueue,
    control_plane: _WebhookControlPlane,
    body: bytes,
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    response = Context().run(harness.client.post, webhook.url, data=body, content_type="application/json")
    assert response.status_code == 200
    _deliver_webhook_plan(harness)
    _deliver_webhook_plan(harness)
    assert len(control_plane.accepted) == 2
    assert broker.qsize() == 0
    with harness.session_factory() as session:
        deliveries = session.scalars(select(WebhookDelivery)).all()
        assert sorted(delivery.status for delivery in deliveries) == ["failed", "succeeded", "succeeded"]
        assert session.scalar(select(WorkflowTriggerLog)) is None


@pytest.mark.parametrize("claimed", [False, True])
def test_disable_then_enable_cancels_old_builtin_without_affecting_remote_or_new_requests(
    harness: _Harness,
    webhook: _Webhook,
    broker: SimpleQueue,
    control_plane: _WebhookControlPlane,
    claimed: bool,
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    assert Context().run(harness.client.post, webhook.url, json={}).status_code == 200
    with harness.session_factory() as session:
        builtin_id = session.scalars(select(WebhookDelivery.id).where(WebhookDelivery.target_key == "builtin")).one()
    store = SQLAlchemyWebhookBroadcastRepository(session_factory=harness.session_factory)
    lease = store.claim(delivery_id=builtin_id, now=naive_utc_now()) if claimed else None
    repository = SQLAlchemyAppTriggerRepository(session_factory=harness.session_factory)
    context = RequestContext("toggle", None, harness.account_id, harness.tenant_id)
    repository.set_enabled(context, webhook.app_id, webhook.trigger_id, enabled=False)
    repository.set_enabled(context, webhook.app_id, webhook.trigger_id, enabled=True)
    if lease is not None:
        store.finish(delivery=lease, error="stale worker retry", retry=True, now=naive_utc_now())
    with harness.session_factory() as session:
        builtin = session.get_one(WebhookDelivery, builtin_id)
        assert builtin.status == "failed"
        assert builtin.lease_token is None
    _deliver_webhook_plan(harness)
    assert broker.qsize() == 0
    assert len(control_plane.accepted) == 2
    with harness.session_factory() as session:
        assert session.scalar(select(WorkflowTriggerLog)) is None

    assert Context().run(harness.client.post, webhook.url, json={}).status_code == 200
    _deliver_webhook_plan(harness)
    assert broker.qsize() == 1
    assert len(control_plane.accepted) == 4
    with harness.session_factory() as session:
        logs = session.scalars(select(WorkflowTriggerLog)).all()
        assert len(logs) == 1
        assert logs[0].id != builtin_id


def test_remote_partial_failure_retries_only_original_target_and_event(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    control_plane.suspended = True
    retried_target = control_plane.targets[0]["trigger_id"]
    control_plane.transient_target = retried_target
    response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == 200
    _deliver_webhook_plan(harness)
    with harness.session_factory.begin() as session:
        rows = session.scalars(select(WebhookDelivery)).all()
        assert sorted(row.status for row in rows) == ["pending", "succeeded"]
        for row in rows:
            row.available_at = naive_utc_now() - timedelta(seconds=1)
    # Enabling a third environment later must not add it to this receipt.
    control_plane.targets.append(
        {
            "trigger_id": str(uuid4()),
            "revision_id": str(uuid4()),
            "admission_epoch": "9",
            "trigger_admission_epoch": "3",
        }
    )
    with harness.app.app_context():
        recover_webhook_deliveries.run()
    _deliver_webhook_plan(harness)
    assert control_plane.discoveries == 1
    assert len(control_plane.events) == 3
    assert len(control_plane.accepted) == 2
    retried_events = [event for event in control_plane.events if event["trigger_id"] == retried_target]
    assert len(retried_events) == 2
    assert retried_events[0] == retried_events[1]
    assert retried_events[0]["trigger_admission_epoch"] == "1"
    assert broker.qsize() == 0


@pytest.mark.parametrize("status", [400, 404, 409, 429, 503])
def test_remote_rejections_are_terminal_except_throttling_and_server_errors(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane, status: int
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    control_plane.suspended = True
    control_plane.targets = control_plane.targets[:1]
    control_plane.reject_status = status
    assert Context().run(harness.client.post, webhook.url, json={}).status_code == 200
    _deliver_webhook_plan(harness)
    with harness.session_factory() as session:
        row = session.scalar(select(WebhookDelivery))
        assert row is not None
        assert row.status == ("pending" if status in (429, 503) else "failed")
    assert broker.qsize() == 0


def test_disabled_remote_is_absent_and_canonical_response_survives_graph_deletion(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane
) -> None:
    _configure(harness, webhook, status_code=201, response_body="published response")
    _publish_webhook_snapshot(harness, webhook)
    control_plane.targets = control_plane.targets[:1]
    with harness.session_factory.begin() as session:
        session.delete(session.get_one(AppTrigger, webhook.trigger_id))
        session.get_one(Workflow, webhook.workflow_id).graph = '{"nodes":[],"edges":[]}'
        session.get_one(Workflow, webhook.draft_id).graph = '{"nodes":[],"edges":[]}'
    response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == 201
    assert response.get_json() == {"message": "published response"}
    _deliver_webhook_plan(harness)
    assert len(control_plane.events) == 1
    assert broker.qsize() == 0


@pytest.mark.parametrize("limit", ["body", "headers", "query"])
def test_broadcast_rejects_oversize_payload_before_discovery_or_persistence(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane, limit: str
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    response = Context().run(
        harness.client.post,
        webhook.url + ("?" + "q" * (64 * 1024 + 1) if limit == "query" else ""),
        data=b"x" * (10 * 1024 * 1024 + 1) if limit == "body" else b"{}",
        headers={"X-Large": "x" * (64 * 1024)} if limit == "headers" else {},
    )
    assert response.status_code == 413
    assert control_plane.discoveries == 0
    with harness.session_factory() as session:
        assert session.scalar(select(WebhookReceipt)) is None
    assert broker.qsize() == 0


@pytest.mark.parametrize("content_type", ["multipart/form-data", "application/octet-stream"])
def test_broadcast_defers_file_processing_to_each_target_owner(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane, content_type: str
) -> None:
    _configure(harness, webhook, content_type=content_type)
    _publish_webhook_snapshot(harness, webhook)
    content = b"independent upload\x00\xff"
    response = Context().run(
        harness.client.post,
        webhook.url,
        data={"upload": (BytesIO(content), "file.bin")} if content_type == "multipart/form-data" else content,
        content_type=content_type,
    )
    assert response.status_code == 200
    with harness.session_factory() as session:
        assert session.scalar(select(ToolFile)) is None
        receipt = session.scalar(select(WebhookReceipt))
        assert receipt is not None
        original = json.loads(receipt.payload)["request"]
    _deliver_webhook_plan(harness)
    assert len(control_plane.events) == 2
    assert all(event["body"] == original["body"] for event in control_plane.events)
    assert content in base64.b64decode(original["body"])
    with harness.session_factory() as session:
        file = session.scalar(select(ToolFile))
        actor = session.scalar(select(EndUser).where(EndUser.app_id == webhook.app_id))
        assert file is not None
        assert actor is not None
        assert file.user_id == actor.id
        assert file.tenant_id == harness.tenant_id
        assert storage.load_once(file.file_key) == content
    assert broker.qsize() == 1


def test_debug_remains_native_only_in_enterprise(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane
) -> None:
    response = Context().run(harness.client.post, webhook.debug_url, json={})
    assert response.status_code == 409
    assert response.get_json()["error"] == "No active debug listener"
    assert control_plane.discoveries == 0
    with harness.session_factory() as session:
        assert session.scalar(select(WebhookReceipt)) is None
    assert broker.qsize() == 0


@pytest.mark.parametrize("builtin", ["disabled", "suspended"])
def test_no_admitted_targets_is_404_without_a_receipt(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane, builtin: str
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    control_plane.targets = []
    control_plane.suspended = builtin == "suspended"
    if builtin == "disabled":
        with harness.session_factory.begin() as session:
            session.get_one(AppTrigger, webhook.trigger_id).status = AppTriggerStatus.DISABLED
    response = Context().run(harness.client.post, webhook.url, json={})
    assert response.status_code == 404
    with harness.session_factory() as session:
        assert session.scalar(select(WebhookReceipt)) is None
        assert session.scalar(select(WebhookDelivery)) is None
    assert broker.qsize() == 0


@pytest.mark.parametrize("removed", ["binding", "app", "node"])
def test_removed_builtin_target_is_terminal_without_blocking_remote_siblings(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane, removed: str
) -> None:
    from models.model import App

    _publish_webhook_snapshot(harness, webhook)
    assert Context().run(harness.client.post, webhook.url, json={}).status_code == 200
    with harness.session_factory.begin() as session:
        if removed == "binding":
            session.execute(
                delete(WorkflowWebhookTrigger).where(WorkflowWebhookTrigger.webhook_id == webhook.webhook_id)
            )
        elif removed == "app":
            session.delete(session.get_one(App, webhook.app_id))
        else:
            session.delete(session.get_one(AppTrigger, webhook.trigger_id))
    _deliver_webhook_plan(harness)
    with harness.session_factory() as session:
        rows = session.scalars(select(WebhookDelivery)).all()
        assert sorted(row.status for row in rows) == ["failed", "succeeded", "succeeded"]
    assert len(control_plane.events) == 2
    assert broker.qsize() == 0


def test_builtin_recovery_republishes_one_execution_log_after_lost_delivery_ack(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    control_plane.targets = []
    assert Context().run(harness.client.post, webhook.url, json={}).status_code == 200
    store = SQLAlchemyWebhookBroadcastRepository(session_factory=harness.session_factory)
    queries = SQLAlchemyAppTriggerRepository(session_factory=harness.session_factory)
    with harness.session_factory() as session:
        delivery_id = session.scalar(select(WebhookDelivery.id))
        assert delivery_id is not None
    first_claim = store.claim(delivery_id=delivery_id, now=naive_utc_now())
    assert first_claim is not None
    with harness.app.app_context():
        services = application_services().triggers
        gateway = WebhookBroadcastGateway(
            files=services.webhook_files,
            webhooks=services.webhooks,
            logs=SQLAlchemyWorkflowTriggerExecutionRepository(session_factory=harness.session_factory),
            queues=CeleryWorkflowQueuePublisher(),
            query=queries.get_logical_webhook,
            reserve_quota=QuotaService.reserve,
            mark_rate_limited=queries.mark_tenant_triggers_rate_limited,
        )
        # Publish successfully, then simulate process death before the delivery ACK.
        gateway.deliver(first_claim)
    assert broker.qsize() == 1
    with harness.session_factory.begin() as session:
        session.get_one(WebhookDelivery, delivery_id).available_at = naive_utc_now() - timedelta(seconds=1)
    _deliver_webhook_plan(harness)
    assert broker.qsize() == 2
    with harness.session_factory.begin() as session:
        logs = session.scalars(select(WorkflowTriggerLog)).all()
        assert len(logs) == 1
        assert logs[0].id == delivery_id
        assert session.get_one(WebhookDelivery, delivery_id).status == "succeeded"
        worker = SQLAlchemyWorkflowTriggerLogRepository(session)
        assert worker.claim_for_execution(trigger_log_id=delivery_id) is not None
    with harness.session_factory.begin() as session:
        assert SQLAlchemyWorkflowTriggerLogRepository(session).claim_for_execution(trigger_log_id=delivery_id) is None


@pytest.mark.parametrize("raw_query", [b"a=%FF&b=%2f&a=+", "q=你好&x=é".encode()])
def test_broadcast_query_round_trips_original_utf8_bytes(
    harness: _Harness, webhook: _Webhook, broker: SimpleQueue, control_plane: _WebhookControlPlane, raw_query: bytes
) -> None:
    _publish_webhook_snapshot(harness, webhook)
    response = Context().run(
        harness.client.post,
        webhook.url,
        json={},
        environ_overrides={"QUERY_STRING": raw_query.decode("latin-1")},
    )
    assert response.status_code == 200
    _deliver_webhook_plan(harness)
    assert len(control_plane.events) == 2
    assert control_plane.events[0]["query_string"].encode("utf-8") == raw_query
    assert broker.qsize() == 1
