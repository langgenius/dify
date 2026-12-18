"""Console routes of the Space overview, checked against the behaviour recorded before the rewrite.

``fixtures/space_overview_console_baseline.json`` holds, for every case of
``space_overview_cases``, the status and body the routes answered with, what they asked the
capability issuer and the remote service for, and the linked-app count they read locally. It was
recorded on the commit this slice started from, so a difference here is a behaviour change. The
damaged-reply cases cover how KnowledgeFS's overview replies are parsed.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource
from pydantic import ValidationError

from controllers.console.knowledge_fs import request_checks, space_overview
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.space_overview.adapters import AppBindingLinkedApps, RemoteSpaceOverviewGateway
from services.knowledge_fs.space_overview.application import SpaceOverviewService
from tests.helpers.unit.knowledge_fs_console_engines import (
    EngineLog,
    RecordingAppBindings,
    RecordingNamespaceIssuer,
    StreamingRemote,
)
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.space_overview_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "space_overview_console_baseline.json").read_text()
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSSpaceOverviewStatsApi": space_overview.KnowledgeFSSpaceOverviewStatsApi,
    "KnowledgeFSSpaceOverviewQueryOutcomesApi": space_overview.KnowledgeFSSpaceOverviewQueryOutcomesApi,
    "KnowledgeFSSpaceOverviewInventoryApi": space_overview.KnowledgeFSSpaceOverviewInventoryApi,
    "KnowledgeFSSpaceOverviewAttentionApi": space_overview.KnowledgeFSSpaceOverviewAttentionApi,
    "KnowledgeFSSpaceOverviewActivityApi": space_overview.KnowledgeFSSpaceOverviewActivityApi,
    "KnowledgeFSSpaceOverviewHealthApi": space_overview.KnowledgeFSSpaceOverviewHealthApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    space_overview: SpaceOverviewService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class SpaceOverviewConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> SpaceOverviewConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    bindings = RecordingAppBindings(world.log)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            space_overview=SpaceOverviewService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: world.issuer),
                gateway=RemoteSpaceOverviewGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: world.remote)),
                linked_apps=AppBindingLinkedApps(load_counter=lambda: bindings),
            )
        )
    )
    monkeypatch.setattr(space_overview, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [request_checks],
    )
    return SpaceOverviewConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: SpaceOverviewConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]


def test_activity_range_compares_a_zoned_and_a_zoneless_bound_in_utc() -> None:
    query = space_overview.KnowledgeFSOverviewActivityListQuery.model_validate(
        {"from": "2026-01-01T10:00:00+08:00", "to": "2026-01-01T03:00:00"}
    )

    assert query.from_at == datetime(2026, 1, 1, 2, tzinfo=UTC)
    assert query.to_at == datetime(2026, 1, 1, 3, tzinfo=UTC)


def test_activity_range_refuses_a_zoned_start_after_a_zoneless_end() -> None:
    with pytest.raises(ValidationError, match="from must not be after to"):
        space_overview.KnowledgeFSOverviewActivityListQuery.model_validate(
            {"from": "2026-01-01T12:00:00+08:00", "to": "2026-01-01T03:00:00"}
        )


def test_activity_range_reads_a_zoneless_time_as_utc() -> None:
    query = space_overview.KnowledgeFSOverviewActivityListQuery.model_validate({"from": "2026-01-01T00:00:00"})

    assert query.from_at == datetime(2026, 1, 1, tzinfo=UTC)
