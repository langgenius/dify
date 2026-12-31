import json
from http import HTTPStatus
from typing import Never

import httpx

from services.auth.errors import (
    DataSourceApiKeyAuthCredentialValidationError,
    DataSourceApiKeyAuthProviderUnavailableError,
)


def raise_for_api_key_validation_error(response: httpx.Response, *, provider: str) -> Never:
    """Raise the provider error for a rejected API-key credential validation response.

    Preconditions: ``response`` is a non-successful provider credential-validation response
    and ``provider`` is the provider's stable identifier.
    Postconditions: always raises, preserving provider-unavailable and credential-error mappings.
    """
    if response.status_code == HTTPStatus.TOO_MANY_REQUESTS or response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
        raise DataSourceApiKeyAuthProviderUnavailableError(provider, response.status_code)

    if response.status_code in {402, 409} or response.text:
        error_message = _error_field(response.text)
        if error_message is None:
            error_message = response.text or "Unknown error occurred"
        raise DataSourceApiKeyAuthCredentialValidationError(
            f"Failed to authorize. Status code: {response.status_code}. Error: {error_message}"
        )

    raise DataSourceApiKeyAuthCredentialValidationError(
        f"Unexpected error occurred while trying to authorize. Status code: {response.status_code}"
    )


def _error_field(body: str) -> str | None:
    """Return the ``error`` field from a JSON object body, or ``None`` for other JSON values."""
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload.get("error", "Unknown error occurred")
