"""Console routes of Spaces, checked against the behaviour recorded before the rewrite.

``fixtures/spaces_console_baseline.json`` holds, for every case of ``spaces_cases``, the status and
body the routes answered with, what they asked the capability issuer, the remote service and the
local control plane for, and which initial import they queued. It was recorded on the commit this
slice started from, so a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource

from controllers.console import wraps
from controllers.console.knowledge_fs import request_checks, spaces
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.spaces.adapters import (
    CeleryInitialSourceImports,
    ControlPlaneSpaceDirectory,
    ControlPlaneSpaceRecords,
    ControlPlaneSpaceTags,
    RemoteSpaceMetadataGateway,
)
from services.knowledge_fs.spaces.application import SpacesService
from tests.helpers.unit.knowledge_fs_console_engines import (
    EngineLog,
    RecordingControlPlane,
    RecordingNamespaceIssuer,
    RecordingProductCatalog,
    RecordingSpaceCommands,
    RecordingSpaceTags,
    RecordingWorkspacePermissions,
    StreamingRemote,
)
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.spaces_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "spaces_console_baseline.json").read_text()
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSSpacesApi": spaces.KnowledgeFSSpacesApi,
    "KnowledgeFSSpaceTagsApi": spaces.KnowledgeFSSpaceTagsApi,
    "KnowledgeFSSpaceApi": spaces.KnowledgeFSSpaceApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    spaces: SpacesService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class SpacesConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> SpacesConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    catalog, permissions = RecordingProductCatalog(world.log), RecordingWorkspacePermissions(world.log)
    commands, control_plane = RecordingSpaceCommands(world.log), RecordingControlPlane(world.log)
    tags = RecordingSpaceTags(world.log)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            spaces=SpacesService(
                directory=ControlPlaneSpaceDirectory(
                    load_catalog=lambda: catalog, load_permissions=lambda: permissions
                ),
                records=ControlPlaneSpaceRecords(
                    load_commands=lambda: commands, load_control_plane=lambda: control_plane
                ),
                space_access=CapabilitySpaceAccess(load_issuer=lambda: world.issuer),
                metadata=RemoteSpaceMetadataGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: world.remote)),
                tags=ControlPlaneSpaceTags(load_tags=lambda: tags),
                initial_sources=CeleryInitialSourceImports(),
            )
        )
    )
    monkeypatch.setattr(spaces, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [request_checks],
    )
    return SpacesConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: SpacesConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]


def test_space_creation_refused_by_rbac_is_never_charged_against_the_rate_limit(
    console: SpacesConsole, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    """The role and RBAC checks run before the knowledge rate limit, as on main."""
    config_overrides(RBAC_ENABLED=True)
    charged: list[str] = []
    monkeypatch.setattr(wraps, "check_knowledge_rate_limit", lambda: charged.append("knowledge"))
    monkeypatch.setattr(
        "controllers.common.rbac.checks.RBACService.CheckAccess.check",
        lambda *_args, **_kwargs: False,
    )

    response = console.client.post("/console/api/knowledge-fs/spaces", json={"name": "Space"})

    assert response.status_code == 403
    assert charged == []
    assert console.world.issuer.calls == []
