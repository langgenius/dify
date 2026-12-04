"""Read delegation target facts using the owner's publication transaction."""

from sqlalchemy.orm import Session

from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from services.agent_call_publication import (
    CallAgentCheckSource,
    CallAgentPublicationError,
    PublicationCheckResult,
    PublicationCheckStatus,
    evaluate_call_agent_references,
)


def check_call_agents(
    session: Session, *, tenant_id: str, sources: tuple[CallAgentCheckSource, ...]
) -> PublicationCheckResult:
    """Read local target facts for the authorized tenant without committing the caller's session."""
    return evaluate_call_agent_references(
        sources,
        read_targets=lambda targets: SQLAlchemyAgentCallTargetStore.read_targets_in_session(
            session, tenant_id=tenant_id, targets=targets
        ),
    )


def require_valid_call_agents(session: Session, *, tenant_id: str, sources: tuple[CallAgentCheckSource, ...]) -> None:
    """Stop publication on confirmed invalid dependencies or incomplete authoritative reads."""
    report = check_call_agents(session, tenant_id=tenant_id, sources=sources)
    if report.status != PublicationCheckStatus.VALID:
        raise CallAgentPublicationError(report)
