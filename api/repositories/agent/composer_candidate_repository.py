"""Persist a Composer write, draft revision, and candidate receipt together.

Write callers hold the owning Agent or Workflow/binding row lock throughout the
transaction. That lock serializes even the first write, when there is no
revision row. A replay is decided before revision checks and does not mutate
the draft or advance its revision. Its receipt describes the original operation.
"""

from collections import Counter
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.agent.publish_visibility import agent_has_workflow_callable_active_snapshot
from libs.uuid_utils import uuidv7
from models.agent import Agent, AgentConfigSnapshot, AgentKind, AgentScope, AgentStatus
from models.agent_config_entities import AgentCallCandidateKind, AgentCallCandidateRef, AgentSoulConfig
from models.composer_candidate import ComposerCandidateOperation, ComposerDraftRevision
from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead
from services.agent.composer_candidate_contracts import (
    ComposerCandidateUnavailableError,
    ComposerRevisionConflictError,
)
from services.agent.prompt_mentions import agent_mention_ids, agent_mention_tokens
from services.entities.agent_entities import ComposerCandidateReceipt

INITIAL_REVISION = "0"


def agent_composer_scope(agent_id: str) -> str:
    """Return the revision/receipt scope for a tenant-owned Agent config."""
    return f"agent:{agent_id}"


def workflow_composer_scope(binding_id: str) -> str:
    """Return the scope of one inline binding incarnation."""
    return f"workflow:{binding_id}"


def read_composer_revision(session: Session, *, tenant_id: str, scope: str) -> str:
    """Return the current revision, or the initial token for untouched scopes."""
    row = session.get(ComposerDraftRevision, (tenant_id, scope))
    return row.revision if row else INITIAL_REVISION


def is_managed_composer(session: Session, *, tenant_id: str, scope: str) -> bool:
    """Check whether a locked owner has entered revision-required candidate management."""
    row = session.get(ComposerDraftRevision, (tenant_id, scope), with_for_update=True)
    return row.managed if row else False


def check_composer_revision(
    session: Session, *, tenant_id: str, scope: str, expected: str | None, require_expected: bool = False
) -> None:
    """With the owner locked, reject mismatches and unwitnessed writes to managed scopes."""
    row = session.get(ComposerDraftRevision, (tenant_id, scope), with_for_update=True)
    current = row.revision if row else INITIAL_REVISION
    if expected is None:
        if require_expected or (row is not None and row.managed):
            raise ComposerRevisionConflictError
    elif expected != current:
        raise ComposerRevisionConflictError


def advance_composer_revision(session: Session, *, tenant_id: str, scope: str, managed: bool = False) -> str:
    """With the owner locked, advance the revision as part of a successful write."""
    row = session.get(ComposerDraftRevision, (tenant_id, scope), with_for_update=True)
    revision = str(uuidv7())
    if row is None:
        session.add(ComposerDraftRevision(tenant_id=tenant_id, scope=scope, revision=revision, managed=managed))
    else:
        row.revision = revision
        row.managed = row.managed or managed
    session.flush()
    return revision


def _receipt(operation_key: str, row: ComposerCandidateOperation) -> ComposerCandidateReceipt:
    """Project the immutable original receipt using the matching request key."""
    return ComposerCandidateReceipt(
        idempotency_key=operation_key,
        candidate_agent_id=row.candidate_agent_id,
        candidate_kind=AgentCallCandidateKind(row.candidate_kind),
        applied=row.applied,
        config_revision=row.result_revision,
    )


def load_candidate_receipt(
    session: Session,
    *,
    tenant_id: str,
    scope: str,
    account_id: str,
    operation_key: str,
    candidate_agent_id: str,
    expected_revision: str,
    candidate_kind: AgentCallCandidateKind = AgentCallCandidateKind.EXTERNAL,
) -> ComposerCandidateReceipt | None:
    """Return an exact prior receipt for the admitted caller, or reject key reuse."""
    row = session.get(
        ComposerCandidateOperation,
        (tenant_id, scope, account_id, sha256(operation_key.encode()).hexdigest()),
        with_for_update=True,
    )
    if row is None:
        return None
    if (
        row.candidate_agent_id != candidate_agent_id
        or row.candidate_kind != candidate_kind.value
        or row.expected_revision != expected_revision
    ):
        raise ComposerRevisionConflictError
    return _receipt(operation_key, row)


