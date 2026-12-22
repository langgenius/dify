"""Why the capability public keys cannot be published."""


class CapabilityKeysError(Exception):
    """Base of the capability key failures."""


class CapabilityKeysUnavailableError(CapabilityKeysError):
    """Capability signing is switched on but its keys are not configured correctly."""
