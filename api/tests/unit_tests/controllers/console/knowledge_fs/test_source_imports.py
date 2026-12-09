"""Console routes of Source imports, checked against the behaviour recorded before the rewrite.

``fixtures/source_imports_console_baseline.json`` holds, for every case of
``source_imports_cases``, the status and body the routes answered with, what they asked the
capability issuer and the remote service for, and which import they queued. It was recorded on
the commit this slice started from, so a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource

from controllers.console.knowledge_fs import request_checks, source_imports
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.source_imports.adapters import CeleryImportFinisher, RemoteSourceImportsGateway
from services.knowledge_fs.source_imports.application import SourceImportsService
from services.knowledge_fs.sources.adapters import RemoteSyncPolicyRevisions
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from tests.helpers.unit.knowledge_fs_console_engines import EngineLog, RecordingNamespaceIssuer, StreamingRemote
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.source_imports_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "source_imports_console_baseline.json").read_text()
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSSpaceSourceCrawlPreviewApi": source_imports.KnowledgeFSSpaceSourceCrawlPreviewApi,
    "KnowledgeFSSpaceSourceCrawlImportApi": source_imports.KnowledgeFSSpaceSourceCrawlImportApi,
    "KnowledgeFSSpaceSourceWorkflowImportApi": source_imports.KnowledgeFSSpaceSourceWorkflowImportApi,
    "KnowledgeFSSourceWorkflowApi": source_imports.KnowledgeFSSourceWorkflowApi,
    "KnowledgeFSSourceWorkflowCancelApi": source_imports.KnowledgeFSSourceWorkflowCancelApi,
    "KnowledgeFSSourceWorkflowRetryApi": source_imports.KnowledgeFSSourceWorkflowRetryApi,
    "KnowledgeFSSourceWorkflowPagesApi": source_imports.KnowledgeFSSourceWorkflowPagesApi,
    "KnowledgeFSSourceWorkflowSelectionApi": source_imports.KnowledgeFSSourceWorkflowSelectionApi,
    "KnowledgeFSSourceAsyncImportApi": source_imports.KnowledgeFSSourceAsyncImportApi,
    "KnowledgeFSSpaceSourcePagesApi": source_imports.KnowledgeFSSpaceSourcePagesApi,
    "KnowledgeFSSpaceSourcePageImportApi": source_imports.KnowledgeFSSpaceSourcePageImportApi,
    "KnowledgeFSSpaceSourceFilesApi": source_imports.KnowledgeFSSpaceSourceFilesApi,
    "KnowledgeFSSpaceSourceFileImportApi": source_imports.KnowledgeFSSpaceSourceFileImportApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    source_imports: SourceImportsService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class SourceImportsConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> SourceImportsConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    remote = KnowledgeFSRemoteCalls(load_remote=lambda: world.remote)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            source_imports=SourceImportsService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: world.issuer),
                gateway=RemoteSourceImportsGateway(remote=remote),
                policy_revisions=RemoteSyncPolicyRevisions(remote=remote),
                finisher=CeleryImportFinisher(),
            )
        )
    )
    monkeypatch.setattr(source_imports, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [request_checks],
    )
    return SourceImportsConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: SourceImportsConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]
