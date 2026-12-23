"""A plugin from a file or a GitHub release installs as in the console, and a file also comes through MCP."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO

import pytest
from werkzeug.test import TestResponse

from configs import dify_config
from controllers.openapi._mcp_tools import CallTool
from core.plugin.plugin_service import PluginService
from services.errors.billing import BillingError
from services.feature_service import FeatureService
from tests.unit_tests.controllers.openapi.test_one_shot_calls import World
from tests.unit_tests.controllers.openapi.test_one_shot_calls import world as world  # noqa: PLC0414

PACKAGE = b"a plugin package"
IDENTIFIER = "acme/search:0.1.0@abc"
RELEASE = {"repo": "acme/dify-search", "version": "0.1.0", "package": "search.difypkg"}

type Calls = list[tuple[object, ...]]


@dataclass(frozen=True)
class _Uploaded:
    unique_identifier: str = IDENTIFIER


@dataclass(frozen=True)
class _Started:
    task_id: str = "task-1"
    all_installed: bool = False


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    made: Calls = []

    def answering(name: str, answer: object) -> Callable[..., object]:
        def call(_tenant_id: str, *args: object) -> object:
            made.append((name, *args))
            return answer

        return call

    uploaded = _Uploaded()
    started = _Started()
    for name, answer in (
        ("upload_pkg", uploaded),
        ("upload_pkg_from_github", uploaded),
        ("install_from_local_pkg", started),
        ("install_from_github", started),
    ):
        monkeypatch.setattr(PluginService, name, answering(name, answer))
    return made


def _post(world: World, action: str, **request: object) -> TestResponse:
    path = f"/openapi/v1/workspaces/{world.caller.workspace_id}/plugins:{action}"
    return world.caller.client.post(path, headers=world.caller.headers, **request)


def _send_file(world: World, content: bytes = PACKAGE) -> TestResponse:
    return _post(world, "install-package", data={"package": (BytesIO(content), "search.difypkg")})


def test_a_file_is_uploaded_and_installed_and_answers_the_task_to_check(world: World, calls: Calls) -> None:
    answer = _send_file(world).get_json()

    assert calls == [("upload_pkg", PACKAGE), ("install_from_local_pkg", [IDENTIFIER])]
    assert (answer["task_id"], answer["hints"][0]["op"]) == ("task-1", "describe.plugin.task")


def test_a_github_release_is_fetched_by_the_server_and_installed(world: World, calls: Calls) -> None:
    answer = _post(world, "install-github", json=RELEASE).get_json()

    release = tuple(RELEASE.values())
    assert calls == [("upload_pkg_from_github", *release), ("install_from_github", IDENTIFIER, *release)]
    assert answer["task_id"] == "task-1"


def test_a_file_comes_through_mcp_with_the_one_time_command(world: World, calls: Calls) -> None:
    package = {"file": "./search.difypkg", "sha256": hashlib.sha256(PACKAGE).hexdigest()}
    command = world.command(
        CallTool.WRITE, "install.plugin.package", workspace_id=world.caller.workspace_id, package=package
    )
    assert calls == []

    first, second = world.use(command, PACKAGE), world.use(command, PACKAGE)

    assert first.get_json()["task_id"] == "task-1"
    assert second.get_json() == first.get_json()
    assert calls == [("upload_pkg", PACKAGE), ("install_from_local_pkg", [IDENTIFIER])]


def test_a_file_over_the_plugin_limit_is_refused(world: World, calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dify_config, "PLUGIN_MAX_PACKAGE_SIZE", 10)

    assert _send_file(world, b"x" * 100_000).status_code == 413
    assert calls == []


def test_a_workspace_without_a_paid_plan_is_refused_before_anything_is_fetched(
    world: World, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FeatureService, "can_install_local_plugin_package", lambda _tenant_id: False)

    refused = [_send_file(world), _post(world, "install-github", json=RELEASE)]

    assert [(answer.status_code, answer.get_json()["code"]) for answer in refused] == [(403, "paid_plan_required")] * 2
    assert calls == []


def test_a_plan_that_cannot_be_read_installs_nothing(
    world: World, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unknown(_tenant_id: str) -> bool:
        raise BillingError("billing is down")

    monkeypatch.setattr(FeatureService, "can_install_local_plugin_package", unknown)

    assert _send_file(world).status_code == 503
    assert calls == []
