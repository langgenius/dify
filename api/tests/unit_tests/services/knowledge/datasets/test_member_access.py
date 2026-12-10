import pytest

from enums.credentials import PermissionEnum
from services.knowledge.datasets.member_access import (
    DatasetMemberAccess,
    DatasetWhitelist,
    DatasetWhitelistChange,
    plan_whitelist_change,
    read_member_access,
)

OWNERS = frozenset({"creator"})


def whitelist(*account_ids: str, everyone: bool = False, locked: tuple[str, ...] = ()) -> DatasetWhitelist:
    return DatasetWhitelist(includes_workspace_members=everyone, account_ids=account_ids, locked_account_ids=locked)


@pytest.mark.parametrize(
    ("permission", "member_ids"),
    [
        (PermissionEnum.ONLY_ME, ("a",)),
        (PermissionEnum.ALL_TEAM, ("a",)),
        (PermissionEnum.PARTIAL_TEAM, ()),
    ],
)
def test_member_ids_come_exactly_with_partial_members(permission: PermissionEnum, member_ids: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="partial_members"):
        DatasetMemberAccess(permission, member_ids)


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        (whitelist("creator", "a", everyone=True), DatasetMemberAccess(PermissionEnum.ALL_TEAM, ())),
        (whitelist(), DatasetMemberAccess(PermissionEnum.ONLY_ME, ())),
        (whitelist("creator"), DatasetMemberAccess(PermissionEnum.ONLY_ME, ())),
        (whitelist("creator", "locked", locked=("locked",)), DatasetMemberAccess(PermissionEnum.ONLY_ME, ())),
        (
            whitelist("creator", "a", "b"),
            DatasetMemberAccess(PermissionEnum.PARTIAL_TEAM, ("creator", "a", "b")),
        ),
    ],
)
def test_read_member_access(current: DatasetWhitelist, expected: DatasetMemberAccess) -> None:
    assert read_member_access(current, owner_ids=OWNERS) == expected


def test_all_team_turns_the_switch_on_without_member_writes() -> None:
    change = plan_whitelist_change(
        whitelist("creator", "a"), DatasetMemberAccess(PermissionEnum.ALL_TEAM, ()), owner_ids=OWNERS
    )

    assert change == DatasetWhitelistChange(includes_workspace_members=True, remove_ids=(), add_ids=())


def test_only_me_removes_everyone_but_owners_and_locked_accounts() -> None:
    change = plan_whitelist_change(
        whitelist("creator", "a", "locked", "b", everyone=True, locked=("locked",)),
        DatasetMemberAccess(PermissionEnum.ONLY_ME, ()),
        owner_ids=OWNERS,
    )

    assert change == DatasetWhitelistChange(includes_workspace_members=False, remove_ids=("a", "b"), add_ids=())


def test_partial_members_adds_missing_and_removes_unlisted_members() -> None:
    change = plan_whitelist_change(
        whitelist("creator", "a", "b"),
        DatasetMemberAccess(PermissionEnum.PARTIAL_TEAM, ("b", "c", "c")),
        owner_ids=OWNERS,
    )

    # `b` keeps whatever policies it already has; `c` is added once.
    assert change == DatasetWhitelistChange(includes_workspace_members=False, remove_ids=("a",), add_ids=("c",))


def test_requesting_the_current_state_writes_no_members() -> None:
    change = plan_whitelist_change(
        whitelist("creator", "a"),
        DatasetMemberAccess(PermissionEnum.PARTIAL_TEAM, ("creator", "a")),
        owner_ids=OWNERS,
    )

    assert change == DatasetWhitelistChange(includes_workspace_members=False, remove_ids=(), add_ids=())
