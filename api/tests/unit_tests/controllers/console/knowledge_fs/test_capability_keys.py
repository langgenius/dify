"""The console's public-key route, checked against the behaviour recorded before the rewrite.

``fixtures/capability_keys_console_baseline.json`` holds, for every case of
``capability_keys_cases``, the status and body the route answered with. It was recorded on the
commit this slice started from, so a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from flask_restx import Resource

from controllers.console.knowledge_fs import capability_keys
from services.knowledge_fs.capability_keys.adapters import ConfiguredPublicKeySource
from services.knowledge_fs.capability_keys.application import CapabilityKeysService
from tests.helpers.unit.knowledge_fs_console_engines import (
    EngineLog,
    RecordingKeyIssuer,
    RecordingNamespaceIssuer,
    StreamingRemote,
)
from tests.helpers.unit.knowledge_fs_console_routes import RouteWorld, build_route_client, run_route_case
from tests.unit_tests.controllers.console.knowledge_fs.capability_keys_cases import CASES, RESOURCES

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "capability_keys_console_baseline.json").read_text()
)


_HANDLERS: dict[str, type[Resource]] = {
    "KnowledgeFSJWKSApi": capability_keys.KnowledgeFSJWKSApi,
}


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group this route reaches in the composition root."""

    capability_keys: CapabilityKeysService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class CapabilityKeysConsole:
    client: FlaskClient
    world: RouteWorld


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> CapabilityKeysConsole:
    world = RouteWorld(issuer=RecordingNamespaceIssuer(), remote=StreamingRemote(), log=EngineLog())
    keys = RecordingKeyIssuer(world.log)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            capability_keys=CapabilityKeysService(keys=ConfiguredPublicKeySource(load_issuer=keys.create))
        )
    )
    monkeypatch.setattr(capability_keys, "application_services", lambda: services)
    client = build_route_client(
        monkeypatch,
        config_overrides,
        world,
        [(_HANDLERS[name], path) for name, path in RESOURCES],
        [capability_keys],
    )
    return CapabilityKeysConsole(client=client, world=world)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: CapabilityKeysConsole, name: str) -> None:
    result = run_route_case(console.client, console.world, CASES[name])

    assert result == BASELINE[name]
