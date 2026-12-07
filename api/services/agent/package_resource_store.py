"""Detached metadata for a batch of localized Agent package files."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class PackageImportedToolFile:
    """Metadata of a package member already saved to storage under its destination key."""

    id: str
    storage_key: str
    name: str
    size: int
    mime_type: str


@dataclass(frozen=True)
class PackageImportedUploadFile:
    """Metadata of a saved package upload, with the content hash and creation time."""

    id: str
    storage_key: str
    name: str
    size: int
    mime_type: str
    extension: str
    content_hash: str
    created_at: datetime


class AgentPackageResourceStore(Protocol):
    """Register files in the destination workspace after their storage writes complete."""

    def persist_resources(
        self,
        *,
        tenant_id: str,
        account_id: str,
        files: Sequence[PackageImportedToolFile | PackageImportedUploadFile],
    ) -> None:
        """Commit the complete batch of files under the supplied destination owner.

        Preconditions: all storage keys identify newly saved files for this import.
        Postconditions: every supplied ID is available for destination package references;
        no partial metadata batch is committed on failure. No storage I/O occurs here.
        """
        ...
