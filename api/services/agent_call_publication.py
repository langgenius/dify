"""Shared, direct-reference checks for Agent and Workflow publication."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from models.agent_config_entities import AgentSoulConfig
from services.agent.prompt_mentions import agent_mention_ids
from services.agent_call_targets.contracts import CatalogTarget, TargetReadError, TargetState
from services.agent_calls.contracts import Target, TargetKind


class PublicationCheckStatus(StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    INCOMPLETE = "incomplete"


class CallAgentFindingReason(StrEnum):
    DELETED = "deleted"
    DISABLED = "disabled"
    NOT_CONNECTED = "not_connected"
    UNPUBLISHED = "unpublished"
    FORBIDDEN = "forbidden"
    NOT_CONFIGURED = "not_configured"
    CHECK_INCOMPLETE = "check_incomplete"


@dataclass(frozen=True, slots=True, kw_only=True)
class CallAgentCheckSource:
    """One direct delegation owner and the exact Soul selected for publication."""

    agent_id: str | None
    soul: AgentSoulConfig | None
    node_id: str | None = None
    node_title: str | None = None
    source_name: str | None = None
    source_version_id: str | None = None
    maintainer_id: str | None = None
    inline: bool = False
    # The Workflow node's own roster reference failed, before any child could be checked.
    roster_issue: CallAgentFindingReason | None = None


@dataclass(frozen=True, slots=True)
class CallAgentFinding:
    source: CallAgentCheckSource
    reason: CallAgentFindingReason
    target: Target | None = None
    target_id: str | None = None
    target_name: str | None = None


@dataclass(frozen=True, slots=True)
class PublicationCheckResult:
    status: PublicationCheckStatus
    findings: tuple[CallAgentFinding, ...] = ()


class CallAgentPublicationError(Exception):
    """Publication failed a required reference check in the commit path."""

    def __init__(self, report: PublicationCheckResult) -> None:
        self.report = report
        super().__init__(report.status.value)


_ASSET_REASONS = {
    TargetState.DELETED: CallAgentFindingReason.DELETED,
    TargetState.DISABLED: CallAgentFindingReason.DISABLED,
    TargetState.NOT_CONNECTED: CallAgentFindingReason.NOT_CONNECTED,
    TargetState.UNPUBLISHED: CallAgentFindingReason.UNPUBLISHED,
    TargetState.FORBIDDEN: CallAgentFindingReason.FORBIDDEN,
}


def incomplete_publication_check(source: CallAgentCheckSource | None = None) -> PublicationCheckResult:
    """Report source-read failure without claiming that any asset is invalid."""
    return PublicationCheckResult(
        PublicationCheckStatus.INCOMPLETE,
        (
            CallAgentFinding(
                source or CallAgentCheckSource(agent_id=None, soul=None), CallAgentFindingReason.CHECK_INCOMPLETE
            ),
        ),
    )


def _saved_targets(soul: AgentSoulConfig) -> tuple[Target, ...]:
    """Project the complete typed candidate set, including targets absent from the prompt."""
    return tuple(Target(TargetKind(ref.kind.value), ref.agent_id) for ref in soul.call_agents)


def _public_id(value: str) -> str | None:
    """Exclude arbitrary text from malformed prompt tokens in externally reported findings."""
    try:
        return str(UUID(value))
    except ValueError:
        return None


def evaluate_call_agent_references(
    sources: tuple[CallAgentCheckSource, ...],
    *,
    read_targets: Callable[[tuple[Target, ...]], tuple[CatalogTarget, ...]],
) -> PublicationCheckResult:
    """Check saved candidates and retained mentions without expanding delegated configurations.

    One batch is used for all resolved sources. Missing or failed observations
    produce retryable incomplete findings, while confirmed asset facts are
    preserved. A caller may use the report for a read or reject publication.
    """
    candidates = [(source, _saved_targets(source.soul)) for source in sources if source.soul is not None]
    requested = tuple(
        dict.fromkeys(target for source, targets in candidates for target in targets if target.id != source.agent_id)
    )
    try:
        observations = {item.target: item for item in read_targets(requested)} if requested else {}
    except TargetReadError:
        observations = {}

    findings = [
        CallAgentFinding(source, source.roster_issue or CallAgentFindingReason.CHECK_INCOMPLETE)
        for source in sources
        if source.soul is None
    ]
    for source, targets in candidates:
        soul = source.soul
        assert soul is not None
        saved_ids = {target.id for target in targets}
        findings.extend(
            CallAgentFinding(source, CallAgentFindingReason.NOT_CONFIGURED, target_id=_public_id(ref_id))
            for ref_id in dict.fromkeys(agent_mention_ids(soul.prompt.system_prompt))
            if ref_id not in saved_ids
        )
        for target in targets:
            if target.id == source.agent_id:
                findings.append(CallAgentFinding(source, CallAgentFindingReason.FORBIDDEN, target=target))
            else:
                observed = observations.get(target)
                if observed is None or observed.state != TargetState.AVAILABLE:
                    reason = (
                        _ASSET_REASONS.get(observed.state, CallAgentFindingReason.CHECK_INCOMPLETE)
                        if observed is not None
                        else CallAgentFindingReason.CHECK_INCOMPLETE
                    )
                    findings.append(
                        CallAgentFinding(source, reason, target=target, target_name=observed.name if observed else None)
                    )
    if any(item.reason == CallAgentFindingReason.CHECK_INCOMPLETE for item in findings):
        return PublicationCheckResult(PublicationCheckStatus.INCOMPLETE, tuple(findings))
    if findings:
        return PublicationCheckResult(PublicationCheckStatus.INVALID, tuple(findings))
    return PublicationCheckResult(PublicationCheckStatus.VALID)
