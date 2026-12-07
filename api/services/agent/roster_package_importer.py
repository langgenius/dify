"""Materialize validated Roster Agent packages into a new Agent App."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO
from urllib.parse import urlsplit

from pydantic import ValidationError

from configs import dify_config
from core.plugin.entities.plugin import PluginDependency
from models import Account
from models.model import IconType
from services.agent.agent_app_contracts import AgentAppNameConflictError
from services.agent.dsl_entities import AgentAppDsl, AgentPackage, AgentPackageMetadata
from services.agent.errors import (
    AgentNameConflictError,
    InvalidRosterAgentPackageError,
    RosterAgentPackageImportFailedError,
    RosterAgentPackageResourceUnavailableError,
    RosterAgentPackageTooLargeError,
)
from services.agent.package_import_store import RosterAgentPackageImportStore
from services.agent.package_resource_importer import AgentPackageResourceImporter
from services.agent.package_soul import resolve_package_soul
from services.agent.roster_package_entities import AgentPackageResources, PackageIcon
from services.agent.roster_package_exporter import RosterAgentPackageExporter
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.app_import_source import download_app_import_source
from services.entities.app_entities import AppEvent
from services.entities.dsl_entities import DslImportWarning
from services.recommended_app_package_service import RecommendedAgentPackageSource

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RosterAgentPackageImportResult:
    app_id: str
    agent_id: str
    warnings: list[DslImportWarning]


class RosterAgentPackageImporter:
    """Commit uploaded file records before creating the Agent in a separate transaction."""

    def __init__(
        self,
        *,
        store: RosterAgentPackageImportStore,
        resources: AgentPackageResourceImporter,
        allow_premium_site_settings: Callable[[str], bool],
        notify_created: Callable[[AppEvent, str, str], None],
        cache_dependencies: Callable[[str, list[PluginDependency]], None],
    ) -> None:
        """Inject persistence and post-commit effects for package imports."""
        self._store = store
        self._resources = resources
        self._allow_premium_site_settings = allow_premium_site_settings
        self._notify_created = notify_created
        self._cache_dependencies = cache_dependencies

    def import_template(
        self,
        *,
        source: RecommendedAgentPackageSource,
        exporter: RosterAgentPackageExporter,
        tenant_id: str,
        account: Account,
        name: str | None = None,
        description: str | None = None,
        icon_type: str | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
    ) -> RosterAgentPackageImportResult:
        """Import a catalog-admitted published source without an outer archive."""
        app, resources = exporter.collect(
            tenant_id=source.tenant_id, agent_id=source.agent_id, version_id=source.version_id
        )
        payloads, resource_index, icons = resources.read_local_resources(app.agent.package_ref)

        return self.import_collected(
            app_dsl=app,
            resources=resource_index,
            icons=icons,
            # Local payloads already passed per-resource and aggregate limits during collection.
            read_member=lambda path, _limit: payloads[path],
            invalid_skills={},
            tenant_id=tenant_id,
            account=account,
            name=name,
            description=description,
            icon_type=icon_type,
            icon=icon,
            icon_background=icon_background,
        )

    def import_package_url(
        self,
        *,
        url: str,
        tenant_id: str,
        account: Account,
        name: str | None = None,
        description: str | None = None,
        icon_type: str | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
    ) -> RosterAgentPackageImportResult:
        """Download a credential-free package URL within the configured size limit, then import it."""
        try:
            parsed = urlsplit(url)
            credential_free = not parsed.username and not parsed.password
        except ValueError:
            credential_free = False
        if not credential_free:
            raise InvalidRosterAgentPackageError("Package URL must be an HTTP(S) URL without credentials")
        with download_app_import_source(url, max_bytes=dify_config.AGENT_PACKAGE_MAX_BYTES) as source:
            return self.import_package(
                source=source,
                tenant_id=tenant_id,
                account=account,
                name=name,
                description=description,
                icon_type=icon_type,
                icon=icon,
                icon_background=icon_background,
            )

    def import_package(
        self,
        *,
        source: BinaryIO,
        tenant_id: str,
        account: Account,
        name: str | None = None,
        description: str | None = None,
        icon_type: str | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
    ) -> RosterAgentPackageImportResult:
        """Validate a single Agent archive before materializing target-workspace resources."""
        with RosterAgentPackageReader().read(source) as package:
            if len(package.apps) != 1:
                raise InvalidRosterAgentPackageError("Import requires exactly one Agent App")
            return self.import_collected(
                app_dsl=next(iter(package.apps.values())),
                resources=package.manifest,
                icons=package.manifest.icons,
                read_member=lambda path, limit: RosterAgentPackageReader().read_member_bytes(
                    package, path, max_bytes=limit
                ),
                invalid_skills=package.invalid_skills,
                tenant_id=tenant_id,
                account=account,
                name=name,
                description=description,
                icon_type=icon_type,
                icon=icon,
                icon_background=icon_background,
            )

    def import_collected(
        self,
        *,
        app_dsl: AgentAppDsl,
        resources: AgentPackageResources,
        icons: list[PackageIcon],
        read_member: Callable[[str, int], bytes],
        invalid_skills: dict[str, str],
        tenant_id: str,
        account: Account,
        name: str | None = None,
        description: str | None = None,
        icon_type: str | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
    ) -> RosterAgentPackageImportResult:
        """Import validated resources, commit the new App and Agent, then run best-effort notifications.

        Resource records retain their independent commit if Agent creation fails.
        No notification runs before the App transaction commits.
        """
        if icon_type is not None:
            try:
                IconType(icon_type)
            except ValueError as exc:
                raise InvalidRosterAgentPackageError("Invalid icon type") from exc
        if not self._store.is_valid_image_icon(tenant_id=tenant_id, icon_type=icon_type, icon=icon):
            raise InvalidRosterAgentPackageError("Image icon must belong to the current workspace")
        agent_package = app_dsl.package
        self._resources.validate(resources=resources, agent_package=agent_package)
        overrides = {
            key: value for key, value in {"name": name, "description": description}.items() if value is not None
        }
        try:
            agent_package.metadata = AgentPackageMetadata.model_validate(
                {**agent_package.metadata.model_dump(), **overrides}
            )
        except ValidationError as exc:
            raise InvalidRosterAgentPackageError("Invalid Agent metadata overrides") from exc

        try:
            # Resolve billing before uploading package members or opening the write transaction.
            allow_premium_site_settings = app_dsl.site is None or self._allow_premium_site_settings(tenant_id)
            materialized_icons = self._resources.materialize_icon_resources(
                read_member=read_member, icons=icons, tenant_id=tenant_id, account_id=account.id
            )
            if agent_package.metadata.icon_type == "image" and agent_package.metadata.icon in materialized_icons:
                agent_package.metadata.icon = materialized_icons[agent_package.metadata.icon]
            app_metadata = AgentPackageMetadata(
                name=agent_package.metadata.name,
                icon_type=app_dsl.app.get("icon_type"),
                icon=app_dsl.app.get("icon"),
                icon_background=app_dsl.app.get("icon_background"),
            )
            if app_metadata.icon_type == "image" and app_metadata.icon in materialized_icons:
                app_metadata.icon = materialized_icons[app_metadata.icon]
            site_data = app_dsl.site.model_copy(deep=True) if app_dsl.site is not None else None
            if site_data is not None and site_data.icon_type == "image":
                site_icon = site_data.icon
                if site_icon is not None and site_icon in materialized_icons:
                    site_data = site_data.model_copy(update={"icon": materialized_icons[site_icon]})
            for field_name, value in {
                "icon_type": icon_type,
                "icon": icon,
                "icon_background": icon_background,
            }.items():
                if value is not None:
                    setattr(agent_package.metadata, field_name, value)
                    setattr(app_metadata, field_name, value)
            materialized, skill_warnings = self._resources.materialize_resources(
                read_member=read_member,
                invalid_skills=invalid_skills,
                resources=resources,
                agent_package=agent_package,
                tenant_id=tenant_id,
                account_id=account.id,
            )
            facts = self._store.load_package_soul_facts(tenant_id=tenant_id, soul=materialized.soul)
            resolved_soul, warnings = resolve_package_soul(
                package=AgentPackage(metadata=agent_package.metadata, soul=materialized.soul),
                package_path="agent",
                facts=facts,
            )
            warnings = [*skill_warnings, *warnings]
            app_id, agent_id = self._store.persist_import(
                tenant_id=tenant_id,
                account_id=account.id,
                interface_language=account.interface_language,
                metadata=agent_package.metadata,
                app_metadata=app_metadata,
                site_data=site_data,
                allow_premium_site_settings=allow_premium_site_settings,
                soul=resolved_soul,
            )
        except Exception as exc:
            if isinstance(exc, AgentAppNameConflictError):
                raise AgentNameConflictError() from exc
            if isinstance(
                exc,
                (
                    AgentNameConflictError,
                    InvalidRosterAgentPackageError,
                    RosterAgentPackageTooLargeError,
                    RosterAgentPackageResourceUnavailableError,
                ),
            ):
                raise
            raise RosterAgentPackageImportFailedError() from exc

        try:
            self._notify_created(AppEvent(app_id, tenant_id, "agent"), account.id, agent_id)
        except Exception:
            logger.warning(
                "Imported Agent App post-commit initialization failed: tenant_id=%s app_id=%s",
                tenant_id,
                app_id,
                exc_info=True,
            )
        if app_dsl.dependencies:
            try:
                self._cache_dependencies(app_id, app_dsl.dependencies)
            except Exception:
                logger.warning(
                    "Imported Agent App dependency check could not be cached: tenant_id=%s app_id=%s",
                    tenant_id,
                    app_id,
                    exc_info=True,
                )
        return RosterAgentPackageImportResult(app_id=app_id, agent_id=agent_id, warnings=warnings)


__all__ = ["RosterAgentPackageImportResult", "RosterAgentPackageImporter"]
