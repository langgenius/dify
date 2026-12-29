from urllib.parse import urljoin

import httpx

from core.helper import ssrf_proxy
from services.auth.errors import (
    InvalidDataSourceApiKeyAuthCredentialsError,
)
from services.data_source.auth._api_key_validation import raise_for_api_key_validation_error
from services.data_source.entities.api_key_auth import DataSourceApiKeyAuthCredentials

# Explicit bounded timeout for credential-validation requests so a slow or
# hanging WaterCrawl endpoint cannot block the worker indefinitely.
_CREDENTIAL_TIMEOUT = httpx.Timeout(10.0)


class WatercrawlAuth:
    def __init__(self, credentials: DataSourceApiKeyAuthCredentials):
        if credentials.auth_type != "x-api-key":
            raise InvalidDataSourceApiKeyAuthCredentialsError(
                "Invalid auth type, WaterCrawl auth type must be x-api-key"
            )
        self.api_key = credentials.api_key
        self.base_url = credentials.options.get("base_url", "https://app.watercrawl.dev")

        if not self.api_key:
            raise InvalidDataSourceApiKeyAuthCredentialsError("No API key provided")

    def validate_credentials(self) -> bool:
        headers = self._prepare_headers()
        url = urljoin(self.base_url, "/api/v1/core/crawl-requests/")
        response = self._get_request(url, headers)
        if response.status_code == 200:
            return True
        raise_for_api_key_validation_error(response, provider="watercrawl")

    def _prepare_headers(self):
        return {"Content-Type": "application/json", "X-API-KEY": self.api_key}

    def _get_request(self, url, headers):
        return ssrf_proxy.get(url, headers=headers, timeout=_CREDENTIAL_TIMEOUT, max_retries=0)
