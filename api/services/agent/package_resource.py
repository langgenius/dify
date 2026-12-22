"""Collect portable Agent resources for export and restore them on import."""

from __future__ import annotations

import hashlib
import io
import logging
import mimetypes
import os
import re
import zipfile
from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol, Self
from uuid import uuid4

from configs import dify_config
from constants import IMAGE_EXTENSIONS
from libs.datetime_utils import naive_utc_now
from models.agent_config_entities import AgentConfigFileRefConfig, AgentSoulConfig
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.config_assets_store import WorkspaceSkillSelection
from services.agent.dsl_entities import (
    AgentPackage,
    AgentPackageWorkspaceSkill,
    make_portable_agent_package_from_metadata,
    make_portable_agent_soul,
)
from services.agent.errors import (
    InvalidComposerConfigError,
    InvalidRosterAgentPackageError,
    PlaintextSecretNotAllowedError,
    RosterAgentPackageExportFailedError,
    RosterAgentPackageResourceUnavailableError,
    RosterAgentPackageTooLargeError,
)
from services.agent.package_store import (
    AgentPackageExportSource,
    AgentPackageFiles,
    AgentPackageResourceStore,
    PackageFile,
    PackageImportedToolFile,
    PackageImportedUploadFile,
    PackageUploadFile,
)
from services.agent.roster_package_entities import (
    AgentPackageResources,
    PackageIcon,
    PackageSkillScope,
    PreparedPackageArchive,
    RosterAgentPackageFile,
    RosterAgentPackageSkill,
)
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.agent.skill_package_service import SkillPackageError, SkillPackageService
from services.agent.workspace_skills import WorkspaceSkillReader
from services.entities.dsl_entities import DslImportWarning
from services.file_upload_policy import file_size_limit

logger = logging.getLogger(__name__)


class PackageStorageReader(Protocol):
    def load_stream(self, filename: str) -> Generator[bytes]: ...


_TOOL_FILE_KIND: Final = "tool_file"
_UPLOAD_FILE_KIND: Final = "upload_file"


def package_file_extension(filename: str) -> str:
    """The extension a packaged file's member path gets: the name's own when it is short and plain, else ``.bin``."""
    extension = os.path.splitext(filename)[1].lower()
    if not extension or not re.fullmatch(r"\.[a-z0-9]{1,16}", extension):
        return ".bin"
    return extension


@dataclass(frozen=True)
class _SkillSource:
    path: str
    storage_key: str
    id: str
    scope: PackageSkillScope
    name: str


@dataclass(frozen=True)
class _FileSource:
    path: str
    storage_key: str
    id: str


