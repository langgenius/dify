"""Framework-free digests, safe to import from any layer."""

from hashlib import sha256


def sha256_hex(value: str) -> str:
    """The hex SHA-256 digest of ``value`` encoded as UTF-8."""
    return sha256(value.encode("utf-8")).hexdigest()
