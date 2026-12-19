"""Workspace datasource selection uses only visible metadata, even for trusted callers."""

from collections.abc import Sequence
from typing import Protocol

from services.credentials.query import DatasourceCredentialMetadata


class DatasourceMetadataQuery(Protocol):
    def list_datasource_metadata(
        self, *, workspace_id: str, plugin_id: str, provider: str
    ) -> Sequence[DatasourceCredentialMetadata]:
        """Read visible workspace identities in a short session, preserving a hidden default's absence."""
        ...


class DatasourceCredentialMetadataService:
    def __init__(self, *, credential_query: DatasourceMetadataQuery) -> None:
        """Bind a metadata reader without reading credentials."""
        self._credential_query = credential_query

    def resolve_default(self, *, tenant_id: str, plugin_id: str, provider: str) -> DatasourceCredentialMetadata | None:
        """For a trusted workspace, prefer its visible default, then name and ID, or None if empty."""
        rows = self._credential_query.list_datasource_metadata(
            workspace_id=tenant_id, plugin_id=plugin_id, provider=provider
        )
        return min(rows, key=lambda item: (not item.is_default, item.name.casefold(), item.id), default=None)
