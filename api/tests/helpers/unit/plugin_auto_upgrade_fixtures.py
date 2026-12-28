"""Shared helpers for plugin auto-upgrade unit tests."""

from collections.abc import Callable, Generator
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.engine import Engine

from models.account import TenantPluginAutoUpgradeCategory


def build_daemon_plugin_payload(
    plugin_id: str,
    *,
    tenant_id: str,
    category: TenantPluginAutoUpgradeCategory,
) -> dict[str, object]:
    """Build a valid plugin-daemon list entry payload for the requested category."""
    declaration: dict[str, object] = {
        "version": "1.0.0",
        "author": "test-author",
        "name": plugin_id,
        "description": {"en_US": f"{plugin_id} description"},
        "icon": "icon.png",
        "label": {"en_US": plugin_id},
        "created_at": "2024-01-01T00:00:00Z",
        "resource": {"memory": 512, "permission": None},
        "plugins": {},
        "meta": {"version": "1.0.0"},
    }
    if category == TenantPluginAutoUpgradeCategory.TOOL:
        declaration["tool"] = {
            "identity": {
                "author": "test-author",
                "name": plugin_id,
                "description": {"en_US": "Tool"},
                "icon": "icon.png",
                "label": {"en_US": "Tool"},
            }
        }
    elif category == TenantPluginAutoUpgradeCategory.MODEL:
        declaration["model"] = {
            "provider": plugin_id,
            "label": {"en_US": "Model"},
            "supported_model_types": ["llm"],
            "configurate_methods": ["predefined-model"],
        }
    return {
        "id": f"entity-{plugin_id}",
        "created_at": "2023-01-01T00:00:00Z",
        "updated_at": "2023-01-02T00:00:00Z",
        "tenant_id": tenant_id,
        "endpoints_setups": 0,
        "endpoints_active": 0,
        "runtime_type": "remote",
        "source": "marketplace",
        "meta": {},
        "plugin_id": plugin_id,
        "plugin_unique_identifier": f"test-org/{plugin_id}:1.0.0",
        "version": "1.0.0",
        "checksum": "abc123",
        "name": plugin_id,
        "installation_id": f"install-{plugin_id}",
        "declaration": declaration,
    }


@contextmanager
def track_active_transactions(engine: Engine) -> Generator[Callable[[], int]]:
    """Track active SQLAlchemy engine transaction depth during a test block.

    Precondition: ``engine`` has no pre-existing uncommitted transactions opened inside the block.
    Postcondition: removes all registered event listeners on exit.
    """
    depth = 0

    def _on_begin(_conn: object) -> None:
        nonlocal depth
        depth += 1

    def _on_end(_conn: object) -> None:
        nonlocal depth
        depth -= 1

    event.listen(engine, "begin", _on_begin)
    event.listen(engine, "commit", _on_end)
    event.listen(engine, "rollback", _on_end)
    try:
        yield lambda: depth
    finally:
        event.remove(engine, "begin", _on_begin)
        event.remove(engine, "commit", _on_end)
        event.remove(engine, "rollback", _on_end)
