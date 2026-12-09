"""Request parts both source slices send: sources directly, and source imports while it marks a source."""

from pydantic import JsonValue

from services.knowledge_fs.remote_calls import compact_body
from services.knowledge_fs.sources.contracts import SyncPolicySetting


def source_path(source_id: str) -> tuple[tuple[str, str], ...]:
    return (("sourceId", source_id),)


def sync_policy_body(setting: SyncPolicySetting) -> dict[str, JsonValue]:
    return compact_body(
        ("customIntervalSeconds", setting.custom_interval_seconds),
        ("enabled", setting.enabled),
        ("mode", setting.mode.value),
    )
