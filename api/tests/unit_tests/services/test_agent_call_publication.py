"""Test batching, retryable failure and safe publication remediation."""

from dataclasses import asdict, dataclass
from uuid import uuid4

import pytest

from machinery.context import RequestContext
from models.agent_config_entities import AgentCallCandidateKind, AgentCallCandidateRef, AgentSoulConfig
from services.agent_call_publication import (
    CallAgentCheckSource,
    CallAgentFindingReason,
    PublicationCheckStatus,
    evaluate_call_agent_references,
    incomplete_publication_check,
)
from services.agent_call_publication_presentation import CallAgentFixKind, present_call_agent_check
from services.agent_call_targets.contracts import CandidateVisibility, CatalogTarget, TargetReadError, TargetState
from services.agent_calls.contracts import Target, TargetKind

_CONTEXT = RequestContext(request_id="request", trace_id=None, account_id="editor", active_workspace_id="workspace")


def _id() -> str:
    return str(uuid4())


def _configured(*targets: Target, prompt: str = "") -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "prompt": {"system_prompt": prompt},
            "call_agents": [
                AgentCallCandidateRef(agent_id=target.id, kind=AgentCallCandidateKind(target.kind.value))
                for target in targets
            ],
        }
    )


def test_publication_checks_every_saved_target_and_previous_mention_in_one_batch() -> None:
    native = Target(TargetKind.DIFY, _id())
    external = Target(TargetKind.EXTERNAL, _id())
    removed = _id()
    source = CallAgentCheckSource(
        agent_id=_id(),
        soul=_configured(native, external, prompt=f"[§agent:{removed}:Removed§] [§agent:{removed}:Again§]"),
        node_id="actual-node",
    )
    other = CallAgentCheckSource(agent_id=_id(), soul=_configured(native))

    def read_targets(targets: tuple[Target, ...]) -> tuple[CatalogTarget, ...]:
        assert targets == (native, external)
        return (CatalogTarget(native, TargetState.AVAILABLE), CatalogTarget(external, TargetState.DISABLED))

    report = evaluate_call_agent_references((source, other), read_targets=read_targets)

    assert report.status == PublicationCheckStatus.INVALID
    assert [item.reason for item in report.findings] == [
        CallAgentFindingReason.NOT_CONFIGURED,
        CallAgentFindingReason.DISABLED,
    ]
    assert report.findings[0].target_id == removed
    assert report.findings[1].target == external
    assert all(item.source.node_id == "actual-node" for item in report.findings)


@pytest.mark.parametrize("read_fails", [True, False])
def test_missing_or_failed_facts_never_claim_deletion(read_fails: bool) -> None:
    target = Target(TargetKind.DIFY, _id())
    source = CallAgentCheckSource(agent_id=_id(), soul=_configured(target))

    def read_targets(targets: tuple[Target, ...]) -> tuple[CatalogTarget, ...]:
        assert targets == (target,)
        if read_fails:
            raise TargetReadError
        return ()

    report = evaluate_call_agent_references((source,), read_targets=read_targets)

    assert report.status == PublicationCheckStatus.INCOMPLETE
    assert [item.reason for item in report.findings] == [CallAgentFindingReason.CHECK_INCOMPLETE]
    assert report.findings[0].target == target


def test_no_configuration_requires_no_target_query_and_malformed_labels_are_omitted() -> None:
    source = CallAgentCheckSource(agent_id=_id(), soul=_configured(prompt="[§agent:not-an-id:secret§]"))

    def read_targets(targets: tuple[Target, ...]) -> tuple[CatalogTarget, ...]:
        pytest.fail(f"Invalid and absent identities must not be queried: {targets}")

    assert evaluate_call_agent_references((), read_targets=read_targets).status == PublicationCheckStatus.VALID
    malformed = evaluate_call_agent_references((source,), read_targets=read_targets)
    assert malformed.status == PublicationCheckStatus.INVALID
    assert malformed.findings[0].reason == CallAgentFindingReason.NOT_CONFIGURED
    assert malformed.findings[0].target_id is None


@dataclass
class _Access:
    visible: CandidateVisibility
    editable: bool
    failures: bool = False

    def visibility(self, context: RequestContext) -> CandidateVisibility:
        assert context == _CONTEXT
        return self.visible

    def can_edit(self, context: RequestContext, target: Target) -> bool:
        assert context == _CONTEXT
        assert target.kind == TargetKind.DIFY
        if self.failures:
            raise TargetReadError
        return self.editable

    def can_connect_external(self, context: RequestContext) -> bool:
        assert context == _CONTEXT
        return False


@pytest.mark.parametrize("editable", [True, False])
def test_checklist_gives_authorized_source_remediation_without_leaking_soul(editable: bool) -> None:
    target = Target(TargetKind.DIFY, _id())
    source_id = _id()
    source = CallAgentCheckSource(
        agent_id=source_id,
        source_name="Published source",
        maintainer_id="maintainer",
        node_id="node",
        soul=_configured(target, prompt="PRIVATE_SOUL_PROMPT"),
    )
    report = evaluate_call_agent_references(
        (source,), read_targets=lambda _targets: (CatalogTarget(target, TargetState.DELETED, name="Private label"),)
    )
    access = _Access(CandidateVisibility((source_id,), ()), editable)
    result = present_call_agent_check(report, _CONTEXT, access=access, inline_edit_allowed=True)
    [finding] = result.findings
    assert finding.reason == CallAgentFindingReason.DELETED
    assert finding.reference is not None
    assert finding.reference.name is None
    assert finding.source_agent_name == "Published source"
    assert finding.can_edit is editable
    if editable:
        assert finding.fix.kind == CallAgentFixKind.AGENT_CONFIG
        assert finding.fix.agent_id == source.agent_id
    else:
        assert finding.fix.kind == CallAgentFixKind.CONTACT_MAINTAINER
        assert finding.fix.maintainer_id == "maintainer"
    assert "PRIVATE_SOUL_PROMPT" not in repr(asdict(result))


@pytest.mark.parametrize("editable", [True, False])
def test_unavailable_roster_remediation_targets_the_node_only(editable: bool) -> None:
    """The reader can repair a missing workflow source only by editing that Workflow node."""
    source = CallAgentCheckSource(
        agent_id=_id(),
        node_id="agent-A",
        node_title="Missing reference",
        soul=None,
        roster_issue=CallAgentFindingReason.DELETED,
    )
    report = evaluate_call_agent_references((source,), read_targets=lambda _: ())
    view = present_call_agent_check(
        report, _CONTEXT, access=_Access(CandidateVisibility((), ()), True), inline_edit_allowed=editable
    )
    [finding] = view.findings
    assert finding.reason == CallAgentFindingReason.DELETED
    assert finding.node_id == "agent-A"
    assert finding.source_agent_name is None
    assert finding.fix.agent_id is None
    assert finding.can_edit is editable
    if editable:
        assert finding.fix.kind == CallAgentFixKind.WORKFLOW_NODE
        assert finding.fix.node_id == "agent-A"
    else:
        assert finding.fix.kind == CallAgentFixKind.CONTACT_MAINTAINER


def test_incomplete_check_has_retry_instead_of_a_fix_location() -> None:
    report = incomplete_publication_check()
    view = present_call_agent_check(
        report, _CONTEXT, access=_Access(CandidateVisibility((), ()), True), inline_edit_allowed=True
    )
    [finding] = view.findings
    assert view.status == PublicationCheckStatus.INCOMPLETE
    assert finding.fix.kind == CallAgentFixKind.RETRY
    assert finding.can_edit is False
    assert finding.reference is None
