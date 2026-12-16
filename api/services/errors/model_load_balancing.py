class ModelLoadBalancingPlanRequiredError(Exception):
    """The workspace's Cloud plan does not support modifying model load-balancing configuration."""

    def __init__(self, description: str | None = None) -> None:
        super().__init__(description or "Model load balancing is not available on your current plan.")


class ModelLoadBalancingEntitlementUnavailableError(Exception):
    """Billing entitlement for model load balancing could not be verified, so writes must fail closed."""

    def __init__(self, description: str | None = None) -> None:
        super().__init__(description or "Billing entitlement is temporarily unavailable.")
