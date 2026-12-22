"""Export and import portable Roster Agent YAML definitions and archives."""

from __future__ import annotations

import hashlib
import logging
import re
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO, cast
from urllib.parse import urlsplit
from uuid import UUID

import yaml
from pydantic import ValidationError

from configs import dify_config
from core.plugin.entities.plugin import PluginDependency
from domain.app_quota import AppQuotaAllowance
from enums import IconType
from services.agent.agent_app_contracts import AgentAppNameConflictError
from services.agent.dependency_service import extract_agent_soul_dependencies
from services.agent.dsl_entities import (
    AgentAppDsl,
    AgentPackage,
    AgentPackageMetadata,
    make_agent_app_dsl,
    make_agent_yaml_dsl,
)
from services.agent.errors import (
    AgentNameConflictError,
    AgentNotFoundError,
    AgentVersionNotFoundError,
    InvalidRosterAgentPackageError,
    RosterAgentPackageImportFailedError,
    RosterAgentPackageResourceUnavailableError,
    RosterAgentPackageTooLargeError,
)
from services.agent.package_resource import (
    AgentPackageResourceExporter,
    AgentPackageResourceImporter,
    PackageStorageReader,
)
from services.agent.package_soul import resolve_package_soul, workspace_skill_import_warnings
from services.agent.package_store import (
    AgentAppYamlImportResult,
    AgentAppYamlImportStore,
    AgentPackageSourceMissingError,
    AgentPackageVersionMissingError,
    RosterAgentPackageImportStore,
    RosterAgentPackageSource,
    RosterAgentPackageStore,
)
from services.agent.roster_package_entities import (
    ROSTER_AGENT_PACKAGE_FORMAT,
    ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
    AgentPackageResources,
    PackageIcon,
    RosterAgentPackageApp,
    RosterAgentPackageExport,
    RosterAgentPackageManifest,
)
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.agent.workspace_skills import WorkspaceSkillReader
from services.app.initial_access import InitialAccessNotSavedError
from services.app_import_source import download_app_import_source
from services.entities.app_entities import AppEvent
from services.entities.dsl_entities import DslImportWarning, serialize_app_dsl
from services.entities.site_dsl import SiteDsl
from services.errors.app import AppQuotaCheckError
from services.errors.base import NoPermissionError
from services.plugin.dependencies_analysis import DependenciesAnalysisService
from services.recommended_app_package_service import RecommendedAgentPackageSource

logger = logging.getLogger(__name__)


