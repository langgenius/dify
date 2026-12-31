import httpx

from core.helper.http_client_pooling import get_pooled_http_client
from services.auth.errors import (
    InvalidDataSourceApiKeyAuthCredentialsError,
)
from services.data_source.auth._api_key_validation import raise_for_api_key_validation_error
from services.data_source.entities.api_key_auth import DataSourceApiKeyAuthCredentials

_http_client: httpx.Client = get_pooled_http_client(
    "auth:jina",
    lambda: httpx.Client(
        timeout=httpx.Timeout(10.0),
        limits=httpx.Limits(max_keepalive_connections=50, max_connections=100),
    ),
)


class JinaAuth:
    def __init__(self, credentials: DataSourceApiKeyAuthCredentials):
        if credentials.auth_type != "bearer":
            raise InvalidDataSourceApiKeyAuthCredentialsError("Invalid auth type, Jina Reader auth type must be Bearer")
        self.api_key = credentials.api_key

        if not self.api_key:
            raise InvalidDataSourceApiKeyAuthCredentialsError("No API key provided")

    def validate_credentials(self) -> bool:
        headers = self._prepare_headers()
        options = {
            "url": "https://example.com",
        }
        response = self._post_request("https://r.jina.ai", options, headers)
        if response.status_code == 200:
            return True
        raise_for_api_key_validation_error(response, provider="jinareader")

    def _prepare_headers(self):
        return {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}

    def _post_request(self, url, data, headers):
        return _http_client.post(url, headers=headers, json=data)
