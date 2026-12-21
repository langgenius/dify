"""Agent Knowledge Bases of a workspace: listing, creating, reading, editing, deleting, and tags.

Dify keeps a record of each knowledge base (its control space): who owns and sees it, and the
KnowledgeFS knowledge base it is bound to once provisioned. Names, descriptions and counts come
from KnowledgeFS as the technical summary.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from enums.knowledge_fs import (
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
    KnowledgeFSScoreThresholdStage,
)
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.space_access.contracts import SpaceGrant

type InitialSource = Mapping[str, object]


class KnowledgeFSSpaceTechnicalStatus(StrEnum):
    """Whether KnowledgeFS could describe the knowledge base: ``not_ready`` until it is provisioned."""

    AVAILABLE = "available"
    NOT_READY = "not_ready"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class TechnicalSummary:
    knowledge_space_id: str
    revision: int
    name: str
    slug: str
    icon: str | None
    icon_background: str | None
    description: str | None
    document_count: int
    index_state: str | None
    model_profile: Mapping[str, object] | None
    last_job_state: str | None


@dataclass(frozen=True, slots=True)
class SpaceTag:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Space:
    control_space_id: str
    created_at: datetime
    state: KnowledgeFSControlSpaceState
    visibility: KnowledgeFSControlSpaceVisibility
    owner_account_id: str
    knowledge_space_id: str | None
    resource_version: int
    permission_keys: tuple[KnowledgeFSProductPermission, ...]
    technical_status: KnowledgeFSSpaceTechnicalStatus
    technical_summary: TechnicalSummary | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SpaceListItem:
    control_space_id: str
    created_at: datetime
    state: KnowledgeFSControlSpaceState
    visibility: KnowledgeFSControlSpaceVisibility
    owner_account_id: str
    knowledge_space_id: str | None
    resource_version: int
    permission_keys: tuple[KnowledgeFSProductPermission, ...]
    technical_status: KnowledgeFSSpaceTechnicalStatus
    technical_summary: TechnicalSummary | None
    updated_at: datetime
    linked_apps: int
    tags: tuple[SpaceTag, ...]


@dataclass(frozen=True, slots=True)
class SpacePage:
    data: tuple[SpaceListItem, ...]
    page: int
    limit: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class SpaceFilter:
    """Which knowledge bases to list; ``query`` matches names, slugs and descriptions."""

    page: int
    limit: int
    creator_ids: tuple[str, ...] | None
    tag_ids: tuple[str, ...] | None
    query: str | None


class KnowledgeFSDefaultRetrievalMode(StrEnum):
    FAST = "fast"
    RESEARCH = "research"
    DEEP = "deep"


@dataclass(frozen=True, slots=True)
class ModelChoice:
    plugin_id: str
    provider: str
    model: str


@dataclass(frozen=True, slots=True)
class RetrievalProfileChoice:
    """The retrieval defaults a new knowledge base starts with; already checked to be consistent."""

    default_mode: KnowledgeFSDefaultRetrievalMode
    reasoning_model: ModelChoice
    rerank_enabled: bool
    rerank_model: ModelChoice | None
    score_threshold_enabled: bool
    score_threshold_stage: KnowledgeFSScoreThresholdStage
    score_threshold_value: float | None
    top_k: int


@dataclass(frozen=True, slots=True)
class SpaceCreation:
    """A knowledge base to create; members are given only with partial-member visibility."""

    name: str
    slug: str
    icon: str | None
    description: str | None
    visibility: KnowledgeFSControlSpaceVisibility
    member_account_ids: tuple[str, ...]
    embedding: ModelChoice | None
    retrieval: RetrievalProfileChoice | None
    idempotency_key: str | None
    initial_source: InitialSource | None
    upgrade_job_id: str | None = None


@dataclass(frozen=True, slots=True)
class SpaceProvisioning:
    """The provisioning request Dify records; KnowledgeFS creates the knowledge base later."""

    workspace_id: str
    owner_account_id: str
    operation_id: str
    idempotency_key: str
    creation: SpaceCreation


@dataclass(frozen=True, slots=True)
class SpaceCreated:
    control_space_id: str
    state: KnowledgeFSControlSpaceState
    operation_id: str
    model_setup_required: bool


@dataclass(frozen=True, slots=True)
class SpaceMetadataChange:
    """Fields KnowledgeFS keeps for the knowledge base; at least one is set."""

    name: str | None
    icon: str | None
    description: str | None


@dataclass(frozen=True, slots=True)
class SpaceUpdate:
    name: str | None
    icon: str | None
    icon_background: str | None
    description: str | None
    visibility: KnowledgeFSControlSpaceVisibility | None

    @property
    def metadata(self) -> SpaceMetadataChange | None:
        if self.name is None and self.icon is None and self.description is None:
            return None
        return SpaceMetadataChange(name=self.name, icon=self.icon, description=self.description)


class SpaceDirectory(Protocol):
    """Dify's records of knowledge bases as the account may see them, with their KnowledgeFS summaries.

    Raises ``KnowledgeFSSpaceNotFoundError`` for a knowledge base the account cannot see and
    ``KnowledgeFSAccessDeniedError`` when it can see it but may not do what was asked.
    """

    def require_product_routes(self, *, workspace_id: str) -> None: ...

    def workspace_allows(
        self, *, workspace_id: str, account_id: str, permission: KnowledgeFSProductPermission
    ) -> bool: ...

    def list_spaces(self, *, workspace_id: str, account_id: str, space_filter: SpaceFilter) -> SpacePage: ...

    def get_space(self, *, workspace_id: str, account_id: str, control_space_id: str) -> Space: ...

    def authorize(
        self, *, workspace_id: str, account_id: str, control_space_id: str, permission: KnowledgeFSProductPermission
    ) -> str | None:
        """Check the permission and return the bound KnowledgeFS knowledge base, ``None`` before provisioning."""
        ...


class SpaceRecords(Protocol):
    """Changes to Dify's records of knowledge bases."""

    def provision(self, provisioning: SpaceProvisioning) -> SpaceCreated: ...

    def request_deletion(
        self, *, workspace_id: str, control_space_id: str, operation_id: str, idempotency_key: str
    ) -> None: ...

    def update_visibility(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None: ...

    def update_icon_background(
        self, *, workspace_id: str, account_id: str, control_space_id: str, icon_background: str
    ) -> None: ...

    def advance_revision(
        self, *, workspace_id: str, control_space_id: str, knowledge_space_id: str, revision: int
    ) -> None:
        """Remember the latest KnowledgeFS revision; an older one is ignored."""
        ...


class SpaceMetadataGateway(Protocol):
    def update(self, *, grant: SpaceGrant, change: SpaceMetadataChange) -> int:
        """Apply the change at the revision the grant was issued for and return the new revision.

        Raises ``SpaceMetadataRevisionConflictError`` when the revision moved on.
        """
        ...


class SpaceTags(Protocol):
    def list_tags(self, *, workspace_id: str, account_id: str, control_space_id: str) -> tuple[SpaceTag, ...]: ...

    def replace_tags(
        self, *, workspace_id: str, account_id: str, control_space_id: str, tag_ids: tuple[str, ...]
    ) -> tuple[SpaceTag, ...]:
        """Raises ``SpaceTagsInvalidError`` when a tag is not a knowledge tag of the workspace."""
        ...


class InitialSourceImports(Protocol):
    def start(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        initial_source: InitialSource,
    ) -> None:
        """Import the first source once the knowledge base is provisioned, in the background."""
        ...


@dataclass(frozen=True)
class KnowledgeFSInitialSourceSubmission:
    """Source creation result; the first import is deliberately best-effort."""

    connection_id: str
    source_id: str
    workflow_id: str | None
    workflow_error: str | None = None
