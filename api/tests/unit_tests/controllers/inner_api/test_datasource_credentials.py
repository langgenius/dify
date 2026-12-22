"""Only the plugin bridge can resolve visible datasource metadata."""

from flask.testing import FlaskClient
from sqlalchemy.orm import Session

from models.oauth import DatasourceProvider

URL = "/inner/api/datasource-credentials/default"
HEADERS = {"X-Inner-Api-Key": "plugin-key"}
SCOPE = {"tenant_id": "tenant-1", "provider": "notion", "plugin_id": "org/notion"}


def test_default_returns_only_metadata(credential_client: FlaskClient, sqlite_session: Session) -> None:
    row = DatasourceProvider(
        **SCOPE,
        name="Workspace default",
        auth_type="oauth2",
        encrypted_credentials={"access_token": "must-not-be-returned"},
        is_default=True,
    )
    sqlite_session.add(row)
    sqlite_session.commit()

    response = credential_client.post(URL, headers=HEADERS, json=SCOPE)

    assert response.status_code == 200
    assert response.get_json() == {
        "credential": {"id": row.id, "name": "Workspace default", "type": "oauth2", "is_default": True}
    }


def test_empty_workspace_returns_null(credential_client: FlaskClient) -> None:
    response = credential_client.post(URL, headers=HEADERS, json=SCOPE)
    assert response.status_code == 200
    assert response.get_json() == {"credential": None}


def test_plugin_key_precedes_body_validation(credential_client: FlaskClient) -> None:
    assert credential_client.post(URL, headers={"X-Inner-Api-Key": "enterprise-key"}, json={}).status_code == 404
    assert credential_client.post(URL, headers=HEADERS, json={}).status_code == 422
