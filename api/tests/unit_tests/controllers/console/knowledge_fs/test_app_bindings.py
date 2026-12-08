"""Console routes of App bindings, checked against the behaviour recorded before the rewrite.

``fixtures/app_bindings_console_baseline.json`` holds, for every case of ``app_bindings_cases``,
the status and body the routes answered with and what they asked the app binding rules for. It
was recorded on the commit this slice started from, so a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource

from controllers.console.knowledge_fs import app_bindings, request_checks
from services.knowledge_fs.app_bindings.adapters import ManagedAppBindings
from services.knowledge_fs.app_bindings.application import AppBindingsService
from tests.helpers.unit.knowledge_fs_console_engines import (
    EngineLog,
    RecordingAppBindings,
    RecordingNamespaceIssuer,
    StreamingRemote,
)
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.app_bindings_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "app_bindings_console_baseline.json").read_text()
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSSpaceAppBindingsApi": app_bindings.KnowledgeFSSpaceAppBindingsApi,
    "KnowledgeFSSpaceAppBindingApi": app_bindings.KnowledgeFSSpaceAppBindingApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    app_bindings: AppBindingsService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class AppBindingsConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> AppBindingsConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    bindings = RecordingAppBindings(world.log)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            app_bindings=AppBindingsService(records=ManagedAppBindings(load_management=lambda: bindings))
        )
    )
    monkeypatch.setattr(app_bindings, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [request_checks],
    )
    return AppBindingsConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: AppBindingsConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]
