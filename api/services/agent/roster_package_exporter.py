"""Export active Roster Agents as portable YAML definitions or ``.ifpkg`` archives."""

from __future__ import annotations

import hashlib
import re
import tempfile
import zipfile
from collections.abc import Callable
from typing import BinaryIO, cast
from uuid import UUID

import yaml

from configs import dify_config
from core.plugin.entities.plugin import PluginDependency
from extensions.ext_storage import storage
from services.agent.dependency_service import extract_agent_soul_dependencies
from services.agent.dsl_entities import (
    AgentAppDsl,
    make_agent_app_dsl_from_data,
    make_portable_agent_package_from_metadata,
)
from services.agent.errors import (
    AgentNotFoundError,
    AgentVersionNotFoundError,
    RosterAgentPackageTooLargeError,
)
from services.agent.package_export_store import (
    AgentPackageSourceMissingError,
    AgentPackageVersionMissingError,
    RosterAgentPackageStore,
)
from services.agent.package_resource_exporter import AgentPackageResourceExporter, _Storage
from services.agent.roster_package_entities import (
    ROSTER_AGENT_PACKAGE_FORMAT,
    ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
    RosterAgentPackageApp,
    RosterAgentPackageExport,
    RosterAgentPackageManifest,
)
from services.entities.dsl_entities import serialize_app_dsl
from services.entities.site_dsl import SiteDsl
from services.plugin.dependencies_analysis import DependenciesAnalysisService


class RosterAgentPackageExporter:
    """Build portable Agent exports from detached, tenant-scoped source records."""

    def __init__(
        self,
        *,
        store: RosterAgentPackageStore,
        storage_backend: _Storage = storage,
        dependency_provider: Callable[[str, list[str]], list[PluginDependency]] | None = None,
    ) -> None:
        """Inject the source of export data and external dependency discovery."""
        self._store = store
        self._storage = storage_backend
        self._dependency_provider = dependency_provider or DependenciesAnalysisService.generate_dependencies

    def export(self, *, tenant_id: str, agent_id: str, version_id: UUID | None) -> RosterAgentPackageExport:
        app, resources = self.collect(tenant_id=tenant_id, agent_id=agent_id, version_id=version_id)
        return self._build_archive(app=app, resources=resources)

    def export_yaml(self, *, tenant_id: str, agent_id: str, version_id: UUID) -> str:
        """Serialize the requested visible version as YAML with omitted asset references.

        The store closes its read session before plugin dependency discovery.
        Missing sources and versions retain their public error contracts.
        """
        try:
            source = self._store.load_yaml_source(tenant_id=tenant_id, agent_id=agent_id, version_id=version_id)
        except AgentPackageSourceMissingError as exc:
            raise AgentNotFoundError() from exc
        except AgentPackageVersionMissingError as exc:
            raise AgentVersionNotFoundError() from exc

        package_ref = "agent_1"
        package = make_portable_agent_package_from_metadata(source.metadata, source.soul, source.workspace_skills)
        app = make_agent_app_dsl_from_data(
            source.app_data, package_ref=package_ref, packages={package_ref: package}, dependencies=[]
        )
        app.site = source.site
        dependency_ids = extract_agent_soul_dependencies(package.soul)
        dependencies = self._dependency_provider(tenant_id, dependency_ids)
        export_data = app.model_dump(mode="json")
        if app.site is None:
            export_data.pop("site", None)
        return serialize_app_dsl(export_data, dependencies)

    def collect(
        self, *, tenant_id: str, agent_id: str, version_id: UUID | None
    ) -> tuple[AgentAppDsl, AgentPackageResourceExporter]:
        """Collect a detached source and prepare package-local resource references.

        An absent version selects the shared draft, with an active snapshot
        fallback. All storage and plugin operations run after the store's read.
        """
        try:
            source = self._store.load_package_source(tenant_id=tenant_id, agent_id=agent_id, version_id=version_id)
        except AgentPackageSourceMissingError as exc:
            raise AgentNotFoundError() from exc
        except AgentPackageVersionMissingError as exc:
            raise AgentVersionNotFoundError() from exc

        resources = AgentPackageResourceExporter(storage_backend=self._storage)
        package_ref = "agent_1"
        package = resources.collect_package(source=source.agent, package_ref=package_ref)
        app = make_agent_app_dsl_from_data(
            source.app_data, package_ref=package_ref, packages={package_ref: package}, dependencies=[]
        )
        upload_files = source.agent.files.upload_files
        resources.collect_icon(metadata=app.app, upload_files=upload_files)
        if source.site is not None:
            site_data = source.site.model_dump(mode="json")
            resources.collect_icon(metadata=site_data, upload_files=upload_files)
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
