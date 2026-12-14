import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from inspect import unwrap
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import Forbidden
from werkzeug.test import TestResponse

from constants import HEADER_NAME_CSRF_TOKEN
from controllers.console.workspace.plugin import (
    ParserAsset,
    ParserAutoUpgradeChange,
    ParserAutoUpgradeFetch,
    ParserExcludePlugin,
    ParserGithubInstall,
    ParserGithubUpgrade,
    ParserGithubUpload,
    ParserIcon,
    ParserLatest,
    ParserList,
    ParserMarketplaceUpgrade,
    ParserPermissionChange,
    ParserPluginIdentifierQuery,
    ParserPluginIdentifiers,
    ParserReadme,
    ParserTasks,
    ParserUninstall,
    PluginAssetApi,
    PluginAutoUpgradeExcludePluginApi,
    PluginCategoryListApi,
    PluginChangeAutoUpgradeApi,
    PluginChangePermissionApi,
    PluginDebuggingKeyApi,
    PluginDeleteAllInstallTaskItemsApi,
    PluginDeleteInstallTaskApi,
    PluginDeleteInstallTaskItemApi,
    PluginFetchAutoUpgradeApi,
    PluginFetchInstallTaskApi,
    PluginFetchInstallTasksApi,
    PluginFetchManifestApi,
    PluginFetchMarketplacePkgApi,
    PluginFetchPermissionApi,
    PluginIconApi,
    PluginInstalledIdsApi,
    PluginInstalledIdsQuery,
    PluginInstallFromGithubApi,
    PluginInstallFromMarketplaceApi,
    PluginInstallFromPkgApi,
    PluginListApi,
    PluginListInstallationsFromIdsApi,
    PluginListLatestVersionsApi,
    PluginReadmeApi,
    PluginUninstallApi,
    PluginUpgradeFromGithubApi,
    PluginUpgradeFromMarketplaceApi,
    PluginUploadFromBundleApi,
    PluginUploadFromGithubApi,
    PluginUploadFromPkgApi,
    _list_hardcoded_builtin_tool_providers,
)
from core.plugin.entities.plugin import PluginCategory, PluginDeclaration, PluginEntity, PluginInstallation
from core.plugin.entities.plugin_daemon import PluginInstallTask
from core.plugin.impl.exc import PluginDaemonClientSideError
from core.plugin.plugin_service import PluginService
from core.tools.entities.api_entities import ToolProviderApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderType
from enums import CloudPlan, DeploymentEdition
from extensions.ext_database import db
from extensions.ext_login import DifyLoginManager, bind_account_loader, load_user_from_request, unauthorized_handler
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models.account import (
    Account,
    AccountStatus,
    Tenant,
    TenantAccountJoin,
    TenantAccountRole,
    TenantPluginAutoUpgradeCategory,
    TenantPluginAutoUpgradeMode,
    TenantPluginAutoUpgradeStrategy,
    TenantPluginAutoUpgradeStrategySetting,
    TenantPluginDebugPermission,
    TenantPluginInstallPermission,
    TenantPluginPermission,
)
from repositories.account.repository import SQLAlchemyAccountRepository
from services.errors.billing import BillingUpstreamUnavailableError
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.controllers.error_body import raised_error
from tests.helpers.unit.model_factories import make_account


def _plugin_category_list_item(category: str = "tool") -> dict[str, Any]:
    now = datetime(2023, 1, 1, 0, 0, 0)
    return {
        "id": "entity-1",
        "created_at": now,
        "updated_at": now,
        "tenant_id": "t1",
        "endpoints_setups": 0,
        "endpoints_active": 0,
        "runtime_type": "remote",
        "source": "marketplace",
        "meta": {},
        "plugin_id": "test-author/test-plugin",
        "plugin_unique_identifier": "test-author/test-plugin:1.0.0@checksum",
        "version": "1.0.0",
        "checksum": "checksum",
        "name": "test-plugin",
        "installation_id": "entity-1",
        "declaration": {
            "version": "1.0.0",
            "author": "test-author",
            "name": "test-plugin",
            "description": {"en_US": "Test plugin"},
            "icon": "icon.svg",
            "label": {"en_US": "Test Plugin"},
            "category": category,
            "created_at": now,
            "resource": {"memory": 268435456, "permission": None},
            "plugins": {"tools": ["provider/test.yaml"]},
            "meta": {"version": "1.0.0"},
            "tool": {
                "identity": {
                    "author": "test-author",
                    "name": "test-plugin",
                    "description": {"en_US": "Test plugin"},
                    "icon": "icon.svg",
                    "label": {"en_US": "Test Plugin"},
                }
            },
        },
    }


def _builtin_tool_provider_item() -> dict[str, Any]:
    return {
        "id": "builtin",
        "author": "dify",
        "name": "builtin",
        "plugin_id": "",
        "plugin_unique_identifier": "",
        "description": {"en_US": "Builtin tool provider"},
        "icon": "icon.svg",
        "icon_dark": "",
        "label": {"en_US": "Builtin"},
        "type": "builtin",
        "team_credentials": {},
        "is_team_authorization": False,
        "allow_delete": True,
        "tools": [],
        "labels": [],
    }


def _plugin_declaration_payload() -> dict[str, Any]:
    return {
        "version": "1.2.3",
        "author": "langgenius",
        "name": "demo_plugin",
        "description": {"en_US": "Demo plugin"},
        "icon": "icon.svg",
        "icon_dark": None,
        "label": {"en_US": "Demo Plugin"},
        "created_at": "2024-01-02T03:04:05",
        "resource": {"memory": 268435456, "permission": None},
        "plugins": {"tools": ["provider/demo.yaml"]},
        "tags": ["search", "demo"],
        "repo": "https://github.com/langgenius/demo",
        "verified": True,
        "meta": {"minimum_dify_version": "0.15.0", "version": "1.2.3"},
    }


def _expected_i18n(en_us: str) -> dict[str, str]:
    return {"en_US": en_us, "zh_Hans": en_us, "pt_BR": en_us, "ja_JP": en_us}


def _expected_plugin_declaration_dump() -> dict[str, Any]:
    return {
        "version": "1.2.3",
        "author": "langgenius",
        "name": "demo_plugin",
        "description": _expected_i18n("Demo plugin"),
        "icon": "icon.svg",
        "icon_dark": None,
        "label": _expected_i18n("Demo Plugin"),
        "category": "extension",
        "created_at": "2024-01-02T03:04:05",
        "resource": {"memory": 268435456, "permission": None},
        "plugins": {
            "tools": ["provider/demo.yaml"],
            "models": [],
            "endpoints": [],
            "datasources": [],
            "triggers": [],
        },
        "tags": ["search", "demo"],
        "repo": "https://github.com/langgenius/demo",
        "verified": True,
        "tool": None,
        "model": None,
        "endpoint": None,
        "agent_strategy": None,
        "datasource": None,
        "trigger": None,
        "meta": {"minimum_dify_version": "0.15.0", "version": "1.2.3"},
    }


