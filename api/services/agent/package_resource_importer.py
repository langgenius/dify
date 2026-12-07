"""Restore packaged Agent assets before persisting their owning application."""

from __future__ import annotations

import hashlib
import mimetypes
import os
from collections.abc import Callable
from typing import Protocol
from uuid import uuid4

from configs import dify_config
from libs.datetime_utils import naive_utc_now
from models.agent_config_entities import AgentSoulConfig
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.dsl_entities import AgentPackage, make_portable_agent_soul
from services.agent.errors import (
    InvalidComposerConfigError,
    InvalidRosterAgentPackageError,
    PlaintextSecretNotAllowedError,
    RosterAgentPackageResourceUnavailableError,
)
from services.agent.package_resource_store import (
    AgentPackageResourceStore,
    PackageImportedToolFile,
    PackageImportedUploadFile,
)
from services.agent.roster_package_entities import AgentPackageResources, PackageIcon, PreparedPackageArchive
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.agent.skill_package_service import SkillPackageError, SkillPackageService
from services.entities.dsl_entities import DslImportWarning
from services.file_upload_policy import file_size_limit


class _Storage(Protocol):
    def save(self, filename: str, data: bytes) -> None: ...


class AgentPackageResourceImporter:
    """Validate portable resources and write blobs before registering their metadata."""

    def __init__(self, *, store: AgentPackageResourceStore, storage_backend: _Storage) -> None:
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
            raise InvalidRosterAgentPackageError("Agent package Soul is invalid") from exc

    @classmethod
    def _validate_supported_resources(cls, resources: AgentPackageResources, *, soul: AgentSoulConfig) -> None:
        skill_names = [item.name for item in soul.config_skills]
        skill_names.extend(item.name for item in resources.skills if item.scope == "workspace")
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
    ) -> tuple[AgentPackage, list[DslImportWarning]]:
        return self.materialize_resources(
            read_member=lambda path, limit: self._reader.read_member_bytes(archive, path, max_bytes=limit),
            invalid_skills=archive.invalid_skills,
            resources=resources,
            agent_package=agent_package,
            tenant_id=tenant_id,
            account_id=account_id,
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
    ) -> tuple[AgentPackage, list[DslImportWarning]]:
        """Materialize validated archive members and commit their destination file metadata together.

        Build destination references only for successfully restored files. Storage writes
        and Soul validation happen before the metadata transaction. Failure may leave
        unreferenced storage objects, but it does not commit partial file metadata.
        """
        files: list[PackageImportedToolFile | PackageImportedUploadFile] = []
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
        for skill_resource in resources.skills:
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
                    payload = read_member(skill_resource.path, dify_config.UPLOAD_SKILL_FILE_SIZE_LIMIT * 1024 * 1024)
                    normalized = self._skill_packages.validate_and_normalize(
                        content=payload, filename=skill_resource.path
                    )
            except SkillPackageError as exc:
                reason = exc.code
            except InvalidRosterAgentPackageError:
                reason = "archive_integrity_failed"
            if normalized is None:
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
                self._save_resource(payload=normalized.archive_bytes, files=files, file=tool_file)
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
            file_kind = package_ref["file_kind"]
            mime_type = package_ref["mime_type"] or "application/octet-stream"
            extension = self._extension(package_ref["name"])
            payload = read_member(file_resource.path, file_resource.size)
            if file_kind == "tool_file":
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
            self._save_resource(payload=payload, files=files, file=file)
            package_ref.update(
                {
                    "file_id": file.id,
                    "is_missing": False,
                    "size": file.size,
                    "hash": hash_value,
                    "mime_type": mime_type,
                }
            )

        soul = AgentSoulConfig.model_validate(soul_data)
        self._store.persist_resources(tenant_id=tenant_id, account_id=account_id, files=files)
        # Localized Skills must not bind to same-named Skills in the target workspace.
        return agent_package.model_copy(update={"soul": soul, "workspace_skills": []}), warnings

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
        files: list[PackageImportedToolFile | PackageImportedUploadFile] = []
        mapping: dict[str, str] = {}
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
            self._save_resource(payload=payload, files=files, file=file)
            mapping[icon.id] = file_id
        if files:
            self._store.persist_resources(tenant_id=tenant_id, account_id=account_id, files=files)
        return mapping

    def _save_resource(
        self,
        *,
        payload: bytes,
        files: list[PackageImportedToolFile | PackageImportedUploadFile],
        file: PackageImportedToolFile | PackageImportedUploadFile,
    ) -> None:
        """Register the file in the pending batch only once the storage write succeeds."""
        try:
            self._storage.save(file.storage_key, payload)
        except Exception as exc:
            raise RosterAgentPackageResourceUnavailableError() from exc
        files.append(file)

    @staticmethod
    def _extension(filename: str) -> str:
        return os.path.splitext(filename)[1].lstrip(".").lower()
