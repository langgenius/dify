"""Space access over the capability issuer: the grant it builds and the failures it names."""

import pytest

from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs_capability import KnowledgeFSCapabilityConfigurationError
from tests.helpers.unit.knowledge_fs_console import RecordingCapabilityIssuer


def _authorize(
    access: CapabilitySpaceAccess, operation: KnowledgeFSOperation = KnowledgeFSOperation.GET_TIDY_SETTINGS
) -> SpaceGrant:
    return access.authorize(
        workspace_id="ws-1", account_id="account-1", control_space_id="space-1", operation=operation
    )


def test_a_grant_carries_the_issued_capability_for_the_operation() -> None:
    issuer = RecordingCapabilityIssuer()

    grant = _authorize(CapabilitySpaceAccess(load_issuer=lambda: issuer))

    assert issuer.calls == [
        {
            "tenant_id": "ws-1",
            "account_id": "account-1",
            "control_space_id": "space-1",
            "operation_id": "getTidySettings",
            "resource_id": None,
        }
    ]
    assert (grant.operation, grant.workspace_id, grant.knowledge_space_id, grant.knowledge_space_revision) == (
        KnowledgeFSOperation.GET_TIDY_SETTINGS,
        "ws-1",
        "ks-1",
        7,
    )
    assert (grant.capability_token, grant.trace_id) == ("capability-token", "trace-1")
    assert "capability-token" not in repr(grant)


@pytest.mark.parametrize(
    ("raised", "reported"),
    [
        (KnowledgeFSProductNotFoundError("missing"), KnowledgeFSSpaceNotFoundError),
        (PermissionError("KnowledgeFS operation is not allowed"), KnowledgeFSAccessDeniedError),
        (KnowledgeFSCapabilityConfigurationError("no signing key"), KnowledgeFSCapabilityConfigurationError),
        (KnowledgeFSOperationUnavailableError("not registered"), KnowledgeFSOperationUnavailableError),
        (KnowledgeFSProductRequestRejectedError(status_code=403), KnowledgeFSProductRequestRejectedError),
    ],
)
def test_authorization_failures_are_reported_as_named_errors(raised: Exception, reported: type[Exception]) -> None:
    access = CapabilitySpaceAccess(load_issuer=lambda: RecordingCapabilityIssuer(error=raised))

    with pytest.raises(reported):
        _authorize(access)


def test_the_issuer_is_resolved_per_call_so_an_unconfigured_deployment_fails_the_request_only() -> None:
    def unconfigured() -> RecordingCapabilityIssuer:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS integration is not configured")

    access = CapabilitySpaceAccess(load_issuer=unconfigured)

    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        _authorize(access)
