"""List selectable targets, resolve saved references and read exact version Cards."""

from dataclasses import dataclass

from machinery.context import RequestContext
from services.agent_call_publication import PublicationCheckResult
from services.agent_call_publication_presentation import PublicationCheckView, present_call_agent_check
from services.agent_calls.contracts import ParentScope, Target, TargetKind

from .contracts import (
    CallAgentCard,
    CatalogPage,
    CatalogTarget,
    ConsoleTargetAccess,
    RuntimeTargetAccess,
    TargetNotAvailableError,
    TargetReadError,
    TargetState,
    TargetStore,
)


@dataclass(frozen=True, slots=True)
class CandidatePage:
    items: tuple[CatalogTarget, ...]
    has_more: bool
    can_connect_external: bool


@dataclass(frozen=True, slots=True)
class EditableCard:
    target: Target
    card: CallAgentCard
    can_edit: bool


class CallTargetCatalog:
    """Read a Composer catalog only after its parent scope has been admitted."""

    def __init__(self, *, store: TargetStore, access: ConsoleTargetAccess) -> None:
        self._store = store
        self._access = access

    def publication_view(
        self, context: RequestContext, report: PublicationCheckResult, *, inline_edit_allowed: bool = False
    ) -> PublicationCheckView:
        """Project findings using the same visibility and edit authorization as the catalog."""
        return present_call_agent_check(report, context, access=self._access, inline_edit_allowed=inline_edit_allowed)

    def candidates(
        self,
        context: RequestContext,
        *,
        parent_agent_id: str | None,
        kind: TargetKind | None,
        keyword: str,
        page: int,
        limit: int,
    ) -> CandidatePage:
        """Return only currently available members of the visible target cohort."""
        visibility = self._access.visibility(context)
        result: CatalogPage = self._store.list_candidates(
            tenant_id=context.active_workspace_id,
            parent_agent_id=parent_agent_id,
            dify_ids=visibility.dify_ids,
            external_ids=visibility.external_ids,
            kind=kind,
            keyword=keyword,
            page=page,
            limit=limit,
        )
        return CandidatePage(result.items, result.has_more, self._access.can_connect_external(context))

    def references(
        self,
        context: RequestContext,
        *,
        parent_agent_id: str | None,
        targets: tuple[Target, ...],
    ) -> tuple[CatalogTarget, ...]:
        """Read saved identities independently of candidate filters and pagination."""
        if not targets:
            return ()
        try:
            visibility = self._access.visibility(context)
        except TargetReadError:
            return tuple(CatalogTarget(target, TargetState.UNAVAILABLE) for target in targets)
        admitted = tuple(target for target in targets if target.id != parent_agent_id and visibility.contains(target))
        try:
            observed = (
                self._store.get_targets(tenant_id=context.active_workspace_id, targets=admitted) if admitted else ()
            )
        except TargetReadError:
            observed = ()
        # Missing observations indicate an incomplete lookup. Only the storage
        # adapter may report a confirmed deletion, after a successful scoped read.
        by_target = {entry.target: entry for entry in observed}
        return tuple(
            by_target.get(target, CatalogTarget(target, TargetState.UNAVAILABLE))
            if target.id != parent_agent_id and visibility.contains(target)
            else CatalogTarget(target, TargetState.FORBIDDEN)
            for target in targets
        )

    def can_select(self, context: RequestContext, *, target_id: str, kind: TargetKind | None) -> bool:
        """Check whether the caller's RBAC visibility allows selecting this candidate target.

        Enforces the workspace preview visibility cohort when RBAC is enabled, without
        blocking legacy non-RBAC Composer candidate tests that add External fixtures
        independent of the deployment toggle.
        """
        from configs import dify_config

        if not dify_config.RBAC_ENABLED:
            return True
        try:
            visibility = self._access.visibility(context)
        except TargetReadError:
            return False
        if kind is not None:
            return visibility.contains(Target(kind, target_id))
        return visibility.contains(Target(TargetKind.DIFY, target_id)) or visibility.contains(
            Target(TargetKind.EXTERNAL, target_id)
        )

    def card(self, context: RequestContext, *, parent_agent_id: str | None, target: Target) -> EditableCard:
        """Show a safe Card only for an available target the caller may use."""
        if target.id == parent_agent_id or not self._access.visibility(context).contains(target):
            raise TargetNotAvailableError
        records = self._store.get_targets(tenant_id=context.active_workspace_id, targets=(target,), with_card=True)
        record = next((item for item in records if item.target == target), None)
        if record is None or record.state != TargetState.AVAILABLE or record.card is None:
            raise TargetNotAvailableError
        return EditableCard(target, record.card, self._access.can_edit(context, target))


class RuntimeTargetResolver:
    """Resolve a configured target for the real Parent execution principal."""

    def __init__(self, *, store: TargetStore, access: RuntimeTargetAccess) -> None:
        self._store = store
        self._access = access

    def resolve(
        self,
        scope: ParentScope,
        target: Target,
        *,
        configured_targets: frozenset[Target],
        pinned_version: str | None = None,
    ) -> CatalogTarget:
        """Reauthorize before reading the current or already-pinned version.

        The caller supplies targets from the Parent's trusted execution config.
        Temporary creation, materials and scheduling policies have their own
        admission checks. A Card or stored version never substitutes for access.
        """
        if (
            target.kind == TargetKind.TEMPORARY
            or target.id == scope.parent_agent_id
            or target not in configured_targets
        ):
            return CatalogTarget(target, TargetState.FORBIDDEN)
        try:
            if not self._access.can_use(scope, target):
                return CatalogTarget(target, TargetState.FORBIDDEN)
            records = self._store.get_targets(
                tenant_id=scope.tenant_id, targets=(target,), with_card=True, pinned_version=pinned_version
            )
        except TargetReadError:
            return CatalogTarget(target, TargetState.UNAVAILABLE)
        result = next((record for record in records if record.target == target), None)
        if result is None:
            return CatalogTarget(target, TargetState.UNAVAILABLE)
        if result.state != TargetState.AVAILABLE:
            return CatalogTarget(target, result.state)
        if result.card is None or result.version_id is None or result.card.version_id != result.version_id:
            return CatalogTarget(target, TargetState.UNAVAILABLE)
        if pinned_version is not None and result.version_id != pinned_version:
            return CatalogTarget(target, TargetState.VERSION_UNAVAILABLE)
        return result
