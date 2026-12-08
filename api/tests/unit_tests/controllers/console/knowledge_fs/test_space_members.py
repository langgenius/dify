"""Console routes of Space members, checked against the behaviour recorded before the rewrite.

``fixtures/space_members_console_baseline.json`` holds, for every case of ``space_members_cases``,
the status and body the routes answered with and what they asked the local control plane for. It
was recorded on the commit this slice started from, so a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource

from controllers.console.knowledge_fs import request_checks, space_members
from services.knowledge_fs.space_members.adapters import ControlPlaneSpaceMembers
from services.knowledge_fs.space_members.application import SpaceMembersService
from tests.helpers.unit.knowledge_fs_console_engines import (
    EngineLog,
    RecordingControlPlane,
    RecordingNamespaceIssuer,
    StreamingRemote,
)
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.space_members_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "space_members_console_baseline.json").read_text()
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSSpacePermissionsApi": space_members.KnowledgeFSSpacePermissionsApi,
    "KnowledgeFSSpaceMembersApi": space_members.KnowledgeFSSpaceMembersApi,
    "KnowledgeFSSpaceExternalAccessApi": space_members.KnowledgeFSSpaceExternalAccessApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    space_members: SpaceMembersService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class SpaceMembersConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> SpaceMembersConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    control_plane = RecordingControlPlane(world.log)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            space_members=SpaceMembersService(
                records=ControlPlaneSpaceMembers(load_control_plane=lambda: control_plane)
            )
        )
    )
    monkeypatch.setattr(space_members, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [request_checks],
    )
    return SpaceMembersConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: SpaceMembersConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]
