"""Write-only secret protocol for ProviderConfig-family credentials.

Stored credentials are a flat mapping keyed by the ``name`` of each field in a
``ProviderConfig`` schema. Fields of type ``secret-input`` are write-only:

- Responses never carry a stored secret. ``describe_secrets`` reports each
  secret field as a ``SecretState`` instead.
- Requests change a stored secret only through an explicit ``secret_updates``
  entry. A key that is absent keeps the stored value, a string replaces it, and
  ``None`` clears it. ``credentials`` then holds only non-secret fields and
  replaces the stored non-secret fields as a whole.

``merge_credentials`` is the single place that combines stored values with a
request. Requests without ``secret_updates`` follow the legacy protocol, where a
``[__HIDDEN__]`` value stands for the stored value of the same key; that branch
is kept for callers that have not migrated yet and lives only in this module.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from constants import HIDDEN_VALUE, UNKNOWN_VALUE
from core.entities.provider_entities import BasicProviderConfig, ProviderConfig, ProviderConfigType, SecretState
from enums.credentials import CredentialType

type SecretUpdates = Mapping[str, str | None]
"""Patch for secret fields: absent key keeps, string sets, None clears."""


class CredentialSecretUpdateError(ValueError):
    """A credential request does not satisfy its ProviderConfig schema."""


class UnknownCredentialFieldError(CredentialSecretUpdateError):
    """A request names a field that the schema does not declare in that position."""


class SecretInCredentialsError(CredentialSecretUpdateError):
    """A request that uses ``secret_updates`` also sends a secret inside ``credentials``."""


class RequiredSecretClearedError(CredentialSecretUpdateError):
    """A request clears a secret field that the schema marks as required."""


class MissingRequiredCredentialError(CredentialSecretUpdateError):
    """The merged credentials lack a value for a required field."""


class SecretUpdatesNotSupportedError(CredentialSecretUpdateError):
    """A request sends ``secret_updates`` for credentials that are not API keys."""


def ensure_secret_updates_supported(credential_type: str | None, secret_updates: SecretUpdates | None) -> None:
    """Reject ``secret_updates`` unless the credentials are API keys.

    OAuth credentials come from the authorization flow and may hold fields their
    schema does not declare; a patch replaces the values as a whole and would drop
    them. Credentials without a type are not API keys.
    """
    if secret_updates is None:
        return
    if not credential_type or CredentialType.of(credential_type) != CredentialType.API_KEY:
        raise SecretUpdatesNotSupportedError(
            f"secret_updates is only supported for API key credentials, not {credential_type or 'untyped'} ones."
        )


def secret_field_names(schema: Sequence[BasicProviderConfig]) -> frozenset[str]:
    """Return the names of the ``secret-input`` fields in ``schema``."""
    return frozenset(field.name for field in schema if field.type == ProviderConfigType.SECRET_INPUT)


def describe_secrets(schema: Sequence[BasicProviderConfig], stored: Mapping[str, Any]) -> dict[str, SecretState]:
    """Describe every secret field of ``schema`` without revealing its value.

    Precondition: ``stored`` holds decrypted values.
    Postcondition: the result has exactly one entry per secret field. A hint is
    given only for values of at least twelve characters: together with the legacy
    mask in the same response (first and last two characters), at most half of a
    secret is revealed.
    """
    return {name: _secret_state(stored.get(name)) for name in secret_field_names(schema)}


def merge_credentials(
    *,
    schema: Sequence[BasicProviderConfig],
    stored: Mapping[str, Any],
    values: Mapping[str, Any],
    secret_updates: SecretUpdates | None,
    legacy_missing_value: str | None = UNKNOWN_VALUE,
) -> dict[str, Any]:
    """Combine stored credentials with a request into the values to persist or use.

    Accepts decrypted ``stored`` values (empty when nothing is stored yet) and the
    request's ``values`` and ``secret_updates``. Required-ness is read from full
    ``ProviderConfig`` entries; a ``BasicProviderConfig`` entry is treated as optional.

    With ``secret_updates`` (current protocol):
    - ``values`` must contain only non-secret schema fields, and replaces every
      stored non-secret field.
    - ``secret_updates`` must contain only secret schema fields. A secret that is
      absent keeps its stored value, a string sets it, and None clears it.
    - Every required field must end up with a non-empty value.

    Without ``secret_updates`` (legacy protocol, removed once all callers migrate):
    each ``[__HIDDEN__]`` value is replaced with the stored value of the same key,
    or ``legacy_missing_value`` when nothing is stored; other values pass through
    unchanged. Callers pass the fallback they used before this protocol existed
    (``[__UNKNOWN__]`` by default, None for dynamic option lookups) so the legacy
    behavior stays identical.

    Raises a ``CredentialSecretUpdateError`` subtype when the current-protocol
    request does not satisfy the schema. Has no side effects.
    """
    if secret_updates is None:
        return {
            key: stored.get(key, legacy_missing_value) if value == HIDDEN_VALUE else value
            for key, value in values.items()
        }

    secret_names = secret_field_names(schema)
    field_names = frozenset(field.name for field in schema)
    leaked_secrets = sorted(secret_names.intersection(values))
    if leaked_secrets:
        raise SecretInCredentialsError(
            f"Secret fields {leaked_secrets} must be sent in secret_updates, not in credentials."
        )
    unknown_values = sorted(set(values) - field_names)
    if unknown_values:
        raise UnknownCredentialFieldError(f"Credential fields {unknown_values} are not declared by the schema.")
    unknown_secrets = sorted(set(secret_updates) - secret_names)
    if unknown_secrets:
        raise UnknownCredentialFieldError(f"secret_updates fields {unknown_secrets} are not secret fields.")

    required_names = frozenset(field.name for field in schema if isinstance(field, ProviderConfig) and field.required)
    cleared_required = sorted(
        name for name, value in secret_updates.items() if value is None and name in required_names
    )
    if cleared_required:
        raise RequiredSecretClearedError(f"Required secret fields {cleared_required} cannot be cleared.")

    kept_secrets = {name: stored[name] for name in secret_names - set(secret_updates) if name in stored}
    set_secrets = {name: value for name, value in secret_updates.items() if value is not None}
    merged = {**values, **kept_secrets, **set_secrets}

    missing = sorted(name for name in required_names if merged.get(name) in (None, ""))
    if missing:
        raise MissingRequiredCredentialError(f"Required credential fields {missing} have no value.")
    return merged


def _secret_state(value: object) -> SecretState:
    if not isinstance(value, str) or value == "":
        return SecretState(configured=False, hint=None)
    return SecretState(configured=True, hint=value[-4:] if len(value) >= 12 else None)
