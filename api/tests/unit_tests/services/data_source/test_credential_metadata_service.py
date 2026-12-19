"""The workspace default wins. Hidden defaults leave a deterministic visible fallback."""

from dataclasses import dataclass

import pytest

from services.credentials.query import DatasourceCredentialMetadata
from services.data_source.credential_metadata_service import DatasourceCredentialMetadataService


@dataclass
class Metadata:
    rows: list[DatasourceCredentialMetadata]

    def list_datasource_metadata(
        self, *, workspace_id: str, provider: str, plugin_id: str
    ) -> list[DatasourceCredentialMetadata]:
        assert (workspace_id, provider, plugin_id) == ("tenant", "notion", "org/plugin")
        return self.rows


@pytest.mark.parametrize("has_default", [False, True])
def test_default_then_casefolded_name_then_id(has_default: bool) -> None:
    records = [
        DatasourceCredentialMetadata("c", "Zulu", "oauth2", has_default),
        DatasourceCredentialMetadata("b", "Alpha", "api-key", False),
        DatasourceCredentialMetadata("a", "alpha", "api-key", False),
    ]
    service = DatasourceCredentialMetadataService(credential_query=Metadata(records))
    result = service.resolve_default(tenant_id="tenant", plugin_id="org/plugin", provider="notion")
    assert result == (records[0] if has_default else records[2])
