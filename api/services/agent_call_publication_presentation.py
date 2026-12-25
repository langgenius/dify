"""Project publication findings without disclosing stored configuration or unauthorized labels."""

from dataclasses import dataclass
from enum import StrEnum

from machinery.context import RequestContext
from services.agent_call_publication import CallAgentFindingReason, PublicationCheckResult, PublicationCheckStatus
from services.agent_call_targets.contracts import CandidateVisibility, ConsoleTargetAccess, TargetReadError
from services.agent_calls.contracts import Target, TargetKind


class CallAgentFixKind(StrEnum):
    WORKFLOW_NODE = "workflow_node"
    AGENT_CONFIG = "agent_config"
    CONTACT_MAINTAINER = "contact_maintainer"
    RETRY = "retry"


@dataclass(frozen=True, slots=True)
class CallAgentReferenceView:
    id: str
    kind: TargetKind | None = None
    name: str | None = None


@dataclass(frozen=True, slots=True)
class CallAgentFix:
    kind: CallAgentFixKind
    node_id: str | None = None
    agent_id: str | None = None
    maintainer_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CallAgentFindingView:
    node_id: str | None
    node_title: str | None
    source_agent_id: str | None
    source_agent_name: str | None
    source_snapshot_id: str | None
    reference: CallAgentReferenceView | None
    reason: CallAgentFindingReason
    can_edit: bool
    fix: CallAgentFix


@dataclass(frozen=True, slots=True)
class PublicationCheckView:
    status: PublicationCheckStatus
    findings: tuple[CallAgentFindingView, ...]


def present_call_agent_check(
    report: PublicationCheckResult,
    context: RequestContext,
    *,
    access: ConsoleTargetAccess,
    inline_edit_allowed: bool,
) -> PublicationCheckView:
    """Expose only scoped diagnostic identities and permission-checked fix affordances.

    Publication already has authoritative asset facts. A permission lookup
    failure suppresses labels and edit actions without changing those facts.
    """
    if not report.findings:
        return PublicationCheckView(report.status, ())
    try:
        visibility = access.visibility(context)
    except TargetReadError:
        visibility = CandidateVisibility((), ())
    edits: dict[Target, bool] = {}
    findings: list[CallAgentFindingView] = []
    for issue in report.findings:
        source = issue.source
        owner = Target(TargetKind.DIFY, source.agent_id) if source.agent_id else None
        source_visible = owner is not None and visibility.contains(owner)
        can_edit = False
        if issue.reason == CallAgentFindingReason.CHECK_INCOMPLETE:
            fix = CallAgentFix(CallAgentFixKind.RETRY)
        else:
            edit_node = source.inline or source.roster_issue is not None
            if edit_node:
                can_edit = inline_edit_allowed
            elif owner is not None and source_visible:
                if owner not in edits:
                    try:
                        edits[owner] = access.can_edit(context, owner)
                    except TargetReadError:
                        edits[owner] = False
                can_edit = edits[owner]

            if can_edit and edit_node:
                fix = CallAgentFix(CallAgentFixKind.WORKFLOW_NODE, node_id=source.node_id)
            elif can_edit:
                fix = CallAgentFix(CallAgentFixKind.AGENT_CONFIG, agent_id=source.agent_id)
            else:
                fix = CallAgentFix(
                    CallAgentFixKind.CONTACT_MAINTAINER,
                    node_id=source.node_id,
                    maintainer_id=source.maintainer_id if source_visible or source.inline else None,
                )
        reference: CallAgentReferenceView | None = None
        if issue.target is not None:
            reference = CallAgentReferenceView(
                id=issue.target.id,
                kind=issue.target.kind,
                name=issue.target_name if visibility.contains(issue.target) else None,
            )
        elif issue.target_id is not None:
            reference = CallAgentReferenceView(id=issue.target_id)
        findings.append(
            CallAgentFindingView(
                node_id=source.node_id,
                node_title=source.node_title,
                source_agent_id=source.agent_id,
                source_agent_name=source.source_name if source_visible or source.inline else None,
                source_snapshot_id=source.source_version_id,
                reference=reference,
                reason=issue.reason,
                can_edit=can_edit,
                fix=fix,
            )
        )
    return PublicationCheckView(report.status, tuple(findings))
