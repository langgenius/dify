"""Console routes of Source previews, checked against the behaviour recorded before the rewrite.

``fixtures/source_previews_console_baseline.json`` holds, for every case of
``source_previews_cases``, the status and body the routes answered with, what they asked the
capability issuer, the remote service and the datasource preview for. It was recorded on the
commit this slice started from, so a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource

from controllers.console.knowledge_fs import request_checks, source_previews
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.source_previews.adapters import PluginDatasourcePreviews, RemotePreviewJobsGateway
from services.knowledge_fs.source_previews.application import SourcePreviewsService
from services.knowledge_fs.space_access.adapters import CapabilityWorkspaceAccess
from tests.helpers.unit.knowledge_fs_console_engines import (
    EngineLog,
    RecordingNamespaceIssuer,
    RecordingSourcePreviews,
    StreamingRemote,
)
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.source_previews_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "source_previews_console_baseline.json").read_text()
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSInitialSourcePreviewApi": source_previews.KnowledgeFSInitialSourcePreviewApi,
    "KnowledgeFSInitialSourcePreviewJobsApi": source_previews.KnowledgeFSInitialSourcePreviewJobsApi,
    "KnowledgeFSInitialSourcePreviewJobApi": source_previews.KnowledgeFSInitialSourcePreviewJobApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    source_previews: SourcePreviewsService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class SourcePreviewsConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> SourcePreviewsConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    engine = RecordingSourcePreviews(world.log)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            source_previews=SourcePreviewsService(
                previews=PluginDatasourcePreviews(load_engine=lambda: engine),
                workspace_access=CapabilityWorkspaceAccess(load_issuer=lambda: world.issuer),
                jobs=RemotePreviewJobsGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: world.remote)),
            )
        )
    )
    monkeypatch.setattr(source_previews, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [request_checks],
    )
    return SourcePreviewsConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: SourcePreviewsConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]
