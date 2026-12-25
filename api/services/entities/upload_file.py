"""Cross-domain upload-file identities and detached persistence records."""

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Self
from uuid import uuid4

from enums.creator import CreatorUserRole


@dataclass(frozen=True, slots=True)
class FileUploadActor:
    """Creator identity, independent of the tenant receiving the upload."""

    id: str
    creator_role: CreatorUserRole


@dataclass(frozen=True, slots=True)
class UploadFileRecord:
    """Detached UploadFile values shared by services and persistence adapters."""

    id: str
    tenant_id: str
    storage_type: str
    key: str
    name: str
    size: int
    extension: str
    mime_type: str | None
    created_by_role: CreatorUserRole
    created_by: str
    created_at: datetime
    hash: str | None
    source_url: str
    used: bool = False
    used_by: str | None = None
    used_at: datetime | None = None

    @classmethod
    def from_content(
        cls,
        *,
        storage_type: str,
        created_at: datetime,
        actor: FileUploadActor,
        tenant_id: str,
        filename: str,
        extension: str,
        content: bytes,
        mimetype: str,
        source_url: str,
    ) -> Self:
        """Allocate a new file identity and storage key for already validated content."""
        return cls(
            id=str(uuid4()),
            tenant_id=tenant_id,
            storage_type=storage_type,
            key=f"upload_files/{tenant_id}/{uuid4()}.{extension}",
            name=filename,
            size=len(content),
            extension=extension,
            mime_type=mimetype,
            created_by_role=actor.creator_role,
            created_by=actor.id,
            created_at=created_at,
            hash=hashlib.sha3_256(content).hexdigest(),
            source_url=source_url,
        )


@dataclass(frozen=True, slots=True)
class CreatedUploadArtifact:
    """A blob created while an extractor constructs its UploadFile record."""

    id: str
    key: str


@dataclass(frozen=True, slots=True)
class UploadFileReferenceCandidate:
    """Stable file identity passed to owner-domain liveness queries."""

    id: str
    key: str
