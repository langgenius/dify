"""Replay console KnowledgeFS requests against recording collaborators and report what happened.

A ``RouteCase`` is one request plus the answers of everything the route reaches: the capability
issuer, the remote KnowledgeFS service (JSON and event streams) and Dify's own records
(``EngineLog``). ``run_route_case`` returns everything observable, so a table of cases can be
recorded on one commit and asserted on another. ``standard_cases`` builds the cases every route
gets: each sample reply and body, the feature switch, the rate limit, every issuer and remote
failure, each scripted engine failure, malformed bodies and query values.
"""

from __future__ import annotations

import itertools
import json
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from types import ModuleType

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from flask_restx import Resource
from pydantic import JsonValue

from controllers.console import flask_admission, wraps
from enums import DeploymentEdition
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from tasks.knowledge_fs_initial_source_tasks import import_initial_source
from tasks.knowledge_fs_source_import_tasks import finalize_source_import
from tests.helpers.unit.knowledge_fs_console import (
    ACCOUNT_ID,
    ISSUER_ERRORS,
    REMOTE_ERRORS,
    WORKSPACE_ID,
)
from tests.helpers.unit.knowledge_fs_console_engines import (
    Answer,
    EngineLog,
    RecordingNamespaceIssuer,
    StreamingRemote,
    StreamScript,
)

IDEMPOTENCY = (("Idempotency-Key", "idem-key-1"),)


@dataclass(frozen=True)
class RouteCase:
    method: str
    path: str
    body: JsonValue = None
    # Sent as the raw request body instead of ``body``.
    raw: str | None = None
    query: Mapping[str, str] | None = None
    headers: tuple[tuple[str, str], ...] = ()
    replies: tuple[JsonValue, ...] = ()
    issuer_error: Callable[[], Exception] | None = None
    issuer_error_at: int | None = None
    remote_error: Callable[[], Exception] | None = None
    remote_error_at: int | None = None
    engine: Mapping[str, Answer] = field(default_factory=dict)
    enabled: bool = True
    rate_limited: bool = False
    stream: StreamScript | None = None


@dataclass
class RouteWorld:
    """The recording collaborators one test app is wired to, and the switches a case sets."""

    issuer: RecordingNamespaceIssuer
    remote: StreamingRemote
    log: EngineLog
    enabled: bool = True
    rate_limited: bool = False
    # Source of the ids the routes draw from ``uuid.uuid4``; restarted for every case.
    ids: Iterator[int] = field(default_factory=lambda: itertools.count(1))


def run_route_case(client: FlaskClient, world: RouteWorld, case: RouteCase) -> dict[str, JsonValue]:
    """Send ``case`` and return the status, body and every collaborator call, as JSON values.

    Precondition: the client's app reads ``world`` for its feature switch and rate limit.
    Postcondition: the collaborators hold only this request's calls; nothing else is changed.
    """
    world.enabled, world.rate_limited = case.enabled, case.rate_limited
    world.ids = itertools.count(1)
    world.log.reset(case.engine)
    world.issuer.calls.clear()
    world.issuer.error = case.issuer_error() if case.issuer_error else None
    world.issuer.error_at = case.issuer_error_at
    world.remote.requests.clear()
    world.remote.closed.clear()
    world.remote.error = case.remote_error() if case.remote_error else None
    world.remote.error_at = case.remote_error_at
    world.remote.reply = None
    world.remote.replies = list(case.replies)
    world.remote.stream = case.stream or StreamScript()
    headers = dict(case.headers)
    query = dict(case.query) if case.query is not None else None
    if case.raw is not None:
        response = client.open(
            case.path,
            method=case.method,
            data=case.raw,
            content_type="application/json",
            headers=headers,
            query_string=query,
        )
    else:
        response = client.open(case.path, method=case.method, json=case.body, headers=headers, query_string=query)
    result: dict[str, object] = {
        "status": response.status_code,
        "body": response.get_json(silent=True),
        "cache_control": response.headers.get("Cache-Control"),
        "issued": list(world.issuer.calls),
        "forwarded": list(world.remote.requests),
        "engine": list(world.log.calls),
        "tasks": list(world.log.tasks),
    }
    if case.stream is not None:
        result["stream_headers"] = sorted(
            [name.lower(), value] for name, value in response.headers.items() if name.lower() != "content-length"
        )
        result["stream_body"] = response.get_data(as_text=True)
        result["stream_closed"] = len(world.remote.closed)
    # Round-trip so the result compares equal to the recorded JSON (tuples become lists).
    recorded: dict[str, JsonValue] = json.loads(json.dumps(result))
    return recorded


