import json
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Any, NamedTuple
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import BaseModel, JsonValue
from requests import HTTPError
from werkzeug import Request

from core.plugin.entities.bundle import PluginBundleDependency, PluginBundleDependencyType
from core.plugin.entities.plugin import (
    MissingPluginDependency,
    PluginCategory,
    PluginDeclaration,
    PluginEntity,
    PluginInstallation,
    PluginInstallationSource,
    PluginResourceRequirements,
)
from core.plugin.entities.plugin_daemon import (
    CredentialType,
    PluginDaemonInnerError,
    PluginDecodeResponse,
    PluginInstallTask,
    PluginInstallTaskStartResponse,
    PluginListResponse,
    PluginListWithoutTotalResponse,
    PluginVerification,
)
from core.plugin.impl.base import BasePluginClient, use_plugin_daemon_request_timeout
from core.plugin.impl.exc import (
    PluginDaemonBadRequestError,
    PluginDaemonClientSideError,
    PluginDaemonError,
    PluginDaemonInternalServerError,
    PluginDaemonNotFoundError,
    PluginDaemonUnauthorizedError,
    PluginDaemonUnavailableError,
    PluginInvokeError,
    PluginNotFoundError,
    PluginPermissionDeniedError,
    PluginUniqueIdentifierError,
)
from core.plugin.impl.plugin import PluginInstaller
from core.plugin.impl.tool import PluginToolManager
from graphon.model_runtime.errors.invoke import (
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeConnectionError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from models.provider_ids import GenericProviderID
from tests.helpers.unit.model_provider_daemon_fixtures import ModelProviderDaemon


def _declaration(name: str = "test-plugin", version: str = "1.0.0", **overrides: JsonValue) -> dict[str, JsonValue]:
    """Build the manifest a daemon sends for a plugin without any tool or model provider."""
    return {
        "version": version,
        "author": "test-author",
        "name": name,
        "description": {"en_US": "Test plugin", "zh_Hans": "测试插件"},
        "icon": "icon.png",
        "label": {"en_US": "Test Plugin", "zh_Hans": "测试插件"},
        "created_at": "2024-01-01T00:00:00Z",
        "resource": {"memory": 512, "permission": None},
        "plugins": {},
        "meta": {"version": version},
        **overrides,
    }


def _installation(plugin_id: str = "plugin-123") -> dict[str, JsonValue]:
    return {
        "id": f"entity-{plugin_id}",
        "created_at": "2023-01-01T00:00:00Z",
        "updated_at": "2023-01-02T00:00:00Z",
        "tenant_id": "test-tenant",
        "endpoints_setups": 0,
        "endpoints_active": 0,
        "runtime_type": "remote",
        "source": "marketplace",
        "meta": {},
        "plugin_id": plugin_id,
        "plugin_unique_identifier": f"test-org/{plugin_id}/1.0.0",
        "version": "1.0.0",
        "checksum": "abc123",
        "declaration": _declaration(),
    }


def _plugin(plugin_id: str = "plugin-123") -> dict[str, JsonValue]:
    return {**_installation(plugin_id), "name": "Test Plugin", "installation_id": "install-123"}


def _task(task_id: str, status: str, completed: int, total: int) -> dict[str, JsonValue]:
    return {
        "id": task_id,
        "created_at": "2024-01-01T00:00:00Z",
        "updated_at": "2024-01-01T00:00:00Z",
        "status": status,
        "total_plugins": total,
        "completed_plugins": completed,
        "plugins": [],
    }


def _task_row(task: PluginInstallTask) -> tuple[str, str, int, int, int]:
    return task.id, task.status.value, task.completed_plugins, task.total_plugins, len(task.plugins)


class _Upload(NamedTuple):
    field: str
    content: bytes
    verify_signature: str


class _Exchange(NamedTuple):
    """One request the daemon expects and the ``data`` it answers with."""

    method: str
    path: str
    answer: JsonValue
    query: dict[str, list[str]] = {}
    body: JsonValue = None
    upload: _Upload | None = None


@contextmanager
def _installer(*exchanges: _Exchange) -> Generator[PluginInstaller]:
    """Yield an installer whose daemon answers exactly these requests, once each and in this order."""
    pending = list(exchanges)

    def answer(request: httpx.Request) -> httpx.Response:
        assert pending, f"unexpected request: {request.method} {request.url}"
        expected = pending.pop(0)
        assert (request.method, request.url.path) == (expected.method, f"/plugin/{expected.path}")
        assert parse_qs(request.url.query.decode(), keep_blank_values=True) == expected.query
        assert request.headers["X-Api-Key"] == "installer-key"
        if expected.upload is not None:
            form = Request.from_values(
                method="POST", data=request.content, content_type=request.headers["Content-Type"]
            )
            file = form.files[expected.upload.field]
            assert (file.filename, file.mimetype) == (expected.upload.field, "application/octet-stream")
            assert file.read() == expected.upload.content
            assert len(form.files) == 1
            assert form.form.to_dict(flat=False) == {"verify_signature": [expected.upload.verify_signature]}
        elif expected.body is not None:
            assert request.headers["Content-Type"] == "application/json"
            assert json.loads(request.content) == expected.body
        else:
            assert request.content == b""
        return httpx.Response(200, json={"code": 0, "message": "", "data": expected.answer})

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        yield PluginInstaller(httpx_client=client)
    assert not pending


def _error_response(error_type: str, message: str) -> httpx.Response:
    error = json.dumps({"error_type": error_type, "message": message})
    return httpx.Response(200, json={"code": -1, "message": error, "data": None})


class TestPluginInstaller:
    @pytest.fixture(autouse=True)
    def _daemon_key(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(PLUGIN_DAEMON_KEY="installer-key")

    def test_list_plugins(self) -> None:
        query = {"page": ["1"], "page_size": ["256"], "response_type": ["paged"]}
        with _installer(
            _Exchange("GET", "test-tenant/management/list", {"list": [_plugin()], "total": 1}, query),
            _Exchange("GET", "empty-tenant/management/list", {"list": [], "total": 0}, query),
        ) as installer:
            plugins = installer.list_plugins("test-tenant")
            assert installer.list_plugins("empty-tenant") == []

        assert plugins == [PluginEntity.model_validate(_plugin())]
        assert (plugins[0].plugin_id, plugins[0].name) == ("plugin-123", "Test Plugin")

    def test_list_plugins_with_total(self) -> None:
        path = "test-tenant/management/list"
        page: dict[str, JsonValue] = {
            "list": [_plugin("plugin-b"), _plugin("plugin-a"), _plugin("plugin-b")],
            "total": 10,
        }
        with _installer(
            _Exchange("GET", path, page, {"page": ["1"], "page_size": ["5"], "response_type": ["paged"]}),
            _Exchange(
                "GET",
                path,
                {"list": [], "total": 50},
                {"page": ["2"], "page_size": ["20"], "response_type": ["paged"]},
            ),
        ) as installer:
            first = installer.list_plugins_with_total("test-tenant", page=1, page_size=5)
            second = installer.list_plugins_with_total("test-tenant", page=2, page_size=20)

        assert [plugin.plugin_id for plugin in first.list] == ["plugin-b", "plugin-a", "plugin-b"]
        assert first.total == 10
        assert second == PluginListResponse(list=[], total=50)

    def test_list_plugins_by_category(self) -> None:
        with _installer(
            _Exchange(
                "GET",
                "test-tenant/management/tool/list",
                {"list": [_plugin()], "has_more": True},
                {
                    "page": ["2"],
                    "page_size": ["10"],
                    "response_type": ["paged"],
                    "query": ["weather"],
                    "tags": ["search", "rag"],
                    "language": ["zh_Hans"],
                },
            ),
            # Without the optional arguments: an empty query, no tags and English.
            _Exchange(
                "GET",
                "test-tenant/management/agent-strategy/list",
                {"list": [], "has_more": False},
                {
                    "page": ["1"],
                    "page_size": ["256"],
                    "response_type": ["paged"],
                    "query": [""],
                    "language": ["en_US"],
                },
            ),
        ) as installer:
            filtered = installer.list_plugins_by_category(
                "test-tenant",
                category=PluginCategory.Tool,
                page=2,
                page_size=10,
                query="weather",
                tags=["search", "rag"],
                language="zh_Hans",
            )
            plain = installer.list_plugins_by_category("test-tenant", PluginCategory.AgentStrategy, 1, 256)

        assert filtered == PluginListWithoutTotalResponse(list=[PluginEntity.model_validate(_plugin())], has_more=True)
        assert plain == PluginListWithoutTotalResponse(list=[], has_more=False)

    def test_list_installed_plugin_ids(self) -> None:
        """The lightweight ID endpoint is unpaginated and does not request plugin details."""
        path = "test-tenant/management/installation/ids"
        with _installer(
            _Exchange(
                "GET", path, {"plugin_ids": ["langgenius/openai", "langgenius/anthropic"]}, {"category": ["tool"]}
            ),
            _Exchange("GET", path, {"plugin_ids": ["langgenius/cohere"]}, {"category": ["model"]}),
        ) as installer:
            assert installer.list_installed_plugin_ids("test-tenant", PluginCategory.Tool) == [
                "langgenius/openai",
                "langgenius/anthropic",
            ]
            assert installer.list_installed_plugin_ids("test-tenant", PluginCategory.Model) == ["langgenius/cohere"]

    def test_fetch_plugin_by_identifier(self) -> None:
        path = "test-tenant/management/fetch/identifier"
        with _installer(
            _Exchange("GET", path, True, {"plugin_unique_identifier": ["test-org/test-plugin/1.0.0"]}),
            _Exchange("GET", path, False, {"plugin_unique_identifier": ["non-existent/plugin/1.0.0"]}),
        ) as installer:
            assert installer.fetch_plugin_by_identifier("test-tenant", "test-org/test-plugin/1.0.0") is True
            assert installer.fetch_plugin_by_identifier("test-tenant", "non-existent/plugin/1.0.0") is False

    def test_upload_pkg(self) -> None:
        path = "test-tenant/management/install/upload/package"
        minimal_manifest: dict[str, JsonValue] = {
            "version": "1.0.0",
            "author": "test-org",
            "name": "minimal-plugin",
            "description": {"en_US": "Test plugin"},
            "icon": "icon.png",
            "label": {"en_US": "Test Plugin"},
            "created_at": "2024-01-01T00:00:00Z",
            "resource": {"memory": 256},
            "plugins": {},
            "meta": {},
        }
        with _installer(
            _Exchange(
                "POST",
                path,
                {
                    "unique_identifier": "test-org/test-plugin/1.0.0",
                    "manifest": _declaration(),
                    "verification": {"authorized_category": "community"},
                },
                upload=_Upload("dify_pkg", b"mock-plugin-package-data", "false"),
            ),
            _Exchange(
                "POST",
                path,
                {
                    "unique_identifier": "verified-org/verified-plugin/1.0.0",
                    "manifest": _declaration("verified-plugin"),
                    "verification": {"authorized_category": "partner"},
                },
                upload=_Upload("dify_pkg", b"signed-plugin-package", "true"),
            ),
            _Exchange(
                "POST",
                path,
                {"unique_identifier": "test-org/minimal", "manifest": minimal_manifest, "verification": None},
                upload=_Upload("dify_pkg", b"\x00\xff\n\x01", "false"),
            ),
        ) as installer:
            unverified = installer.upload_pkg("test-tenant", b"mock-plugin-package-data", verify_signature=False)
            verified = installer.upload_pkg("test-tenant", b"signed-plugin-package", verify_signature=True)
            default = installer.upload_pkg("test-tenant", b"\x00\xff\n\x01")

        assert unverified == PluginDecodeResponse(
            unique_identifier="test-org/test-plugin/1.0.0",
            manifest=PluginDeclaration.model_validate(_declaration()),
            verification=PluginVerification(authorized_category=PluginVerification.AuthorizedCategory.Community),
        )
        assert verified.unique_identifier == "verified-org/verified-plugin/1.0.0"
        assert verified.manifest.name == "verified-plugin"
        assert verified.verification == PluginVerification(
            authorized_category=PluginVerification.AuthorizedCategory.Partner
        )
        assert default.unique_identifier == "test-org/minimal"
        assert default.manifest.name == "minimal-plugin"
        assert default.verification is None

    def test_upload_bundle(self) -> None:
        path = "test-tenant/management/install/upload/bundle"
        marketplace: dict[str, JsonValue] = {
            "type": "marketplace",
            "value": {"organization": "langgenius", "plugin": "search-tool", "version": "1.2.0"},
        }
        github: dict[str, JsonValue] = {
            "type": "github",
            "value": {
                "repo_address": "https://github.com/example/plugin",
                "repo": "example/plugin",
                "release": "v2.0.0",
                "packages": "plugin-v2.0.0.zip",
            },
        }
        package: dict[str, JsonValue] = {
            "type": "package",
            "value": {
                "unique_identifier": "org/bundled-plugin/1.5.0",
                "manifest": _declaration("bundled-plugin", "1.5.0"),
            },
        }
        with _installer(
            _Exchange("POST", path, [marketplace], upload=_Upload("dify_bundle", b"marketplace-bundle", "false")),
            _Exchange("POST", path, [github], upload=_Upload("dify_bundle", b"github-bundle", "false")),
            _Exchange("POST", path, [package], upload=_Upload("dify_bundle", b"package-bundle", "false")),
            _Exchange("POST", path, [marketplace, github], upload=_Upload("dify_bundle", b"mixed-bundle", "false")),
            _Exchange("POST", path, [github, marketplace], upload=_Upload("dify_bundle", b"mixed-bundle", "true")),
        ) as installer:
            from_marketplace = installer.upload_bundle("test-tenant", b"marketplace-bundle")
            from_github = installer.upload_bundle("test-tenant", b"github-bundle")
            from_package = installer.upload_bundle("test-tenant", b"package-bundle")
            unverified = installer.upload_bundle("test-tenant", b"mixed-bundle", verify_signature=False)
            verified = installer.upload_bundle("test-tenant", b"mixed-bundle", verify_signature=True)

        marketplace_dependency = PluginBundleDependency(
            type=PluginBundleDependencyType.Marketplace,
            value=PluginBundleDependency.Marketplace(organization="langgenius", plugin="search-tool", version="1.2.0"),
        )
        github_dependency = PluginBundleDependency(
            type=PluginBundleDependencyType.Github,
            value=PluginBundleDependency.Github(
                repo_address="https://github.com/example/plugin",
                repo="example/plugin",
                release="v2.0.0",
                packages="plugin-v2.0.0.zip",
            ),
        )
        assert from_marketplace == [marketplace_dependency]
        assert from_github == [github_dependency]
        assert from_package == [
            PluginBundleDependency(
                type=PluginBundleDependencyType.Package,
                value=PluginBundleDependency.Package(
                    unique_identifier="org/bundled-plugin/1.5.0",
                    manifest=PluginDeclaration.model_validate(_declaration("bundled-plugin", "1.5.0")),
                ),
            )
        ]
        assert unverified == [marketplace_dependency, github_dependency]
        assert verified == [github_dependency, marketplace_dependency]

    def test_install_from_identifiers(self) -> None:
        path = "test-tenant/management/install/identifiers"
        with _installer(
            _Exchange(
                "POST",
                path,
                {"all_installed": False, "task_id": "task-123"},
                body={
                    "plugin_unique_identifiers": ["plugin1/1.0.0", "plugin2/2.0.0"],
                    "source": "marketplace",
                    "metas": [{"key": "value1"}, {"key": "value2"}],
                },
            ),
            _Exchange(
                "POST",
                path,
                {"all_installed": True, "task_id": ""},
                body={"plugin_unique_identifiers": ["existing-plugin/1.0.0"], "source": "package", "metas": [{}]},
            ),
            _Exchange(
                "POST",
                path,
                {"all_installed": False, "task_id": "task-github"},
                body={"plugin_unique_identifiers": ["plugin3/3.0.0"], "source": "github", "metas": [{}]},
            ),
            _Exchange(
                "POST",
                path,
                {"all_installed": False, "task_id": "task-remote"},
                body={"plugin_unique_identifiers": [], "source": "remote", "metas": []},
            ),
        ) as installer:
            started = installer.install_from_identifiers(
                tenant_id="test-tenant",
                identifiers=["plugin1/1.0.0", "plugin2/2.0.0"],
                source=PluginInstallationSource.Marketplace,
                metas=[{"key": "value1"}, {"key": "value2"}],
            )
            installed = installer.install_from_identifiers(
                "test-tenant", ["existing-plugin/1.0.0"], PluginInstallationSource.Package, [{}]
            )
            github = installer.install_from_identifiers(
                "test-tenant", ["plugin3/3.0.0"], PluginInstallationSource.Github, [{}]
            )
            remote = installer.install_from_identifiers("test-tenant", [], PluginInstallationSource.Remote, [])

        assert started == PluginInstallTaskStartResponse(all_installed=False, task_id="task-123")
        assert installed == PluginInstallTaskStartResponse(all_installed=True, task_id="")
        assert (github.task_id, remote.task_id) == ("task-github", "task-remote")

    def test_upgrade_plugin(self) -> None:
        with _installer(
            _Exchange(
                "POST",
                "test-tenant/management/install/upgrade",
                {"all_installed": False, "task_id": "upgrade-task-123"},
                body={
                    "original_plugin_unique_identifier": "plugin/1.0.0",
                    "new_plugin_unique_identifier": "plugin/2.0.0",
                    "source": "marketplace",
                    "meta": {"upgrade": "true"},
                },
            )
        ) as installer:
            result = installer.upgrade_plugin(
                tenant_id="test-tenant",
                original_plugin_unique_identifier="plugin/1.0.0",
                new_plugin_unique_identifier="plugin/2.0.0",
                source=PluginInstallationSource.Marketplace,
                meta={"upgrade": "true"},
            )

        assert result == PluginInstallTaskStartResponse(all_installed=False, task_id="upgrade-task-123")

    def test_fetch_plugin_installation_task(self) -> None:
        rows = [
            ("pending-task", "pending", 0, 3),
            ("task-123", "running", 1, 3),
            ("running-task", "running", 2, 5),
            ("success-task", "success", 4, 4),
            ("failed-task", "failed", 1, 3),
        ]
        with _installer(
            *(_Exchange("GET", f"test-tenant/management/install/tasks/{row[0]}", _task(*row)) for row in rows)
        ) as installer:
            tasks = [installer.fetch_plugin_installation_task("test-tenant", row[0]) for row in rows]

        assert [_task_row(task) for task in tasks] == [(*row, 0) for row in rows]

    def test_fetch_plugin_installation_tasks(self) -> None:
        path = "test-tenant/management/install/tasks"
        with _installer(
            _Exchange(
                "GET",
                path,
                [_task("task-1", "running", 1, 2), _task("task-2", "success", 1, 1)],
                {"page": ["1"], "page_size": ["10"]},
            ),
            _Exchange("GET", path, [], {"page": ["3"], "page_size": ["25"]}),
        ) as installer:
            tasks = installer.fetch_plugin_installation_tasks("test-tenant", page=1, page_size=10)
            assert installer.fetch_plugin_installation_tasks("test-tenant", page=3, page_size=25) == []

        assert [_task_row(task) for task in tasks] == [("task-1", "running", 1, 2, 0), ("task-2", "success", 1, 1, 0)]

    @pytest.mark.parametrize("answer", [True, False])
    def test_delete_tasks_and_uninstall(self, answer: bool) -> None:
        tasks = "test-tenant/management/install/tasks"
        with _installer(
            _Exchange("POST", f"{tasks}/task-123/delete", answer),
            _Exchange("POST", f"{tasks}/task-123/delete/plugin-identifier", answer),
            _Exchange("POST", f"{tasks}/delete_all", answer),
            _Exchange(
                "POST", "test-tenant/management/uninstall", answer, body={"plugin_installation_id": "install-123"}
            ),
        ) as installer:
            assert installer.delete_plugin_installation_task("test-tenant", "task-123") is answer
            item_deleted = installer.delete_plugin_installation_task_item(
                "test-tenant", "task-123", "plugin-identifier"
            )
            assert item_deleted is answer
            assert installer.delete_all_plugin_installation_task_items("test-tenant") is answer
            assert installer.uninstall("test-tenant", "install-123") is answer

    def test_fetch_plugin_manifest(self) -> None:
        def manifest() -> dict[str, JsonValue]:
            return _declaration(
                description={"en_US": "Multilingual support", "zh_Hans": "支持多语言", "ja_JP": "多言語対応"},
                label={"en_US": "Multilingual Plugin", "zh_Hans": "多语言插件", "ja_JP": "多言語プラグイン"},
                meta={"version": "1.0.0", "minimum_dify_version": "0.6.0"},
            )

        with _installer(
            _Exchange(
                "GET",
                "test-tenant/management/fetch/manifest",
                manifest(),
                {"plugin_unique_identifier": ["test-org/test-plugin/1.0.0"]},
            )
        ) as installer:
            result = installer.fetch_plugin_manifest("test-tenant", "test-org/test-plugin/1.0.0")

        assert result == PluginDeclaration.model_validate(manifest())
        assert (result.name, result.version, result.author) == ("test-plugin", "1.0.0", "test-author")
        assert result.meta.minimum_dify_version == "0.6.0"
        assert (result.description.en_US, result.description.zh_Hans) == ("Multilingual support", "支持多语言")
        assert (result.label.en_US, result.label.zh_Hans) == ("Multilingual Plugin", "多语言插件")

    def test_decode_plugin_from_identifier(self) -> None:
        with _installer(
            _Exchange(
                "GET",
                "test-tenant/management/decode/from_identifier",
                {
                    "unique_identifier": "org/decode-plugin/2.0.0",
                    "manifest": _declaration("decode-plugin", "2.0.0", category="model"),
                },
                {
                    "plugin_unique_identifier": ["org/decode-plugin/2.0.0"],
                    "PluginUniqueIdentifier": ["org/decode-plugin/2.0.0"],
                },
            )
        ) as installer:
            result = installer.decode_plugin_from_identifier("test-tenant", "org/decode-plugin/2.0.0")

        assert result == PluginDecodeResponse(
            unique_identifier="org/decode-plugin/2.0.0",
            manifest=PluginDeclaration.model_validate(_declaration("decode-plugin", "2.0.0")),
            verification=None,
        )
        assert result.manifest.name == "decode-plugin"

    def test_fetch_plugin_installation_by_ids(self) -> None:
        with _installer(
            _Exchange(
                "POST",
                "test-tenant/management/installation/fetch/batch",
                [_installation("plugin-1")],
                body={"plugin_ids": ["plugin-1", "plugin-2"]},
            )
        ) as installer:
            result = installer.fetch_plugin_installation_by_ids("test-tenant", ["plugin-1", "plugin-2"])

        assert result == [PluginInstallation.model_validate(_installation("plugin-1"))]
        assert result[0].plugin_id == "plugin-1"

    def test_fetch_plugin_installation_sources_by_ids_does_not_validate_declarations(
        self, model_provider_daemon: ModelProviderDaemon
    ) -> None:
        model_provider_daemon.serve_installations(
            {
                "plugin_id": "org/plugin1",
                "plugin_unique_identifier": "org/plugin1:1.0.0@checksum",
                "source": "marketplace",
                "declaration": {"this": "is not a plugin declaration"},
            },
            {"plugin_unique_identifier": "org/plugin2:2.0.0@checksum", "source": "remote"},
        )

        result = PluginInstaller().fetch_plugin_installation_sources_by_ids(
            "test-tenant", ["org/plugin1", "org/plugin2"]
        )

        assert [(record.plugin_unique_identifier, record.source) for record in result] == [
            ("org/plugin1:1.0.0@checksum", PluginInstallationSource.Marketplace),
            ("org/plugin2:2.0.0@checksum", PluginInstallationSource.Remote),
        ]
        assert model_provider_daemon.installation_requests == [
            ("test-tenant", {"plugin_ids": ["org/plugin1", "org/plugin2"]})
        ]

    def test_fetch_missing_dependencies(self) -> None:
        path = "test-tenant/management/installation/missing"
        with _installer(
            _Exchange(
                "POST",
                path,
                [
                    {"plugin_unique_identifier": "dep1/1.0.0", "current_identifier": None},
                    {"plugin_unique_identifier": "dep2/2.0.0", "current_identifier": "dep2/1.0.0"},
                ],
                body={"plugin_unique_identifiers": ["plugin1/1.0.0", "plugin2/2.0.0"]},
            ),
            _Exchange("POST", path, [], body={"plugin_unique_identifiers": ["plugin1/1.0.0"]}),
            # One plugin can need several others.
            _Exchange(
                "POST",
                path,
                [
                    {"plugin_unique_identifier": "plugin-c/1.0.0", "current_identifier": None},
                    {"plugin_unique_identifier": "plugin-b/1.0.0", "current_identifier": None},
                ],
                body={"plugin_unique_identifiers": ["plugin-a/1.0.0"]},
            ),
        ) as installer:
            missing = installer.fetch_missing_dependencies("test-tenant", ["plugin1/1.0.0", "plugin2/2.0.0"])
            assert installer.fetch_missing_dependencies("test-tenant", ["plugin1/1.0.0"]) == []
            chain = installer.fetch_missing_dependencies("test-tenant", ["plugin-a/1.0.0"])

        assert missing == [
            MissingPluginDependency(plugin_unique_identifier="dep1/1.0.0", current_identifier=None),
            MissingPluginDependency(plugin_unique_identifier="dep2/2.0.0", current_identifier="dep2/1.0.0"),
        ]
        assert chain == [
            MissingPluginDependency(plugin_unique_identifier="plugin-c/1.0.0", current_identifier=None),
            MissingPluginDependency(plugin_unique_identifier="plugin-b/1.0.0", current_identifier=None),
        ]

    def test_check_tools_existence(self) -> None:
        with _installer(
            _Exchange(
                "POST",
                "test-tenant/management/tools/check_existence",
                [True, False, True],
                body={
                    "provider_ids": [
                        {"plugin_id": "org1/plugin1", "provider_name": "provider1"},
                        {"plugin_id": "org2/plugin2", "provider_name": "provider2"},
                        {"plugin_id": "org1/plugin1", "provider_name": "provider1"},
                    ]
                },
            )
        ) as installer:
            result = installer.check_tools_existence(
                "test-tenant",
                [
                    GenericProviderID("org1/plugin1/provider1"),
                    GenericProviderID("org2/plugin2/provider2"),
                    GenericProviderID("org1/plugin1/provider1"),
                ],
            )

        assert result == [True, False, True]

    def test_fetch_plugin_readme(self) -> None:
        path = "test-tenant/management/fetch/readme"
        readmes = {
            "en_US": "# English README\n\nThis is the English version.",
            "zh_Hans": "# 中文说明\n\n这是中文版本。",
        }
        with _installer(
            *(
                _Exchange(
                    "GET",
                    path,
                    {"content": content, "language": language},
                    {
                        "tenant_id": ["test-tenant"],
                        "plugin_unique_identifier": ["plugin/1.0.0"],
                        "language": [language],
                    },
                )
                for language, content in readmes.items()
            )
        ) as installer:
            for language, content in readmes.items():
                assert installer.fetch_plugin_readme("test-tenant", "plugin/1.0.0", language) == content

    def test_fetch_plugin_readme_not_found(self) -> None:
        """Test fetching readme when it doesn't exist (404 error)."""
        plugin_installer = PluginInstaller()
        # Arrange: Mock HTTP 404 error - the actual implementation catches HTTPError from requests library
        mock_error = HTTPError("404 Not Found")

        with patch.object(plugin_installer, "_request_with_plugin_daemon_response", side_effect=mock_error):
            result = plugin_installer.fetch_plugin_readme("test-tenant", "test-org/test-plugin/1.0.0", "en_US")

        assert result == ""

    def test_fetch_plugin_readme_reports_daemon_http_404(self) -> None:
        with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(404))) as client:
            with pytest.raises(PluginDaemonClientSideError) as exc_info:
                PluginInstaller(httpx_client=client).fetch_plugin_readme("test-tenant", "test-org/test-plugin", "en")

        assert exc_info.type is PluginDaemonClientSideError

    def test_daemon_errors_reach_the_caller(self) -> None:
        """One installer reports each daemon error under its own type."""
        errors = {
            "/plugin/test-tenant/management/fetch/manifest": ("PluginDaemonNotFoundError", "Plugin not found"),
            "/plugin/test-tenant/management/install/identifiers": ("PluginDaemonBadRequestError", "Invalid request"),
            "/plugin/test-tenant/management/list": ("PluginDaemonInternalServerError", "Internal error"),
        }

        def answer(request: httpx.Request) -> httpx.Response:
            return _error_response(*errors[request.url.path])

        with httpx.Client(transport=httpx.MockTransport(answer)) as client:
            installer = PluginInstaller(httpx_client=client)
            with pytest.raises(PluginDaemonNotFoundError, match="PluginDaemonNotFoundError: Plugin not found$"):
                installer.fetch_plugin_manifest("test-tenant", "non-existent/plugin/1.0.0")
            with pytest.raises(PluginDaemonBadRequestError, match="PluginDaemonBadRequestError: Invalid request$"):
                installer.install_from_identifiers("test-tenant", [], PluginInstallationSource.Marketplace, [])
            with pytest.raises(
                PluginDaemonInternalServerError, match="PluginDaemonInternalServerError: Internal error$"
            ):
                installer.list_plugins("test-tenant")