def _plugin_installation_payload() -> dict[str, Any]:
    return {
        "id": "installation-row-1",
        "created_at": "2024-01-02T03:04:05",
        "updated_at": "2024-01-03T04:05:06",
        "tenant_id": "tenant-1",
        "endpoints_setups": 2,
        "endpoints_active": 1,
        "runtime_type": "remote",
        "source": "marketplace",
        "meta": {"from": "marketplace"},
        "plugin_id": "langgenius/demo_plugin",
        "plugin_unique_identifier": "langgenius/demo_plugin:1.2.3@sha256:abc",
        "version": "1.2.3",
        "checksum": "sha256:abc",
        "declaration": _plugin_declaration_payload(),
    }


def _plugin_entity_payload() -> dict[str, Any]:
    return {
        **_plugin_installation_payload(),
        "name": "demo_plugin",
        "installation_id": "installation-row-1",
    }


def _plugin_declaration() -> PluginDeclaration:
    return PluginDeclaration.model_validate(_plugin_declaration_payload())


def _plugin_installation() -> PluginInstallation:
    return PluginInstallation.model_validate(_plugin_installation_payload())


def _plugin_entity() -> PluginEntity:
    return PluginEntity.model_validate(_plugin_entity_payload())


def _expected_plugin_installation_dump() -> dict[str, Any]:
    return {
        "id": "installation-row-1",
        "created_at": "2024-01-02T03:04:05",
        "updated_at": "2024-01-03T04:05:06",
        "tenant_id": "tenant-1",
        "endpoints_setups": 2,
        "endpoints_active": 1,
        "runtime_type": "remote",
        "source": "marketplace",
        "meta": {"from": "marketplace"},
        "plugin_id": "langgenius/demo_plugin",
        "plugin_unique_identifier": "langgenius/demo_plugin:1.2.3@sha256:abc",
        "version": "1.2.3",
        "checksum": "sha256:abc",
        "declaration": _expected_plugin_declaration_dump(),
    }


def _expected_plugin_entity_dump() -> dict[str, Any]:
    return {
        **_expected_plugin_installation_dump(),
        "name": "demo_plugin",
        "installation_id": "installation-row-1",
    }


def _plugin_task_payload() -> dict[str, Any]:
    return {
        "id": "task-1",
        "created_at": "2024-02-03T04:05:06",
        "updated_at": "2024-02-03T04:06:07",
        "status": "running",
        "total_plugins": 2,
        "completed_plugins": 1,
        "plugins": [
            {
                "plugin_unique_identifier": "langgenius/demo_plugin:1.2.3@sha256:abc",
                "plugin_id": "langgenius/demo_plugin",
                "status": "success",
                "message": "installed",
                "icon": "icon.svg",
                "labels": {"en_US": "Demo Plugin"},
                "source": "marketplace",
            }
        ],
    }


def _plugin_task() -> PluginInstallTask:
    return PluginInstallTask.model_validate(_plugin_task_payload())


def _expected_plugin_task_dump() -> dict[str, Any]:
    return {
        "id": "task-1",
        "created_at": "2024-02-03T04:05:06",
        "updated_at": "2024-02-03T04:06:07",
        "status": "running",
        "total_plugins": 2,
        "completed_plugins": 1,
        "plugins": [
            {
                "plugin_unique_identifier": "langgenius/demo_plugin:1.2.3@sha256:abc",
                "plugin_id": "langgenius/demo_plugin",
                "status": "success",
                "message": "installed",
                "icon": "icon.svg",
                "labels": _expected_i18n("Demo Plugin"),
                "source": "marketplace",
            }
        ],
    }


def _latest_plugin_cache() -> PluginService.LatestPluginCache:
    return PluginService.LatestPluginCache(
        plugin_id="langgenius/demo_plugin",
        version="1.3.0",
        unique_identifier="langgenius/demo_plugin:1.3.0@sha256:def",
        status="active",
        deprecated_reason="",
        alternative_plugin_id="",
    )


def _expected_latest_plugin_cache_dump() -> dict[str, str]:
    return {
        "plugin_id": "langgenius/demo_plugin",
        "version": "1.3.0",
        "unique_identifier": "langgenius/demo_plugin:1.3.0@sha256:def",
        "status": "active",
        "deprecated_reason": "",
        "alternative_plugin_id": "",
    }


def _account(role: TenantAccountRole = TenantAccountRole.OWNER) -> Account:
    return make_account(account_id="u1", name="Test User", email="u1@example.com", role=role)


@pytest.fixture
def user() -> Account:
    return _account()


@pytest.fixture
def tenant() -> str:
    return "t1"


class TestPluginListLatestVersionsApi:
    def test_success(self, app: Flask) -> None:
        api = PluginListLatestVersionsApi()
        method = unwrap(api.post)

        payload = {"plugin_ids": ["langgenius/demo_plugin", "langgenius/missing_plugin"]}
        versions = {
            "langgenius/demo_plugin": _latest_plugin_cache(),
            "langgenius/missing_plugin": None,
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.plugin.PluginService.list_latest_versions", return_value=versions),
        ):
            result = method(api, ParserLatest.model_validate(payload))

        assert result == {
            "versions": {
                "langgenius/demo_plugin": _expected_latest_plugin_cache_dump(),
                "langgenius/missing_plugin": None,
            }
        }

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginListLatestVersionsApi()
        method = unwrap(api.post)

        payload = {"plugin_ids": ["p1"]}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_latest_versions",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserLatest.model_validate(payload)))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginDebuggingKeyApi:
    def test_debugging_key_success(self, app: Flask) -> None:
        api = PluginDebuggingKeyApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.plugin.PluginService.get_debugging_key", return_value="k"),
        ):
            result = method(api, "t1")

        assert result["key"] == "k"

    def test_debugging_key_error(self, app: Flask) -> None:
        api = PluginDebuggingKeyApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.plugin.PluginService.get_debugging_key",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginListApi:
    def test_plugin_list(self, app: Flask) -> None:
        api = PluginListApi()
        method = unwrap(api.get)

        plugins_with_total = MagicMock(list=[_plugin_entity()], total=1)

        with (
            app.test_request_context("/?page=1&page_size=10"),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_with_total",
                return_value=plugins_with_total,
            ) as mock_list_with_total,
        ):
            result = method(api, ParserList(page=1, page_size=10), "t1", "u1")

        assert result == {"plugins": [_expected_plugin_entity_dump()], "total": 1}
        mock_list_with_total.assert_called_once_with("t1", "u1", 1, 10)


