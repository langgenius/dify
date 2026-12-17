"""Framework-neutral list options shared by Studio, the Agents roster and installed app lists."""

from typing import Literal

AppListSortBy = Literal["last_modified", "recently_created", "earliest_created"]

AppListMode = Literal["completion", "chat", "advanced-chat", "workflow", "agent-chat", "agent", "channel", "all"]
"""The app list's mode filter: one app mode, or ``all`` for every app but Agents, which the roster lists."""


def app_list_mode_includes(list_mode: AppListMode, app_mode: str) -> bool:
    """Whether the app list filtered by ``list_mode`` shows an app of ``app_mode``."""
    return app_mode != "agent" if list_mode == "all" else app_mode == list_mode