class AgentPackageResourceExporter:
    """Remap detached resource metadata, resolve workspace Skills, then stream the archive."""

    def __init__(self, *, storage_backend: PackageStorageReader) -> None:
        self._storage = storage_backend
        self.sources: dict[str, tuple[list[_SkillSource], list[_FileSource]]] = {}
        self.icon_sources: dict[str, tuple[str, str]] = {}
        self.packages: dict[str, AgentPackage] = {}
        self._workspace_sources: dict[str, WorkspaceSkillSelection] = {}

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
        self._workspace_sources[package_ref] = WorkspaceSkillSelection(
            tenant_id=source.tenant_id,
            agent_id=source.agent_id,
            config_snapshot_id=source.snapshot_id,
            include_draft=source.include_draft,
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

    def collect_workspace_skills(self, reader: WorkspaceSkillReader) -> None:
        """Resolve each selected version after the package read closes, preferring attached Skills by name."""
        skill_index = sum(len(skills) for skills, _ in self.sources.values())
        for ref, selection in self._workspace_sources.items():
            package = self.packages[ref]
            skills = reader.list_skills(selection)
            skill_sources = self.sources[ref][0]
            names = {item.name for item in package.soul.config_skills if not item.is_missing}
            for skill in sorted(skills, key=lambda item: item.source.priority):
                if skill.identity.name not in names:
                    names.add(skill.identity.name)
                    skill_index += 1
                    resource_id = f"s_{skill_index:06d}"
                    skill_sources.append(
                        _SkillSource(
                            path=f"{resource_id}.zip",
                            storage_key=skill.source.archive.storage_key,
                            id=resource_id,
                            scope=PackageSkillScope.WORKSPACE,
                            name=skill.identity.name,
                        )
                    )
                    package.workspace_skills.append(
                        AgentPackageWorkspaceSkill(
                            name=skill.identity.name,
                            display_name=skill.identity.display_name,
                            description=skill.identity.description,
                            priority=skill.source.priority,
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
                    scope=PackageSkillScope.AGENT_CONFIG,
                    name=skill_ref.name,
                )
            )

        for file_ref, portable_file_ref in zip(soul.config_files, resource_data["config_files"], strict=False):
            if file_ref.is_missing:
                continue
            resource_id = f"f_{file_offset + len(file_sources) + 1:06d}"
            extension = package_file_extension(file_ref.name)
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


class PackageStorageWriter(Protocol):
    def save(self, filename: str, data: bytes) -> None: ...

    def delete(self, filename: str) -> None: ...


class PackageStorageBackend(PackageStorageReader, PackageStorageWriter, Protocol): ...


class _StoredFiles:
    """The files one batch has stored and not yet handed to the resource store.

    Leaving the block with an error deletes them. After it, whoever records them decides.
    """

    def __init__(self, storage_backend: PackageStorageWriter) -> None:
        self._storage = storage_backend
        self.records: list[PackageImportedToolFile | PackageImportedUploadFile] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, failure: type[BaseException] | None, *_: object) -> None:
        if failure is None:
            return
        for file in self.records:
            try:
                self._storage.delete(file.storage_key)
            except Exception:
                logger.exception("A failed import left an orphaned package file, key=%s", file.storage_key)

    def add(self, file: PackageImportedToolFile | PackageImportedUploadFile, payload: bytes) -> None:
        """Store one file. A failed write may leave part of it, so the file counts as stored from here on."""
        self.records.append(file)
        try:
            self._storage.save(file.storage_key, payload)
        except Exception as exc:
            raise RosterAgentPackageResourceUnavailableError() from exc


class ReusableAssets:
    """One Agent's saved skills and files during an in-place update, so unchanged ones are not stored again.

    Every Agent an in-place update writes gets one; a new Agent has nothing saved. Its presence also means the
    update keeps shared skills as links instead of private copies. A skill is the same when the files inside its
    zip are the same, since zipping it again changes the bytes; a file is the same when its bytes are.
    """

    def __init__(self, source: AgentPackageExportSource | None, storage_backend: PackageStorageReader) -> None:
        soul = source.soul if source is not None else AgentSoulConfig()
        tool_files = source.files.tool_files if source is not None else {}
        upload_files = source.files.upload_files if source is not None else {}
        stored: dict[str, Mapping[str, PackageFile | PackageUploadFile]] = {
            _TOOL_FILE_KIND: tool_files,
            _UPLOAD_FILE_KIND: upload_files,
        }
        self._skills = {
            ref.name: (ref, tool_files[ref.file_id].storage_key)
            for ref in soul.config_skills
            if ref.file_id in tool_files
        }
        self._files: dict[tuple[str, str], tuple[AgentConfigFileRefConfig, str]] = {
            (ref.name, ref.file_kind): (ref, stored[ref.file_kind][ref.file_id].storage_key)
            for ref in soul.config_files
            if ref.file_id in stored.get(ref.file_kind, {})
        }
        self._storage = storage_backend

    def _read(self, storage_key: str) -> bytes:
        return b"".join(self._storage.load_stream(storage_key))

    @staticmethod
    def _tree(archive: bytes) -> dict[str, bytes]:
        with zipfile.ZipFile(io.BytesIO(archive)) as opened:
            return {name: opened.read(name) for name in opened.namelist()}

    def skill(self, name: str, archive: bytes) -> dict[str, Any] | None:
        """The saved skill entry named ``name`` when ``archive`` holds the same files, else None."""
        saved = self._skills.get(name)
        if saved is None or self._tree(self._read(saved[1])) != self._tree(archive):
            return None
        return saved[0].model_dump(mode="json")

    def file(self, name: str, kind: str, payload: bytes) -> dict[str, Any] | None:
        """The saved file entry for ``name`` and ``kind`` when it holds exactly ``payload``, else None."""
        saved = self._files.get((name, kind))
        if saved is None or self._read(saved[1]) != payload:
            return None
        return saved[0].model_dump(mode="json")


