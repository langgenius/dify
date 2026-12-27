"""Shared admission of ordinary workspace images used as Agent icons."""

from collections.abc import Iterable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from libs.uuid_utils import filter_uuid_strings
from models.external_agent import ExternalAgentFileLease
from models.model import UploadFile


def owned_icon_file_ids(session: Session, *, tenant_id: str, file_ids: Iterable[str]) -> frozenset[str]:
    """Return only eligible image IDs from already visible Agents in the given workspace.

    Batch the read in the caller's session. Invalid IDs, temporary copies and remote
    outputs must never acquire a new download capability through an icon.
    """
    ids = filter_uuid_strings(dict.fromkeys(file_ids))
    if not ids:
        return frozenset()
    temporary_origin = (
        select(ExternalAgentFileLease.id)
        .where(
            ExternalAgentFileLease.tenant_id == tenant_id,
            ExternalAgentFileLease.file_id == UploadFile.id,
            or_(ExternalAgentFileLease.temporary_copy.is_(True), ExternalAgentFileLease.purpose == "output"),
        )
        .exists()
    )
    return frozenset(
        session.scalars(
            select(UploadFile.id).where(
                UploadFile.tenant_id == tenant_id,
                UploadFile.id.in_(ids),
                UploadFile.mime_type.like("image/%"),
                ~temporary_origin,
            )
        )
    )
