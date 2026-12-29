"""Data contract and integrity validation for portable Roster Agent archives."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, BinaryIO, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from constants import IMAGE_EXTENSIONS
from services.agent.dsl_entities import AgentAppDsl, AgentPackage
from services.agent.package_soul import SavedAgent

ROSTER_AGENT_PACKAGE_FORMAT: Final[Literal["dify.roster-agent"]] = "dify.roster-agent"
ROSTER_AGENT_PACKAGE_FORMAT_VERSION: Final[Literal[1]] = 1
ROSTER_AGENT_PACKAGE_MAX_SIGNATURE_BYTES = 64 * 1024

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class PackageSkillScope(StrEnum):
    """Whose skill a packaged skill is, and the folder its skills sit in when an Agent is edited as a folder."""

    folder: str

    AGENT_CONFIG = ("agent_config", "skills")
    WORKSPACE = ("workspace", "workspace_skills")

    def __new__(cls, value: str, folder: str) -> PackageSkillScope:
        member = str.__new__(cls, value)
        member._value_ = value
        member.folder = folder
        return member


@dataclass(frozen=True)
class RosterAgentPackageMember:
    size: int
    sha256: str


class _RosterAgentPackageResource(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=0)
    sha256: str

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        if _SHA256_PATTERN.fullmatch(value) is None:
            raise ValueError("sha256 must be a lowercase hexadecimal SHA-256 digest")
        return value


class RosterAgentPackageApp(_RosterAgentPackageResource):
    @field_validator("path")
    @classmethod
    def validate_app_path(cls, value: str) -> str:
        if "/" in value or "\\" in value or not value.endswith((".yaml", ".yml")):
            raise ValueError("app path must be a root-level YAML member")
        if value.casefold() == "manifest.yaml":
            raise ValueError("app path must not use the package manifest name")
        return value


class RosterAgentPackageSkill(_RosterAgentPackageResource):
    id: str = Field(pattern=r"^s_[0-9]{6}$")
    scope: PackageSkillScope
    name: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_skill_path(self) -> Self:
        if self.path != f"{self.id}.zip":
            raise ValueError("skill path must be the resource id with a .zip extension")
        return self


class RosterAgentPackageFile(_RosterAgentPackageResource):
    id: str = Field(pattern=r"^f_[0-9]{6}$")

    @model_validator(mode="after")
    def validate_file_metadata(self) -> Self:
        if self.path == self.id or not self.path.startswith(f"{self.id}."):
            raise ValueError("file path must start with the resource id and include an extension")
        if "/" in self.path or "\\" in self.path:
            raise ValueError("file path must be a root-level archive member")
        return self


class PackageIcon(_RosterAgentPackageResource):
    id: str = Field(pattern=r"^i_[0-9]{6}$")

    @model_validator(mode="after")
    def validate_icon_path(self) -> Self:
        if self.path not in {f"{self.id}.{extension}" for extension in IMAGE_EXTENSIONS}:
            raise ValueError("icon path must use its resource id and an image extension")
        return self


class AgentPackageResources(BaseModel):
    """Resources belonging to one portable Agent, independent of its container."""

    model_config = ConfigDict(extra="ignore")

    skills: list[RosterAgentPackageSkill] = Field(default_factory=list)
    files: list[RosterAgentPackageFile] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_resource_index(self) -> Self:
        ids = [item.id for item in self.skills] + [item.id for item in self.files]
        if len(ids) != len(set(ids)):
            raise ValueError("resource ids must be unique")
        paths = [item.path.casefold() for item in [*self.skills, *self.files]]
        if len(paths) != len(set(paths)):
            raise ValueError("resource paths must be unique")
        skill_names = [item.name for item in self.skills]
        if len(skill_names) != len(set(skill_names)):
            raise ValueError("skill names must be unique after workspace Skills are localized")

        return self

    def validate_packages(self, packages: Iterable[AgentPackage]) -> None:
        """Resolve Agent references against this resource index."""
        skill_by_id = {item.id: item for item in self.skills}
        file_by_id = {item.id: item for item in self.files}
        workspace_names = {item.name for item in self.skills if item.scope == PackageSkillScope.WORKSPACE}
        referenced_skill_ids: set[str] = set()
        referenced_file_ids: set[str] = set()
        referenced_workspace_names: set[str] = set()
        for package in packages:
            if package.soul.schema_version != 1:
                raise ValueError("unsupported Agent Soul schema version")
            resource_ids = [item.file_id for item in package.soul.config_skills if not item.is_missing] + [
                item.file_id for item in package.soul.config_files if not item.is_missing
            ]
            if len(resource_ids) != len(set(resource_ids)):
                raise ValueError("Agent config resources must have unique references")
            for skill_ref in package.soul.config_skills:
                if skill_ref.is_missing:
                    continue
                skill_resource = skill_by_id.get(skill_ref.file_id)
                if skill_resource is None or skill_resource.scope != PackageSkillScope.AGENT_CONFIG:
                    raise ValueError("config skill reference must resolve to an agent_config skill")
                if skill_resource.name != skill_ref.name:
                    raise ValueError("config skill name must match its resource metadata")
                referenced_skill_ids.add(skill_resource.id)
            app_workspace_names = [item.name for item in package.workspace_skills]
            if len(app_workspace_names) != len(set(app_workspace_names)):
                raise ValueError("workspace skill names must be unique in the Agent DSL")
            if set(app_workspace_names) - workspace_names:
                raise ValueError("workspace skill references must match the package resource index")
            referenced_workspace_names.update(app_workspace_names)
            for file_ref in package.soul.config_files:
                if file_ref.is_missing:
                    continue
                if file_ref.file_id not in file_by_id:
                    raise ValueError("config file reference must resolve to a package file")
                referenced_file_ids.add(file_ref.file_id)
        if {item.id for item in self.skills if item.scope == PackageSkillScope.AGENT_CONFIG} - referenced_skill_ids:
            raise ValueError("agent_config skill resources must be referenced by the Agent Soul")
        if workspace_names != referenced_workspace_names:
            raise ValueError("workspace skill references must match the package resource index")
        if set(file_by_id) - referenced_file_ids:
            raise ValueError("file resources must be referenced by the Agent Soul")


class RosterAgentPackageManifest(AgentPackageResources):
    """Package metadata and resource index stored in ``manifest.yaml``."""

    format: Literal["dify.roster-agent"]
    format_version: Literal[1]
    icons: list[PackageIcon] = Field(default_factory=list)
    apps: list[RosterAgentPackageApp] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_app_paths(self) -> Self:
        paths = [item.path.casefold() for item in [*self.apps, *self.skills, *self.files, *self.icons]]
        if len(paths) != len(set(paths)):
            raise ValueError("resource paths must be unique")
        return self

    def validate_apps(self, apps: Mapping[str, AgentAppDsl]) -> None:
        if set(apps) != {item.path for item in self.apps}:
            raise ValueError("app members must match the package app index")
        self.validate_packages(app.package for app in apps.values())
        icon_metadata = [item for app in apps.values() for item in (app.app, app.package.metadata.model_dump())]
        icon_metadata.extend(app.site.model_dump() for app in apps.values() if app.site is not None)
        validate_icon_references(self.icons, icon_metadata)


@dataclass(kw_only=True)
class PreparedPackageArchive:
    """Own one validated archive and its member index until import finishes."""

    archive: BinaryIO
    members: dict[str, RosterAgentPackageMember]
    invalid_skills: dict[str, str] = field(default_factory=dict)

    def close(self) -> None:
        self.archive.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


@dataclass(kw_only=True)
class PreparedRosterAgentPackage(PreparedPackageArchive):
    manifest: RosterAgentPackageManifest
    apps: dict[str, AgentAppDsl]


@dataclass
class RosterAgentPackageExport:
    """Export artifact owning its archive until its consumer closes it.

    ``kept_token`` is the ``kept_values_token`` of the draft in an App package exported for editing, and ``saved`` the
    state of a standalone Agent exported for editing.
    """

    archive: BinaryIO
    filename: str
    size: int
    kept_token: str | None = None
    saved: SavedAgent | None = None

    def close(self) -> None:
        self.archive.close()

    def __enter__(self) -> RosterAgentPackageExport:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


def validate_icon_references(icons: list[PackageIcon], metadata: list[dict[str, Any]]) -> None:
    references: set[str] = set()
    for item in metadata:
        if item.get("icon_type") == "image":
            reference = item.get("icon")
            if reference is not None and not isinstance(reference, str):
                raise ValueError("Image icon references must be strings")
            if reference:
                references.add(reference)
    ids = {item.id for item in icons}
    if len(ids) != len(icons):
        raise ValueError("Packaged icons must have unique ids")
    if ids - references or any(ref.startswith("i_") and ref not in ids for ref in references):
        raise ValueError("Packaged icons must match image references")


__all__ = [
    "ROSTER_AGENT_PACKAGE_FORMAT",
    "ROSTER_AGENT_PACKAGE_FORMAT_VERSION",
    "ROSTER_AGENT_PACKAGE_MAX_SIGNATURE_BYTES",
    "AgentPackageResources",
    "PackageIcon",
    "PackageSkillScope",
    "PreparedPackageArchive",
    "PreparedRosterAgentPackage",
    "RosterAgentPackageApp",
    "RosterAgentPackageExport",
    "RosterAgentPackageFile",
    "RosterAgentPackageManifest",
    "RosterAgentPackageMember",
    "RosterAgentPackageSkill",
    "validate_icon_references",
]