def standard_cases(
    name: str,
    base: RouteCase,
    *,
    replies: Iterable[JsonValue] = (),
    bodies: Iterable[JsonValue] = (),
    engine_failures: Mapping[str, Mapping[str, Answer]] = {},
    reply_count: int = 3,
    calls_knowledge_fs: bool = True,
) -> dict[str, RouteCase]:
    """The cases every route gets, built around ``base`` (the first sample reply and body).

    ``replies`` answer every remote request of the case; ``engine_failures`` maps an engine
    method to the named errors it can raise. Capability issuer and remote client failures are
    injected only when ``calls_knowledge_fs`` says the route reaches them.
    """
    cases: dict[str, RouteCase] = {}
    for index, reply in enumerate(replies):
        cases[f"{name}/reply{index}"] = replace(base, replies=(reply,) * reply_count)
    for index, body in enumerate(bodies):
        cases[f"{name}/body{index}"] = replace(base, body=body)
    cases[f"{name}/disabled"] = replace(base, enabled=False)
    cases[f"{name}/rate_limited"] = replace(base, rate_limited=True)
    issuer_errors = ISSUER_ERRORS if calls_knowledge_fs else {}
    remote_errors = REMOTE_ERRORS if calls_knowledge_fs else {}
    for label, error in issuer_errors.items():
        cases[f"{name}/issuer/{label}"] = replace(base, issuer_error=error)
    for label, error in remote_errors.items():
        cases[f"{name}/remote/{label}"] = replace(base, remote_error=error)
    for method, failures in engine_failures.items():
        for label, failure in failures.items():
            cases[f"{name}/engine/{method}/{label}"] = replace(base, engine={**base.engine, method: failure})
    if base.method in ("POST", "PUT", "PATCH"):
        cases[f"{name}/raw_invalid"] = replace(base, body=None, raw="{not json")
        cases[f"{name}/raw_list"] = replace(base, body=None, raw="[1]")
        cases[f"{name}/raw_empty"] = replace(base, body=None, raw="")
        cases[f"{name}/no_idempotency"] = replace(base, headers=())
        cases[f"{name}/bad_idempotency"] = replace(base, headers=(("Idempotency-Key", "x" * 300),))
    if base.query:
        for key in base.query:
            cases[f"{name}/query/{key}:drop"] = replace(base, query={k: v for k, v in base.query.items() if k != key})
            for bad in ("", "-1", "0", "abc", "1000", "x" * 300):
                cases[f"{name}/query/{key}:{bad[:5]}"] = replace(base, query={**base.query, key: bad})
    return cases


_ROUTE_APPS: dict[tuple[tuple[type[Resource], str], ...], Flask] = {}


def _get_route_app(routes: tuple[tuple[type[Resource], str], ...]) -> Flask:
    app = _ROUTE_APPS.get(routes)
    if app is None:
        app = Flask(__name__)
        app.config["RESTX_ERROR_404_HELP"] = False
        blueprint = Blueprint("console", __name__, url_prefix="/console/api")
        api = ExternalApi(blueprint)
        for resource, path in routes:
            api.add_resource(resource, path)
        app.register_blueprint(blueprint)
        _ROUTE_APPS[routes] = app
    return app


def build_route_client(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    world: RouteWorld,
    routes: Iterable[tuple[type[Resource], str]],
    feature_modules: Iterable[ModuleType],
) -> FlaskClient:
    """A console app serving ``routes`` for one signed-in owner, with ``world``'s switches.

    The account admission, the feature switch (looked up in ``feature_modules``), the knowledge
    rate limit, random ids and the background tasks routes queue are replaced; nothing else is.
    """
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        LOGIN_DISABLED=True,
        RBAC_ENABLED=False,
        CONSOLE_API_URL="",
        KNOWLEDGE_FS_CAPABILITY_V2_ENABLED=True,
    )
    account = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID
    account.role = TenantAccountRole.OWNER

    def current_account() -> AccountWithTenant:
        return AccountWithTenant(account, WORKSPACE_ID)

    def features() -> KnowledgeFSFeatures:
        return KnowledgeFSFeatures(enabled=world.enabled, upload_enabled=True, agent_enabled=False)

    def rate_limit() -> None:
        if world.rate_limited:
            wraps.abort(403, "Sorry, you have reached the knowledge base request rate limit of your subscription.")

    for module in (flask_admission, wraps):
        monkeypatch.setattr(module, "current_account_with_tenant", current_account)
    for module in feature_modules:
        monkeypatch.setattr(module, "get_knowledge_fs_features", features)
        if hasattr(module, "current_account_with_tenant"):
            monkeypatch.setattr(module, "current_account_with_tenant", current_account)
    monkeypatch.setattr(wraps, "check_knowledge_rate_limit", rate_limit)
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=next(world.ids)))

    def queue_initial_source(**arguments: object) -> None:
        world.log.record_task("import_initial_source", **arguments)

    def queue_finalize(**arguments: object) -> None:
        world.log.record_task("finalize_source_import", **arguments)

    monkeypatch.setattr(import_initial_source, "delay", queue_initial_source)
    monkeypatch.setattr(finalize_source_import, "delay", queue_finalize)
    return _get_route_app(tuple(routes)).test_client()
