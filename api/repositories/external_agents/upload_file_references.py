"""External Agent lease references to shared upload files."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.external_agent import ExternalAgentFileLease
from repositories.file.reference_queries import candidate_batches
from services.entities.upload_file import UploadFileReferenceCandidate


def get_referenced_upload_file_ids(
    session: Session,
    *,
    tenant_id: str,
    candidates: Sequence[UploadFileReferenceCandidate],
) -> set[str]:
    """Retain this tenant's candidates until their External Agent leases release them.

    The reclaimer holds the candidate UploadFile locks in its transaction. Each
    unreleased lease retains its file, including a planned write or an expired
    lease awaiting cleanup. Propagate owner lock contention to the reclaimer.
    """
    referenced: set[str] = set()
    for batch in candidate_batches(candidates):
        referenced.update(
            session.scalars(
                select(ExternalAgentFileLease.file_id)
                .where(
                    ExternalAgentFileLease.tenant_id == tenant_id,
                    ExternalAgentFileLease.file_id.in_(tuple(candidate.id for candidate in batch)),
                    ExternalAgentFileLease.released_at.is_(None),
                )
                .with_for_update(read=True, nowait=True)
            )
        )
    return referenced
