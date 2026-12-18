"""Verify the shared admission policy supplies the right authority to each reader."""

from dataclasses import replace
from typing import NamedTuple
from unittest.mock import Mock, create_autospec

import pytest

from services.agent_call_targets.contracts import CallAgentCard, CatalogTarget, TargetState
from services.agent_call_targets.service import RuntimeTargetResolver
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallPolicyUnavailableError,
    ParentCallConfig,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
)
from services.agent_calls.ports import CallMaterialAccess, ParentCallConfigReader, ParentExecutionAccess
from services.agent_calls.runtime_policy import RuntimeAgentCallPolicy

_SCOPE = ParentScope(
    tenant_id="tenant",
    app_id="app",
    root_run_id="execution",
    parent_run_id="execution",
    parent_agent_id="parent",
    principal_kind=PrincipalKind.END_USER,
    principal_id="actor",
    surface=ParentSurface.AGENT_APP,
    conversation_id="conversation",
)
_NATIVE = Target(TargetKind.DIFY, "native")
_EXTERNAL = Target(TargetKind.EXTERNAL, "external")
_TEMP = Target(TargetKind.TEMPORARY, "temporary")
_GRANTS = frozenset({"file"})
_CONFIG = ParentCallConfig("config", frozenset({_NATIVE, _EXTERNAL}), False, granted_upload_ids=_GRANTS)


class _PolicyHarness(NamedTuple):
    service: RuntimeAgentCallPolicy
    parents: Mock
    access: Mock
    targets: Mock
    materials: Mock


def _resolved(target: Target, version: str) -> CatalogTarget:
    card = CallAgentCard("Child", "", version, input_modes=("text/plain", "application/octet-stream"))
    return CatalogTarget(target, TargetState.AVAILABLE, version_id=version, card=card)


@pytest.fixture
def harness() -> _PolicyHarness:
    parents = create_autospec(ParentCallConfigReader, instance=True, spec_set=True)
    access = create_autospec(ParentExecutionAccess, instance=True, spec_set=True)
    targets = create_autospec(RuntimeTargetResolver, instance=True, spec_set=True)
    materials = create_autospec(CallMaterialAccess, instance=True, spec_set=True)
    parents.get_parent_config.return_value = _CONFIG
    access.can_run_parent.return_value = True
    targets.resolve.return_value = _resolved(_NATIVE, "published")
    materials.check_materials.return_value = None
    service = RuntimeAgentCallPolicy(parents=parents, access=access, targets=targets, materials=materials)
    return _PolicyHarness(service, parents, access, targets, materials)


@pytest.mark.parametrize(
    ("target", "has_config", "can_run", "reason"),
    [
        (_NATIVE, False, True, "parent_config_unavailable"),
        (_NATIVE, True, False, "parent_access_denied"),
        (_TEMP, True, True, "temporary_agents_disabled"),
        (Target(TargetKind.DIFY, "parent"), True, True, "self_reference"),
        (Target(TargetKind.EXTERNAL, "native"), True, True, "target_not_configured"),
    ],
)
def test_policy_denies_before_target_or_material_lookup(
    harness: _PolicyHarness, target: Target, has_config: bool, can_run: bool, reason: str
) -> None:
    harness.parents.get_parent_config.return_value = _CONFIG if has_config else None
    harness.access.can_run_parent.return_value = can_run

    assert harness.service.check_admission(_SCOPE, AdmissionRequest("key", target, None), None) == PolicyDecision(
        False, reason=reason
    )
    harness.targets.resolve.assert_not_called()
    harness.materials.check_materials.assert_not_called()


def test_native_dispatch_reuses_original_pin_and_validates_exact_materials(harness: _PolicyHarness) -> None:
    queued = QueuedCall("queued", _NATIVE, ("file",), "published")

    assert harness.service.check_dispatch(_SCOPE, queued) == PolicyDecision(True, "published")

    harness.targets.resolve.assert_called_once_with(
        _SCOPE, _NATIVE, configured_targets=_CONFIG.configured_targets, pinned_version="published"
    )
    harness.materials.check_materials.assert_called_once_with(
        _SCOPE, _NATIVE, ("file",), granted_upload_ids=_GRANTS, input_modes=("text/plain", "application/octet-stream")
    )


def test_enabled_temporary_uses_parent_config_and_materials_without_catalog(harness: _PolicyHarness) -> None:
    inherited = TemporaryCallConfiguration(_CONFIG.configuration_id, "draft", {"model": "frozen"})
    harness.parents.get_parent_config.return_value = replace(
        _CONFIG, allow_temporary=True, temporary_configuration=inherited
    )
    assert harness.service.check_admission(_SCOPE, AdmissionRequest("key", _TEMP, None, ("file",)), None) == (
        PolicyDecision(True, _SCOPE.parent_run_id)
    )
    harness.targets.resolve.assert_not_called()
    harness.materials.check_materials.assert_called_once_with(
        _SCOPE, _TEMP, ("file",), granted_upload_ids=_GRANTS, input_modes=None
    )


