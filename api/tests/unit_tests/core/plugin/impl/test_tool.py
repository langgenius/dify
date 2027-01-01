from collections.abc import Callable, Sequence
from types import SimpleNamespace
from typing import Unpack

import httpx
import pytest
from pydantic import JsonValue
from pytest_mock import MockerFixture
from typing_extensions import TypedDict

from core.plugin.entities.plugin_daemon import (
    CredentialType,
    PluginDaemonRawResponse,
    PluginToolProviderEntity,
)
from core.plugin.impl.exc import PluginDaemonError
from core.plugin.impl.tool import PluginToolManager
from tests.helpers.installed_tool_inventory import (
    FakeTool,
    FakeToolDaemon,
    provider_payload,
)
from tests.unit_tests.core.plugin.impl.test_base import _issue_41605_management_tools_list


class DaemonOptions(TypedDict, total=False, closed=True):
    providers_by_tenant: dict[str, list[dict[str, object]]]
    fail_on_page: int | None
    ignore_page: bool
    endless_unique_pages: bool
    max_requests: int


def _tool_provider(name: str = "provider") -> PluginToolProviderEntity:
    provider = PluginToolProviderEntity.model_validate(
        provider_payload("org/plugin", name, [FakeTool(name="run", label="Run")])
    )
    for tool in provider.declaration.tools:
        tool.identity.provider = ""
    return provider


_Transformer = Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse]


def _raw_response(data: JsonValue) -> PluginDaemonRawResponse:
    return PluginDaemonRawResponse(code=0, message="", data=data)


