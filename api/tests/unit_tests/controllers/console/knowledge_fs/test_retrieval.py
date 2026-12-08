"""Console routes of Retrieval, checked against the behaviour recorded before the rewrite.

``fixtures/retrieval_console_baseline.json`` holds, for every case of ``retrieval_cases``, the
status and body the routes answered with, what they asked the capability issuer, the remote
service and the query-image checks for, and for the two event streams the headers, the body and
whether the upstream stream was closed. It was recorded on the commit this slice started from, so
a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.knowledge_fs import request_checks, retrieval
from services.knowledge_fs.query_image_previews import adapters as preview_adapters
from services.knowledge_fs.query_image_previews.adapters import UploadedQueryImagePreviews
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.retrieval import adapters as retrieval_adapters
from services.knowledge_fs.retrieval.adapters import (
    RemoteRetrievalGateway,
    RemoteRetrievalStreams,
    UploadedQueryImageReferences,
)
from services.knowledge_fs.retrieval.application import RetrievalService
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from tests.helpers.unit.knowledge_fs_console_engines import (
    EngineLog,
    RecordingNamespaceIssuer,
    RecordingQueryImages,
    StreamingRemote,
)
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.retrieval_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "retrieval_console_baseline.json").read_text()
)
# The streams pass an upstream error through untouched, as main did; the error-contract check
# cannot read a streamed body, so these cases rely on the recorded body alone.
PASSED_THROUGH = frozenset(
    name for name, case in CASES.items() if case.stream is not None and case.stream.status >= 400
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSSpaceQueriesApi": retrieval.KnowledgeFSSpaceQueriesApi,
    "KnowledgeFSSpaceQueryAdmissionApi": retrieval.KnowledgeFSSpaceQueryAdmissionApi,
    "KnowledgeFSSpaceResearchTasksApi": retrieval.KnowledgeFSSpaceResearchTasksApi,
    "KnowledgeFSSpaceResearchTaskPlanApi": retrieval.KnowledgeFSSpaceResearchTaskPlanApi,
    "KnowledgeFSSpaceResearchTaskApi": retrieval.KnowledgeFSSpaceResearchTaskApi,
    "KnowledgeFSSpaceResearchTaskPartialsApi": retrieval.KnowledgeFSSpaceResearchTaskPartialsApi,
    "KnowledgeFSSpaceQueryStreamCapabilityApi": retrieval.KnowledgeFSSpaceQueryStreamCapabilityApi,
    "KnowledgeFSTaskStreamCapabilityApi": retrieval.KnowledgeFSTaskStreamCapabilityApi,
    "KnowledgeFSQueryStreamProxyApi": retrieval.KnowledgeFSQueryStreamProxyApi,
    "KnowledgeFSResearchTaskStreamProxyApi": retrieval.KnowledgeFSResearchTaskStreamProxyApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    retrieval: RetrievalService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class RetrievalConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
) -> RetrievalConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    images = RecordingQueryImages(world.log)
    # The adapters stay real; only the database reads behind them are replaced.
    monkeypatch.setattr(retrieval_adapters, "validate_query_image_references", images.validate)
    monkeypatch.setattr(preview_adapters, "load_query_image_previews", images.load_previews)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            retrieval=RetrievalService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: world.issuer),
                gateway=RemoteRetrievalGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: world.remote)),
                streams=RemoteRetrievalStreams(load_remote=lambda: world.remote),
                query_images=UploadedQueryImageReferences(session_maker=sqlite_session_factory),
                query_image_previews=UploadedQueryImagePreviews(session_maker=sqlite_session_factory),
            )
        )
    )
    monkeypatch.setattr(retrieval, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [request_checks],
    )
    return RetrievalConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(name, marks=pytest.mark.allow_error_contract_violations) if name in PASSED_THROUGH else name
        for name in sorted(CASES)
    ],
)
def test_route_behaves_as_recorded(console: RetrievalConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]