def test_temporary_continuation_resolves_original_capture_with_current_parent_opt_in(harness: _PolicyHarness) -> None:
    harness.parents.get_parent_config.return_value = replace(
        _CONFIG, configuration_id="new-draft", allow_temporary=True
    )
    harness.parents.get_temporary_configuration.return_value = TemporaryCallConfiguration(
        "old-draft", "draft", {"model": "original"}
    )

    assert harness.service.check_dispatch(
        _SCOPE, QueuedCall("queued", _TEMP, (), "original-parent-run")
    ) == PolicyDecision(True, "original-parent-run")

    harness.parents.get_temporary_configuration.assert_called_once_with(_SCOPE, "original-parent-run")
    harness.parents.get_parent_config.return_value = _CONFIG
    assert harness.service.check_dispatch(
        _SCOPE, QueuedCall("queued", _TEMP, (), "original-parent-run")
    ) == PolicyDecision(False, reason="temporary_agents_disabled")
    assert harness.parents.get_temporary_configuration.call_count == 1


@pytest.mark.parametrize("pin", [None, "old-parent"])
def test_temporary_legacy_configuration_without_trusted_capture_is_denied(
    harness: _PolicyHarness, pin: str | None
) -> None:
    harness.parents.get_parent_config.return_value = replace(_CONFIG, allow_temporary=True)
    harness.parents.get_temporary_configuration.return_value = None

    assert harness.service.check_admission(_SCOPE, AdmissionRequest("key", _TEMP, None), pin) == PolicyDecision(
        False, reason="temporary_configuration_unavailable"
    )
    harness.targets.resolve.assert_not_called()
    harness.materials.check_materials.assert_not_called()


def test_known_text_only_modes_are_preserved_for_material_rejection(harness: _PolicyHarness) -> None:
    card = CallAgentCard("Text child", "", "published", input_modes=("text/plain",))
    harness.targets.resolve.return_value = CatalogTarget(
        _NATIVE, TargetState.AVAILABLE, version_id=card.version_id, card=card
    )
    harness.materials.check_materials.return_value = "material_media_not_supported"
    request = AdmissionRequest("key", _NATIVE, None, ("file",))

    assert harness.service.check_admission(_SCOPE, request, None) == PolicyDecision(
        False, reason="material_media_not_supported"
    )
    harness.materials.check_materials.assert_called_once_with(
        _SCOPE, _NATIVE, ("file",), granted_upload_ids=_GRANTS, input_modes=("text/plain",)
    )


@pytest.mark.parametrize("target", [_NATIVE, _EXTERNAL])
def test_fresh_preflight_defers_version_and_dispatch_rechecks_current_card_and_materials(
    harness: _PolicyHarness, target: Target
) -> None:
    harness.targets.resolve.return_value = _resolved(target, "preflight")
    request = AdmissionRequest("key", target, None, ("file",))
    assert harness.service.check_admission(_SCOPE, request, None) == PolicyDecision(True)
    harness.targets.resolve.return_value = _resolved(target, "live-at-dispatch")
    assert harness.service.check_dispatch(_SCOPE, QueuedCall("queued", target, ("file",), None)) == PolicyDecision(
        True, "live-at-dispatch"
    )
    assert harness.targets.resolve.call_count == harness.materials.check_materials.call_count == 2
    harness.targets.resolve.assert_called_with(
        _SCOPE, target, configured_targets=_CONFIG.configured_targets, pinned_version=None
    )
    harness.materials.check_materials.assert_called_with(
        _SCOPE, target, ("file",), granted_upload_ids=_GRANTS, input_modes=("text/plain", "application/octet-stream")
    )


def test_native_dispatch_rejects_changed_material_support_before_claim(harness: _PolicyHarness) -> None:
    request = AdmissionRequest("key", _NATIVE, None, ("file",))
    assert harness.service.check_admission(_SCOPE, request, None).allowed
    card = CallAgentCard("Text release", "", "new-release", input_modes=("text/plain",))
    harness.targets.resolve.return_value = CatalogTarget(
        _NATIVE, TargetState.AVAILABLE, version_id=card.version_id, card=card
    )
    harness.materials.check_materials.return_value = "material_media_not_supported"

    assert harness.service.check_dispatch(_SCOPE, QueuedCall("queued", _NATIVE, ("file",), None)) == PolicyDecision(
        False, reason="material_media_not_supported"
    )
    harness.materials.check_materials.assert_called_with(
        _SCOPE, _NATIVE, ("file",), granted_upload_ids=_GRANTS, input_modes=("text/plain",)
    )


def test_queued_rejections_preserve_specific_material_version_and_read_reasons(harness: _PolicyHarness) -> None:
    queued = QueuedCall("queued", _NATIVE, ("file",), "published")
    harness.materials.check_materials.return_value = "material_not_available"
    assert harness.service.check_dispatch(_SCOPE, queued) == PolicyDecision(False, reason="material_not_available")
    harness.targets.resolve.return_value = CatalogTarget(_NATIVE, TargetState.VERSION_UNAVAILABLE)
    assert harness.service.check_dispatch(_SCOPE, queued) == PolicyDecision(False, reason="version_unavailable")
    harness.parents.get_parent_config.side_effect = CallPolicyUnavailableError
    assert harness.service.check_dispatch(_SCOPE, queued) == PolicyDecision(False, reason="policy_unavailable")
