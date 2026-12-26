from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session

from core.db.session_factory import session_factory as db_session_factory
from core.tools.entities.api_entities import ToolProviderApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderType
from services.tools import tools_manage_service
from services.tools.tools_manage_service import ToolCommonService


def _provider(name: str, plugin_id: str | None = None) -> ToolProviderApiEntity:
    return ToolProviderApiEntity(
        id=f"{name}-id",
        author="author",
        name=name,
        description=I18nObject(en_US=name),
        icon=f"{name}.svg",
        label=I18nObject(en_US=name),
        type=ToolProviderType.BUILT_IN,
        plugin_id=plugin_id,
    )


def test_list_tool_providers_adds_icons_for_the_requested_type(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(CONSOLE_API_URL="https://app.dify.ai")
    prefix = "https://app.dify.ai/console/api/workspaces/current"
    google, weather, slack = _provider("google"), _provider("weather", "langgenius/weather"), _provider("slack")
    providers: dict[tuple[str, str, str | None], list[ToolProviderApiEntity]] = {
        ("user-1", "tenant-1", None): [weather, google],
        ("user-1", "tenant-1", "builtin"): [slack],
        ("u", "t", None): [],
    }
    captured_session_factories: list[Callable[[], Session]] = []

    def list_providers_from_api(
        user_id: str,
        tenant_id: str,
        typ: str | None,
        *,
        session_factory: Callable[[], Session],
    ) -> list[ToolProviderApiEntity]:
        captured_session_factories.append(session_factory)
        return providers[user_id, tenant_id, typ]

    monkeypatch.setattr(
        tools_manage_service.ToolManager,
        "list_providers_from_api",
        list_providers_from_api,
    )

    every_type = ToolCommonService.list_tool_providers("user-1", "tenant-1")
    builtin = ToolCommonService.list_tool_providers("user-1", "tenant-1", typ="builtin")

    expected_session_factory = db_session_factory.get_session_maker()
    assert every_type == [weather.to_dict(), google.to_dict()]
    assert [(provider["name"], provider["icon"]) for provider in every_type] == [
        ("weather", f"{prefix}/plugin/icon?tenant_id=tenant-1&filename=weather.svg"),
        ("google", f"{prefix}/tool-provider/builtin/google/icon"),
    ]
    assert builtin == [slack.to_dict()]
    assert [provider["icon"] for provider in builtin] == [f"{prefix}/tool-provider/builtin/slack/icon"]
    assert ToolCommonService.list_tool_providers("u", "t") == []
    assert captured_session_factories == [
        expected_session_factory,
        expected_session_factory,
        expected_session_factory,
    ]
