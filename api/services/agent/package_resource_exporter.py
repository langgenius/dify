"""Collect and stream Agent assets for roster and workflow package exports."""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
from collections.abc import Generator, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from configs import dify_config
from constants import IMAGE_EXTENSIONS
from extensions.ext_storage import storage
from models.agent_config_entities import AgentSoulConfig
from services.agent.dsl_entities import (
    AgentPackage,
    AgentPackageWorkspaceSkill,
    make_portable_agent_package_from_metadata,
)
from services.agent.errors import RosterAgentPackageExportFailedError, RosterAgentPackageTooLargeError
from services.agent.package_export_store import AgentPackageExportSource, AgentPackageFiles, PackageUploadFile
from services.agent.roster_package_entities import (
    AgentPackageResources,
    PackageIcon,
    RosterAgentPackageFile,
    RosterAgentPackageSkill,
)
from services.agent.skill_package_service import SkillPackageError, SkillPackageService
from services.skill_management_service import SkillManagementService


class _Storage(Protocol):
    def load_stream(self, filename: str) -> Generator[bytes]: ...


@dataclass(frozen=True)
class _SkillSource:
    path: str
    storage_key: str
    id: str
    scope: Literal["agent_config", "workspace"]
    name: str


@dataclass(frozen=True)
class _FileSource:
    path: str
    storage_key: str
    id: str


