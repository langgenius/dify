"""Export scoped Roster Agent definitions, allowing quota-disabled sources only for explicit downloads."""

from __future__ import annotations

import hashlib
import re
import tempfile
import zipfile
from collections.abc import Callable
from functools import partial
from typing import BinaryIO, cast
from uuid import UUID

import yaml
from sqlalchemy.orm import Session

from configs import dify_config
from core.db.session_factory import session_factory
from core.plugin.entities.plugin import PluginDependency
from extensions.ext_storage import storage
from models.agent import Agent
from models.agent_config_entities import AgentSoulConfig
from models.model import App
from repositories.agent.agent_app_queries import find_roster_package_source
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_roster_queries import find_roster_package_draft
from repositories.agent.agent_version_queries import find_visible_agent_snapshot
from services.agent.dependency_service import extract_agent_soul_dependencies
from services.agent.dsl_entities import (
    AgentAppDsl,
    make_agent_app_dsl,
)
from services.agent.errors import (
    AgentNotFoundError,
    AgentVersionNotFoundError,
    RosterAgentPackageTooLargeError,
)
from services.agent.package_resource_exporter import AgentPackageResourceExporter, _Storage
from services.agent.roster_package_entities import (
    ROSTER_AGENT_PACKAGE_FORMAT,
    ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
    RosterAgentPackageApp,
    RosterAgentPackageExport,
    RosterAgentPackageManifest,
)
from services.app_dsl_service import AppDslService
from services.entities.site_dsl import SiteDsl
from services.plugin.dependencies_analysis import DependenciesAnalysisService