class TestPluginToolManager:
    def test_fetch_tool_providers(self, mocker: MockerFixture) -> None:
        manager = PluginToolManager()
        provider = _tool_provider("remote")
        mocker.patch("core.plugin.impl.tool.resolve_dify_schema_refs", return_value={"resolved": True})

        def fake_request(
            method: str,
            path: str,
            type_: object,
            *,
            transformer: _Transformer,
            **kwargs: object,
        ) -> list[PluginToolProviderEntity]:
            payload = _raw_response(
                [
                    {
                        "declaration": {
                            "identity": {"name": "remote"},
                            "tools": [{"identity": {"provider": "old"}, "output_schema": {"$ref": "#/x"}}],
                        }
                    }
                ]
            )
            transformed = transformer(payload)
            assert transformed.data == [
                {
                    "declaration": {
                        "identity": {"name": "remote"},
                        "tools": [{"identity": {"provider": "remote"}, "output_schema": {"resolved": True}}],
                    }
                }
            ]
            return [provider]

        request_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response", side_effect=fake_request)

        result = manager.fetch_tool_providers("tenant-1")

        assert request_mock.call_count == 1
        assert result[0].declaration.identity.name == "org/plugin/remote"
        assert result[0].declaration.tools[0].identity.provider == "org/plugin/remote"

    def test_fetch_tool_providers_skips_tool_without_identity(self, mocker: MockerFixture) -> None:
        manager = PluginToolManager()
        sibling = _tool_provider("good")
        broken = _tool_provider("broken")
        mocker.patch("core.plugin.impl.tool.resolve_dify_schema_refs", return_value={"resolved": True})

        def fake_request(
            method: str,
            path: str,
            type_: object,
            *,
            transformer: _Transformer,
            **kwargs: object,
        ) -> list[PluginToolProviderEntity]:
            payload = _raw_response(
                [
                    {
                        "plugin_id": "org/plugin",
                        "declaration": {
                            "identity": {"name": "good"},
                            "tools": [{"identity": {"provider": "old"}, "output_schema": {"$ref": "#/x"}}],
                        },
                    },
                    {
                        "plugin_id": "org/broken",
                        "declaration": {
                            "identity": {"name": "broken"},
                            "tools": [{"name": "missing-identity"}, "not-a-dict"],
                        },
                    },
                ]
            )
            transformed = transformer(payload)
            assert transformed.data == [
                {
                    "plugin_id": "org/plugin",
                    "declaration": {
                        "identity": {"name": "good"},
                        "tools": [{"identity": {"provider": "good"}, "output_schema": {"resolved": True}}],
                    },
                },
                {
                    "plugin_id": "org/broken",
                    "declaration": {
                        "identity": {"name": "broken"},
                        "tools": [],
                    },
                },
            ]
            return [sibling, broken]

        request_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response", side_effect=fake_request)

        result = manager.fetch_tool_providers("tenant-1")

        assert request_mock.call_count == 1
        assert [provider.declaration.identity.name for provider in result] == [
            "org/plugin/good",
            "org/plugin/broken",
        ]

    def test_fetch_tool_providers_keeps_siblings_when_one_declaration_is_invalid(self) -> None:
        valid = {
            "provider": "weather",
            "plugin_unique_identifier": "langgenius/weather:0.0.1@abc",
            "plugin_id": "langgenius/weather",
            "declaration": {
                "identity": {
                    "author": "langgenius",
                    "name": "weather",
                    "description": {"en_US": "Weather"},
                    "icon": "icon.svg",
                    "label": {"en_US": "Weather"},
                },
                "tools": [
                    {
                        "identity": {
                            "author": "langgenius",
                            "name": "get_weather",
                            "label": {"en_US": "Get Weather"},
                            "provider": "weather",
                        },
                        "description": {"human": {"en_US": "Get weather"}, "llm": "Get weather"},
                    },
                    {"name": "broken-tool-without-identity"},
                ],
            },
        }
        sibling = {
            "provider": "search",
            "plugin_unique_identifier": "langgenius/search:0.0.1@def",
            "plugin_id": "langgenius/search",
            "declaration": {
                "identity": {
                    "author": "langgenius",
                    "name": "search",
                    "description": {"en_US": "Search"},
                    "icon": "icon.svg",
                    "label": {"en_US": "Search"},
                },
                "tools": [
                    {
                        "identity": {
                            "author": "langgenius",
                            "name": "web_search",
                            "label": {"en_US": "Web Search"},
                            "provider": "search",
                        },
                        "description": {"human": {"en_US": "Search the web"}, "llm": "Search the web"},
                    }
                ],
            },
        }
        payload = {
            "code": 0,
            "message": "",
            "data": [valid, {"plugin_id": "langgenius/corrupt", "provider": "corrupt"}, sibling],
        }
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload, request=request))
        manager = PluginToolManager(httpx_client=httpx.Client(transport=transport))

        result = manager.fetch_tool_providers("tenant-1")

        assert [provider.plugin_id for provider in result] == ["langgenius/weather", "langgenius/search"]
        assert [tool.identity.name for tool in result[0].declaration.tools] == ["get_weather"]
        assert result[1].declaration.identity.name == "langgenius/search/search"

    def test_fetch_tool_providers_skips_multiple_true_on_non_select_parameter(self) -> None:
        payload = {"code": 0, "message": "", "data": _issue_41605_management_tools_list()}
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload, request=request))
        manager = PluginToolManager(httpx_client=httpx.Client(transport=transport))

        result = manager.fetch_tool_providers("tenant-1")

        assert [provider.plugin_id for provider in result] == [
            "langgenius/provider-0",
            "langgenius/provider-1",
            "langgenius/provider-2",
            "langgenius/search",
        ]
        assert result[-1].declaration.identity.name == "langgenius/search/search"

    def test_fetch_tool_provider(self, mocker: MockerFixture) -> None:
        manager = PluginToolManager()
        provider = _tool_provider("provider")
        mocker.patch("core.plugin.impl.tool.resolve_dify_schema_refs", return_value={"resolved": True})

        def fake_request(
            method: str,
            path: str,
            type_: object,
            *,
            transformer: _Transformer,
            **kwargs: object,
        ) -> PluginToolProviderEntity:
            payload = _raw_response(
                {"declaration": {"tools": [{"identity": {"provider": "old"}, "output_schema": {"$ref": "#/x"}}]}}
            )
            transformed = transformer(payload)
            assert transformed.data == {
                "declaration": {"tools": [{"identity": {"provider": "provider"}, "output_schema": {"resolved": True}}]}
            }
            return provider

        request_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response", side_effect=fake_request)

        result = manager.fetch_tool_provider("tenant-1", "org/plugin/provider")

        assert request_mock.call_count == 1
        assert result.declaration.identity.name == "org/plugin/provider"
        assert result.declaration.tools[0].identity.provider == "org/plugin/provider"

    def test_invoke_merges_chunks(self, mocker: MockerFixture) -> None:
        manager = PluginToolManager()
        stream_mock = mocker.patch.object(
            manager, "_request_with_plugin_daemon_response_stream", return_value=iter(["chunk"])
        )
        merge_mock = mocker.patch("core.plugin.impl.tool.merge_blob_chunks", return_value=["merged"])

        result = manager.invoke(
            tenant_id="tenant-1",
            user_id="user-1",
            tool_provider="org/plugin/provider",
            tool_name="search",
            credentials={"api_key": "k"},
            credential_type=CredentialType.API_KEY,
            tool_parameters={"q": "python"},
            conversation_id="conv-1",
            app_id="app-1",
            message_id="msg-1",
        )

        assert result == ["merged"]
        assert merge_mock.call_count == 1
        assert stream_mock.call_args.kwargs["headers"]["X-Plugin-ID"] == "org/plugin"

    def test_validate_credentials_paths(self, mocker: MockerFixture) -> None:
        manager = PluginToolManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")

        stream_mock.return_value = iter([SimpleNamespace(result=True)])
        assert manager.validate_provider_credentials("tenant-1", "user-1", "org/plugin/provider", {"k": "v"}) is True

        stream_mock.return_value = iter([])
        assert manager.validate_provider_credentials("tenant-1", "user-1", "org/plugin/provider", {"k": "v"}) is False

        stream_mock.return_value = iter([SimpleNamespace(result=True)])
        assert manager.validate_datasource_credentials("tenant-1", "user-1", "org/plugin/provider", {"k": "v"}) is True

        stream_mock.return_value = iter([])
        assert manager.validate_datasource_credentials("tenant-1", "user-1", "org/plugin/provider", {"k": "v"}) is False

    def test_get_runtime_parameters_paths(self, mocker: MockerFixture) -> None:
        manager = PluginToolManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")

        stream_mock.return_value = iter([SimpleNamespace(parameters=[{"name": "p"}])])
        params = manager.get_runtime_parameters("tenant-1", "user-1", "org/plugin/provider", {}, "search")
        assert params == [{"name": "p"}]

        stream_mock.return_value = iter([])
        params = manager.get_runtime_parameters("tenant-1", "user-1", "org/plugin/provider", {}, "search")
        assert params == []


