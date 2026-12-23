"""Read release metadata through the shared SSRF client."""

import httpx
from pydantic import BaseModel, Field

from core.helper import ssrf_proxy


class _Release(BaseModel):
    version: str | None = None  # Omitted versions are compared using the installed release.
    release_notes: str = Field(default="", validation_alias="releaseNotes")


def fetch_release(url: str, current_version: str) -> dict[str, str]:
    """Send one verified request to the configured URL and decode metadata regardless of status.

    Transport and decoding failures propagate to the version check for fallback.
    """
    response = ssrf_proxy.get(
        url,
        params={"current_version": current_version},
        timeout=httpx.Timeout(10.0, connect=3.0),
        max_retries=0,
        ssl_verify=True,
    )
    return _Release.model_validate(response.json()).model_dump(exclude_none=True)