def record_candidate_receipt(
    session: Session,
    *,
    tenant_id: str,
    scope: str,
    account_id: str,
    operation_key: str,
    candidate_agent_id: str,
    expected_revision: str,
    applied: bool,
    revision: str,
    candidate_kind: AgentCallCandidateKind = AgentCallCandidateKind.EXTERNAL,
) -> ComposerCandidateReceipt:
    """Stage a new receipt, including no-op additions, in the owning write transaction."""
    row = ComposerCandidateOperation(
        tenant_id=tenant_id,
        scope=scope,
        account_id=account_id,
        operation_digest=sha256(operation_key.encode()).hexdigest(),
        candidate_agent_id=candidate_agent_id,
        candidate_kind=candidate_kind.value,
        expected_revision=expected_revision,
        result_revision=revision,
        applied=applied,
    )
    session.add(row)
    return _receipt(operation_key, row)


def _validated_candidate(
    session: Session,
    *,
    tenant_id: str,
    parent_agent_id: str | None,
    candidate_agent_id: str,
    candidate_kind: AgentCallCandidateKind | None,
    connected_by: str | None = None,
) -> AgentCallCandidateRef:
    """Validate a newly selected workspace asset without rebasing retained invalid references.

    Parent edit admission is supplied by the Console boundary. Existing BYOA
    workflow references are workspace assets, while the narrow Connect and add
    operation additionally requires its connecting actor. Native targets reuse
    the existing publish-visibility predicate, independent of dirty drafts.
    """
    try:
        candidate_agent_id = str(UUID(candidate_agent_id))
    except ValueError as exc:
        raise ComposerCandidateUnavailableError from exc
    agent = session.scalar(select(Agent).where(Agent.tenant_id == tenant_id, Agent.id == candidate_agent_id))
    if (
        agent is None
        or agent.id == parent_agent_id
        or agent.scope != AgentScope.ROSTER
        or agent.status != AgentStatus.ACTIVE
    ):
        raise ComposerCandidateUnavailableError
    actual_kind = (
        AgentCallCandidateKind.EXTERNAL
        if agent.agent_kind == AgentKind.EXTERNAL_A2A
        else AgentCallCandidateKind.DIFY
        if agent.agent_kind == AgentKind.DIFY_AGENT
        else None
    )
    if actual_kind is None or (candidate_kind is not None and candidate_kind != actual_kind):
        raise ComposerCandidateUnavailableError
    if actual_kind == AgentCallCandidateKind.EXTERNAL:
        head = session.scalar(
            select(ExternalAgentHead)
            .join(
                ExternalAgentConnectionRevision,
                (ExternalAgentConnectionRevision.id == ExternalAgentHead.active_connection_revision_id)
                & (ExternalAgentConnectionRevision.tenant_id == ExternalAgentHead.tenant_id)
                & (ExternalAgentConnectionRevision.agent_id == ExternalAgentHead.agent_id),
            )
            .where(
                ExternalAgentHead.tenant_id == tenant_id,
                ExternalAgentHead.agent_id == agent.id,
                ExternalAgentHead.active_connection_revision_id.is_not(None),
                ExternalAgentHead.enabled.is_(True),
                ExternalAgentHead.deleted_at.is_(None),
                ExternalAgentConnectionRevision.secret_cleared_at.is_(None),
            )
        )
        if head is None or (connected_by is not None and agent.created_by != connected_by):
            raise ComposerCandidateUnavailableError
    else:
        snapshot = session.scalar(
            select(AgentConfigSnapshot.id).where(
                AgentConfigSnapshot.tenant_id == tenant_id,
                AgentConfigSnapshot.agent_id == agent.id,
                AgentConfigSnapshot.id == agent.active_config_snapshot_id,
            )
        )
        if snapshot is None or not agent_has_workflow_callable_active_snapshot(session=session, agent=agent):
            raise ComposerCandidateUnavailableError
    return AgentCallCandidateRef(agent_id=agent.id, kind=actual_kind)


