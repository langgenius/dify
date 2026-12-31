"""Shared helpers for plugin auto-upgrade unit tests."""

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import event
from sqlalchemy.engine import Connection, Engine

from core.plugin.entities.plugin import (
    PluginCategory,
    PluginDeclaration,
    PluginEntity,
    PluginInstallationSource,
    PluginResourceRequirements,
)
from core.plugin.entities.plugin_daemon import PluginDaemonBasicResponse, PluginListResponse
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderEntity, ToolProviderIdentity
from graphon.model_runtime.entities.common_entities import I18nObject as ModelI18nObject
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.provider_entities import ConfigurateMethod, ProviderEntity
from models.account import TenantPluginAutoUpgradeCategory


def build_daemon_plugin_entity(
    plugin_id: str,
    *,
    tenant_id: str,
    category: TenantPluginAutoUpgradeCategory,
) -> PluginEntity:
    """Build a valid plugin-daemon list entry entity for the requested category."""
    tool: ToolProviderEntity | None = None
    model: ProviderEntity | None = None
    if category == TenantPluginAutoUpgradeCategory.TOOL:
        plugin_category = PluginCategory.Tool
        tool = ToolProviderEntity(
            identity=ToolProviderIdentity(
                author="test-author",
                name=plugin_id,
                description=I18nObject(en_US="Tool"),
                icon="icon.png",
                label=I18nObject(en_US="Tool"),
            )
        )
    elif category == TenantPluginAutoUpgradeCategory.MODEL:
        plugin_category = PluginCategory.Model
        model = ProviderEntity(
            provider=plugin_id,
            label=ModelI18nObject(en_US="Model"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
        )
    elif category == TenantPluginAutoUpgradeCategory.EXTENSION:
        plugin_category = PluginCategory.Extension
    else:
        raise ValueError(f"Unsupported plugin category for test fixture: {category}")

    return PluginEntity(
        id=f"entity-{plugin_id}",
        created_at=datetime(2023, 1, 1, tzinfo=UTC),
        updated_at=datetime(2023, 1, 2, tzinfo=UTC),
        tenant_id=tenant_id,
        endpoints_setups=0,
        endpoints_active=0,
        runtime_type="remote",
        source=PluginInstallationSource.Marketplace,
        meta={},
        plugin_id=plugin_id,
        plugin_unique_identifier=f"test-org/{plugin_id}:1.0.0",
        version="1.0.0",
        checksum="abc123",
        name=plugin_id,
        installation_id=f"install-{plugin_id}",
        declaration=PluginDeclaration(
            version="1.0.0",
            author="test-author",
            name=plugin_id,
            description=I18nObject(en_US=f"{plugin_id} description"),
            icon="icon.png",
            label=I18nObject(en_US=plugin_id),
            category=plugin_category,
            created_at=datetime(2024, 1, 1, tzinfo=UTC),
            resource=PluginResourceRequirements(memory=512, permission=None),
            plugins=PluginDeclaration.Plugins(),
            meta=PluginDeclaration.Meta(version="1.0.0"),
            tool=tool,
            model=model,
        ),
    )


def build_daemon_plugin_list_response(
    plugins: Sequence[PluginEntity],
) -> PluginDaemonBasicResponse[PluginListResponse]:
    """Wrap plugin entities in a typed plugin-daemon list response envelope."""
    return PluginDaemonBasicResponse[PluginListResponse](
        code=0,
        message="",
        data=PluginListResponse(list=list(plugins), total=len(plugins)),
    )


@contextmanager
def track_active_transactions(engine: Engine) -> Generator[Callable[[], int]]:
    """Track active SQLAlchemy engine transaction depth during a test block.

    Precondition: ``engine`` has no pre-existing uncommitted transactions opened inside the block.
    Postcondition: removes all registered event listeners on exit.
    """
    depth = 0

    def _on_begin(_conn: Connection) -> None:
        nonlocal depth
        depth += 1

    def _on_end(_conn: Connection) -> None:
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