# ---- ENG-1191: complete tenant tool inventory across daemon pages ------------
#
# The daemon's ListTools (dify-plugin-daemon internal/server/controllers/tool.go
# and internal/service/manage_plugin.go ListTools) accepts page >= 1 and
# page_size <= 256 and returns one tenant-filtered ``db.Page``; the response
# carries no total. Only the pooled HTTP client is faked here -- the real
# transformer and Pydantic provider entities run.


def _daemon(monkeypatch: pytest.MonkeyPatch, **kwargs: Unpack[DaemonOptions]) -> FakeToolDaemon:
    from tests.helpers.installed_tool_inventory import install_fake_daemon

    return install_fake_daemon(monkeypatch, FakeToolDaemon(**kwargs))


def _providers(count: int, prefix: str = "p") -> list[dict[str, object]]:
    from tests.helpers.installed_tool_inventory import filler_providers

    return filler_providers(count, prefix=prefix)


def _ids(result: Sequence[PluginToolProviderEntity]) -> list[str]:
    return [provider.declaration.identity.name for provider in result]


class TestFetchToolProvidersPagination:
    def test_exactly_one_full_page_reads_the_empty_final_page(self, monkeypatch: pytest.MonkeyPatch) -> None:
        daemon = _daemon(monkeypatch, providers_by_tenant={"tenant-1": _providers(256)})

        result = PluginToolManager().fetch_complete_tool_providers("tenant-1")

        assert len(result) == 256
        pages = daemon.list_tools_requests()
        assert [r.params["page"] for r in pages] == [1, 2]
        assert all(r.params["page_size"] == 256 for r in pages)

    def test_more_than_one_page_returns_every_provider_with_stable_ids(self, monkeypatch: pytest.MonkeyPatch) -> None:
        daemon = _daemon(monkeypatch, providers_by_tenant={"tenant-1": _providers(300)})

        result = PluginToolManager().fetch_complete_tool_providers("tenant-1")

        assert len(result) == 300
        assert len(set(_ids(result))) == 300
        # the native stable id stays "<plugin_id>/<provider>", on tools too
        assert "aaa/p_299/p_299" in _ids(result)
        last = next(p for p in result if p.declaration.identity.name == "aaa/p_299/p_299")
        assert last.declaration.tools[0].identity.provider == "aaa/p_299/p_299"
        assert [r.params["page"] for r in daemon.list_tools_requests()] == [1, 2]
        assert daemon.requests == daemon.list_tools_requests()

    def test_every_page_request_is_scoped_to_the_tenant(self, monkeypatch: pytest.MonkeyPatch) -> None:
        daemon = _daemon(
            monkeypatch,
            providers_by_tenant={"tenant-1": _providers(300), "tenant-2": _providers(3, prefix="other")},
        )

        result = PluginToolManager().fetch_complete_tool_providers("tenant-1")

        assert not any("other" in name for name in _ids(result))
        assert {r.path for r in daemon.list_tools_requests()} == {"/plugin/tenant-1/management/tools"}

    def test_a_failed_later_page_fails_the_fetch_instead_of_returning_a_partial_inventory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _daemon(monkeypatch, providers_by_tenant={"tenant-1": _providers(300)}, fail_on_page=2)

        with pytest.raises(PluginDaemonError, match="500|page failed"):
            PluginToolManager().fetch_complete_tool_providers("tenant-1")

    def test_duplicate_plugin_ids_across_pages_fail_the_fetch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        page_one = _providers(256)
        # an offset shift may repeat a row from the previous page while omitting another
        tenant_rows = [*page_one, page_one[10], *_providers(5, prefix="tail")]
        _daemon(monkeypatch, providers_by_tenant={"tenant-1": tenant_rows})

        with pytest.raises(ValueError, match="listed more than once"):
            PluginToolManager().fetch_complete_tool_providers("tenant-1")

    def test_a_daemon_that_repeats_the_same_full_page_fails_explicitly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        daemon = _daemon(monkeypatch, providers_by_tenant={"tenant-1": _providers(300)}, ignore_page=True)

        with pytest.raises(ValueError, match="listed more than once"):
            PluginToolManager().fetch_complete_tool_providers("tenant-1")
        assert len(daemon.list_tools_requests()) == 2

    def test_paging_is_bounded_and_fails_explicitly_rather_than_claiming_completeness(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        daemon = _daemon(monkeypatch, endless_unique_pages=True, max_requests=200)

        with pytest.raises(ValueError, match="full tool provider pages"):
            PluginToolManager().fetch_complete_tool_providers("tenant-1")
        assert 2 <= len(daemon.list_tools_requests()) < 200


# ---- ENG-1191: provider metadata consistency --------------------------------


def _foreign_unique_identifier(plugin_id: str = "aaa/p_009", version: str = "0.0.1") -> str:
    return f"{plugin_id}:{version}@{'e' * 64}"


class TestFetchToolProviderMetadataConsistency:
    """Public provider metadata must agree with itself; inconsistent rows fail
    instead of being dropped or trusted."""

    def test_a_bulk_unique_identifier_of_another_plugin_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rows = _providers(5)
        foreign = {**rows[1], "plugin_unique_identifier": _foreign_unique_identifier()}
        _daemon(monkeypatch, providers_by_tenant={"tenant-1": [rows[0], foreign, *rows[2:]]})

        with pytest.raises(ValueError, match="another plugin"):
            PluginToolManager().fetch_complete_tool_providers("tenant-1")
