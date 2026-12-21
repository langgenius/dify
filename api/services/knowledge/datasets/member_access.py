"""Dataset member access under RBAC, stated in the dataset permission vocabulary.

RBAC keeps who may reach a dataset as a whitelist: a switch that includes every
workspace member, and a list of member accounts. The dataset API speaks the
older vocabulary (``only_me``, ``all_team_members``, ``partial_members``). This
module translates between the two without I/O.

Invariants:
- The dataset's owners (creator and maintainer) and the accounts RBAC locks on
  the whitelist are never removed by a plan.
- RBAC lists workspace owners and admins on every whitelist as locked accounts.
  They do not make a dataset read as ``partial_members``.
"""

from collections.abc import Collection
from dataclasses import dataclass

from enums.credentials import PermissionEnum


class DatasetMemberAccessRequiresRBACError(RuntimeError):
    """Member access lives in RBAC, which this deployment has turned off."""


class DatasetMemberAccessUnavailableError(RuntimeError):
    """RBAC answered without the whitelist of a requested dataset."""


class DatasetMemberNotInWorkspaceError(ValueError):
    """The request would add accounts that are not members of the dataset's workspace."""


@dataclass(frozen=True)
class DatasetMemberAccess:
    """Who may reach a dataset, as the dataset API states it.

    ``member_ids`` lists the whitelisted accounts and is non-empty exactly when
    ``permission`` is ``partial_members``.
    """

    permission: PermissionEnum
    member_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if bool(self.member_ids) != (self.permission == PermissionEnum.PARTIAL_TEAM):
            raise ValueError("member_ids must be given exactly when permission is partial_members")


@dataclass(frozen=True)
class DatasetWhitelist:
    """One dataset's RBAC whitelist as the RBAC service reports it."""

    includes_workspace_members: bool
    account_ids: tuple[str, ...]
    locked_account_ids: tuple[str, ...]


@dataclass(frozen=True)
class DatasetWhitelistChange:
    """The RBAC writes that move a whitelist to a requested access level.

    Apply the switch first, then ``remove_ids``, then ``add_ids``; each write is
    idempotent, so repeating the whole change converges.
    """

    includes_workspace_members: bool
    remove_ids: tuple[str, ...]
    add_ids: tuple[str, ...]


def read_member_access(whitelist: DatasetWhitelist, *, owner_ids: Collection[str]) -> DatasetMemberAccess:
    """State a whitelist in the dataset vocabulary.

    ``owner_ids`` holds the dataset's creator and maintainer. The switch on reads
    as ``all_team_members``; a list of only owners and locked accounts reads as
    ``only_me``; anything else is ``partial_members`` with every listed account,
    owners included, in RBAC's order.
    """
    if whitelist.includes_workspace_members:
        return DatasetMemberAccess(PermissionEnum.ALL_TEAM, ())
    kept = {*owner_ids, *whitelist.locked_account_ids}
    if all(account_id in kept for account_id in whitelist.account_ids):
        return DatasetMemberAccess(PermissionEnum.ONLY_ME, ())
    return DatasetMemberAccess(PermissionEnum.PARTIAL_TEAM, whitelist.account_ids)


def plan_whitelist_change(
    current: DatasetWhitelist, requested: DatasetMemberAccess, *, owner_ids: Collection[str]
) -> DatasetWhitelistChange:
    """Plan the writes that make ``current`` read as ``requested``.

    ``all_team_members`` only turns the switch on: RBAC then adds every member
    itself, as the console's switch does. The other two turn it off, remove the
    listed accounts that are neither kept nor requested, and add the requested
    accounts not yet listed. Accounts already listed keep their current policies.
    """
    if requested.permission == PermissionEnum.ALL_TEAM:
        return DatasetWhitelistChange(includes_workspace_members=True, remove_ids=(), add_ids=())
    kept = {*owner_ids, *current.locked_account_ids, *requested.member_ids}
    listed = set(current.account_ids)
    return DatasetWhitelistChange(
        includes_workspace_members=False,
        remove_ids=tuple(account_id for account_id in current.account_ids if account_id not in kept),
        add_ids=tuple(dict.fromkeys(account_id for account_id in requested.member_ids if account_id not in listed)),
    )