class TestPluginCategoryListApi:
    def test_plugin_category_list(self, app: Flask) -> None:
        api = PluginCategoryListApi()
        method = unwrap(api.get)
        plugin_item = _plugin_category_list_item()
        builtin_item = _builtin_tool_provider_item()
        mock_list = MagicMock(list=[plugin_item], has_more=True)

        with (
            app.test_request_context("/?page=2&page_size=10&query=weather&tags=search&tags=rag&language=zh_Hans"),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_by_category", return_value=mock_list
            ) as list_mock,
            patch(
                "controllers.console.workspace.plugin._list_hardcoded_builtin_tool_providers",
                return_value=[builtin_item],
            ) as builtin_mock,
        ):
            result = method(api, "t1", "tool")

        list_mock.assert_called_once_with(
            "t1",
            "tool",
            2,
            10,
            query="weather",
            tags=["search", "rag"],
            language="zh_Hans",
        )
        assert result["plugins"][0]["id"] == "entity-1"
        assert result["plugins"][0]["plugin_unique_identifier"] == "test-author/test-plugin:1.0.0@checksum"
        assert result["builtin_tools"][0]["id"] == "builtin"
        assert result["builtin_tools"][0]["type"] == "builtin"
        assert result["has_more"] is True
        assert "total" not in result
        builtin_mock.assert_called_once_with(
            "t1",
            query="weather",
            tags=["search", "rag"],
            language="zh_Hans",
        )

    def test_builtin_tool_providers_use_the_category_list_filters(self) -> None:
        search_provider = ToolProviderApiEntity(
            id="search-provider",
            author="dify",
            name="search-provider",
            description=I18nObject(en_US="Search provider", zh_Hans="搜索工具"),
            icon="icon.svg",
            label=I18nObject(en_US="Search", zh_Hans="搜索"),
            type=ToolProviderType.BUILT_IN,
            labels=["search"],
        )
        rag_provider = ToolProviderApiEntity(
            id="rag-provider",
            author="dify",
            name="rag-provider",
            description=I18nObject(en_US="RAG provider", zh_Hans="知识库工具"),
            icon="icon.svg",
            label=I18nObject(en_US="RAG", zh_Hans="知识库"),
            type=ToolProviderType.BUILT_IN,
            labels=["rag"],
        )

        with (
            patch("controllers.console.workspace.plugin.ToolManager.list_default_builtin_providers", return_value=[]),
            patch(
                "controllers.console.workspace.plugin.ToolManager.list_hardcoded_providers",
                return_value=[MagicMock(), MagicMock()],
            ),
            patch("controllers.console.workspace.plugin.is_filtered", return_value=False),
            patch(
                "controllers.console.workspace.plugin.ToolTransformService.builtin_provider_to_user_provider",
                side_effect=[search_provider, rag_provider],
            ),
            patch("controllers.console.workspace.plugin.ToolTransformService.repack_provider"),
            patch(
                "controllers.console.workspace.plugin.BuiltinToolProviderSort.sort",
                side_effect=lambda providers: providers,
            ),
        ):
            result = _list_hardcoded_builtin_tool_providers(
                "t1",
                query="搜索",
                tags=["search", "weather"],
                language="zh_Hans",
            )

        assert [provider["id"] for provider in result] == ["search-provider"]

    def test_non_tool_category_does_not_include_builtin_tools(self, app: Flask) -> None:
        api = PluginCategoryListApi()
        method = unwrap(api.get)
        mock_list = MagicMock(list=[_plugin_category_list_item(category="datasource")], has_more=False)

        with (
            app.test_request_context("/?page=1&page_size=10"),
            patch("controllers.console.workspace.plugin.PluginService.list_by_category", return_value=mock_list),
            patch("controllers.console.workspace.plugin._list_hardcoded_builtin_tool_providers") as builtin_mock,
        ):
            result = method(api, "t1", "datasource")

        assert result["plugins"][0]["id"] == "entity-1"
        assert result["builtin_tools"] == []
        assert result["has_more"] is False
        builtin_mock.assert_not_called()

    def test_invalid_category(self, app: Flask) -> None:
        api = PluginCategoryListApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?page=1&page_size=10"),
        ):
            result = raised_error(lambda: method(api, "t1", "unknown"))

        assert result == ({"code": "invalid_param", "message": "invalid plugin category"}, 400)

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginCategoryListApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?page=1&page_size=10"),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_by_category",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, "t1", "tool"))

        assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginIconApi:
    def test_plugin_icon(self, app: Flask) -> None:
        api = PluginIconApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?tenant_id=t1&filename=a.png"),
            patch("controllers.console.workspace.plugin.PluginService.get_asset", return_value=(b"x", "image/png")),
        ):
            response = method(api, ParserIcon.model_validate({"tenant_id": "t1", "filename": "a.png"}))

        assert response.mimetype == "image/png"


class TestPluginAssetApi:
    def test_plugin_asset(self, app: Flask) -> None:
        api = PluginAssetApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?plugin_unique_identifier=p&file_name=a.bin"),
            patch("controllers.console.workspace.plugin.PluginService.extract_asset", return_value=b"x"),
        ):
            response = method(
                api, ParserAsset.model_validate({"plugin_unique_identifier": "p", "file_name": "a.bin"}), "t1"
            )

        assert response.mimetype == "application/octet-stream"


class TestPluginUploadFromPkgApi:
    def test_upload_pkg_success(self, app: Flask) -> None:
        api = PluginUploadFromPkgApi()
        method = unwrap(api.post)

        data = {
            "pkg": (io.BytesIO(b"x"), "test.pkg"),
        }

        with (
            app.test_request_context("/", data=data, content_type="multipart/form-data"),
            patch("controllers.console.workspace.plugin.PluginService.upload_pkg", return_value={"ok": True}),
        ):
            result = method(api, "t1")

        assert result["ok"] is True

    def test_upload_pkg_too_large(self, app: Flask) -> None:
        api = PluginUploadFromPkgApi()
        method = unwrap(api.post)

        data = {
            "pkg": (io.BytesIO(b"x"), "test.pkg"),
        }

        with (
            app.test_request_context("/", data=data, content_type="multipart/form-data"),
            config_overrides_context(PLUGIN_MAX_PACKAGE_SIZE=0),
            patch("controllers.console.workspace.plugin.PluginService.upload_pkg") as upload_pkg_mock,
        ):
            with pytest.raises(ValueError, match="File size exceeds the maximum allowed size") as exc_info:
                method(api, "t1")
            assert "File size exceeds the maximum allowed size" in str(exc_info.value)

        upload_pkg_mock.assert_not_called()


class TestPluginInstallFromPkgApi:
    def test_install_from_pkg(self, app: Flask) -> None:
        api = PluginInstallFromPkgApi()
        method = unwrap(api.post)

        payload = {"plugin_unique_identifiers": ["p1"]}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.install_from_local_pkg", return_value={"ok": True}
            ),
        ):
            result = method(api, ParserPluginIdentifiers.model_validate(payload), "t1")

        assert result["ok"] is True


class TestPluginUninstallApi:
    @pytest.mark.parametrize("preserve_credentials", [False, True])
    def test_uninstall(self, app: Flask, preserve_credentials: bool) -> None:
        api = PluginUninstallApi()
        method = unwrap(api.post)

        payload = {
            "plugin_installation_id": "x",
            "preserve_credentials": preserve_credentials,
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.plugin.PluginService.uninstall", return_value=True) as uninstall_mock,
        ):
            result = method(api, ParserUninstall.model_validate(payload), "t1")

        assert result["success"] is True
        uninstall_mock.assert_called_once_with(
            "t1",
            "x",
            preserve_credentials=preserve_credentials,
        )


