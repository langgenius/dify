"""Readiness of the Dify BFF operations against the Capability v2 registry.

An operation is executable only when ``capability_operation_id`` resolves to an
exact method/path/action/resource entry in the P2 registry. Declared operations
without an executable transport remain explicit gaps and fail before token
issuance or external I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from services.knowledge_fs.operation_specs import (
    KNOWLEDGE_FS_OPERATION_SPECS,
    KnowledgeFSProductOperation,
    KnowledgeFSTransport,
)
from services.knowledge_fs.operations import RBAC_PERMISSION_BY_PRODUCT_PERMISSION, KnowledgeFSOperation
from services.knowledge_fs_capability import KNOWLEDGE_FS_CAPABILITY_OPERATIONS

# String-keyed view for callers that have not moved to the enum yet.
KNOWLEDGE_FS_PRODUCT_OPERATIONS: Final[Mapping[str, KnowledgeFSProductOperation]] = MappingProxyType(
    {operation.value: spec for operation, spec in KNOWLEDGE_FS_OPERATION_SPECS.items()}
)


def is_operation_registered(operation: KnowledgeFSOperation) -> bool:
    """Whether the Capability registry holds exactly this method, path, action and resource."""
    spec = KNOWLEDGE_FS_OPERATION_SPECS[operation]
    if spec.capability_operation_id is None or spec.kfs_path is None:
        return False
    capability = KNOWLEDGE_FS_CAPABILITY_OPERATIONS.get(spec.capability_operation_id)
    return bool(
        capability
        and capability.method == spec.method
        and capability.path == spec.kfs_path
        and capability.action
        and capability.resource_type == spec.resource_resolver
        and RBAC_PERMISSION_BY_PRODUCT_PERMISSION[spec.permission] == spec.rbac_permission
    )


def is_operation_ready(operation: KnowledgeFSOperation) -> bool:
    """Whether the operation has an executable transport and a registered capability."""
    return KNOWLEDGE_FS_OPERATION_SPECS[
        operation
    ].transport != KnowledgeFSTransport.UNAVAILABLE and is_operation_registered(operation)


def capability_action(spec: KnowledgeFSProductOperation) -> str | None:
    """The Capability action the operation is minted for, when the registry knows its capability."""
    if spec.capability_operation_id is None:
        return None
    capability = KNOWLEDGE_FS_CAPABILITY_OPERATIONS.get(spec.capability_operation_id)
    return capability.action if capability is not None else None


def _known_operation(operation_id: str) -> KnowledgeFSOperation | None:
    return KnowledgeFSOperation(operation_id) if operation_id in KNOWLEDGE_FS_PRODUCT_OPERATIONS else None


def is_product_operation_registered(operation_id: str) -> bool:
    operation = _known_operation(operation_id)
    return operation is not None and is_operation_registered(operation)


def is_product_operation_ready(operation_id: str) -> bool:
    operation = _known_operation(operation_id)
    return operation is not None and is_operation_ready(operation)


def knowledge_fs_product_operation_gaps() -> tuple[str, ...]:
    return tuple(operation.value for operation in KnowledgeFSOperation if not is_operation_ready(operation))


def product_operation_action(operation_id: str) -> str:
    if not is_product_operation_ready(operation_id):
        raise KeyError(operation_id)
    capability_operation_id = KNOWLEDGE_FS_PRODUCT_OPERATIONS[operation_id].capability_operation_id
    if capability_operation_id is None:
        raise KeyError(operation_id)
    return KNOWLEDGE_FS_CAPABILITY_OPERATIONS[capability_operation_id].action


__all__ = [
    "KNOWLEDGE_FS_PRODUCT_OPERATIONS",
    "capability_action",
    "is_operation_ready",
    "is_operation_registered",
    "is_product_operation_ready",
    "is_product_operation_registered",
    "knowledge_fs_product_operation_gaps",
    "product_operation_action",
]