class AgentPackageResourceImporter:
    """Validate portable resources and write blobs before registering their metadata."""

    def __init__(self, *, store: AgentPackageResourceStore, storage_backend: PackageStorageWriter) -> None:
        """Retain the resource ports without starting storage or database I/O."""
        self._reader = RosterAgentPackageReader()
        self._skill_packages = SkillPackageService()
        self._storage = storage_backend
        self._store = store

    def validate(self, *, resources: AgentPackageResources, agent_package: AgentPackage) -> None:
        agent_package.soul = make_portable_agent_soul(agent_package.soul)
        self._validate_supported_resources(resources, soul=agent_package.soul)
        try:
            ComposerConfigValidator.validate_importable_agent_soul(agent_package.soul)
        except (InvalidComposerConfigError, PlaintextSecretNotAllowedError) as exc:
            raise InvalidRosterAgentPackageError(f"Agent package Soul is invalid: {exc.description}") from exc

    @classmethod
    def _validate_supported_resources(cls, resources: AgentPackageResources, *, soul: AgentSoulConfig) -> None:
        skill_names = [item.name for item in soul.config_skills]
        skill_names.extend(item.name for item in resources.skills if item.scope == PackageSkillScope.WORKSPACE)
        if len(skill_names) != len(set(skill_names)):
            raise InvalidRosterAgentPackageError("Roster Agent package contains duplicate effective Skill names")
        file_names = [item.name for item in soul.config_files]
        if len(file_names) != len(set(file_names)):
            raise InvalidRosterAgentPackageError("Roster Agent package contains duplicate config file names")
        file_refs = {item.file_id: item for item in soul.config_files if not item.is_missing}
        for resource in resources.files:
            filename = file_refs[resource.id].name
            extension = cls._extension(filename)
            limit = file_size_limit(extension=extension)
            if resource.size > limit:
                raise InvalidRosterAgentPackageError(
                    f"Roster Agent package file {filename!r} exceeds its file size limit"
                )
            if extension and extension in dify_config.UPLOAD_FILE_EXTENSION_BLACKLIST:
                raise InvalidRosterAgentPackageError(
                    f"Roster Agent package file extension '.{extension}' is not allowed"
                )

    def materialize(
        self,
        *,
        archive: PreparedPackageArchive,
        resources: AgentPackageResources,
        agent_package: AgentPackage,
        tenant_id: str,
        account_id: str,
        reuse: ReusableAssets | None,
    ) -> tuple[AgentPackage, list[DslImportWarning]]:
        return self.materialize_resources(
            read_member=lambda path, limit: self._reader.read_member_bytes(archive, path, max_bytes=limit),
            invalid_skills=archive.invalid_skills,
            resources=resources,
            agent_package=agent_package,
            tenant_id=tenant_id,
            account_id=account_id,
            reuse=reuse,
        )

    def materialize_resources(
        self,
        *,
        read_member: Callable[[str, int], bytes],
        invalid_skills: dict[str, str],
        resources: AgentPackageResources,
        agent_package: AgentPackage,
        tenant_id: str,
        account_id: str,
        reuse: ReusableAssets | None,
    ) -> tuple[AgentPackage, list[DslImportWarning]]:
        """Materialize validated archive members and commit their destination file metadata together.

        ``reuse`` is None for a new Agent from a plain import. For an in-place update it holds the Agent's saved
        skills and files: unchanged ones keep their entries, shared skills stay links, and an unreadable skill
        fails the update instead of becoming a missing skill.
        Build destination references only for successfully restored files. Storage writes
        and Soul validation happen before the metadata transaction. A failure before it deletes
        what was stored; from there on the resource store owns the files.
        """
        warnings: list[DslImportWarning] = []
        soul_data = agent_package.soul.model_dump(mode="json")
        skill_refs_by_package_id = {
            item["file_id"]: item for item in soul_data["config_skills"] if not item["is_missing"]
        }
        file_refs_by_package_id = {
            item["file_id"]: item for item in soul_data["config_files"] if not item["is_missing"]
        }

        skill_descriptions = {item.name: item.description for item in agent_package.workspace_skills}
        skill_descriptions.update({item.name: item.description for item in agent_package.soul.config_skills})
        # An in-place update keeps shared skills as links, so only the Agent's own skills are stored.
        stored_skills = [
            skill for skill in resources.skills if reuse is None or skill.scope != PackageSkillScope.WORKSPACE
        ]
        with _StoredFiles(self._storage) as files:
            for skill_resource in stored_skills:
                target_ref = skill_refs_by_package_id.get(skill_resource.id)
                if target_ref is None:
                    target_ref = {}
                    soul_data["config_skills"].append(target_ref)
                target_ref.update(
                    {
                        "name": skill_resource.name,
                        "description": skill_descriptions.get(skill_resource.name, ""),
                        "file_kind": "tool_file",
                        "file_id": "",
                        "is_missing": True,
                        "size": skill_resource.size,
                        "hash": skill_resource.sha256,
                        "mime_type": "application/zip",
                    }
                )
                reason = invalid_skills.get(skill_resource.id)
                normalized = None
                try:
                    if reason is None:
                        payload = read_member(
                            skill_resource.path, dify_config.UPLOAD_SKILL_FILE_SIZE_LIMIT * 1024 * 1024
                        )
                        normalized = self._skill_packages.validate_and_normalize(
                            content=payload, filename=skill_resource.path
                        )
                except SkillPackageError as exc:
                    reason = exc.code
                except InvalidRosterAgentPackageError:
                    reason = "archive_integrity_failed"
                if normalized is None and reuse is not None:
                    raise InvalidRosterAgentPackageError(f"Skill {skill_resource.name!r} can't be read: {reason}")
                kept = reuse.skill(skill_resource.name, normalized.archive_bytes) if reuse and normalized else None
                if kept is not None:
                    target_ref.update(kept)
                elif normalized is None:
                    warnings.append(
                        DslImportWarning(
                            code="agent_skill_missing",
                            path=f"skills.{skill_resource.id}",
                            message=f"Skill {skill_resource.name!r} is damaged and must be uploaded again.",
                            details={"name": skill_resource.name, "reason": reason, "path": skill_resource.path},
                        )
                    )
                else:
                    tool_file = PackageImportedToolFile(
                        id=str(uuid4()),
                        storage_key=f"tools/{tenant_id}/{uuid4().hex}.zip",
                        mime_type="application/zip",
                        name=f"{skill_resource.name}.zip",
                        size=len(normalized.archive_bytes),
                    )
                    files.add(tool_file, normalized.archive_bytes)
                    target_ref.update(
                        {
                            "description": normalized.manifest.description,
                            "file_id": tool_file.id,
                            "is_missing": False,
                            "size": tool_file.size,
                            "hash": normalized.manifest.hash,
                        }
                    )

            for file_resource in resources.files:
                package_ref = file_refs_by_package_id[file_resource.id]
                payload = read_member(file_resource.path, file_resource.size)
                kept = reuse.file(package_ref["name"], package_ref["file_kind"], payload) if reuse is not None else None
                package_ref.update(
                    kept
                    if kept is not None
                    else self._store_file(package_ref=package_ref, payload=payload, tenant_id=tenant_id, files=files)
                )

            soul = AgentSoulConfig.model_validate(soul_data)
        if files.records:
            self._store.persist_resources(tenant_id=tenant_id, account_id=account_id, files=files.records)
        # Localized Skills must not bind to same-named Skills in the target workspace; an in-place update keeps
        # the Agent's links.
        shared = agent_package.workspace_skills if reuse is not None else []
        return agent_package.model_copy(update={"soul": soul, "workspace_skills": shared}), warnings

    def materialize_icons(
        self, *, archive: PreparedPackageArchive, icons: list[PackageIcon], tenant_id: str, account_id: str
    ) -> dict[str, str]:
        return self.materialize_icon_resources(
            read_member=lambda path, limit: self._reader.read_member_bytes(archive, path, max_bytes=limit),
            icons=icons,
            tenant_id=tenant_id,
            account_id=account_id,
        )

    def materialize_icon_resources(
        self,
        *,
        read_member: Callable[[str, int], bytes],
        icons: list[PackageIcon],
        tenant_id: str,
        account_id: str,
    ) -> dict[str, str]:
        """Copy icon payloads and register their destination-owned metadata as one batch.

        If every storage write and the metadata commit succeeds, return the mapping
        from package references to committed upload IDs. No database session is used
        while copying the bytes.
        """
        mapping: dict[str, str] = {}
        with _StoredFiles(self._storage) as files:
            for icon in icons:
                payload = read_member(icon.path, dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT * 1024 * 1024)
                extension = self._extension(icon.path)
                file_id = str(uuid4())
                file = PackageImportedUploadFile(
                    id=file_id,
                    storage_key=f"upload_files/{tenant_id}/{file_id}.{extension}",
                    name=icon.path,
                    size=len(payload),
                    extension=extension,
                    mime_type=mimetypes.guess_type(icon.path)[0] or "application/octet-stream",
                    created_at=naive_utc_now(),
                    content_hash=hashlib.sha3_256(payload).hexdigest(),
                )
                files.add(file, payload)
                mapping[icon.id] = file_id
        if files.records:
            self._store.persist_resources(tenant_id=tenant_id, account_id=account_id, files=files.records)
        return mapping

    def _store_file(
        self,
        *,
        package_ref: Mapping[str, Any],
        payload: bytes,
        tenant_id: str,
        files: _StoredFiles,
    ) -> dict[str, Any]:
        """Save one Agent file under the destination tenant, add it to ``files`` and return its new entry fields.

        The storage write happens here; the metadata is registered with the rest of ``files`` afterwards.
        """
        file_kind = package_ref["file_kind"]
        mime_type = package_ref["mime_type"] or "application/octet-stream"
        extension = self._extension(package_ref["name"])
        if file_kind == _TOOL_FILE_KIND:
            file: PackageImportedToolFile | PackageImportedUploadFile = PackageImportedToolFile(
                id=str(uuid4()),
                storage_key=f"tools/{tenant_id}/{uuid4().hex}.{extension or 'bin'}",
                mime_type=mime_type,
                name=package_ref["name"],
                size=len(payload),
            )
            hash_value = None
        else:
            file = PackageImportedUploadFile(
                id=str(uuid4()),
                storage_key=f"upload_files/{tenant_id}/{uuid4()}.{extension or 'bin'}",
                name=package_ref["name"],
                size=len(payload),
                extension=extension,
                mime_type=mime_type,
                created_at=naive_utc_now(),
                content_hash=hashlib.sha3_256(payload).hexdigest(),
            )
            hash_value = file.content_hash
        files.add(file, payload)
        return {"file_id": file.id, "is_missing": False, "size": file.size, "hash": hash_value, "mime_type": mime_type}

    @staticmethod
    def _extension(filename: str) -> str:
        return os.path.splitext(filename)[1].lstrip(".").lower()