class AgentPackageResourceExporter:
    """Remap detached resource metadata, resolve workspace Skills, then stream the archive."""

    def __init__(self, *, storage_backend: _Storage = storage) -> None:
        self._storage = storage_backend
        self.sources: dict[str, tuple[list[_SkillSource], list[_FileSource]]] = {}
        self.icon_sources: dict[str, tuple[str, str]] = {}
        self.packages: dict[str, AgentPackage] = {}
        self._workspace_sources: dict[str, tuple[str, str, str | None, bool]] = {}

    def collect_package(
        self,
        *,
        source: AgentPackageExportSource,
        package_ref: str,
    ) -> AgentPackage:
        """Remap a loaded export source into a portable package and collect its payload references.

        The caller supplies tenant-scoped detached metadata. No database or
        storage reads occur here. Required missing payloads raise export errors.
        """
        soul, skills, files = self._collect_payloads(
            soul=source.soul,
            metadata=source.files,
            skill_offset=sum(len(skills) for skills, _ in self.sources.values()),
            file_offset=sum(len(files) for _, files in self.sources.values()),
        )
        self.sources[package_ref] = skills, files
        package = make_portable_agent_package_from_metadata(source.metadata, soul, include_assets=True)
        metadata = package.metadata.model_dump()
        self.collect_icon(metadata=metadata, upload_files=source.files.upload_files)
        package.metadata.icon = metadata["icon"]
        self.packages[package_ref] = package
        self._workspace_sources[package_ref] = (
            source.tenant_id,
            source.agent_id,
            source.snapshot_id,
            source.include_draft,
        )
        return package

    def collect_icon(self, *, metadata: dict[str, Any], upload_files: Mapping[str, PackageUploadFile]) -> None:
        """Rewrite uploaded image IDs from loaded metadata and deduplicate archive icons.

        Non-image metadata remains unchanged. An unavailable or unsupported
        image raises an export error before any archive bytes are written.
        """
        if metadata.get("icon_type") != "image" or not metadata.get("icon"):
            return
        file_id = metadata["icon"]
        if file_id not in self.icon_sources:
            upload = upload_files.get(file_id)
            if upload is None:
                raise RosterAgentPackageExportFailedError("App icon payload is unavailable")
            extension = upload.extension.lower()
            if extension not in IMAGE_EXTENSIONS:
                raise RosterAgentPackageExportFailedError("App icon must be an image")
            resource_id = f"i_{len(self.icon_sources) + 1:06d}"
            self.icon_sources[file_id] = f"{resource_id}.{extension}", upload.storage_key
        metadata["icon"] = self.icon_sources[file_id][0].split(".")[0]

    def write_icons(self, archive: zipfile.ZipFile, *, total_size: int) -> tuple[list[PackageIcon], int]:
        if len(archive.infolist()) + len(self.icon_sources) + 2 > dify_config.AGENT_PACKAGE_MAX_ENTRIES:
            raise RosterAgentPackageTooLargeError("Agent package has too many members")
        icons = []
        for path, key in self.icon_sources.values():
            size, digest = self._write_storage_member(
                archive,
                path=path,
                storage_key=key,
                max_bytes=min(
                    dify_config.AGENT_PACKAGE_MAX_BYTES - total_size,
                    dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT * 1024 * 1024,
                ),
            )
            total_size += size
            icons.append(PackageIcon(id=path.split(".")[0], path=path, size=size, sha256=digest))
        return icons, total_size

    def collect_workspace_skills(self) -> None:
        """Resolve legacy Skill metadata after the caller closes its database read session."""
        # TODO: Inject the workspace Skill archive reader when SkillManagementService is migrated.
        for ref, (tenant_id, agent_id, snapshot_id, include_draft) in self._workspace_sources.items():
            package = self.packages[ref]
            archives = SkillManagementService().list_runtime_agent_skill_archives(
                tenant_id=tenant_id,
                agent_id=agent_id,
                config_snapshot_id=snapshot_id,
                include_draft=include_draft,
            )
            skill_sources = self.sources[ref][0]
            skill_index = sum(len(skills) for skills, _ in self.sources.values())
            names = {item.name for item in package.soul.config_skills if not item.is_missing}
            for archive in sorted(archives, key=lambda item: item.priority):
                if archive.name in names:
                    continue
                names.add(archive.name)
                skill_index += 1
                resource_id = f"s_{skill_index:06d}"
                skill_sources.append(
                    _SkillSource(
                        path=f"{resource_id}.zip",
                        storage_key=archive.storage_key,
                        id=resource_id,
                        scope="workspace",
                        name=archive.name,
                    )
                )
                package.workspace_skills.append(
                    AgentPackageWorkspaceSkill(
                        name=archive.name,
                        display_name=archive.display_name,
                        description=archive.description,
                        priority=archive.priority,
                    )
                )
        self._workspace_sources.clear()

    def read_local_resources(
        self, package_ref: str
    ) -> tuple[dict[str, bytes], AgentPackageResources, list[PackageIcon]]:
        """Read bounded local assets without building an outer archive."""
        skill_sources, file_sources = self.sources[package_ref]
        if len(skill_sources) + len(file_sources) + len(self.icon_sources) + 2 > dify_config.AGENT_PACKAGE_MAX_ENTRIES:
            raise RosterAgentPackageTooLargeError("Agent template has too many resources")
        payloads: dict[str, bytes] = {}
        total_size = 0

        def read(path: str, storage_key: str, limit: int) -> tuple[int, str]:
            nonlocal total_size
            content = bytearray()
            try:
                for chunk in self._storage.load_stream(storage_key):
                    if len(content) + len(chunk) > min(limit, dify_config.AGENT_PACKAGE_MAX_BYTES - total_size):
                        raise RosterAgentPackageTooLargeError("Agent template resources exceed the size limit")
                    content.extend(chunk)
            except RosterAgentPackageTooLargeError:
                raise
            except Exception as exc:
                raise RosterAgentPackageExportFailedError(f"Unable to read template resource {path!r}") from exc
            payload = bytes(content)
            payloads[path] = payload
            total_size += len(payload)
            return len(payload), hashlib.sha256(payload).hexdigest()

        skills: list[RosterAgentPackageSkill] = []
        files: list[RosterAgentPackageFile] = []
        nested_uncompressed_size = 0
        skill_packages = SkillPackageService()
        for item in skill_sources:
            size, digest = read(item.path, item.storage_key, dify_config.UPLOAD_SKILL_FILE_SIZE_LIMIT * 1024 * 1024)
            try:
                inspection = skill_packages.inspect(content=payloads[item.path], filename=item.path)
            except SkillPackageError as exc:
                raise RosterAgentPackageExportFailedError(
                    f"Agent template contains unusable Skill {item.name!r}"
                ) from exc
            if inspection.name != item.name:
                raise RosterAgentPackageExportFailedError(f"Agent template Skill {item.name!r} has a name mismatch")
            nested_uncompressed_size += inspection.uncompressed_size
            if nested_uncompressed_size > dify_config.AGENT_PACKAGE_MAX_BYTES:
                raise RosterAgentPackageTooLargeError("Agent template nested Skill contents exceed the size limit")
            skills.append(
                RosterAgentPackageSkill(
                    id=item.id,
                    scope=item.scope,
                    name=item.name,
                    path=item.path,
                    size=size,
                    sha256=digest,
                )
            )
        for file_source in file_sources:
            size, digest = read(file_source.path, file_source.storage_key, dify_config.AGENT_PACKAGE_MAX_BYTES)
            files.append(
                RosterAgentPackageFile(
                    id=file_source.id,
                    path=file_source.path,
                    size=size,
                    sha256=digest,
                )
            )
        icons = []
        for path, key in self.icon_sources.values():
            size, digest = read(path, key, dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT * 1024 * 1024)
            icons.append(PackageIcon(id=path.split(".")[0], path=path, size=size, sha256=digest))
        resources = AgentPackageResources(skills=skills, files=files)
        resources.validate_packages([self.packages[package_ref]])
        return payloads, resources, icons

    def write_resources(self, archive: zipfile.ZipFile) -> tuple[dict[str, AgentPackageResources], int]:
        entry_count = sum(len(skills) + len(files) for skills, files in self.sources.values()) + 2
        if entry_count > dify_config.AGENT_PACKAGE_MAX_ENTRIES:
            raise RosterAgentPackageTooLargeError("Agent package has too many members")
        total_size = 0
        nested_uncompressed_size = 0
        skill_packages = SkillPackageService()
        resources: dict[str, AgentPackageResources] = {}
        for ref, (skill_sources, file_sources) in self.sources.items():
            skills: list[RosterAgentPackageSkill] = []
            files: list[RosterAgentPackageFile] = []
            sources: list[_SkillSource | _FileSource] = [*skill_sources, *file_sources]
            for source in sources:
                remaining_bytes = dify_config.AGENT_PACKAGE_MAX_BYTES - total_size
                if isinstance(source, _SkillSource):
                    remaining_bytes = min(remaining_bytes, dify_config.UPLOAD_SKILL_FILE_SIZE_LIMIT * 1024 * 1024)
                member_size, member_digest = self._write_storage_member(
                    archive, path=source.path, storage_key=source.storage_key, max_bytes=remaining_bytes
                )
                total_size += member_size
                if isinstance(source, _SkillSource):
                    # Inspect only the embedded Skill; our writer already owns
                    # the outer container, resource sizes, and digests.
                    try:
                        inspection = skill_packages.inspect(content=archive.read(source.path), filename=source.path)
                    except SkillPackageError as exc:
                        raise RosterAgentPackageExportFailedError(
                            f"Roster Agent package contains unusable Skill {source.name!r}"
                        ) from exc
                    if inspection.name != source.name:
                        raise RosterAgentPackageExportFailedError(
                            f"Roster Agent package contains unusable Skill {source.name!r}: name mismatch"
                        )
                    nested_uncompressed_size += inspection.uncompressed_size
                    if nested_uncompressed_size > dify_config.AGENT_PACKAGE_MAX_BYTES:
                        raise RosterAgentPackageTooLargeError(
                            "Roster Agent package nested Skill contents exceed the size limit"
                        )

                    skills.append(
                        RosterAgentPackageSkill(
                            id=source.id,
                            scope=source.scope,
                            name=source.name,
                            path=source.path,
                            size=member_size,
                            sha256=member_digest,
                        )
                    )
                else:
                    files.append(
                        RosterAgentPackageFile(
                            id=source.id,
                            path=source.path,
                            size=member_size,
                            sha256=member_digest,
                        )
                    )
            resources[ref] = AgentPackageResources(skills=skills, files=files)
        return resources, total_size

    def _collect_payloads(
        self,
        *,
        soul: AgentSoulConfig,
        metadata: AgentPackageFiles,
        skill_offset: int = 0,
        file_offset: int = 0,
    ) -> tuple[AgentSoulConfig, list[_SkillSource], list[_FileSource]]:
        """Build a new Soul with package-local asset IDs and ordered payload references."""
        resource_data = soul.model_dump(mode="json")
        skill_sources: list[_SkillSource] = []
        file_sources: list[_FileSource] = []

        for skill_ref, portable_skill_ref in zip(soul.config_skills, resource_data["config_skills"], strict=False):
            if skill_ref.is_missing:
                continue
            resource_id = f"s_{skill_offset + len(skill_sources) + 1:06d}"
            tool_file = metadata.tool_files.get(skill_ref.file_id)
            if tool_file is None:
                raise RosterAgentPackageExportFailedError(f"Config skill {skill_ref.name!r} payload is unavailable")
            path = f"{resource_id}.zip"
            portable_skill_ref["file_id"] = resource_id
            portable_skill_ref["is_missing"] = False
            skill_sources.append(
                _SkillSource(
                    path=path,
                    storage_key=tool_file.storage_key,
                    id=resource_id,
                    scope="agent_config",
                    name=skill_ref.name,
                )
            )

        for file_ref, portable_file_ref in zip(soul.config_files, resource_data["config_files"], strict=False):
            if file_ref.is_missing:
                continue
            resource_id = f"f_{file_offset + len(file_sources) + 1:06d}"
            extension = self._safe_extension(file_ref.name)
            path = f"{resource_id}{extension}"
            files = metadata.tool_files if file_ref.file_kind == "tool_file" else metadata.upload_files
            stored_file = files.get(file_ref.file_id)
            if stored_file is None:
                raise RosterAgentPackageExportFailedError(f"Config file {file_ref.name!r} payload is unavailable")
            mime_type = file_ref.mime_type or stored_file.mime_type
            portable_file_ref["file_id"] = resource_id
            portable_file_ref["is_missing"] = False
            portable_file_ref["mime_type"] = mime_type or "application/octet-stream"
            file_sources.append(
                _FileSource(
                    path=path,
                    storage_key=stored_file.storage_key,
                    id=resource_id,
                )
            )

        return AgentSoulConfig.model_validate(resource_data), skill_sources, file_sources

    def _write_storage_member(
        self,
        archive: zipfile.ZipFile,
        *,
        path: str,
        storage_key: str,
        max_bytes: int,
    ) -> tuple[int, str]:
        digest = hashlib.sha256()
        size = 0
        try:
            with archive.open(path, "w", force_zip64=True) as target:
                for chunk in self._storage.load_stream(storage_key):
                    if not isinstance(chunk, bytes):
                        raise TypeError("storage stream returned a non-bytes chunk")
                    if size + len(chunk) > max_bytes:
                        raise RosterAgentPackageTooLargeError("Roster Agent package payload exceeds the size limit")
                    size += len(chunk)
                    digest.update(chunk)
                    target.write(chunk)
        except RosterAgentPackageTooLargeError:
            raise
        except Exception as exc:
            raise RosterAgentPackageExportFailedError(f"Unable to read package resource {path!r}") from exc
        return size, digest.hexdigest()

    @staticmethod
    def _safe_extension(filename: str) -> str:
        extension = os.path.splitext(filename)[1].lower()
        if not extension or not re.fullmatch(r"\.[a-z0-9]{1,16}", extension):
            return ".bin"
        return extension
