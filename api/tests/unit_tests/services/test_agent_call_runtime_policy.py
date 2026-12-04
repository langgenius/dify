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
    harness.parents.get_parent_config.return_value = replace(_CONFIG, allow_temporary=True)
    assert harness.service.check_admission(_SCOPE, AdmissionRequest("key", _TEMP, None, ("file",)), None) == (
        PolicyDecision(True, "config")
    )
    harness.targets.resolve.assert_not_called()
    harness.materials.check_materials.assert_called_once_with(
        _SCOPE, _TEMP, ("file",), granted_upload_ids=_GRANTS, input_modes=None
    )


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


def test_fresh_external_preflight_does_not_pin_connection(harness: _PolicyHarness) -> None:
    harness.targets.resolve.return_value = _resolved(_EXTERNAL, "preflight")
    request = AdmissionRequest("key", _EXTERNAL, None)
    assert harness.service.check_admission(_SCOPE, request, None) == PolicyDecision(True)
    harness.targets.resolve.return_value = _resolved(_EXTERNAL, "live-at-dispatch")
    assert harness.service.check_dispatch(_SCOPE, QueuedCall("queued", _EXTERNAL, (), None)) == PolicyDecision(
        True, "live-at-dispatch"
    )


def test_queued_rejections_preserve_specific_material_version_and_read_reasons(harness: _PolicyHarness) -> None:
    queued = QueuedCall("queued", _NATIVE, ("file",), "published")
    harness.materials.check_materials.return_value = "material_not_available"
    assert harness.service.check_dispatch(_SCOPE, queued) == PolicyDecision(False, reason="material_not_available")
    harness.targets.resolve.return_value = CatalogTarget(_NATIVE, TargetState.VERSION_UNAVAILABLE)
    assert harness.service.check_dispatch(_SCOPE, queued) == PolicyDecision(False, reason="version_unavailable")
    harness.parents.get_parent_config.side_effect = CallPolicyUnavailableError
    assert harness.service.check_dispatch(_SCOPE, queued) == PolicyDecision(False, reason="policy_unavailable")