def add_call_candidate(
    session: Session,
    *,
    tenant_id: str,
    account_id: str,
    parent_agent_id: str | None,
    soul: AgentSoulConfig,
    candidate_agent_id: str,
    candidate_kind: AgentCallCandidateKind,
) -> tuple[AgentSoulConfig, bool]:
    """Validate a new typed Add and append once, preserving every other Soul field."""
    candidate = _validated_candidate(
        session,
        tenant_id=tenant_id,
        parent_agent_id=parent_agent_id,
        candidate_agent_id=candidate_agent_id,
        candidate_kind=candidate_kind,
        connected_by=account_id if candidate_kind == AgentCallCandidateKind.EXTERNAL else None,
    )
    existing = next((ref for ref in soul.call_agents if ref.agent_id == candidate_agent_id), None)
    if existing is not None:
        if existing.kind != candidate_kind:
            raise ComposerCandidateUnavailableError
        return soul, False
    return soul.model_copy(update={"call_agents": [*soul.call_agents, candidate]}), True


def merge_composer_call_agents(
    session: Session,
    *,
    tenant_id: str,
    parent_agent_id: str | None,
    current: AgentSoulConfig,
    proposed: AgentSoulConfig,
) -> tuple[AgentSoulConfig, bool]:
    """Merge explicit candidate edits and newly inserted mentions under the owner's write lock.

    Omitted fields preserve the latest delegation settings. Only increased
    occurrence counts express a new @ selection: a retained unresolved mention
    never resurrects an explicitly removed candidate. Existing invalid targets
    remain editable; additions and changed kinds require current asset validity.
    """
    refs = list(proposed.call_agents if "call_agents" in proposed.model_fields_set else current.call_agents)
    previous = {ref.agent_id: ref for ref in current.call_agents}
    by_id = {ref.agent_id: ref for ref in refs}
    validated: set[str] = set()
    added_mentions = Counter(agent_mention_ids(proposed.prompt.system_prompt)) - Counter(
        agent_mention_ids(current.prompt.system_prompt)
    )
    for identifier in added_mentions:
        if identifier not in by_id:
            ref = _validated_candidate(
                session,
                tenant_id=tenant_id,
                parent_agent_id=parent_agent_id,
                candidate_agent_id=identifier,
                candidate_kind=None,
            )
            refs.append(ref)
            by_id[identifier] = ref
            validated.add(ref.agent_id)
    for ref in refs:
        if previous.get(ref.agent_id) != ref and ref.agent_id not in validated:
            _validated_candidate(
                session,
                tenant_id=tenant_id,
                parent_agent_id=parent_agent_id,
                candidate_agent_id=ref.agent_id,
                candidate_kind=ref.kind,
            )
    allow_temporary = (
        proposed.allow_temporary_agents
        if "allow_temporary_agents" in proposed.model_fields_set
        else current.allow_temporary_agents
    )
    resolved = proposed.model_copy(update={"call_agents": refs, "allow_temporary_agents": allow_temporary})
    return resolved, delegation_config_changed(current, resolved)


def delegation_config_changed(current: AgentSoulConfig, proposed: AgentSoulConfig) -> bool:
    """Compare only fields whose mutation changes delegation or retained Agent references."""
    return (
        proposed.call_agents != current.call_agents
        or proposed.allow_temporary_agents != current.allow_temporary_agents
        or agent_mention_tokens(proposed.prompt.system_prompt) != agent_mention_tokens(current.prompt.system_prompt)
    )