class RosterAgentPackageExporter:
    """Build portable Agent exports from detached, tenant-scoped source records."""

    def __init__(
        self,
        *,
        store: RosterAgentPackageStore,
        workspace_skills: WorkspaceSkillReader,
        storage_backend: PackageStorageReader,
        dependency_provider: Callable[[str, list[str]], list[PluginDependency]] | None = None,
    ) -> None:
        """Inject the source of export data and external dependency discovery."""
        self._store = store
        self._workspace_skills = workspace_skills
        self._storage = storage_backend
        self._dependency_provider = dependency_provider or DependenciesAnalysisService.generate_dependencies

    def export(
        self, *, tenant_id: str, agent_id: str, version_id: UUID | None, app_id: str | None = None
    ) -> RosterAgentPackageExport:
        app, resources = self.collect(tenant_id=tenant_id, agent_id=agent_id, version_id=version_id, app_id=app_id)
        return self._build_archive(app=app, resources=resources)

    def export_for_download(
        self, *, tenant_id: str, app_id: str, agent_id: str, version_id: UUID | None
    ) -> RosterAgentPackageExport:
        """Download the admitted App's bound Agent even when disabled, but never when archived."""
        app, resources = self._collect(
            tenant_id,
            lambda: self._store.load_download_source(
                tenant_id=tenant_id, app_id=app_id, agent_id=agent_id, version_id=version_id
            ),
        )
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

        app = make_agent_yaml_dsl(
            source.app_data,
            site=source.site,
            metadata=source.metadata,
            soul=source.soul,
            workspace_skills=source.workspace_skills,
        )
        dependency_ids = extract_agent_soul_dependencies(app.package.soul)
        dependencies = self._dependency_provider(tenant_id, dependency_ids)
        return serialize_app_dsl(app.to_yaml_data(), dependencies)

    def collect(
        self, *, tenant_id: str, agent_id: str, version_id: UUID | None, app_id: str | None = None
    ) -> tuple[AgentAppDsl, AgentPackageResourceExporter]:
        """Collect a detached source and prepare package-local resource references.

        An absent version selects the shared draft, with an active snapshot
        fallback. All storage and plugin operations run after the store's read.
        """
        return self._collect(
            tenant_id,
            lambda: self._store.load_package_source(
                tenant_id=tenant_id, app_id=app_id, agent_id=agent_id, version_id=version_id
            ),
        )

    def _collect(
        self, tenant_id: str, load_source: Callable[[], RosterAgentPackageSource]
    ) -> tuple[AgentAppDsl, AgentPackageResourceExporter]:
        try:
            source = load_source()
        except AgentPackageSourceMissingError as exc:
            raise AgentNotFoundError() from exc
        except AgentPackageVersionMissingError as exc:
            raise AgentVersionNotFoundError() from exc

        resources = AgentPackageResourceExporter(storage_backend=self._storage)
        package_ref = "agent_1"
        package = resources.collect_package(source=source.agent, package_ref=package_ref)
        app = make_agent_app_dsl(
            source.app_data, package_ref=package_ref, packages={package_ref: package}, dependencies=[]
        )
        upload_files = source.agent.files.upload_files
        resources.collect_icon(metadata=app.app, upload_files=upload_files)
        if source.site is not None:
            site_data = source.site.model_dump(mode="json")
            resources.collect_icon(metadata=site_data, upload_files=upload_files)
            app.site = SiteDsl.model_validate(site_data)
        dependency_ids = extract_agent_soul_dependencies(package.soul)

        resources.collect_workspace_skills(self._workspace_skills)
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
        check_quota: Callable[[str], AppQuotaAllowance],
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
        self._check_quota = check_quota
        self._cache_dependencies = cache_dependencies

    def import_template(
        self,
        *,
        source: RecommendedAgentPackageSource,
        exporter: RosterAgentPackageExporter,
        tenant_id: str,
        account_id: str,
        interface_language: str | None,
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
            account_id=account_id,
            interface_language=interface_language,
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
        account_id: str,
        interface_language: str | None,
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
                account_id=account_id,
                interface_language=interface_language,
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
        account_id: str,
        interface_language: str | None,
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
                account_id=account_id,
                interface_language=interface_language,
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
        account_id: str,
        interface_language: str | None,
        name: str | None = None,
        description: str | None = None,
        icon_type: str | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
    ) -> RosterAgentPackageImportResult:
        """Import validated resources, commit the new App and Agent, then run best-effort notifications.

        The caller supplies the admitted workspace and account IDs. A missing
        interface language uses the destination Site default. Resource records
        retain their independent commit if Agent creation fails. No notification
        runs before the App transaction commits.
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
            quota = self._check_quota(tenant_id)
            allow_premium_site_settings = app_dsl.site is None or self._allow_premium_site_settings(tenant_id)
            materialized_icons = self._resources.materialize_icon_resources(
                read_member=read_member, icons=icons, tenant_id=tenant_id, account_id=account_id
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
                account_id=account_id,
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
                account_id=account_id,
                interface_language=interface_language,
                metadata=agent_package.metadata,
                app_metadata=app_metadata,
                site_data=site_data,
                allow_premium_site_settings=allow_premium_site_settings,
                soul=resolved_soul,
                quota=quota,
            )
        except Exception as exc:
            if isinstance(exc, AgentAppNameConflictError):
                raise AgentNameConflictError() from exc
            if isinstance(
                exc,
                (
                    AgentNameConflictError,
                    AppQuotaCheckError,
                    NoPermissionError,
                    InvalidRosterAgentPackageError,
                    RosterAgentPackageTooLargeError,
                    RosterAgentPackageResourceUnavailableError,
                ),
            ):
                raise
            raise RosterAgentPackageImportFailedError() from exc

        try:
            self._notify_created(AppEvent(app_id, tenant_id, "agent"), account_id, agent_id)
        except InitialAccessNotSavedError:
            logger.warning(
                "Web app access of imported Agent App could not be saved: tenant_id=%s app_id=%s",
                tenant_id,
                app_id,
                exc_info=True,
            )
            warnings.append(
                DslImportWarning(
                    code="web_app_access_not_saved",
                    path="agent",
                    message="The app is offline because its web app access could not be saved. "
                    "Set who may open it before you turn it on.",
                )
            )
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


def import_agent_app_yaml_package(
    *,
    store: AgentAppYamlImportStore,
    tenant_id: str,
    package: AgentPackage,
) -> AgentAppYamlImportResult:
    """Resolve and stage an imported YAML Agent App package through ``store``.

    Preconditions: ``store`` participates in the caller's App DSL import transaction for
    ``tenant_id`` and ``package`` has already passed schema validation.
    Postconditions: localizes ``package.soul`` against destination workspace facts, stages
    the backing Agent, initial unpublished draft, and workspace skill bindings through
    ``store`` without committing, and returns detached identifiers with ordered warnings.
    """
    facts = store.load_package_soul_facts(tenant_id=tenant_id, soul=package.soul)
    soul, warnings = resolve_package_soul(package=package, package_path="agent", facts=facts)
    agent_id, snapshot_id, missing_skills = store.stage_imported_agent_app(
        metadata=package.metadata,
        soul=soul,
        workspace_skills=package.workspace_skills,
    )
    warnings.extend(workspace_skill_import_warnings(missing_skills))
    return AgentAppYamlImportResult(agent_id=agent_id, snapshot_id=snapshot_id, warnings=warnings)


__all__ = [
    "AgentAppYamlImportResult",
    "RosterAgentPackageExporter",
    "RosterAgentPackageImportResult",
    "RosterAgentPackageImporter",
    "import_agent_app_yaml_package",
]