class TestPluginChangePermissionApi:
    def test_change_permission_forbidden(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginChangePermissionApi()
        method = unwrap(api.post)

        user = _account(TenantAccountRole.NORMAL)

        payload = {
            "install_permission": TenantPluginInstallPermission.EVERYONE,
            "debug_permission": TenantPluginDebugPermission.EVERYONE,
        }

        with app.test_request_context("/", json=payload):
            with pytest.raises(Forbidden):
                method(api, sqlite_session, ParserPermissionChange.model_validate(payload), "t1", user)

        saved = sqlite_session.scalar(select(TenantPluginPermission).where(TenantPluginPermission.tenant_id == "t1"))
        assert saved is None

    def test_change_permission_success(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginChangePermissionApi()
        method = unwrap(api.post)

        user = _account()

        payload = {
            "install_permission": TenantPluginInstallPermission.ADMINS,
            "debug_permission": TenantPluginDebugPermission.NOBODY,
        }

        with app.test_request_context("/", json=payload):
            result = method(api, sqlite_session, ParserPermissionChange.model_validate(payload), "t1", user)

        assert result["success"] is True
        saved = sqlite_session.scalar(select(TenantPluginPermission).where(TenantPluginPermission.tenant_id == "t1"))
        assert saved is not None
        assert saved.install_permission == TenantPluginInstallPermission.ADMINS
        assert saved.debug_permission == TenantPluginDebugPermission.NOBODY


class TestPluginFetchPermissionApi:
    def test_fetch_permission_default(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginFetchPermissionApi()
        method = unwrap(api.get)

        with app.test_request_context("/"):
            result = method(api, sqlite_session, "t1")

        assert result["install_permission"] == TenantPluginInstallPermission.ADMINS
        assert result["debug_permission"] == TenantPluginDebugPermission.EVERYONE

    def test_fetch_permission_saved_for_tenant(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginFetchPermissionApi()
        method = unwrap(api.get)
        sqlite_session.add_all(
            [
                TenantPluginPermission(
                    tenant_id="t1",
                    install_permission=TenantPluginInstallPermission.NOBODY,
                    debug_permission=TenantPluginDebugPermission.ADMINS,
                ),
                TenantPluginPermission(
                    tenant_id="t2",
                    install_permission=TenantPluginInstallPermission.EVERYONE,
                    debug_permission=TenantPluginDebugPermission.EVERYONE,
                ),
            ]
        )
        sqlite_session.commit()

        with app.test_request_context("/"):
            result = method(api, sqlite_session, "t1")

        assert result["install_permission"] == TenantPluginInstallPermission.NOBODY
        assert result["debug_permission"] == TenantPluginDebugPermission.ADMINS


class TestPluginReadmeApi:
    def test_fetch_readme(self, app: Flask) -> None:
        api = PluginReadmeApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?plugin_unique_identifier=p"),
            patch("controllers.console.workspace.plugin.PluginService.fetch_plugin_readme", return_value="readme"),
        ):
            result = method(api, ParserReadme.model_validate({"plugin_unique_identifier": "p"}), "t1")

        assert result["readme"] == "readme"


class TestPluginListInstallationsFromIdsApi:
    def test_success(self, app: Flask, user: Account) -> None:
        api = PluginListInstallationsFromIdsApi()
        method = unwrap(api.post)

        payload = {"plugin_ids": ["langgenius/demo_plugin"]}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_installations_from_ids",
                return_value=[_plugin_installation()],
            ),
        ):
            result = method(api, ParserLatest.model_validate(payload), "t1")

        assert result == {"plugins": [_expected_plugin_installation_dump()]}

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginListInstallationsFromIdsApi()
        method = unwrap(api.post)

        payload = {"plugin_ids": ["p1"]}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_installations_from_ids",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserLatest.model_validate(payload), "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginInstalledIdsApi:
    def test_success(self, app: Flask) -> None:
        api = PluginInstalledIdsApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?category=tool"),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_installed_plugin_ids",
                return_value=["langgenius/openai", "langgenius/anthropic"],
            ) as list_installed_plugin_ids,
        ):
            result = method(api, PluginInstalledIdsQuery.model_validate({"category": "tool"}), "t1")

        assert result == {"plugin_ids": ["langgenius/openai", "langgenius/anthropic"]}
        list_installed_plugin_ids.assert_called_once_with("t1", PluginCategory.Tool)

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginInstalledIdsApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?category=tool"),
            patch(
                "controllers.console.workspace.plugin.PluginService.list_installed_plugin_ids",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(
                lambda: method(api, PluginInstalledIdsQuery.model_validate({"category": "tool"}), "t1")
            )

        assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginUploadFromGithubApi:
    def test_success(self, app: Flask, user: Account) -> None:
        api = PluginUploadFromGithubApi()
        method = unwrap(api.post)

        payload = {"repo": "r", "version": "v", "package": "p"}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.upload_pkg_from_github", return_value={"ok": True}
            ),
        ):
            result = method(api, ParserGithubUpload.model_validate(payload), "t1")

        assert result["ok"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginUploadFromGithubApi()
        method = unwrap(api.post)

        payload = {"repo": "r", "version": "v", "package": "p"}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.upload_pkg_from_github",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserGithubUpload.model_validate(payload), "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)

    def test_download_error_reports_status(self, app: Flask) -> None:
        api = PluginUploadFromGithubApi()
        method = unwrap(api.post)

        payload = {"repo": "r", "version": "v", "package": "p"}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.upload_pkg_from_github",
                side_effect=PluginDaemonClientSideError("Failed to download file: HTTP 403"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserGithubUpload.model_validate(payload), "t1"))
            assert result == ({"code": "plugin_error", "message": "Failed to download file: HTTP 403"}, 400)


class TestPluginUploadFromBundleApi:
    def test_success(self, app: Flask) -> None:
        api = PluginUploadFromBundleApi()
        method = unwrap(api.post)

        file = FileStorage(
            stream=io.BytesIO(b"x"),
            filename="test.bundle",
            content_type="application/octet-stream",
        )

        with (
            app.test_request_context(
                "/",
                data={"bundle": file},
                content_type="multipart/form-data",
            ),
            patch("controllers.console.workspace.plugin.PluginService.upload_bundle", return_value={"ok": True}),
        ):
            result = method(api, "t1")

        assert result["ok"] is True

    def test_too_large(self, app: Flask) -> None:
        api = PluginUploadFromBundleApi()
        method = unwrap(api.post)

        file = FileStorage(
            stream=io.BytesIO(b"x"),
            filename="test.bundle",
            content_type="application/octet-stream",
        )

        with (
            app.test_request_context(
                "/",
                data={"bundle": file},
                content_type="multipart/form-data",
            ),
            config_overrides_context(PLUGIN_MAX_BUNDLE_SIZE=0),
            patch("controllers.console.workspace.plugin.PluginService.upload_bundle") as upload_bundle_mock,
        ):
            with pytest.raises(ValueError, match="File size exceeds the maximum allowed size") as exc_info:
                method(api, "t1")
            assert "File size exceeds the maximum allowed size" in str(exc_info.value)

        upload_bundle_mock.assert_not_called()