class TestPluginDeclaration:
    @pytest.mark.parametrize("version", ["1.0.0", "2.1.3", "0.0.1", "10.20.30"])
    def test_accepts_valid_versions(self, version: str) -> None:
        declaration = PluginDeclaration.model_validate(_declaration(version=version))

        assert (declaration.version, declaration.meta.version) == (version, version)

    @pytest.mark.parametrize(
        ("field", "value", "error"),
        [
            ("version", "invalid-version", "Value error, Invalid version format: invalid-version"),
            ("author", "invalid author with spaces!@#", "String should match pattern"),
            ("name", "Invalid_Plugin_Name_With_Uppercase", "String should match pattern"),
        ],
    )
    def test_rejects_invalid_fields(self, field: str, value: str, error: str) -> None:
        with pytest.raises(ValueError, match=rf"^1 validation error for PluginDeclaration\n{field}\n  {error}"):
            PluginDeclaration.model_validate({**_declaration(), field: value})

    def test_rejects_invalid_minimum_dify_version(self) -> None:
        with pytest.raises(ValueError, match="Invalid version format: invalid.version"):
            PluginDeclaration.Meta(version="1.0.0", minimum_dify_version="invalid.version")

    @pytest.mark.parametrize("category", ["tool", "model", "extension"])
    def test_category_is_extension_without_a_provider(self, category: str) -> None:
        declaration = PluginDeclaration.model_validate(_declaration(category=category))

        assert declaration.category == PluginCategory.Extension

    def test_resource_requirements(self) -> None:
        permissions: dict[str, JsonValue] = {
            "tool": {"enabled": True},
            "model": {
                "enabled": True,
                "llm": True,
                "text_embedding": True,
                "rerank": True,
                "tts": False,
                "speech2text": False,
                "moderation": True,
            },
            "node": {"enabled": True},
            "endpoint": {"enabled": True},
            "storage": {"enabled": True, "size": 10485760},
        }
        for name, permission in permissions.items():
            resource = PluginResourceRequirements.model_validate({"memory": 2048, "permission": {name: permission}})
            assert resource.model_dump() == {
                "memory": 2048,
                "permission": {**dict.fromkeys(permissions), name: permission},
            }

        assert PluginResourceRequirements.model_validate({"memory": 512}).model_dump() == {
            "memory": 512,
            "permission": None,
        }


