"""Read-only trigger records for enterprise deployments."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DeploymentSubscription:
    provider_id: str
    subscription_id: str
    display_name: str


@dataclass(frozen=True, slots=True)
class NativeTriggerNode:
    node_id: str
    trigger_type: str
    subscription_id: str
    provider_id: str


@dataclass(frozen=True, slots=True)
class NativeTriggerState:
    enabled: bool | None
    authorized: bool | None
