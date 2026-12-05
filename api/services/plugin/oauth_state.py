"""Bind an OAuth authorization attempt to the state echoed by its provider."""

from hashlib import sha256
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlsplit

from domain.plugins.provider_id import normalize_provider_id


class OAuthStateError(ValueError):
    """A browser redirect cannot be matched to one provider authorization attempt."""


def oauth_state_digest(provider: str, query: bytes | str) -> str:
    """Require one nonempty state and bind its opaque value to the provider."""
    try:
        values = parse_qs(query.decode() if isinstance(query, bytes) else query, keep_blank_values=True)
        provider = normalize_provider_id(provider)
    except ValueError as error:
        raise OAuthStateError("Invalid OAuth callback") from error
    states = values.get("state", [])
    if len(states) != 1 or not states[0]:
        raise OAuthStateError("Invalid OAuth state")
    return sha256(f"{provider}\0{states[0]}".encode()).hexdigest()


def bind_authorization_url(url: str, provider: str) -> tuple[str, str]:
    """Keep a provider's state, or append a random state before reserving the browser attempt."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise OAuthStateError("Invalid OAuth authorization URL")
    if "state" not in parse_qs(parsed.query, keep_blank_values=True):
        query = (parsed.query + "&" if parsed.query else "") + "state=" + token_urlsafe(32)
        parsed = parsed._replace(query=query)
        url = parsed.geturl()
    return url, oauth_state_digest(provider, parsed.query)
