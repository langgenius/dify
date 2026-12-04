"""Authorize the same delegation boundary at admission and immediately before dispatch."""

from services.agent_call_targets.contracts import TargetState
from services.agent_call_targets.service import RuntimeTargetResolver

from .contracts import (
    AdmissionRequest,
    CallPolicyUnavailableError,
    ParentScope,
    PolicyDecision,
    QueuedCall,
    Target,
    TargetKind,
)
from .ports import CallMaterialAccess, ParentCallConfigReader, ParentExecutionAccess


class RuntimeAgentCallPolicy:
    """Use the frozen Parent configuration and fresh actor, target and material facts."""

    def __init__(
        self,
        *,
        parents: ParentCallConfigReader,
        access: ParentExecutionAccess,
        targets: RuntimeTargetResolver,
        materials: CallMaterialAccess,
    ) -> None:
        """Receive bounded readers that perform no dispatch or material handoff."""
        self._parents = parents
        self._access = access
        self._targets = targets
        self._materials = materials

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        """Preflight fresh targets; only continuations and Temporary Calls retain an admission pin."""
        return self._check(scope, request.target, request.material_ids, pinned_snapshot_id, dispatch=False)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        """Select the currently published fresh target or revalidate an exact continuation pin."""
        return self._check(scope, queued.target, queued.material_ids, queued.pinned_snapshot_id, dispatch=True)

    def _check(
        self,
        scope: ParentScope,
        target: Target,
        material_ids: tuple[str, ...],
        pinned_snapshot_id: str | None,
        *,
        dispatch: bool,
    ) -> PolicyDecision:
        """Return detached safe reasons and an authorized pin when the phase requires one."""
        try:
            config = self._parents.get_parent_config(scope)
            if config is None:
                return PolicyDecision(False, reason="parent_config_unavailable")
            if not self._access.can_run_parent(scope):
                return PolicyDecision(False, reason="parent_access_denied")
            input_modes = None
            if target.kind == TargetKind.TEMPORARY:
                if not config.allow_temporary:
                    return PolicyDecision(False, reason="temporary_agents_disabled")
                snapshot_id = pinned_snapshot_id or scope.parent_run_id
                inherited = (
                    config.temporary_configuration
                    if snapshot_id == scope.parent_run_id
                    else self._parents.get_temporary_configuration(scope, snapshot_id)
                )
                if inherited is None:
                    return PolicyDecision(False, reason="temporary_configuration_unavailable")
            else:
                if target.id == scope.parent_agent_id:
                    return PolicyDecision(False, reason="self_reference")
                if target not in config.configured_targets:
                    return PolicyDecision(False, reason="target_not_configured")
                resolved = self._targets.resolve(
                    scope, target, configured_targets=config.configured_targets, pinned_version=pinned_snapshot_id
                )
                if resolved.state != TargetState.AVAILABLE or resolved.card is None:
                    return PolicyDecision(False, reason=resolved.state.value)
                snapshot_id = resolved.version_id
                input_modes = resolved.card.input_modes

            material_denial = self._materials.check_materials(
                scope,
                target,
                material_ids,
                granted_upload_ids=config.granted_upload_ids,
                input_modes=input_modes,
            )
        except CallPolicyUnavailableError:
            return PolicyDecision(False, reason="policy_unavailable")
        if material_denial is not None:
            return PolicyDecision(False, reason=material_denial)
        if target.kind in (TargetKind.DIFY, TargetKind.EXTERNAL) and not dispatch and pinned_snapshot_id is None:
            return PolicyDecision(True)
        return PolicyDecision(True, snapshot_id=snapshot_id)
