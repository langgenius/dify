"""Detached persistence contracts for Agent package import and export."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from models.agent_config_entities import AgentSoulConfig
from services.agent.dsl_entities import AgentPackageMetadata, AgentPackageWorkspaceSkill
from services.entities.dsl_entities import AppDslHeader, DslImportWarning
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


@dataclass(frozen=True, slots=True)
class RosterAgentEditingSource:
    """The draft to edit as a folder. ``token`` names the saved state it was read from."""

    source: RosterAgentPackageSource
    token: str


@dataclass(frozen=True, slots=True)
class AgentEditingFacts:
    """What a check of an edited folder needs to know beside the draft."""

    name_taken: bool
    has_build_copy: bool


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

    def load_editing_source(self, *, tenant_id: str, app_id: str) -> RosterAgentEditingSource:
        """Read the draft, or the active version without one, of the active standalone Agent behind an App.

        The token and the source come from one read, the token first, so it is never newer than the source. Raises
        AgentPackageSourceMissingError for any other App and AgentPackageVersionMissingError without a version.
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


@dataclass(frozen=True, slots=True)
class PackageSoulFacts:
    """IDs of referenced assets and datasets found in the admitted workspace."""

    dataset_ids: frozenset[str]
    tool_file_ids: frozenset[str]
    upload_file_ids: frozenset[str]


class RosterAgentPackageImportStore(Protocol):
    """Look up local references and commit the package's App aggregate."""

    def is_valid_image_icon(self, *, tenant_id: str, icon_type: str | None, icon: str | None) -> bool:
        """Validate a proposed uploaded image against the target workspace.

        Non-image icon types need no file lookup. An image with an invalid,
        absent, or foreign file ID is rejected without any write.
        """
        ...

    def load_package_soul_facts(self, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
        """Return the target workspace's existing package references without writing."""
        ...

    def persist_import(
        self,
        *,
        tenant_id: str,
        account_id: str,
        interface_language: str | None,
        metadata: AgentPackageMetadata,
        app_metadata: AgentPackageMetadata,
        site_data: SiteDsl | None,
        allow_premium_site_settings: bool,
        soul: AgentSoulConfig,
    ) -> tuple[str, str]:
        """Commit the imported App, Agent, configuration, and required records together.

        The caller supplies validated, localized metadata and Soul, with file
        metadata already committed in the destination workspace. None for
        interface_language uses the default Site language; None for site_data
        keeps the destination's default Site settings. The store chooses an
        available Roster name and relies on the unique constraint to prevent
        concurrent duplicate names. A conflicting insert raises
        AgentAppNameConflictError. No imported App records commit on failure.
        Return (app_id, agent_id) only after a successful commit.
        """
        ...


@dataclass(frozen=True)
class PackageImportedToolFile:
    """Metadata of a package member already saved to storage under its destination key."""

    id: str
    storage_key: str
    name: str
    size: int
    mime_type: str


@dataclass(frozen=True)
class PackageImportedUploadFile:
    """Metadata of a saved package upload, with the content hash and creation time."""

    id: str
    storage_key: str
    name: str
    size: int
    mime_type: str
    extension: str
    content_hash: str
    created_at: datetime


class AgentPackageResourceStore(Protocol):
    """Register files in the destination workspace after their storage writes complete."""

    def persist_resources(
        self,
        *,
        tenant_id: str,
        account_id: str,
        files: Sequence[PackageImportedToolFile | PackageImportedUploadFile],
    ) -> None:
        """Register the complete batch of files under the supplied destination owner, as one batch.

        Preconditions: all storage keys identify newly saved files for this import.
        Postconditions: every supplied ID is available for destination package references once the batch's
        transaction commits, whether the store's own or the caller's; no partial metadata batch is committed on
        failure.
        """
        ...


@dataclass(frozen=True)
class AgentsInPlace:
    """What an in-place update gives the import of its Agents' skills and files.

    ``saved`` maps package ref to the Agent the update writes over, so unchanged skills and files are not stored
    again. ``records`` registers the new ones in the update's own transaction, so they commit with the draft.
    """

    saved: Mapping[str, AgentPackageExportSource]
    records: AgentPackageResourceStore


@dataclass(frozen=True, slots=True)
class AgentAppYamlImportResult:
    """Detached identifiers and ordered warnings from importing a YAML Agent App package."""

    agent_id: str
    snapshot_id: str
    warnings: list[DslImportWarning]


class AgentAppYamlImportStore(Protocol):
    """Transaction-participant persistence contract for legacy YAML Agent App imports."""

    def load_package_soul_facts(self, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
        """Read existing tenant-owned Soul references inside the caller's transaction.

        Preconditions: ``tenant_id`` identifies the destination workspace.
        Postconditions: returns detached ``PackageSoulFacts`` without mutating rows.
        """
        ...

    def stage_imported_agent_app(
        self,
        *,
        metadata: AgentPackageMetadata,
        soul: AgentSoulConfig,
        workspace_skills: Sequence[AgentPackageWorkspaceSkill],
    ) -> tuple[str, str, tuple[str, ...]]:
        """Stage the imported backing Agent, initial draft, and skill bindings in the caller session.

        Preconditions: ``soul`` has already been localized against destination workspace facts.
        Postconditions: flushes the backing ``AppModelConfig`` (if absent), ``Agent``,
        initial ``AgentConfigSnapshot``, unpublished ``AgentConfigDraft``, and resolved
        workspace skill bindings without committing; returns ``(agent_id, snapshot_id,
        missing_workspace_skill_names)``.
        """
        ...
