"""Detached persistence contracts for Agent package exports."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from models.agent_config_entities import AgentSoulConfig
from services.agent.dsl_entities import AgentPackageMetadata, AgentPackageWorkspaceSkill
from services.entities.dsl_entities import AppDslHeader
from services.entities.site_dsl import SiteDsl


@dataclass(frozen=True, slots=True)
class PackageFile:
    """Storage metadata for a tenant-owned file."""

    storage_key: str
    mime_type: str | None


@dataclass(frozen=True, slots=True)
class PackageUploadFile(PackageFile):
    """An uploaded file's storage metadata with its persisted extension."""

    extension: str


@dataclass(frozen=True, slots=True)
class AgentPackageFiles:
    """File metadata indexed by source IDs, omitting unavailable or foreign references."""

    tool_files: Mapping[str, PackageFile]
    upload_files: Mapping[str, PackageUploadFile]


@dataclass(frozen=True, slots=True)
class AgentPackageExportSource:
    """Loaded Agent metadata, selected Soul and files for a single export source.

    The snapshot identifies the published workspace Skills when one is available.
    Draft exports request the current draft Skill bindings instead.
    """

    tenant_id: str
    agent_id: str
    snapshot_id: str | None
    include_draft: bool
    metadata: AgentPackageMetadata
    soul: AgentSoulConfig
    files: AgentPackageFiles


@dataclass(frozen=True, slots=True)
class RosterAgentPackageSource:
    """A complete roster export source, including optional Site and all referenced icons."""

    app_data: AppDslHeader
    site: SiteDsl | None
    agent: AgentPackageExportSource


@dataclass(frozen=True, slots=True)
class RosterAgentYamlSource:
    """Selected Agent source for YAML; file payload metadata is not required."""

    app_data: AppDslHeader
    site: SiteDsl | None
    metadata: AgentPackageMetadata
    soul: AgentSoulConfig
    workspace_skills: list[AgentPackageWorkspaceSkill]


class AgentPackageSourceMissingError(Exception):
    """The requested roster Agent or App is missing or ineligible for the requested export."""


class AgentPackageVersionMissingError(Exception):
    """The selected Agent configuration version is unavailable."""


class RosterAgentPackageStore(Protocol):
    def load_package_source(
        self, *, tenant_id: str, agent_id: str, version_id: UUID | None
    ) -> RosterAgentPackageSource:
        """Load the tenant's active roster Agent and selected configuration for an archive.

        Without an explicit version, use the shared draft or active snapshot.
        Reject unavailable Agents and versions, and close the read session before
        returning detached metadata and file references. The upload-file mapping
        in ``agent.files`` includes all available tenant-owned metadata for image
        icons referenced by the App, optional Site and Agent. Missing or foreign
        icons remain absent; no storage reads occur.
        """
        ...

    def load_yaml_source(self, *, tenant_id: str, agent_id: str, version_id: UUID) -> RosterAgentYamlSource:
        """Load the tenant's visible published version without file payload metadata.

        Reject unavailable Agents and versions. Return detached source data after
        the read session closes, before plugin dependency resolution.
        """
        ...


def package_icon_ids(metadata: Sequence[Mapping[str, object]]) -> list[str]:
    """Collect nonempty uploaded image IDs from already loaded App/Agent/Site metadata."""
    return [
        icon
        for item in metadata
        if item.get("icon_type") == "image" and isinstance(icon := item.get("icon"), str) and icon
    ]
