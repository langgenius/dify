import pytest

from domain.accounts.account_status import (
    AccountState,
    ManagedStatusTarget,
    StatusTransition,
    can_activate,
    is_disabled,
    plan_status_transition,
)
from domain.accounts.errors import InvalidStatusTransitionError


@pytest.mark.parametrize(
    ("current", "target", "expected"),
    [
        (AccountState.PENDING, ManagedStatusTarget.ACTIVE, StatusTransition.ACTIVATE),
        (AccountState.UNINITIALIZED, ManagedStatusTarget.ACTIVE, StatusTransition.ACTIVATE),
        (AccountState.ACTIVE, ManagedStatusTarget.ACTIVE, StatusTransition.UNCHANGED),
        (AccountState.BANNED, ManagedStatusTarget.ACTIVE, StatusTransition.RESTORE),
        (AccountState.PENDING, ManagedStatusTarget.BANNED, StatusTransition.BAN),
        (AccountState.UNINITIALIZED, ManagedStatusTarget.BANNED, StatusTransition.BAN),
        (AccountState.ACTIVE, ManagedStatusTarget.BANNED, StatusTransition.BAN),
        (AccountState.BANNED, ManagedStatusTarget.BANNED, StatusTransition.UNCHANGED),
        (AccountState.CLOSED, ManagedStatusTarget.BANNED, StatusTransition.UNCHANGED),
    ],
)
# spec: account-email-identity/ee-administrators-ban-and-restore-accounts
def test_every_reachable_transition(
    current: AccountState, target: ManagedStatusTarget, expected: StatusTransition
) -> None:
    assert plan_status_transition(current, target) == expected


# spec: account-email-identity/ee-administrators-ban-and-restore-accounts
def test_closed_account_cannot_become_active() -> None:
    with pytest.raises(InvalidStatusTransitionError) as raised:
        plan_status_transition(AccountState.CLOSED, ManagedStatusTarget.ACTIVE)
    assert (raised.value.current, raised.value.target) == ("closed", "active")


def test_every_state_is_classified_once() -> None:
    activatable = {state for state in AccountState if can_activate(state)}
    disabled = {state for state in AccountState if is_disabled(state)}
    assert activatable == {AccountState.PENDING, AccountState.UNINITIALIZED}
    assert disabled == {AccountState.BANNED, AccountState.CLOSED}
    assert not activatable & disabled


@pytest.mark.parametrize("unknown", ["suspended", "", "ACTIVE"])
def test_unknown_stored_status_is_rejected(unknown: str) -> None:
    with pytest.raises(ValueError, match="is not a valid AccountState"):
        AccountState(unknown)
