"""Configuration for malware scanning of uploaded files."""

from functools import lru_cache

from pydantic import Field, PositiveInt
from pydantic_settings import BaseSettings


@lru_cache(maxsize=1)
def _parse_allowed_tenant_ids(raw: str) -> frozenset[str]:
    """Parse the comma-separated workspace allowlist once per configuration value."""
    return frozenset(tenant_id for item in raw.split(",") if (tenant_id := item.strip().lower()))


class FileScanConfig(BaseSettings):
    """Deployment-level switches for file malware scanning."""

    FILE_SCAN_ENABLED: bool = Field(
        default=False,
        description="Expose file malware scanning to all workspaces. Each resource still turns it on in its settings.",
    )
    FILE_SCAN_ALLOWED_TENANT_IDS: str = Field(
        default="",
        description=(
            "Comma-separated workspace (tenant) IDs allowed to use file malware scanning "
            "even when FILE_SCAN_ENABLED is false."
        ),
    )
    FILE_SCAN_REQUEST_TIMEOUT_SECONDS: PositiveInt = Field(
        default=300,
        ge=5,
        le=3600,
        description="Timeout in seconds for one request to a scanner, for every scanner type.",
    )
    FILE_SCAN_MAX_ATTEMPTS: PositiveInt = Field(
        default=3, ge=1, le=5, description="Attempts per file when a scanner is temporarily unreachable."
    )
    FILE_SCAN_CLEAN_VERDICT_TTL_HOURS: PositiveInt = Field(
        default=24, description="How long a clean verdict for the same file content and scanner is reused."
    )

    def is_file_scan_enabled_for_tenant(self, tenant_id: str | None) -> bool:
        """Return whether file malware scanning is exposed to ``tenant_id``.

        Preconditions: ``tenant_id`` is a workspace identifier or empty/``None``.
        Postconditions: returns ``True`` when ``FILE_SCAN_ENABLED`` is true or
        ``tenant_id`` matches an entry in ``FILE_SCAN_ALLOWED_TENANT_IDS``
        (case-insensitive, trimmed); returns ``False`` otherwise without mutating state.
        """
        if self.FILE_SCAN_ENABLED:
            return True
        if not tenant_id or not self.FILE_SCAN_ALLOWED_TENANT_IDS:
            return False
        return tenant_id.strip().lower() in _parse_allowed_tenant_ids(self.FILE_SCAN_ALLOWED_TENANT_IDS)