class TestPluginInstallFromGithubApi:
    def test_success(self, app: Flask) -> None:
        api = PluginInstallFromGithubApi()
        method = unwrap(api.post)

        payload = {
            "plugin_unique_identifier": "p",
            "repo": "r",
            "version": "v",
            "package": "pkg",
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.plugin.PluginService.install_from_github", return_value={"ok": True}),
        ):
            result = method(api, ParserGithubInstall.model_validate(payload), "t1")

        assert result["ok"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginInstallFromGithubApi()
        method = unwrap(api.post)

        payload = {
            "plugin_unique_identifier": "p",
            "repo": "r",
            "version": "v",
            "package": "pkg",
        }

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.install_from_github",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserGithubInstall.model_validate(payload), "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginInstallFromMarketplaceApi:
    def test_success(self, app: Flask) -> None:
        api = PluginInstallFromMarketplaceApi()
        method = unwrap(api.post)

        payload = {"plugin_unique_identifiers": ["p1"]}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.install_from_marketplace_pkg",
                return_value={"ok": True},
            ),
        ):
            result = method(api, ParserPluginIdentifiers.model_validate(payload), "t1")

        assert result["ok"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginInstallFromMarketplaceApi()
        method = unwrap(api.post)

        payload = {"plugin_unique_identifiers": ["p1"]}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.install_from_marketplace_pkg",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserPluginIdentifiers.model_validate(payload), "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginFetchMarketplacePkgApi:
    def test_success(self, app: Flask) -> None:
        api = PluginFetchMarketplacePkgApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?plugin_unique_identifier=p"),
            patch(
                "controllers.console.workspace.plugin.PluginService.fetch_marketplace_pkg",
                return_value=_plugin_declaration(),
            ),
        ):
            result = method(api, ParserPluginIdentifierQuery.model_validate({"plugin_unique_identifier": "p"}), "t1")

        assert result == {"manifest": _expected_plugin_declaration_dump()}

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginFetchMarketplacePkgApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?plugin_unique_identifier=p"),
            patch(
                "controllers.console.workspace.plugin.PluginService.fetch_marketplace_pkg",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(
                lambda: method(api, ParserPluginIdentifierQuery.model_validate({"plugin_unique_identifier": "p"}), "t1")
            )
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginFetchManifestApi:
    def test_success(self, app: Flask) -> None:
        api = PluginFetchManifestApi()
        method = unwrap(api.get)

        manifest = _plugin_declaration()

        with (
            app.test_request_context("/?plugin_unique_identifier=p"),
            patch("controllers.console.workspace.plugin.PluginService.fetch_plugin_manifest", return_value=manifest),
        ):
            result = method(api, ParserPluginIdentifierQuery.model_validate({"plugin_unique_identifier": "p"}), "t1")

        assert result == {"manifest": _expected_plugin_declaration_dump()}

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginFetchManifestApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?plugin_unique_identifier=p"),
            patch(
                "controllers.console.workspace.plugin.PluginService.fetch_plugin_manifest",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(
                lambda: method(api, ParserPluginIdentifierQuery.model_validate({"plugin_unique_identifier": "p"}), "t1")
            )
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginFetchInstallTasksApi:
    def test_success(self, app: Flask) -> None:
        api = PluginFetchInstallTasksApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?page=1&page_size=10"),
            patch(
                "controllers.console.workspace.plugin.PluginService.fetch_install_tasks",
                return_value=[_plugin_task()],
            ),
        ):
            result = method(api, ParserTasks(), "t1")

        assert result == {"tasks": [_expected_plugin_task_dump()]}

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginFetchInstallTasksApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/?page=1&page_size=10"),
            patch(
                "controllers.console.workspace.plugin.PluginService.fetch_install_tasks",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserTasks(), "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginFetchInstallTaskApi:
    def test_success(self, app: Flask) -> None:
        api = PluginFetchInstallTaskApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.plugin.PluginService.fetch_install_task", return_value=_plugin_task()),
        ):
            result = method(api, "t1", "x")

        assert result == {"task": _expected_plugin_task_dump()}

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginFetchInstallTaskApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.plugin.PluginService.fetch_install_task",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, "t1", "t"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginDeleteInstallTaskApi:
    def test_success(self, app: Flask) -> None:
        api = PluginDeleteInstallTaskApi()
        method = unwrap(api.post)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.plugin.PluginService.delete_install_task", return_value=True),
        ):
            result = method(api, "t1", "x")

        assert result["success"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginDeleteInstallTaskApi()
        method = unwrap(api.post)

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.plugin.PluginService.delete_install_task",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, "t1", "t"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginDeleteAllInstallTaskItemsApi:
    def test_success(self, app: Flask) -> None:
        api = PluginDeleteAllInstallTaskItemsApi()
        method = unwrap(api.post)

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.plugin.PluginService.delete_all_install_task_items", return_value=True
            ),
        ):
            result = method(api, "t1")

        assert result["success"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginDeleteAllInstallTaskItemsApi()
        method = unwrap(api.post)

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.plugin.PluginService.delete_all_install_task_items",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginDeleteInstallTaskItemApi:
    def test_success(self, app: Flask) -> None:
        api = PluginDeleteInstallTaskItemApi()
        method = unwrap(api.post)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.plugin.PluginService.delete_install_task_item", return_value=True),
        ):
            result = method(api, "t1", "task1", "item1")

        assert result["success"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginDeleteInstallTaskItemApi()
        method = unwrap(api.post)

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.plugin.PluginService.delete_install_task_item",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, "t1", "task1", "item1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginUpgradeFromMarketplaceApi:
    def test_success(self, app: Flask, user: Account) -> None:
        api = PluginUpgradeFromMarketplaceApi()
        method = unwrap(api.post)

        payload = {
            "original_plugin_unique_identifier": "p1",
            "new_plugin_unique_identifier": "p2",
        }

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.upgrade_plugin_with_marketplace",
                return_value={"ok": True},
            ),
        ):
            result = method(api, ParserMarketplaceUpgrade.model_validate(payload), "t1")

        assert result["ok"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginUpgradeFromMarketplaceApi()
        method = unwrap(api.post)

        payload = {
            "original_plugin_unique_identifier": "p1",
            "new_plugin_unique_identifier": "p2",
        }

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.upgrade_plugin_with_marketplace",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserMarketplaceUpgrade.model_validate(payload), "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginUpgradeFromGithubApi:
    def test_success(self, app: Flask) -> None:
        api = PluginUpgradeFromGithubApi()
        method = unwrap(api.post)

        payload = {
            "original_plugin_unique_identifier": "p1",
            "new_plugin_unique_identifier": "p2",
            "repo": "r",
            "version": "v",
            "package": "pkg",
        }

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.upgrade_plugin_with_github",
                return_value={"ok": True},
            ),
        ):
            result = method(api, ParserGithubUpgrade.model_validate(payload), "t1")

        assert result["ok"] is True

    def test_daemon_error(self, app: Flask) -> None:
        api = PluginUpgradeFromGithubApi()
        method = unwrap(api.post)

        payload = {
            "original_plugin_unique_identifier": "p1",
            "new_plugin_unique_identifier": "p2",
            "repo": "r",
            "version": "v",
            "package": "pkg",
        }

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.plugin.PluginService.upgrade_plugin_with_github",
                side_effect=PluginDaemonClientSideError("error"),
            ),
        ):
            result = raised_error(lambda: method(api, ParserGithubUpgrade.model_validate(payload), "t1"))
            assert result == ({"code": "plugin_error", "message": "error"}, 400)