"""Comprehensive unit tests for Plugin Runtime functionality.

This test module covers all aspects of plugin runtime including:
- Plugin execution through the plugin daemon
- Sandbox isolation via HTTP communication
- Resource limits (timeout, memory constraints)
- Error handling for various failure scenarios
- Plugin communication (request/response patterns, streaming)

All tests use mocking to avoid external dependencies and ensure fast, reliable execution.
Tests follow the Arrange-Act-Assert pattern for clarity.
"""


class TestPluginRuntimeCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _patch_shared_httpx_client():
        """Make BasePluginClient's module-level httpx client delegate to patched httpx.request/stream.

        After refactor, code uses core.plugin.impl.base._httpx_client directly.
        Patch its request/stream to route through module-level httpx so existing mocks still apply.
        """

        def request[**P](*args: P.args, **kwargs: P.kwargs) -> httpx.Response:
            response = httpx.request(*args, **kwargs)
            method, url = kwargs["method"], kwargs["url"]
            assert isinstance(method, str)
            assert isinstance(url, str)
            response.request = httpx.Request(method, url)
            return response

        @contextmanager
        def stream[**P](*args: P.args, **kwargs: P.kwargs) -> Generator[httpx.Response]:
            with httpx.stream(*args, **kwargs) as response:
                method, url = kwargs["method"], kwargs["url"]
                assert isinstance(method, str)
                assert isinstance(url, str)
                response.request = httpx.Request(method, url)
                yield response

        with (
            patch("core.plugin.impl.base._httpx_client.request", side_effect=request),
            patch("core.plugin.impl.base._httpx_client.stream", side_effect=stream),
        ):
            yield

    class TestPluginRuntimeExecution:
        """Unit tests for plugin execution functionality.

        Tests cover:
        - Successful plugin invocation
        - Request preparation and headers
        - Response parsing
        - Streaming responses
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-api-key",
            )

        def test_request_preparation(self, plugin_client, mock_config):
            """Test that requests are properly prepared with correct headers and URL."""
            # Arrange
            path = "plugin/test-tenant/management/list"
            headers = {"Custom-Header": "value"}
            data = {"key": "value"}
            params = {"page": 1}

            # Act
            url, prepared_headers, prepared_data, prepared_params, files = plugin_client._prepare_request(
                path, headers, data, params, None
            )

            # Assert
            assert url == "http://127.0.0.1:5002/plugin/test-tenant/management/list"
            assert prepared_headers["X-Api-Key"] == "test-api-key"
            assert prepared_headers["Custom-Header"] == "value"
            assert prepared_headers["Accept-Encoding"] == "gzip, deflate, br"
            assert prepared_data == data
            assert prepared_params == params

        def test_request_with_json_content_type(self, plugin_client, mock_config):
            """Test request preparation with JSON content type."""
            # Arrange
            path = "plugin/test-tenant/management/install"
            headers = {"Content-Type": "application/json"}
            data = {"plugin_id": "test-plugin"}

            # Act
            url, prepared_headers, prepared_data, prepared_params, files = plugin_client._prepare_request(
                path, headers, data, None, None
            )

            # Assert
            assert prepared_headers["Content-Type"] == "application/json"
            assert prepared_data == json.dumps(data)

        def test_successful_request_execution(self, plugin_client, mock_config):
            """Test successful HTTP request execution."""
            # Arrange
            mock_response = httpx.Response(200, json={"result": "success"})

            with patch("httpx.request", return_value=mock_response, autospec=True) as mock_request:
                # Act
                response = plugin_client._request("GET", "plugin/test-tenant/management/list")

                # Assert
                assert response.status_code == 200
                mock_request.assert_called_once()
                call_kwargs = mock_request.call_args[1]
                assert call_kwargs["method"] == "GET"
                assert "http://127.0.0.1:5002/plugin/test-tenant/management/list" in call_kwargs["url"]
                assert call_kwargs["headers"]["X-Api-Key"] == "test-api-key"

        def test_request_timeout_can_be_scoped_to_current_context(self, plugin_client, mock_config):
            mock_response = httpx.Response(200)

            with (
                patch("core.plugin.impl.base.plugin_daemon_request_timeout", httpx.Timeout(600.0)),
                patch("httpx.request", return_value=mock_response, autospec=True) as mock_request,
            ):
                with use_plugin_daemon_request_timeout(30.0):
                    plugin_client._request("GET", "plugin/test-tenant/test")
                plugin_client._request("GET", "plugin/test-tenant/test")

            scoped_timeout = mock_request.call_args_list[0].kwargs["timeout"]
            default_timeout = mock_request.call_args_list[1].kwargs["timeout"]
            assert isinstance(scoped_timeout, httpx.Timeout)
            assert isinstance(default_timeout, httpx.Timeout)
            assert scoped_timeout.read == 30.0
            assert default_timeout.read == 600.0

        @pytest.mark.parametrize("timeout_seconds", [0.0, -1.0])
        def test_request_timeout_override_rejects_non_positive_values(self, timeout_seconds):
            with pytest.raises(ValueError, match="greater than zero"):
                with use_plugin_daemon_request_timeout(timeout_seconds):
                    pass

        def test_request_connection_error(self, plugin_client, mock_config):
            """Test handling of connection errors during request."""
            # Arrange
            with patch("httpx.request", side_effect=httpx.RequestError("Connection failed"), autospec=True):
                # Act & Assert
                with pytest.raises(PluginDaemonUnavailableError) as exc_info:
                    plugin_client._request("GET", "plugin/test-tenant/test")
                assert "Request to Plugin Daemon Service failed" in exc_info.value.description

    class TestPluginRuntimeSandboxIsolation:
        """Unit tests for plugin sandbox isolation.

        Tests cover:
        - Isolated execution environment via HTTP
        - API key authentication
        - Request/response boundaries
        - Plugin daemon communication protocol
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="secure-api-key",
            )

        def test_isolated_plugin_execution_via_http(self, plugin_client, mock_config):
            """Test that plugin execution is isolated via HTTP communication."""

            # Arrange
            class TestResponse(BaseModel):
                result: str

            mock_response = httpx.Response(
                200, json={"code": 0, "message": "", "data": {"result": "isolated_execution"}}
            )

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act
                result = plugin_client._request_with_plugin_daemon_response(
                    "POST", "plugin/test-tenant/dispatch/tool/invoke", TestResponse, data={"tool": "test"}
                )

                # Assert
                assert result.result == "isolated_execution"

    class TestPluginRuntimeResourceLimits:
        """Unit tests for plugin resource limits.

        Tests cover:
        - Timeout enforcement
        - Memory constraints
        - Resource limit violations
        - Graceful degradation
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration with timeout."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )
            with patch("core.plugin.impl.base.plugin_daemon_request_timeout", httpx.Timeout(30.0)):
                yield

        def test_timeout_error_handling(self, plugin_client, mock_config):
            """Test handling of timeout errors."""
            # Arrange
            with patch("httpx.request", side_effect=httpx.TimeoutException("Request timeout"), autospec=True):
                # Act & Assert
                with pytest.raises(PluginDaemonUnavailableError) as exc_info:
                    plugin_client._request("GET", "plugin/test-tenant/test")
                assert "Request to Plugin Daemon Service failed" in exc_info.value.description

        def test_streaming_request_timeout(self, plugin_client, mock_config):
            """Test timeout handling for streaming requests."""
            # Arrange
            with patch("httpx.stream", side_effect=httpx.TimeoutException("Stream timeout"), autospec=True):
                # Act & Assert
                with pytest.raises(PluginDaemonUnavailableError) as exc_info:
                    list(plugin_client._stream_request("POST", "plugin/test-tenant/stream"))
                assert "Request to Plugin Daemon Service failed" in exc_info.value.description

    class TestPluginRuntimeErrorHandling:
        """Unit tests for plugin runtime error handling.

        Tests cover:
        - Various error types (invoke, validation, connection)
        - Error propagation and transformation
        - User-friendly error messages
        - Error recovery mechanisms
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )

        @pytest.mark.parametrize(
            ("error_type", "message", "expected"),
            [
                ("PluginDaemonUnauthorizedError", "Unauthorized access", PluginDaemonUnauthorizedError),
                ("PluginDaemonUnauthorizedError", "Invalid API key", PluginDaemonUnauthorizedError),
                ("PluginPermissionDeniedError", "Permission denied for this operation", PluginPermissionDeniedError),
                ("PluginDaemonInternalServerError", "Resource limit exceeded", PluginDaemonInternalServerError),
                ("PluginNotFoundError", "Plugin with ID 'test-plugin' not found", PluginNotFoundError),
                ("PluginUniqueIdentifierError", "Invalid plugin identifier format", PluginUniqueIdentifierError),
                ("PluginDaemonBadRequestError", "Missing required parameter", PluginDaemonBadRequestError),
                ("PluginDaemonNotFoundError", "Resource not found", PluginDaemonNotFoundError),
            ],
        )
        def test_daemon_error_types(self, error_type: str, message: str, expected: type[PluginDaemonError]) -> None:
            transport = httpx.MockTransport(lambda _request: _error_response(error_type, message))
            with httpx.Client(transport=transport) as daemon, pytest.raises(expected) as exc_info:
                BasePluginClient(httpx_client=daemon)._request_with_plugin_daemon_response(
                    "GET", "plugin/test-tenant/test", bool
                )

            assert exc_info.type is expected
            assert exc_info.value.description == message

        def test_daemon_judges_out_of_range_parameters(self) -> None:
            def answer(request: httpx.Request) -> httpx.Response:
                assert request.url.query == b"page=-1&limit=0"
                return _error_response("PluginDaemonBadRequestError", "Invalid parameters: page must be positive")

            with (
                httpx.Client(transport=httpx.MockTransport(answer)) as daemon,
                pytest.raises(PluginDaemonBadRequestError) as exc_info,
            ):
                BasePluginClient(httpx_client=daemon)._request_with_plugin_daemon_response(
                    "GET", "plugin/test-tenant/list", list, params={"page": -1, "limit": 0}
                )

            assert exc_info.value.description == "Invalid parameters: page must be positive"

        @pytest.mark.parametrize("with_args", [True, False])
        @pytest.mark.parametrize(
            ("error_type", "message", "expected"),
            [
                ("InvokeRateLimitError", "Rate limit exceeded", InvokeRateLimitError),
                ("InvokeAuthorizationError", "Invalid credentials", InvokeAuthorizationError),
                ("InvokeBadRequestError", "Invalid parameters", InvokeBadRequestError),
                ("InvokeConnectionError", "Connection to external service failed", InvokeConnectionError),
                ("InvokeServerUnavailableError", "Service temporarily unavailable", InvokeServerUnavailableError),
                ("CredentialsValidateFailedError", "Invalid API key format", CredentialsValidateFailedError),
            ],
        )
        def test_plugin_invoke_error_types(
            self, error_type: str, message: str, expected: type[ValueError], with_args: bool
        ) -> None:
            invoke_error: dict[str, JsonValue] = {"error_type": error_type, "message": message}
            if with_args:
                invoke_error["args"] = {"description": message}
            response = _error_response("PluginInvokeError", json.dumps(invoke_error))

            with (
                httpx.Client(transport=httpx.MockTransport(lambda _request: response)) as daemon,
                pytest.raises(expected) as exc_info,
            ):
                BasePluginClient(httpx_client=daemon)._request_with_plugin_daemon_response(
                    "POST", "plugin/test-tenant/invoke", bool
                )

            assert exc_info.type is expected
            assert str(exc_info.value) == message

        def test_generic_plugin_invoke_error(self, plugin_client, mock_config):
            """Test handling of generic plugin invoke errors."""
            # Arrange
            # Create a proper nested JSON structure for PluginInvokeError
            invoke_error_message = json.dumps(
                {"error_type": "UnknownInvokeError", "message": "Generic plugin execution error"}
            )
            error_message = json.dumps({"error_type": "PluginInvokeError", "message": invoke_error_message})
            mock_response = httpx.Response(200, json={"code": -1, "message": error_message, "data": None})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(PluginInvokeError) as exc_info:
                    plugin_client._request_with_plugin_daemon_response("POST", "plugin/test-tenant/invoke", bool)
                assert exc_info.value.description == invoke_error_message

        def test_unknown_error_type(self, plugin_client, mock_config):
            """Test handling of unknown error types."""
            # Arrange
            error_message = json.dumps({"error_type": "UnknownErrorType", "message": "Unknown error occurred"})
            mock_response = httpx.Response(200, json={"code": -1, "message": error_message, "data": None})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(
                    Exception,
                    match=("got unknown error from plugin daemon: UnknownErrorType, message: Unknown error occurred"),
                ) as exc_info:
                    plugin_client._request_with_plugin_daemon_response("POST", "plugin/test-tenant/test", bool)
                assert "got unknown error from plugin daemon" in str(exc_info.value)

        def test_http_status_error_handling(self, plugin_client, mock_config):
            """Test handling of HTTP status errors."""
            # Arrange
            mock_response = httpx.Response(
                500, request=httpx.Request("GET", "http://127.0.0.1:5002/plugin/test-tenant/test")
            )

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(PluginDaemonInternalServerError):
                    plugin_client._request_with_plugin_daemon_response("GET", "plugin/test-tenant/test", bool)

        def test_empty_data_response_error(self, plugin_client, mock_config):
            """Test handling of empty data in successful response."""
            # Arrange
            mock_response = httpx.Response(200, json={"code": 0, "message": "", "data": None})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(ValueError, match="got empty data from plugin daemon") as exc_info:
                    plugin_client._request_with_plugin_daemon_response("GET", "plugin/test-tenant/test", bool)
                assert "got empty data from plugin daemon" in str(exc_info.value)

    class TestPluginRuntimeCommunication:
        """Unit tests for plugin communication patterns.

        Tests cover:
        - Request/response communication
        - Streaming responses
        - Data serialization/deserialization
        - Message formatting
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )

        def test_request_response_communication(self, plugin_client, mock_config):
            """Test basic request/response communication pattern."""

            # Arrange
            class TestModel(BaseModel):
                value: str
                count: int

            mock_response = httpx.Response(200, json={"code": 0, "message": "", "data": {"value": "test", "count": 42}})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act
                result = plugin_client._request_with_plugin_daemon_response(
                    "POST", "plugin/test-tenant/test", TestModel, data={"input": "data"}
                )

                # Assert
                assert isinstance(result, TestModel)
                assert result.value == "test"
                assert result.count == 42

        def test_streaming_response_communication(self, plugin_client, mock_config):
            """Test streaming response communication pattern."""

            # Arrange
            class StreamModel(BaseModel):
                chunk: str

            stream_data = [
                'data: {"code": 0, "message": "", "data": {"chunk": "first"}}',
                'data: {"code": 0, "message": "", "data": {"chunk": "second"}}',
                'data: {"code": 0, "message": "", "data": {"chunk": "third"}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    plugin_client._request_with_plugin_daemon_response_stream(
                        "POST", "plugin/test-tenant/stream", StreamModel
                    )
                )

                # Assert
                assert len(results) == 3
                assert all(isinstance(r, StreamModel) for r in results)
                assert results[0].chunk == "first"
                assert results[1].chunk == "second"
                assert results[2].chunk == "third"

        def test_streaming_with_error_in_stream(self, plugin_client, mock_config):
            """Test error handling in streaming responses."""
            # Arrange
            # Create proper error structure for -500 code
            error_obj = json.dumps({"error_type": "PluginDaemonInnerError", "message": "Stream error occurred"})
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"chunk": "first"}}',
                f'data: {{"code": -500, "message": {json.dumps(error_obj)}, "data": null}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                class StreamModel(BaseModel):
                    chunk: str

                results = plugin_client._request_with_plugin_daemon_response_stream(
                    "POST", "plugin/test-tenant/stream", StreamModel
                )

                # Assert
                first_result = next(results)
                assert first_result.chunk == "first"

                with pytest.raises(PluginDaemonInnerError) as exc_info:
                    next(results)
                assert exc_info.value.code == -500

        def test_streaming_connection_error(self, plugin_client, mock_config):
            """Test connection error during streaming."""
            # Arrange
            with patch("httpx.stream", side_effect=httpx.RequestError("Stream connection failed"), autospec=True):
                # Act & Assert
                with pytest.raises(PluginDaemonUnavailableError) as exc_info:
                    list(plugin_client._stream_request("POST", "plugin/test-tenant/stream"))
                assert "Request to Plugin Daemon Service failed" in exc_info.value.description

        def test_request_with_model_parsing(self, plugin_client, mock_config):
            """Test request with direct model parsing (without daemon response wrapper)."""

            # Arrange
            class DirectModel(BaseModel):
                status: str
                data: dict[str, Any]

            mock_response = httpx.Response(200, json={"status": "success", "data": {"key": "value"}})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act
                result = plugin_client._request_with_model("GET", "plugin/test-tenant/direct", DirectModel)

                # Assert
                assert isinstance(result, DirectModel)
                assert result.status == "success"
                assert result.data == {"key": "value"}

        def test_streaming_with_model_parsing(self, plugin_client, mock_config):
            """Test streaming with direct model parsing."""

            # Arrange
            class StreamItem(BaseModel):
                id: int
                text: str

            stream_data = [
                '{"id": 1, "text": "first"}',
                '{"id": 2, "text": "second"}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    plugin_client._stream_request_with_model("POST", "plugin/test-tenant/stream", StreamItem)
                )

                # Assert
                assert len(results) == 2
                assert results[0].id == 1
                assert results[0].text == "first"
                assert results[1].id == 2
                assert results[1].text == "second"

        def test_streaming_skips_empty_lines(self, plugin_client, mock_config):
            """Test that streaming properly skips empty lines."""

            # Arrange
            class StreamModel(BaseModel):
                value: str

            stream_data = [
                "",
                '{"code": 0, "message": "", "data": {"value": "first"}}',
                "",
                "",
                '{"code": 0, "message": "", "data": {"value": "second"}}',
                "",
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    plugin_client._request_with_plugin_daemon_response_stream(
                        "POST", "plugin/test-tenant/stream", StreamModel
                    )
                )

                # Assert
                assert len(results) == 2
                assert results[0].value == "first"
                assert results[1].value == "second"

    class TestPluginToolManagerIntegration:
        """Integration tests for PluginToolManager.

        Tests cover:
        - Tool invocation
        - Credential validation
        - Runtime parameter retrieval
        - Tool provider management
        """

        @pytest.fixture
        def tool_manager(self):
            """Create a PluginToolManager instance for testing."""
            return PluginToolManager()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )

        def test_tool_invocation_success(self, tool_manager, mock_config):
            """Test successful tool invocation."""
            # Arrange
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"type": "text", "message": {"text": "Result"}}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    tool_manager.invoke(
                        tenant_id="test-tenant",
                        user_id="test-user",
                        tool_provider="langgenius/test-plugin/test-provider",
                        tool_name="test-tool",
                        credentials={"api_key": "test-key"},
                        credential_type=CredentialType.API_KEY,
                        tool_parameters={"param1": "value1"},
                    )
                )

                # Assert
                assert len(results) > 0
                assert results[0].type == "text"

        def test_validate_provider_credentials_success(self, tool_manager, mock_config):
            """Test successful provider credential validation."""
            # Arrange
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"result": true}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                result = tool_manager.validate_provider_credentials(
                    tenant_id="test-tenant",
                    user_id="test-user",
                    provider="langgenius/test-plugin/test-provider",
                    credentials={"api_key": "valid-key"},
                )

                # Assert
                assert result is True

        def test_validate_provider_credentials_failure(self, tool_manager, mock_config):
            """Test failed provider credential validation."""
            # Arrange
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"result": false}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                result = tool_manager.validate_provider_credentials(
                    tenant_id="test-tenant",
                    user_id="test-user",
                    provider="langgenius/test-plugin/test-provider",
                    credentials={"api_key": "invalid-key"},
                )

                # Assert
                assert result is False

        def test_validate_datasource_credentials_success(self, tool_manager, mock_config):
            """Test successful datasource credential validation."""
            # Arrange
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"result": true}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                result = tool_manager.validate_datasource_credentials(
                    tenant_id="test-tenant",
                    user_id="test-user",
                    provider="langgenius/test-plugin/test-datasource",
                    credentials={"connection_string": "valid"},
                )

                # Assert
                assert result is True

    class TestPluginRuntimeEdgeCases:
        """Tests for edge cases and corner scenarios in plugin runtime.

        Tests cover:
        - Malformed responses
        - Unexpected data types
        - Concurrent requests
        - Large payloads
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )

        def test_malformed_json_response(self, plugin_client, mock_config):
            """Test handling of malformed JSON responses."""
            # Arrange
            mock_response = httpx.Response(200, content=b"invalid JSON")

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(
                    ValueError,
                    match=(
                        "Failed to parse response from plugin daemon to "
                        "PluginDaemonBasicResponse \\[bool\\], url: plugin/test\\-tenant/test"
                    ),
                ):
                    plugin_client._request_with_plugin_daemon_response("GET", "plugin/test-tenant/test", bool)

        def test_invalid_response_structure(self, plugin_client, mock_config):
            """Test handling of invalid response structure."""
            # Arrange
            # Missing required fields in response
            mock_response = httpx.Response(200, json={"invalid": "structure"})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(
                    ValueError,
                    match=(
                        "Failed to parse response from plugin daemon to "
                        "PluginDaemonBasicResponse \\[bool\\], url: plugin/test\\-tenant/test"
                    ),
                ):
                    plugin_client._request_with_plugin_daemon_response("GET", "plugin/test-tenant/test", bool)

        def test_streaming_with_invalid_json_line(self, plugin_client, mock_config):
            """Test streaming with invalid JSON in one line."""
            # Arrange
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"value": "valid"}}',
                "data: {invalid json}",
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                class StreamModel(BaseModel):
                    value: str

                results = plugin_client._request_with_plugin_daemon_response_stream(
                    "POST", "plugin/test-tenant/stream", StreamModel
                )

                # Assert
                first_result = next(results)
                assert first_result.value == "valid"

                with pytest.raises(PluginDaemonInternalServerError, match="Invalid response from plugin daemon"):
                    next(results)

        def test_request_with_bytes_data(self, plugin_client, mock_config):
            """Test request with bytes data."""
            # Arrange
            mock_response = httpx.Response(200)

            with patch("httpx.request", return_value=mock_response, autospec=True) as mock_request:
                # Act
                plugin_client._request("POST", "plugin/test-tenant/upload", data=b"binary data")

                # Assert
                call_kwargs = mock_request.call_args[1]
                assert call_kwargs["content"] == b"binary data"

        def test_request_with_files(self, plugin_client, mock_config):
            """Test request with file upload."""
            # Arrange
            mock_response = httpx.Response(200)

            files = {"file": ("test.txt", b"file content", "text/plain")}

            with patch("httpx.request", return_value=mock_response, autospec=True) as mock_request:
                # Act
                plugin_client._request("POST", "plugin/test-tenant/upload", files=files)

                # Assert
                call_kwargs = mock_request.call_args[1]
                assert call_kwargs["files"] == files

        def test_streaming_empty_response(self, plugin_client, mock_config):
            """Test streaming with empty response."""
            # Arrange
            mock_response = httpx.Response(200, content=b"")

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(plugin_client._stream_request("POST", "plugin/test-tenant/stream"))

                # Assert
                assert len(results) == 0

        def test_daemon_inner_error_with_code_500(self, plugin_client, mock_config):
            """Test handling of daemon inner error with code -500 in stream."""
            # Arrange
            error_obj = json.dumps({"error_type": "PluginDaemonInnerError", "message": "Internal error"})
            stream_data = [
                f'data: {{"code": -500, "message": {json.dumps(error_obj)}, "data": null}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act & Assert
                class StreamModel(BaseModel):
                    data: str

                results = plugin_client._request_with_plugin_daemon_response_stream(
                    "POST", "plugin/test-tenant/stream", StreamModel
                )
                with pytest.raises(PluginDaemonInnerError) as exc_info:
                    next(results)
                assert exc_info.value.code == -500

        def test_non_json_error_message(self, plugin_client, mock_config):
            """Test handling of non-JSON error message."""
            # Arrange
            mock_response = httpx.Response(200, json={"code": -1, "message": "Plain text error message", "data": None})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(ValueError, match="Plain text error message, code: \\-1") as exc_info:
                    plugin_client._request_with_plugin_daemon_response("GET", "plugin/test-tenant/test", bool)
                assert "Plain text error message" in str(exc_info.value)

    class TestPluginRuntimeAdvancedScenarios:
        """Advanced test scenarios for plugin runtime.

        Tests cover:
        - Complex error recovery
        - Concurrent request handling
        - Plugin state management
        - Advanced streaming patterns
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )

        def test_multiple_sequential_requests(self, plugin_client, mock_config):
            """Test multiple sequential requests to the same endpoint."""
            # Arrange
            mock_response = httpx.Response(200, json={"code": 0, "message": "", "data": True})

            with patch("httpx.request", return_value=mock_response, autospec=True) as mock_request:
                # Act
                for i in range(5):
                    result = plugin_client._request_with_plugin_daemon_response(
                        "GET", f"plugin/test-tenant/test/{i}", bool
                    )
                    assert result is True

                # Assert
                assert mock_request.call_count == 5

        def test_request_with_complex_nested_data(self, plugin_client, mock_config):
            """Test request with complex nested data structures."""

            # Arrange
            class ComplexModel(BaseModel):
                nested: dict[str, Any]
                items: list[dict[str, Any]]

            complex_data = {
                "nested": {"level1": {"level2": {"level3": "deep_value"}}},
                "items": [
                    {"id": 1, "name": "item1"},
                    {"id": 2, "name": "item2"},
                ],
            }

            mock_response = httpx.Response(200, json={"code": 0, "message": "", "data": complex_data})

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act
                result = plugin_client._request_with_plugin_daemon_response(
                    "POST", "plugin/test-tenant/complex", ComplexModel
                )

                # Assert
                assert result.nested["level1"]["level2"]["level3"] == "deep_value"
                assert len(result.items) == 2
                assert result.items[0]["id"] == 1

        def test_streaming_with_multiple_chunk_types(self, plugin_client, mock_config):
            """Test streaming with different chunk types in sequence."""

            # Arrange
            class MultiTypeModel(BaseModel):
                type: str
                data: dict[str, Any]

            stream_data = [
                '{"code": 0, "message": "", "data": {"type": "start", "data": {"status": "initializing"}}}',
                '{"code": 0, "message": "", "data": {"type": "progress", "data": {"percent": 50}}}',
                '{"code": 0, "message": "", "data": {"type": "complete", "data": {"result": "success"}}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    plugin_client._request_with_plugin_daemon_response_stream(
                        "POST", "plugin/test-tenant/multi-stream", MultiTypeModel
                    )
                )

                # Assert
                assert len(results) == 3
                assert results[0].type == "start"
                assert results[1].type == "progress"
                assert results[2].type == "complete"
                assert results[1].data["percent"] == 50

        def test_error_recovery_with_retry_pattern(self, plugin_client, mock_config):
            """Test error recovery pattern (simulated retry logic)."""
            # Arrange
            call_count = 0

            def side_effect[**P](*args: P.args, **kwargs: P.kwargs):
                nonlocal call_count
                call_count += 1
                if call_count < 3:
                    raise httpx.RequestError("Temporary failure")
                mock_response = httpx.Response(200)
                return mock_response

            with patch("httpx.request", side_effect=side_effect, autospec=True):
                # Act & Assert - First two calls should fail
                with pytest.raises(PluginDaemonUnavailableError):
                    plugin_client._request("GET", "plugin/test-tenant/test")

                with pytest.raises(PluginDaemonUnavailableError):
                    plugin_client._request("GET", "plugin/test-tenant/test")

                # Third call should succeed
                response = plugin_client._request("GET", "plugin/test-tenant/test")
                assert response.status_code == 200

        def test_request_with_custom_headers_preservation(self, plugin_client, mock_config):
            """Test that custom headers are preserved through request pipeline."""
            # Arrange
            custom_headers = {
                "X-Custom-Header": "custom-value",
                "X-Request-ID": "req-123",
                "X-Tenant-ID": "tenant-456",
            }

            mock_response = httpx.Response(200)

            with patch("httpx.request", return_value=mock_response, autospec=True) as mock_request:
                # Act
                plugin_client._request("GET", "plugin/test-tenant/test", headers=custom_headers)

                # Assert
                call_kwargs = mock_request.call_args[1]
                for key, value in custom_headers.items():
                    assert call_kwargs["headers"][key] == value

        def test_streaming_with_large_chunks(self, plugin_client, mock_config):
            """Test streaming with large data chunks."""

            # Arrange
            class LargeChunkModel(BaseModel):
                chunk_id: int
                data: str

            # Create large chunks (simulating large data transfer)
            large_data = "x" * 10000  # 10KB of data
            stream_data = [
                f'{{"code": 0, "message": "", "data": {{"chunk_id": {i}, "data": "{large_data}"}}}}' for i in range(10)
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    plugin_client._request_with_plugin_daemon_response_stream(
                        "POST", "plugin/test-tenant/large-stream", LargeChunkModel
                    )
                )

                # Assert
                assert len(results) == 10
                for i, result in enumerate(results):
                    assert result.chunk_id == i
                    assert len(result.data) == 10000

    class TestPluginRuntimeSecurityAndValidation:
        """Tests for security and validation aspects of plugin runtime.

        Tests cover:
        - Input validation
        - Security headers
        - Authentication failures
        - Authorization checks
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="secure-key-123",
            )

        def test_request_with_sensitive_data_in_body(self, plugin_client, mock_config):
            """Test handling of sensitive data in request body."""
            # Arrange
            sensitive_data = {
                "api_key": "secret-api-key",
                "password": "secret-password",
                "credentials": {"token": "secret-token"},
            }

            mock_response = httpx.Response(200, json={"code": 0, "message": "", "data": True})

            with patch("httpx.request", return_value=mock_response, autospec=True) as mock_request:
                # Act
                plugin_client._request_with_plugin_daemon_response(
                    "POST",
                    "plugin/test-tenant/validate",
                    bool,
                    data=sensitive_data,
                    headers={"Content-Type": "application/json"},
                )

                # Assert - Verify data was sent
                call_kwargs = mock_request.call_args[1]
                assert call_kwargs["content"] == (
                    '{"api_key": "secret-api-key", "password": "secret-password", '
                    '"credentials": {"token": "secret-token"}}'
                )
                assert "data" not in call_kwargs
                assert call_kwargs["headers"]["Content-Type"] == "application/json"
                assert call_kwargs["headers"]["X-Api-Key"] == "secure-key-123"

    class TestPluginRuntimePerformanceScenarios:
        """Tests for performance-related scenarios in plugin runtime.

        Tests cover:
        - High-volume streaming
        - Concurrent operations simulation
        - Memory-efficient processing
        - Timeout handling under load
        """

        @pytest.fixture
        def plugin_client(self):
            """Create a BasePluginClient instance for testing."""
            return BasePluginClient()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )

        def test_high_volume_streaming(self, plugin_client, mock_config):
            """Test streaming with high volume of chunks."""

            # Arrange
            class StreamChunk(BaseModel):
                index: int
                value: str

            # Generate 100 chunks
            stream_data = [
                f'{{"code": 0, "message": "", "data": {{"index": {i}, "value": "chunk_{i}"}}}}' for i in range(100)
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    plugin_client._request_with_plugin_daemon_response_stream(
                        "POST", "plugin/test-tenant/high-volume", StreamChunk
                    )
                )

                # Assert
                assert len(results) == 100
                assert results[0].index == 0
                assert results[99].index == 99
                assert results[50].value == "chunk_50"

    class TestPluginToolManagerAdvanced:
        """Advanced tests for PluginToolManager functionality.

        Tests cover:
        - Complex tool invocations
        - Runtime parameter handling
        - Tool provider discovery
        - Advanced credential scenarios
        """

        @pytest.fixture
        def tool_manager(self):
            """Create a PluginToolManager instance for testing."""
            return PluginToolManager()

        @pytest.fixture
        def mock_config(self, config_overrides):
            """Mock plugin daemon configuration."""
            config_overrides(
                PLUGIN_DAEMON_URL="http://127.0.0.1:5002",
                PLUGIN_DAEMON_KEY="test-key",
            )

        def test_tool_invocation_with_complex_parameters(self, tool_manager, mock_config):
            """Test tool invocation with complex parameter structures."""
            # Arrange
            complex_params = {
                "simple_string": "value",
                "number": 42,
                "boolean": True,
                "nested_object": {"key1": "value1", "key2": ["item1", "item2"]},
                "array": [1, 2, 3, 4, 5],
            }

            stream_data = [
                (
                    'data: {"code": 0, "message": "", "data": {"type": "text", '
                    '"message": {"text": "Complex params processed"}}}'
                ),
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    tool_manager.invoke(
                        tenant_id="test-tenant",
                        user_id="test-user",
                        tool_provider="langgenius/test-plugin/test-provider",
                        tool_name="complex-tool",
                        credentials={"api_key": "test-key"},
                        credential_type=CredentialType.API_KEY,
                        tool_parameters=complex_params,
                    )
                )

                # Assert
                assert len(results) > 0

        def test_tool_invocation_with_conversation_context(self, tool_manager, mock_config):
            """Test tool invocation with conversation context."""
            # Arrange
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"type": "text", '
                '"message": {"text": "Context-aware result"}}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                results = list(
                    tool_manager.invoke(
                        tenant_id="test-tenant",
                        user_id="test-user",
                        tool_provider="langgenius/test-plugin/test-provider",
                        tool_name="test-tool",
                        credentials={"api_key": "test-key"},
                        credential_type=CredentialType.API_KEY,
                        tool_parameters={"query": "test"},
                        conversation_id="conv-123",
                        app_id="app-456",
                        message_id="msg-789",
                    )
                )

                # Assert
                assert len(results) > 0

        def test_get_runtime_parameters_success(self, tool_manager, mock_config):
            """Test successful retrieval of runtime parameters."""
            # Arrange
            stream_data = [
                'data: {"code": 0, "message": "", "data": {"parameters": []}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                result = tool_manager.get_runtime_parameters(
                    tenant_id="test-tenant",
                    user_id="test-user",
                    provider="langgenius/test-plugin/test-provider",
                    credentials={"api_key": "test-key"},
                    tool="test-tool",
                )

                # Assert
                assert isinstance(result, list)

        def test_validate_credentials_with_oauth(self, tool_manager, mock_config):
            """Test credential validation with OAuth credentials."""
            # Arrange
            oauth_credentials = {
                "access_token": "oauth-token-123",
                "refresh_token": "refresh-token-456",
                "expires_at": 1234567890,
            }

            stream_data = [
                'data: {"code": 0, "message": "", "data": {"result": true}}',
            ]

            mock_response = httpx.Response(200, text="\n".join(stream_data))

            with patch("httpx.stream", autospec=True) as mock_stream:
                mock_stream.return_value.__enter__.return_value = mock_response

                # Act
                result = tool_manager.validate_provider_credentials(
                    tenant_id="test-tenant",
                    user_id="test-user",
                    provider="langgenius/test-plugin/oauth-provider",
                    credentials=oauth_credentials,
                )

                # Assert
                assert result is True
