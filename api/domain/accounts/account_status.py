"""Account status rules.

Invariants:
- Only an account that has not finished onboarding (pending or uninitialized) can be activated.
  Activation never revives a banned or closed account, so a ban always outlasts a concurrent
  sign-in, invitation acceptance or onboarding step.
- A closed account is terminal: it can only stay closed (a ban request leaves it unchanged).
- Restoring is the only way out of banned, and it always lands on active.
"""

from enum import StrEnum

from domain.accounts.errors import InvalidStatusTransitionError


class AccountState(StrEnum):
    """Every status an account can hold."""

    PENDING = "pending"
    UNINITIALIZED = "uninitialized"
    ACTIVE = "active"
    BANNED = "banned"
    CLOSED = "closed"


class ManagedStatusTarget(StrEnum):
    """A status an administrator can ask an existing account to reach."""

    ACTIVE = "active"
    BANNED = "banned"


class StatusTransition(StrEnum):
    """What reaching a target status does to the account."""

    UNCHANGED = "unchanged"
    ACTIVATE = "activate"
    BAN = "ban"
    RESTORE = "restore"


_ACTIVATABLE = frozenset({AccountState.PENDING, AccountState.UNINITIALIZED})
_DISABLED = frozenset({AccountState.BANNED, AccountState.CLOSED})


def is_disabled(current: AccountState) -> bool:
    """Return whether ``current`` blocks sign-in and onboarding: true exactly for banned and closed."""
    return current in _DISABLED


def can_activate(current: AccountState) -> bool:
    """Return whether onboarding may move ``current`` to active.

    Postcondition: true exactly for pending and uninitialized accounts.
    """
    return current in _ACTIVATABLE


def plan_status_transition(current: AccountState, target: ManagedStatusTarget) -> StatusTransition:
    """Decide how an existing account reaches an administrator's target status.

    Preconditions: ``current`` is the status read under the account's row lock.
    Postconditions: the result is the transition to apply; ``UNCHANGED`` means no write.
    Raises ``InvalidStatusTransitionError`` when a closed account is asked to become active.
    """
    if target == ManagedStatusTarget.BANNED:
        return StatusTransition.UNCHANGED if is_disabled(current) else StatusTransition.BAN
    if current == AccountState.ACTIVE:
        return StatusTransition.UNCHANGED
    if current == AccountState.BANNED:
        return StatusTransition.RESTORE
    if can_activate(current):
        return StatusTransition.ACTIVATE
    raise InvalidStatusTransitionError(current=current.value, target=target.value)
