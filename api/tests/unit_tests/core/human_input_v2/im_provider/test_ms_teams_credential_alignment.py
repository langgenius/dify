from __future__ import annotations

from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import MSTeamsCredentials


def test_ms_teams_credentials_repr_hides_the_client_secret() -> None:
    credentials = MSTeamsCredentials(
        provider=IMProvider.MS_TEAMS,
        tenant_id="11111111-1111-1111-1111-111111111111",
        client_id="22222222-2222-2222-2222-222222222222",
        client_secret="test-only-client-secret",
    )

    assert "test-only-client-secret" not in repr(credentials)
