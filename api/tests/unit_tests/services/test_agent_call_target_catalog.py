"""Exercise the target catalog's authorization and failure contracts."""

from dataclasses import dataclass, field

import pytest

from machinery.context import RequestContext
from services.agent_call_targets.contracts import (
    CallAgentCard,
    CandidateVisibility,
    CatalogPage,
    CatalogTarget,
    TargetNotAvailableError,
    TargetReadError,
    TargetState,
)
from services.agent_call_targets.service import CallTargetCatalog, RuntimeTargetResolver
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind, Target, TargetKind

_CONTEXT = RequestContext(request_id="request", trace_id=None, account_id="editor", active_workspace_id="workspace")
_NATIVE = Target(TargetKind.DIFY, "native")
_EXTERNAL = Target(TargetKind.EXTERNAL, "external")
_HIDDEN = Target(TargetKind.DIFY, "hidden")
_MISSING = Target(TargetKind.DIFY, "missing")
_VISIBLE = CandidateVisibility((_NATIVE.id, _MISSING.id), (_EXTERNAL.id,))


@dataclass
class _Store:
    entries: tuple[CatalogTarget, ...] = ()
    reads: list[tuple[str, tuple[Target, ...], bool, str | None]] = field(default_factory=list)
    query: dict[str, object] = field(default_factory=dict)
    fails: bool = False

    def list_candidates(
        self,
        *,
        tenant_id: str,
        parent_agent_id: str | None,
        dify_ids: tuple[str, ...] | None,
        external_ids: tuple[str, ...] | None,
        kind: TargetKind | None,
        keyword: str,
        page: int,
        limit: int,
    ) -> CatalogPage:
        self.query = {
            "tenant_id": tenant_id,
            "parent_agent_id": parent_agent_id,
            "dify_ids": dify_ids,
            "external_ids": external_ids,
            "kind": kind,
            "keyword": keyword,
            "page": page,
            "limit": limit,
        }
        if self.fails:
            raise TargetReadError
        return CatalogPage(self.entries, has_more=True)

    def get_targets(
        self,
        *,
        tenant_id: str,
        targets: tuple[Target, ...],
        with_card: bool = False,
        pinned_version: str | None = None,
    ) -> tuple[CatalogTarget, ...]:
        self.reads.append((tenant_id, targets, with_card, pinned_version))
        if self.fails:
            raise TargetReadError
        return tuple(item for item in self.entries if item.target in targets)


@dataclass
class _Access:
    cohort: CandidateVisibility = _VISIBLE
    editable: bool = False
    connect: bool = False
    fails: bool = False

    def visibility(self, context: RequestContext) -> CandidateVisibility:
        assert context == _CONTEXT
        if self.fails:
            raise TargetReadError
        return self.cohort

    def can_edit(self, context: RequestContext, target: Target) -> bool:
        assert context == _CONTEXT
        assert target == _NATIVE
        return self.editable

    def can_connect_external(self, context: RequestContext) -> bool:
        assert context == _CONTEXT
        return self.connect


def _available(target: Target, *, version: str = "published") -> CatalogTarget:
    return CatalogTarget(
        target, TargetState.AVAILABLE, target.id, version, CallAgentCard(target.id, "Description", version)
    )


def test_candidate_query_passes_visible_cohorts_before_pagination() -> None:
    store = _Store(entries=(_available(_NATIVE),))
    catalog = CallTargetCatalog(store=store, access=_Access(connect=True))
    response = catalog.candidates(
        _CONTEXT, parent_agent_id="parent", kind=TargetKind.DIFY, keyword="N", page=2, limit=3
    )
    assert store.query == {
        "tenant_id": "workspace",
        "parent_agent_id": "parent",
        "dify_ids": ("native", "missing"),
        "external_ids": ("external",),
        "kind": TargetKind.DIFY,
        "keyword": "N",
        "page": 2,
        "limit": 3,
    }
    assert response.items == store.entries
    assert response.has_more
    assert response.can_connect_external