class TestPluginChangeAutoUpgradeApi:
    def test_success(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginChangeAutoUpgradeApi()
        method = unwrap(api.post)

        user = _account()

        payload = {
            "category": TenantPluginAutoUpgradeCategory.TOOL.value,
            "auto_upgrade": {
                "strategy_setting": TenantPluginAutoUpgradeStrategySetting.FIX_ONLY,
                "upgrade_time_of_day": 0,
                "upgrade_mode": TenantPluginAutoUpgradeMode.EXCLUDE,
                "exclude_plugins": list[str](),
                "include_plugins": list[str](),
            },
        }

        with app.test_request_context("/", json=payload):
            result = method(api, sqlite_session, ParserAutoUpgradeChange.model_validate(payload), "t1", user)

        assert result["success"] is True
        saved = sqlite_session.scalar(
            select(TenantPluginAutoUpgradeStrategy).where(
                TenantPluginAutoUpgradeStrategy.tenant_id == "t1",
                TenantPluginAutoUpgradeStrategy.category == TenantPluginAutoUpgradeCategory.TOOL,
            )
        )
        assert saved is not None
        assert saved.strategy_setting == TenantPluginAutoUpgradeStrategySetting.FIX_ONLY
        assert saved.upgrade_mode == TenantPluginAutoUpgradeMode.EXCLUDE

    def test_success_with_model_category_auto_upgrade(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginChangeAutoUpgradeApi()
        method = unwrap(api.post)

        user = _account()

        payload = {
            "category": TenantPluginAutoUpgradeCategory.MODEL.value,
            "auto_upgrade": {
                "strategy_setting": TenantPluginAutoUpgradeStrategySetting.LATEST,
                "upgrade_time_of_day": 3600,
                "upgrade_mode": TenantPluginAutoUpgradeMode.ALL,
                "exclude_plugins": list[str](),
                "include_plugins": list[str](),
            },
        }

        with app.test_request_context("/", json=payload):
            result = method(api, sqlite_session, ParserAutoUpgradeChange.model_validate(payload), "t1", user)

        assert result["success"] is True
        saved = sqlite_session.scalar(
            select(TenantPluginAutoUpgradeStrategy).where(
                TenantPluginAutoUpgradeStrategy.tenant_id == "t1",
                TenantPluginAutoUpgradeStrategy.category == TenantPluginAutoUpgradeCategory.MODEL,
            )
        )
        assert saved is not None
        assert saved.strategy_setting == TenantPluginAutoUpgradeStrategySetting.LATEST
        assert saved.upgrade_time_of_day == 3600
        assert saved.upgrade_mode == TenantPluginAutoUpgradeMode.ALL

    def test_auto_upgrade_fail(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginChangeAutoUpgradeApi()
        method = unwrap(api.post)

        user = _account()

        payload = {
            "category": TenantPluginAutoUpgradeCategory.TOOL.value,
            "auto_upgrade": {
                "strategy_setting": TenantPluginAutoUpgradeStrategySetting.FIX_ONLY,
                "upgrade_time_of_day": 0,
                "upgrade_mode": TenantPluginAutoUpgradeMode.EXCLUDE,
                "exclude_plugins": list[str](),
                "include_plugins": list[str](),
            },
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.plugin.PluginAutoUpgradeService.change_strategy", return_value=False),
        ):
            result = method(api, sqlite_session, ParserAutoUpgradeChange.model_validate(payload), "t1", user)

        assert result["success"] is False


class TestPluginFetchAutoUpgradeApi:
    def test_returns_saved_strategy_for_tenant_and_category(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginFetchAutoUpgradeApi()
        method = unwrap(api.get)
        sqlite_session.add_all(
            TenantPluginAutoUpgradeStrategy(
                tenant_id=tenant_id,
                category=category,
                strategy_setting=TenantPluginAutoUpgradeStrategySetting.FIX_ONLY,
                upgrade_time_of_day=hour,
                upgrade_mode=TenantPluginAutoUpgradeMode.EXCLUDE,
                exclude_plugins=[],
                include_plugins=[],
            )
            for tenant_id, category, hour in (
                ("t1", TenantPluginAutoUpgradeCategory.TOOL, 1),
                ("t2", TenantPluginAutoUpgradeCategory.TOOL, 2),
                ("t1", TenantPluginAutoUpgradeCategory.MODEL, 3),
            )
        )
        sqlite_session.commit()

        with app.test_request_context(f"/?category={TenantPluginAutoUpgradeCategory.TOOL.value}"):
            result = method(
                api,
                sqlite_session,
                ParserAutoUpgradeFetch.model_validate({"category": TenantPluginAutoUpgradeCategory.TOOL.value}),
                "t1",
            )

        assert result["category"] == TenantPluginAutoUpgradeCategory.TOOL
        assert result["auto_upgrade"]["upgrade_time_of_day"] == 1

    def test_returns_disabled_settings_when_strategy_is_missing(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginFetchAutoUpgradeApi()
        method = unwrap(api.get)

        with (
            app.test_request_context(f"/?category={TenantPluginAutoUpgradeCategory.MODEL.value}"),
            patch(
                "controllers.console.workspace.plugin.PluginAutoUpgradeService.default_upgrade_time_of_day",
                return_value=78300,
            ),
        ):
            result = method(
                api,
                sqlite_session,
                ParserAutoUpgradeFetch.model_validate({"category": TenantPluginAutoUpgradeCategory.MODEL.value}),
                "t1",
            )

        assert result == {
            "category": TenantPluginAutoUpgradeCategory.MODEL,
            "auto_upgrade": {
                "strategy_setting": TenantPluginAutoUpgradeStrategySetting.DISABLED,
                "upgrade_time_of_day": 78300,
                "upgrade_mode": TenantPluginAutoUpgradeMode.EXCLUDE,
                "exclude_plugins": [],
                "include_plugins": [],
            },
        }


class TestPluginAutoUpgradeExcludePluginApi:
    def test_success(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginAutoUpgradeExcludePluginApi()
        method = unwrap(api.post)

        payload = {"plugin_id": "p", "category": TenantPluginAutoUpgradeCategory.TOOL.value}

        with app.test_request_context("/", json=payload):
            result = method(api, sqlite_session, ParserExcludePlugin.model_validate(payload), "t1")

        assert result["success"] is True
        saved = sqlite_session.scalar(
            select(TenantPluginAutoUpgradeStrategy).where(
                TenantPluginAutoUpgradeStrategy.tenant_id == "t1",
                TenantPluginAutoUpgradeStrategy.category == TenantPluginAutoUpgradeCategory.TOOL,
            )
        )
        assert saved is not None
        assert saved.exclude_plugins == ["p"]

    def test_fail(self, app: Flask, sqlite_session: Session) -> None:
        api = PluginAutoUpgradeExcludePluginApi()
        method = unwrap(api.post)

        payload = {"plugin_id": "p", "category": TenantPluginAutoUpgradeCategory.TOOL.value}

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.plugin.PluginAutoUpgradeService.exclude_plugin", return_value=False),
        ):
            result = method(api, sqlite_session, ParserExcludePlugin.model_validate(payload), "t1")

        assert result["success"] is False


@dataclass(frozen=True)
class _PluginSessionHarness:
    client: FlaskClient
    headers: dict[str, str]
    tenant_id: str
    session_factory: sessionmaker[Session]


def _make_plugin_session_harness(
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    *,
    role: TenantAccountRole = TenantAccountRole.OWNER,
) -> _PluginSessionHarness:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        RBAC_ENABLED=False,
        LOGIN_DISABLED=False,
        SECRET_KEY="plugin-session-http-secret-at-least-32-bytes",
        CONSOLE_API_URL="https://console.example.test",
        CONSOLE_WEB_URL="https://console.example.test",
    )
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        account = Account(
            email="plugin-owner@example.com",
            name="Plugin owner",
            status=AccountStatus.ACTIVE,
            initialized_at=now,
        )
        account.last_active_at = now
        tenant = Tenant(name="Plugin workspace")
        session.add_all([account, tenant])
        session.flush()
        session.add(
            TenantAccountJoin(
                tenant_id=tenant.id,
                account_id=account.id,
                role=role,
                current=True,
            )
        )
        account_id, tenant_id = account.id, tenant.id

    app = Flask(__name__)
    # The workspace permission decorator reads db.engine rather than the injected session factory.
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_session_factory.kw["bind"].url))
    db.init_app(app)
    accounts = SQLAlchemyAccountRepository(sqlite_session_factory)
    bind_account_loader(app, lambda uid: accounts.load_identity(uid, now=naive_utc_now()))
    login_manager = DifyLoginManager()
    login_manager.request_loader(load_user_from_request)
    login_manager.unauthorized_handler(unauthorized_handler)
    login_manager.init_app(app)

    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    api.add_resource(PluginChangePermissionApi, "/workspaces/current/plugin/permission/change")
    api.add_resource(PluginFetchPermissionApi, "/workspaces/current/plugin/permission/fetch")
    api.add_resource(PluginChangeAutoUpgradeApi, "/workspaces/current/plugin/auto-upgrade/change")
    api.add_resource(PluginAutoUpgradeExcludePluginApi, "/workspaces/current/plugin/auto-upgrade/exclude")
    api.add_resource(PluginDebuggingKeyApi, "/workspaces/current/plugin/debugging-key")
    api.add_resource(PluginUploadFromPkgApi, "/workspaces/current/plugin/upload/pkg")
    api.add_resource(PluginUploadFromGithubApi, "/workspaces/current/plugin/upload/github")
    api.add_resource(PluginUploadFromBundleApi, "/workspaces/current/plugin/upload/bundle")
    api.add_resource(PluginInstallFromPkgApi, "/workspaces/current/plugin/install/pkg")
    api.add_resource(PluginInstallFromGithubApi, "/workspaces/current/plugin/install/github")
    api.add_resource(PluginUpgradeFromGithubApi, "/workspaces/current/plugin/upgrade/github")
    app.register_blueprint(blueprint)

    client = app.test_client()
    csrf_token = generate_csrf_token(account_id)
    client.set_cookie(_real_cookie_name("csrf_token"), csrf_token)
    headers = {
        "Authorization": f"Bearer {PassportService().issue({'user_id': account_id})}",
        HEADER_NAME_CSRF_TOKEN: csrf_token,
    }
    return _PluginSessionHarness(
        client=client,
        headers=headers,
        tenant_id=tenant_id,
        session_factory=sqlite_session_factory,
    )


class TestPluginSessionRoutes:
    def test_permission_fetch_and_change_use_request_scoped_sessions(
        self,
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
    ) -> None:
        harness = _make_plugin_session_harness(sqlite_session_factory, config_overrides)

        default_resp = harness.client.get(
            "/console/api/workspaces/current/plugin/permission/fetch",
            headers=harness.headers,
        )
        assert default_resp.status_code == HTTPStatus.OK
        assert default_resp.get_json() == {
            "install_permission": TenantPluginInstallPermission.ADMINS,
            "debug_permission": TenantPluginDebugPermission.EVERYONE,
        }

        change_resp = harness.client.post(
            "/console/api/workspaces/current/plugin/permission/change",
            headers=harness.headers,
            json={
                "install_permission": TenantPluginInstallPermission.NOBODY,
                "debug_permission": TenantPluginDebugPermission.ADMINS,
            },
        )
        assert change_resp.status_code == HTTPStatus.OK
        assert change_resp.get_json() == {"success": True}

        fetched_resp = harness.client.get(
            "/console/api/workspaces/current/plugin/permission/fetch",
            headers=harness.headers,
        )
        assert fetched_resp.status_code == HTTPStatus.OK
        assert fetched_resp.get_json() == {
            "install_permission": TenantPluginInstallPermission.NOBODY,
            "debug_permission": TenantPluginDebugPermission.ADMINS,
        }

    def test_permission_change_rejects_non_admin_without_writing(
        self,
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
    ) -> None:
        harness = _make_plugin_session_harness(
            sqlite_session_factory,
            config_overrides,
            role=TenantAccountRole.NORMAL,
        )

        resp = harness.client.post(
            "/console/api/workspaces/current/plugin/permission/change",
            headers=harness.headers,
            json={
                "install_permission": TenantPluginInstallPermission.EVERYONE,
                "debug_permission": TenantPluginDebugPermission.EVERYONE,
            },
        )
        assert resp.status_code == HTTPStatus.FORBIDDEN
        with harness.session_factory() as verify_session:
            assert (
                verify_session.scalar(
                    select(TenantPluginPermission).where(TenantPluginPermission.tenant_id == harness.tenant_id)
                )
                is None
            )

    def test_auto_upgrade_change_and_exclude_persist_through_with_session(
        self,
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
    ) -> None:
        harness = _make_plugin_session_harness(sqlite_session_factory, config_overrides)

        change_resp = harness.client.post(
            "/console/api/workspaces/current/plugin/auto-upgrade/change",
            headers=harness.headers,
            json={
                "category": TenantPluginAutoUpgradeCategory.TOOL.value,
                "auto_upgrade": {
                    "strategy_setting": TenantPluginAutoUpgradeStrategySetting.LATEST,
                    "upgrade_time_of_day": 7200,
                    "upgrade_mode": TenantPluginAutoUpgradeMode.EXCLUDE,
                    "exclude_plugins": ["author/alpha"],
                    "include_plugins": [],
                },
            },
        )
        assert change_resp.status_code == HTTPStatus.OK
        assert change_resp.get_json() == {"success": True}

        exclude_resp = harness.client.post(
            "/console/api/workspaces/current/plugin/auto-upgrade/exclude",
            headers=harness.headers,
            json={
                "plugin_id": "author/beta",
                "category": TenantPluginAutoUpgradeCategory.TOOL.value,
            },
        )
        assert exclude_resp.status_code == HTTPStatus.OK
        assert exclude_resp.get_json() == {"success": True}

        with harness.session_factory() as verify_session:
            strategy = verify_session.scalar(
                select(TenantPluginAutoUpgradeStrategy).where(
                    TenantPluginAutoUpgradeStrategy.tenant_id == harness.tenant_id,
                    TenantPluginAutoUpgradeStrategy.category == TenantPluginAutoUpgradeCategory.TOOL,
                )
            )
            assert strategy is not None
            assert strategy.strategy_setting == TenantPluginAutoUpgradeStrategySetting.LATEST
            assert strategy.upgrade_time_of_day == 7200
            assert strategy.exclude_plugins == ["author/alpha", "author/beta"]


_LOCAL_PLUGIN_PACKAGE_ROUTES = (
    ("/console/api/workspaces/current/plugin/debugging-key", "PluginService.get_debugging_key"),
    ("/console/api/workspaces/current/plugin/upload/pkg", "PluginService.upload_pkg"),
    ("/console/api/workspaces/current/plugin/upload/github", "PluginService.upload_pkg_from_github"),
    ("/console/api/workspaces/current/plugin/upload/bundle", "PluginService.upload_bundle"),
    ("/console/api/workspaces/current/plugin/install/pkg", "PluginService.install_from_local_pkg"),
    ("/console/api/workspaces/current/plugin/install/github", "PluginService.install_from_github"),
    ("/console/api/workspaces/current/plugin/upgrade/github", "PluginService.upgrade_plugin_with_github"),
)


class TestLocalPluginPackagePaidPlanRoutes:
    def _request_local_plugin_route(self, harness: _PluginSessionHarness, route: str) -> TestResponse:
        if route == "/console/api/workspaces/current/plugin/debugging-key":
            return harness.client.get(route, headers=harness.headers)
        if route == "/console/api/workspaces/current/plugin/upload/pkg":
            return harness.client.post(
                route,
                headers=harness.headers,
                data={"pkg": (io.BytesIO(b"pkg-bytes"), "demo.difypkg")},
                content_type="multipart/form-data",
            )
        if route == "/console/api/workspaces/current/plugin/upload/bundle":
            return harness.client.post(
                route,
                headers=harness.headers,
                data={"bundle": (io.BytesIO(b"bundle-bytes"), "demo.difybndl")},
                content_type="multipart/form-data",
            )
        if route == "/console/api/workspaces/current/plugin/upload/github":
            return harness.client.post(
                route,
                headers=harness.headers,
                json={"repo": "acme/demo", "version": "v1.0.0", "package": "demo.difypkg"},
            )
        if route == "/console/api/workspaces/current/plugin/install/github":
            return harness.client.post(
                route,
                headers=harness.headers,
                json={
                    "plugin_unique_identifier": "acme/demo:1.0.0@checksum",
                    "repo": "acme/demo",
                    "version": "v1.0.0",
                    "package": "demo.difypkg",
                },
            )
        if route == "/console/api/workspaces/current/plugin/upgrade/github":
            return harness.client.post(
                route,
                headers=harness.headers,
                json={
                    "original_plugin_unique_identifier": "acme/demo:1.0.0@checksum",
                    "new_plugin_unique_identifier": "acme/demo:1.1.0@checksum",
                    "repo": "acme/demo",
                    "version": "v1.1.0",
                    "package": "demo.difypkg",
                },
            )
        return harness.client.post(
            route,
            headers=harness.headers,
            json={"plugin_unique_identifiers": ["acme/demo:1.0.0@checksum"]},
        )

    @pytest.mark.parametrize(("route", "service_target"), _LOCAL_PLUGIN_PACKAGE_ROUTES)
    # spec: plugin-management/cloud-sandbox-cannot-upload-or-install-local-packages
    def test_cloud_sandbox_is_blocked_before_calling_plugin_service(
        self,
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
        route: str,
        service_target: str,
    ) -> None:
        harness = _make_plugin_session_harness(sqlite_session_factory, config_overrides)

        with (
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=CloudPlan.SANDBOX,
            ) as get_workspace_plan,
            patch(f"controllers.console.workspace.plugin.{service_target}") as service_mock,
        ):
            resp = self._request_local_plugin_route(harness, route)

        assert resp.status_code == HTTPStatus.FORBIDDEN
        payload = resp.get_json()
        assert payload is not None
        assert payload["code"] == "paid_plan_required"
        get_workspace_plan.assert_called_once_with(harness.tenant_id)
        service_mock.assert_not_called()

    @pytest.mark.parametrize("plan", [CloudPlan.PROFESSIONAL, CloudPlan.TEAM])
    @pytest.mark.parametrize(("route", "service_target"), _LOCAL_PLUGIN_PACKAGE_ROUTES)
    # spec: plugin-management/cloud-paid-workspace-can-upload-and-install-local-packages
    def test_cloud_paid_plan_is_allowed_to_reach_plugin_service(
        self,
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
        plan: CloudPlan,
        route: str,
        service_target: str,
    ) -> None:
        harness = _make_plugin_session_harness(sqlite_session_factory, config_overrides)
        service_return_value: Any = "debug-key" if service_target == "PluginService.get_debugging_key" else {"ok": True}

        with (
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=plan,
            ) as get_workspace_plan,
            patch(
                f"controllers.console.workspace.plugin.{service_target}",
                return_value=service_return_value,
            ) as service_mock,
        ):
            resp = self._request_local_plugin_route(harness, route)

        assert resp.status_code == HTTPStatus.OK
        if service_target == "PluginService.get_debugging_key":
            payload = resp.get_json()
            assert payload is not None
            assert payload["key"] == "debug-key"
        else:
            assert resp.get_json() == {"ok": True}
        get_workspace_plan.assert_called_once_with(harness.tenant_id)
        service_mock.assert_called_once()

    @pytest.mark.parametrize(("route", "service_target"), _LOCAL_PLUGIN_PACKAGE_ROUTES)
    # spec: plugin-management/cloud-billing-outage-fails-closed-for-local-packages
    def test_cloud_billing_outage_fails_closed_before_calling_plugin_service(
        self,
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
        route: str,
        service_target: str,
    ) -> None:
        harness = _make_plugin_session_harness(sqlite_session_factory, config_overrides)

        with (
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                side_effect=BillingUpstreamUnavailableError("billing unavailable"),
            ),
            patch(f"controllers.console.workspace.plugin.{service_target}") as service_mock,
        ):
            resp = self._request_local_plugin_route(harness, route)

        assert resp.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        service_mock.assert_not_called()

    @pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
    @pytest.mark.parametrize(("route", "service_target"), _LOCAL_PLUGIN_PACKAGE_ROUTES)
    # spec: plugin-management/community-and-enterprise-skip-billing-for-local-packages
    def test_non_cloud_editions_skip_billing_lookup(
        self,
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
        edition: DeploymentEdition,
        route: str,
        service_target: str,
    ) -> None:
        harness = _make_plugin_session_harness(sqlite_session_factory, config_overrides)
        config_overrides(DEPLOYMENT_EDITION=edition)
        service_return_value: Any = "debug-key" if service_target == "PluginService.get_debugging_key" else {"ok": True}

        with (
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                side_effect=AssertionError("billing must not be queried outside cloud"),
            ),
            patch(
                f"controllers.console.workspace.plugin.{service_target}",
                return_value=service_return_value,
            ) as service_mock,
        ):
            resp = self._request_local_plugin_route(harness, route)

        assert resp.status_code == HTTPStatus.OK
        if service_target == "PluginService.get_debugging_key":
            payload = resp.get_json()
            assert payload is not None
            assert payload["key"] == "debug-key"
        else:
            assert resp.get_json() == {"ok": True}
        service_mock.assert_called_once()
