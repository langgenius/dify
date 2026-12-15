"""Unit tests for pure domain log-deletion policies."""

import pytest

from domain.log_deletion import (
    ApiLogDeletionDisabledError,
    LogDeletionPaidPlanRequiredError,
    LogDeletionPermissionDeniedError,
    LogDeletionUnsupportedAppModeError,
    can_manage_log_deletion,
    ensure_can_change_api_log_deletion_toggle,
    ensure_can_invoke_service_api_log_deletion,
    ensure_supported_log_deletion_app_mode,
)


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("owner", True),
        ("admin", False),
        ("editor", False),
        ("normal", False),
        ("dataset_operator", False),
        (None, False),
    ],
)
def test_can_manage_log_deletion_roles(role: str | None, expected: bool) -> None:
    assert can_manage_log_deletion(role) is expected


@pytest.mark.parametrize("app_mode", ["completion", "chat", "agent-chat", "advanced-chat", "workflow", "agent"])
def test_supported_app_modes_are_accepted(app_mode: str) -> None:
    ensure_supported_log_deletion_app_mode(app_mode)


@pytest.mark.parametrize("app_mode", ["rag-pipeline", "channel", "unknown"])
def test_unsupported_app_modes_are_rejected(app_mode: str) -> None:
    with pytest.raises(LogDeletionUnsupportedAppModeError):
        ensure_supported_log_deletion_app_mode(app_mode)


def test_toggle_enable_requires_paid_plan_on_cloud() -> None:
    with pytest.raises(LogDeletionPaidPlanRequiredError):
        ensure_can_change_api_log_deletion_toggle(
            role="owner",
            app_mode="workflow",
            target_enabled=True,
            requires_paid_plan=True,
            has_paid_plan=False,
        )


def test_toggle_disable_allowed_after_cloud_plan_downgrade() -> None:
    ensure_can_change_api_log_deletion_toggle(
        role="owner",
        app_mode="advanced-chat",
        target_enabled=False,
        requires_paid_plan=True,
        has_paid_plan=False,
    )


def test_toggle_enable_allowed_on_cloud_paid_and_self_hosted() -> None:
    ensure_can_change_api_log_deletion_toggle(
        role="owner",
        app_mode="chat",
        target_enabled=True,
        requires_paid_plan=True,
        has_paid_plan=True,
    )
    ensure_can_change_api_log_deletion_toggle(
        role="owner",
        app_mode="agent",
        target_enabled=True,
        requires_paid_plan=False,
        has_paid_plan=False,
    )


def test_toggle_change_rejects_non_privileged_role_and_unsupported_mode() -> None:
    with pytest.raises(LogDeletionPermissionDeniedError):
        ensure_can_change_api_log_deletion_toggle(
            role="editor",
            app_mode="chat",
            target_enabled=True,
            requires_paid_plan=False,
            has_paid_plan=True,
        )

    with pytest.raises(LogDeletionUnsupportedAppModeError):
        ensure_can_change_api_log_deletion_toggle(
            role="owner",
            app_mode="rag-pipeline",
            target_enabled=True,
            requires_paid_plan=False,
            has_paid_plan=True,
        )


def test_service_api_invocation_policy_checks_mode_toggle_and_entitlement() -> None:
    with pytest.raises(LogDeletionUnsupportedAppModeError):
        ensure_can_invoke_service_api_log_deletion(
            app_mode="channel",
            enable_api_log_deletion=True,
            requires_paid_plan=False,
            has_paid_plan=True,
        )

    with pytest.raises(ApiLogDeletionDisabledError):
        ensure_can_invoke_service_api_log_deletion(
            app_mode="workflow",
            enable_api_log_deletion=False,
            requires_paid_plan=True,
            has_paid_plan=True,
        )

    with pytest.raises(LogDeletionPaidPlanRequiredError):
        ensure_can_invoke_service_api_log_deletion(
            app_mode="workflow",
            enable_api_log_deletion=True,
            requires_paid_plan=True,
            has_paid_plan=False,
        )

    ensure_can_invoke_service_api_log_deletion(
        app_mode="workflow",
        enable_api_log_deletion=True,
        requires_paid_plan=True,
        has_paid_plan=True,
    )
    ensure_can_invoke_service_api_log_deletion(
        app_mode="completion",
        enable_api_log_deletion=True,
        requires_paid_plan=False,
        has_paid_plan=False,
    )
