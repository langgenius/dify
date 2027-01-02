"""Safe, detached facts about saved and callable delegation targets."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from machinery.context import RequestContext
from services.agent_calls.contracts import ParentScope, Target, TargetKind


class TargetState(StrEnum):
    AVAILABLE = "available"
    DELETED = "deleted"
    DISABLED = "disabled"
    NOT_CONNECTED = "not_connected"
    UNPUBLISHED = "unpublished"
    FORBIDDEN = "forbidden"
    UNAVAILABLE = "unavailable"
    VERSION_UNAVAILABLE = "version_unavailable"


@dataclass(frozen=True, slots=True)
class CallAgentSkill:
    id: str
    name: str
    description: str = ""
    examples: tuple[str, ...] = ()
    input_modes: tuple[str, ...] = ()
    output_modes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CallAgentInput:
    name: str
    type: str
    required: bool = False
    label: str = ""


@dataclass(frozen=True, slots=True)
class CallAgentCard:
    """Safe model-facing metadata bound to one actual release or connection revision.

    The name always comes from the workspace. External provider names are
    descriptive metadata. Capabilities belong to the release identified by version_id.
    """

    name: str
    description: str
    version_id: str
    version: str | None = None
    input_modes: tuple[str, ...] = ()
    output_modes: tuple[str, ...] = ()
    skills: tuple[CallAgentSkill, ...] = ()
    inputs: tuple[CallAgentInput, ...] = ()


@dataclass(frozen=True, slots=True)
class CatalogTarget:
    target: Target
    state: TargetState
    name: str | None = None
    version_id: str | None = None
    card: CallAgentCard | None = None


@dataclass(frozen=True, slots=True)
class CatalogPage:
    items: tuple[CatalogTarget, ...]
    has_more: bool


@dataclass(frozen=True, slots=True)
class CandidateVisibility:
    """Visible IDs per kind. None denotes an explicitly workspace-wide grant."""

    dify_ids: tuple[str, ...] | None
    external_ids: tuple[str, ...] | None

    def contains(self, target: Target) -> bool:
        """Apply the authorized cohort for this exact target kind."""
        if target.kind == TargetKind.TEMPORARY:
            return False
        allowed = self.dify_ids if target.kind == TargetKind.DIFY else self.external_ids
        return allowed is None or target.id in allowed


class TargetReadError(Exception):
    """A catalog read could not produce authoritative facts."""


class TargetAccessUnavailableError(TargetReadError):
    """The permission source could not resolve a target cohort."""


class TargetNotAvailableError(Exception):
    """The requested Card is inaccessible or no longer usable."""


class TargetStore(Protocol):
    def list_candidates(
        self,
        *,
        tenant_id: str,
        parent_agent_id: str | None,
        dify_ids: tuple[str, ...] | None,
        external_ids: tuple[str, ...] | None,
        kind: TargetKind | None,
        keyword: str,
        page: int,
        limit: int,
    ) -> CatalogPage: ...

    def get_targets(
        self,
        *,
        tenant_id: str,
        targets: tuple[Target, ...],
        with_card: bool = False,
        pinned_version: str | None = None,
    ) -> tuple[CatalogTarget, ...]: ...


class ConsoleTargetAccess(Protocol):
    def visibility(self, context: RequestContext) -> CandidateVisibility: ...
    def can_edit(self, context: RequestContext, target: Target) -> bool: ...
    def can_connect_external(self, context: RequestContext) -> bool: ...


class RuntimeTargetAccess(Protocol):
    """Authorize the current execution principal for this exact workspace target."""

    def can_use(self, scope: ParentScope, target: Target) -> bool: ...
