"""Business failures of account rules; application services translate them into the slice's errors."""


class AccountRuleError(Exception):
    """An account rule refused a change; the message states the rule."""


class InvalidStatusTransitionError(AccountRuleError):
    """The requested status cannot be reached from the account's current status."""

    def __init__(self, current: str, target: str) -> None:
        self.current = current
        self.target = target
        super().__init__(f"An account in status {current} cannot become {target}.")
