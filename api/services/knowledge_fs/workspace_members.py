"""Shared workspace membership validation for KnowledgeFS access mutations."""

from collections.abc import Sequence


class AccessChangedError(PermissionError):
    """A stale RBAC decision cannot authorize a new access version."""


class KnowledgeFSControlPlaneInvariantError(RuntimeError):
    """Required authorization revision state is absent or inconsistent."""


def validate_member_account_ids(*, owner_account_id: str, account_ids: Sequence[str]) -> None:
    if len(set(account_ids)) != len(account_ids) or owner_account_id in account_ids:
        raise KnowledgeFSControlPlaneInvariantError("Member bindings must be unique and exclude the owner")