class RosterAgentPackageExporter:
    """Collect a Roster Agent through a dedicated read Session and build its archive."""

    def __init__(
        self,
        *,
        storage_backend: _Storage = storage,
        dependency_provider: Callable[[str, list[str]], list[PluginDependency]] | None = None,
    ) -> None:
        self._storage = storage_backend
        self._dependency_provider = dependency_provider or DependenciesAnalysisService.generate_dependencies

    def export(
        self, *, tenant_id: str, agent_id: str, version_id: UUID | None, app_id: str | None = None
    ) -> RosterAgentPackageExport:
        app, resources = self.collect(tenant_id=tenant_id, agent_id=agent_id, app_id=app_id, version_id=version_id)
        return self._build_archive(app=app, resources=resources)

    def export_for_download(
        self, *, tenant_id: str, app_id: str, agent_id: str, version_id: UUID | None
    ) -> RosterAgentPackageExport:
        """Export the admitted App's bound Agent, including a disabled but never an archived source."""
        app, resources = self._collect(
            tenant_id,
            version_id,
            partial(
                find_roster_package_source, tenant_id=tenant_id, agent_id=agent_id, app_id=app_id, include_disabled=True
            ),
        )
        return self._build_archive(app=app, resources=resources)

    def export_yaml(self, *, tenant_id: str, agent_id: str, version_id: UUID) -> str:
        """Reuse the standard YAML export semantics, including omitted asset references."""
        with session_factory.create_session() as session:
            _, app_model = self._require_source(
                find_roster_package_source(session, tenant_id=tenant_id, agent_id=agent_id)
            )
            return AppDslService.export_dsl(app_model=app_model, session=session, version_id=version_id)

    @staticmethod
    def _require_source(source: tuple[Agent, App] | None) -> tuple[Agent, App]:
        if source is None:
            raise AgentNotFoundError()
        return source

    def collect(
        self, *, tenant_id: str, agent_id: str, version_id: UUID | None, app_id: str | None = None
    ) -> tuple[AgentAppDsl, AgentPackageResourceExporter]:
        """Collect an active source for reuse without serializing a package."""
        return self._collect(
            tenant_id,
            version_id,
            partial(find_roster_package_source, tenant_id=tenant_id, agent_id=agent_id, app_id=app_id),
        )

    def _collect(
        self, tenant_id: str, version_id: UUID | None, load_source: Callable[[Session], tuple[Agent, App] | None]
    ) -> tuple[AgentAppDsl, AgentPackageResourceExporter]:
        resources = AgentPackageResourceExporter(storage_backend=self._storage)
        with session_factory.create_session() as session:
            agent, app_model = self._require_source(load_source(session))

            draft = None
            snapshot_id = agent.active_config_snapshot_id
            if version_id is not None:
                snapshot = find_visible_agent_snapshot(
                    session, tenant_id=tenant_id, agent=agent, version_id=str(version_id)
                )
                if snapshot is None:
                    raise AgentVersionNotFoundError()
                snapshot_id = snapshot.id
                soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
            else:
                draft = find_roster_package_draft(session, tenant_id=tenant_id, agent_id=agent.id)
                if draft is not None:
                    soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
                else:
                    active_snapshot = find_agent_snapshot(
                        session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=snapshot_id
                    )
                    if active_snapshot is None:
                        raise AgentVersionNotFoundError()
                    soul = AgentSoulConfig.model_validate(active_snapshot.config_snapshot_dict)

            package = resources.collect_package(
                session=session,
                agent=agent,
                soul=soul,
                snapshot_id=snapshot_id,
                package_ref="agent_1",
                include_draft=draft is not None,
            )
            app = make_agent_app_dsl(app_model, package_ref="agent_1", packages={"agent_1": package}, dependencies=[])
            resources.collect_icon(session=session, tenant_id=tenant_id, metadata=app.app)
            if (site := app_model.site_with_session(session=session)) is not None:
                site_data = SiteDsl.from_site(site).model_dump(mode="json")
                resources.collect_icon(session=session, tenant_id=tenant_id, metadata=site_data)
                app.site = SiteDsl.model_validate(site_data)
            dependency_ids = extract_agent_soul_dependencies(package.soul)

        resources.collect_workspace_skills()
        app.dependencies = self._dependency_provider(tenant_id, dependency_ids)
        return app, resources

    def _build_archive(
        self,
        *,
        app: AgentAppDsl,
        resources: AgentPackageResourceExporter,
    ) -> RosterAgentPackageExport:
        # Ownership is transferred to RosterAgentPackageExport.
        output = cast(
            BinaryIO,
            tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024, mode="w+b"),  # noqa: SIM115
        )
        try:
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                groups, total_size = resources.write_resources(archive)
                group = groups[app.agent.package_ref]
                icons, total_size = resources.write_icons(archive, total_size=total_size)
                app_bytes = yaml.safe_dump(
                    app.model_dump(mode="json", exclude_none=True), allow_unicode=True, sort_keys=False
                ).encode("utf-8")
                manifest = RosterAgentPackageManifest(
                    format=ROSTER_AGENT_PACKAGE_FORMAT,
                    format_version=ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
                    apps=[
                        RosterAgentPackageApp(
                            path="app.yaml", size=len(app_bytes), sha256=hashlib.sha256(app_bytes).hexdigest()
                        )
                    ],
                    icons=icons,
                    skills=group.skills,
                    files=group.files,
                )
                manifest.validate_apps({"app.yaml": app})
                manifest_bytes = yaml.safe_dump(
                    manifest.model_dump(mode="json", exclude_none=True, exclude={"icons"} if not icons else set()),
                    allow_unicode=True,
                    sort_keys=False,
                ).encode("utf-8")
                for path, document_bytes in (("app.yaml", app_bytes), ("manifest.yaml", manifest_bytes)):
                    if len(document_bytes) > dify_config.AGENT_PACKAGE_MAX_MANIFEST_BYTES:
                        raise RosterAgentPackageTooLargeError(f"Roster Agent package {path} exceeds the size limit")
                    total_size += len(document_bytes)
                    if total_size > dify_config.AGENT_PACKAGE_MAX_BYTES:
                        raise RosterAgentPackageTooLargeError("Roster Agent package exceeds the size limit")
                    archive.writestr(path, document_bytes)

            size = output.tell()
            if size > dify_config.AGENT_PACKAGE_MAX_BYTES:
                raise RosterAgentPackageTooLargeError("Roster Agent package exceeds the archive size limit")
            output.seek(0)
            return RosterAgentPackageExport(
                archive=output,
                filename=f"{self._safe_slug(app.package.metadata.name)}.ifpkg",
                size=size,
            )
        except Exception:
            output.close()
            raise

    @staticmethod
    def _safe_slug(name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        return slug[:80] or "agent"


__all__ = ["RosterAgentPackageExporter"]
