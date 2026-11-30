from flask import request

from core.rbac import RBACPermission, RBACResourceScope

from .checks import RBAC_CHECKS_ATTR, RBACCheck, enforce_rbac_checks
from .locators import (
    AgentBehindApp,
    AgentId,
    DatasetByDocument,
    DatasetByPipeline,
    DatasetId,
    PlainApp,
    ResourceIdentity,
    ResourceLocator,
    Workspace,
)

__all__ = [
    "RBAC_CHECKS_ATTR",
    "AgentBehindApp",
    "AgentId",
    "DatasetByDocument",
    "DatasetByPipeline",
    "DatasetId",
    "PlainApp",
    "RBACCheck",
    "RBACPermission",
    "RBACResourceScope",
    "ResourceIdentity",
    "ResourceLocator",
    "Workspace",
    "enforce_rbac_checks",
    "normalize_rbac_language",
    "rbac_language",
]

_RBAC_LANGUAGES = frozenset({"en", "ja", "zh"})


def normalize_rbac_language(value: object) -> str | None:
    """Normalize an optional RBAC label language into a supported locale code.

    Preconditions:
        ``value`` may be any raw query or payload input.

    Postconditions:
        Returns ``"en"``, ``"ja"``, or ``"zh"`` when ``value`` is a string matching
        a supported RBAC label language after trimming and lowercasing; otherwise
        returns ``None``.

    Invariants:
        Never raises on malformed or non-string inputs.
    """
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized if normalized in _RBAC_LANGUAGES else None


def rbac_language() -> str | None:
    """Read and normalize the optional RBAC label language from the query string."""
    return normalize_rbac_language(request.args.get("language"))