def test_saved_references_check_exact_eligible_targets_independently() -> None:
    store = _Store(entries=(CatalogTarget(_EXTERNAL, TargetState.DISABLED),))
    catalog = CallTargetCatalog(store=store, access=_Access())
    observed = catalog.references(_CONTEXT, parent_agent_id=_NATIVE.id, targets=(_EXTERNAL, _HIDDEN, _MISSING, _NATIVE))
    assert store.reads == [("workspace", (_EXTERNAL, _MISSING), False, None)]
    assert [item.state for item in observed] == [
        TargetState.DISABLED,
        TargetState.FORBIDDEN,
        TargetState.UNAVAILABLE,
        TargetState.FORBIDDEN,
    ]


@pytest.mark.parametrize("failure", ["store", "access"])
def test_reference_read_failure_does_not_mark_a_target_deleted(failure: str) -> None:
    store = _Store(fails=failure == "store")
    catalog = CallTargetCatalog(store=store, access=_Access(fails=failure == "access"))
    assert catalog.references(_CONTEXT, parent_agent_id=None, targets=(_NATIVE,)) == (
        CatalogTarget(_NATIVE, TargetState.UNAVAILABLE),
    )
    with pytest.raises(TargetReadError):
        catalog.candidates(_CONTEXT, parent_agent_id=None, kind=None, keyword="", page=1, limit=20)


def test_card_uses_a_separate_edit_capability_and_hides_missing_targets() -> None:
    visible = _available(_NATIVE)
    store = _Store(entries=(visible, CatalogTarget(_EXTERNAL, TargetState.DELETED)))
    access = _Access()
    catalog = CallTargetCatalog(store=store, access=access)
    readonly = catalog.card(_CONTEXT, parent_agent_id=None, target=_NATIVE)
    assert readonly.card == visible.card
    assert readonly.can_edit is False
    access.editable = True
    assert catalog.card(_CONTEXT, parent_agent_id=None, target=_NATIVE).can_edit
    for blocked in (_HIDDEN, _EXTERNAL, _MISSING, Target(TargetKind.TEMPORARY, "temporary")):
        with pytest.raises(TargetNotAvailableError):
            catalog.card(_CONTEXT, parent_agent_id=None, target=blocked)


@dataclass
class _RuntimeAccess:
    allowed: bool = True
    fails: bool = False
    checks: list[tuple[ParentScope, Target]] = field(default_factory=list)

    def can_use(self, scope: ParentScope, target: Target) -> bool:
        self.checks.append((scope, target))
        if self.fails:
            raise TargetReadError
        return self.allowed


def test_runtime_rechecks_the_actual_caller_and_pinned_version() -> None:
    scope = ParentScope(
        "workspace",
        "app",
        "root",
        "parent",
        "parent-agent",
        PrincipalKind.END_USER,
        "actual-reader",
        ParentSurface.AGENT_APP,
        conversation_id="conversation",
    )
    access = _RuntimeAccess()
    store = _Store(entries=(_available(_NATIVE),))
    resolver = RuntimeTargetResolver(store=store, access=access)
    configured = frozenset({_NATIVE})
    current = resolver.resolve(scope, _NATIVE, configured_targets=configured)
    assert current.version_id == "published"
    assert resolver.resolve(scope, _NATIVE, configured_targets=configured, pinned_version="old").state == (
        TargetState.VERSION_UNAVAILABLE
    )
    assert store.reads[-1] == ("workspace", (_NATIVE,), True, "old")
    access.allowed = False
    denied = resolver.resolve(scope, _NATIVE, configured_targets=configured, pinned_version="published")
    assert denied == CatalogTarget(_NATIVE, TargetState.FORBIDDEN)
    assert len(store.reads) == 2
    assert resolver.resolve(scope, _EXTERNAL, configured_targets=configured).state == TargetState.FORBIDDEN
    assert access.checks == [(scope, _NATIVE)] * 3
    access.fails = True
    assert resolver.resolve(scope, _NATIVE, configured_targets=configured).state == TargetState.UNAVAILABLE
