"""Read-only model-usage inventory across a workspace's workflows.

A model provider can discontinue a model at any time, and the workspace has no
single place to see which workflows still depend on it: each app keeps its model
selections inside its own graph JSON. This module turns the persisted graphs into
one queryable inventory and supports the reverse lookup an operator needs when a
provider announces a deprecation — "which workflows use this model?".

Invariants owned here:

- A reported usage belongs to an app the caller may see. Visibility is the same
  app-access rule the console app list applies, so the inventory never widens
  access to a workflow the caller cannot open.
- One usage is reported per ``(app, node, provider, model, kind)``. A node that
  stores the same model in more than one field keeps separate rows because each
  field must be edited separately, while the same node reached through both the
  draft and the published workflow is merged into one row. That row carries one
  publication state, not one state per version: ``published`` is true exactly
  when the app's live published workflow selects the model. The draft row is
  reported as unpublished because it holds the next publish's content, so the
  inventory never labels a model "published" that production does not run yet.
- Counts and pages are derived from the same collected usages, so a summary and
  the reference list it links to can never disagree.
- Results are deterministically ordered. Equal inputs always produce equal
  output ordering, which keeps pagination stable across repeated requests.

The service performs no writes and keeps no cache: a workflow that is saved a
second from now is reflected by the next request.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, Protocol

from domain.model_usage.model_reference import (
    ModelReference,
    ModelReferenceKind,
    ModelReferenceType,
    canonical_provider_id,
    extract_app_model_reference,
    extract_model_references,
)
from machinery.context import RequestContext

type _UsageKey = tuple[str, str, str, ModelReferenceType, ModelReferenceKind, str]
type _SummaryKey = tuple[str, str, ModelReferenceType]


class WorkflowScope(StrEnum):
    """The workflow version a reference was read from."""

    DRAFT = "draft"
    PUBLISHED = "published"


class ModelUsageScope(StrEnum):
    """Publication-state filter accepted by the inventory queries."""

    ALL = "all"
    PUBLISHED = "published"
    UNPUBLISHED = "unpublished"

    def includes(self, *, published: bool) -> bool:
        """Return whether a usage in publication state ``published`` belongs in this filter.

        Precondition: ``published`` is the merged usage's publication state, not
        the state of a single workflow version.
        Postcondition: ``ALL`` accepts both states; ``PUBLISHED`` and
        ``UNPUBLISHED`` accept exactly their own state.
        """

        if self is ModelUsageScope.ALL:
            return True
        return (self is ModelUsageScope.PUBLISHED) is published


@dataclass(frozen=True, slots=True)
class WorkflowSource:
    """One workflow version's graph, or one app-level model configuration.

    ``graph`` and ``environment_variables`` are already-decoded JSON objects: the
    persistence adapter validates them at the database boundary so the inventory
    can treat them as trusted shapes.

    ``scope`` is ``None`` for an app type that has no workflow version at all
    (chat, completion, and the legacy Agent app). Such an app keeps its model in
    ``app_model`` and applies it as soon as the configuration is saved, so it has
    a live model but no draft/published pair to report.
    """

    app_id: str
    app_name: str
    app_mode: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    maintainer: str | None
    scope: WorkflowScope | None
    graph: Mapping[str, Any]
    environment_variables: Mapping[str, Any]
    app_model: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """One node field that selects a model, in one app.

    ``published`` reports whether the app's live published workflow selects the
    model. It is false when only the draft does, which is the case for an app
    that was never published or whose next publish already dropped the model.
    """

    provider: str
    model: str
    mode: str | None
    model_type: ModelReferenceType
    kind: ModelReferenceKind
    app_id: str
    app_name: str
    app_mode: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    node_id: str
    node_title: str
    node_type: str
    dynamic: bool
    published: bool


@dataclass(frozen=True, slots=True)
class ModelUsageSummary:
    """Aggregate of every usage of one model in the workspace.

    ``published_app_count`` and ``unpublished_app_count`` are disjoint: an app is
    counted as published as soon as one of its published references selects the
    model, and only otherwise as unpublished.
    """

    provider: str
    model: str
    mode: str | None
    model_type: ModelReferenceType
    app_count: int
    unpublished_app_count: int
    published_app_count: int


@dataclass(frozen=True, slots=True)
class ModelUsageReferencePage:
    """One page of usage rows plus the totals needed to page further."""

    items: tuple[ModelUsage, ...]
    total: int
    page: int
    limit: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class ModelUsageFilters:
    """Optional narrowing of the inventory.

    ``provider`` matches the canonical provider identifier; ``model`` matches a
    case-insensitive substring of the model name, which is how an operator
    searches after reading a deprecation notice. ``app_mode`` limits rows to one
    app type, such as ``workflow`` or ``chat``. ``scope`` limits rows to the
    publication state the caller asked for.
    """

    provider: str | None = None
    model: str | None = None
    model_type: ModelReferenceType | None = None
    app_mode: str | None = None
    scope: ModelUsageScope = ModelUsageScope.ALL


class WorkflowSourceQuery(Protocol):
    """Persistence port that yields the workflow versions to inspect."""

    def list_workflow_sources(self, *, tenant_id: str) -> Sequence[WorkflowSource]: ...


class AppVisibility(Protocol):
    """Visibility port mirroring the console app list's access rule."""

    def accessible_app_ids(self, context: RequestContext) -> set[str] | None:
        """Return the app ids the caller may preview, or ``None`` when unrestricted."""
        ...


class ModelUsageQuery(Protocol):
    """Read-only inventory of the models a workspace's workflows select."""

    def list_models(self, context: RequestContext, filters: ModelUsageFilters) -> tuple[ModelUsageSummary, ...]: ...

    def list_references(
        self,
        context: RequestContext,
        filters: ModelUsageFilters,
        *,
        page: int,
        limit: int,
    ) -> ModelUsageReferencePage: ...


class ModelUsageQueryService:
    """Answer model-usage questions from the workspace's persisted workflow graphs.

    The service owns aggregation and visibility, not persistence: it reads
    :class:`WorkflowSource` records from its port, so the same rules can be
    exercised with fixtures and the database adapter stays a thin reader. It
    holds no cache, so a workflow saved a moment ago is reflected by the next
    request.
    """

    def __init__(self, *, sources: WorkflowSourceQuery, visibility: AppVisibility) -> None:
        self._sources = sources
        self._visibility = visibility

    def list_models(self, context: RequestContext, filters: ModelUsageFilters) -> tuple[ModelUsageSummary, ...]:
        """Return one summary per ``(provider, model, model type)`` in the workspace.

        Precondition: ``context`` carries an active workspace and an account id.
        Postcondition: summaries cover exactly the usages ``list_references``
        returns for the same ``filters``, ordered by descending app count and
        then by provider and model so equal inputs always order identically.
        """

        usages = self._collect(context, filters)
        return _summarize(usages)

    def list_references(
        self,
        context: RequestContext,
        filters: ModelUsageFilters,
        *,
        page: int,
        limit: int,
    ) -> ModelUsageReferencePage:
        """Return one page of usage rows for ``filters``.

        Precondition: ``page`` is at least 1 and ``limit`` is at least 1; the
        transport validates both before calling.
        Postcondition: ``items`` holds the rows at the requested offset of the
        deterministically ordered collection, ``total`` counts every row the
        filters select, and ``has_more`` is true exactly when rows follow the
        page. A request beyond the last page returns no items and ``has_more``
        false.
        """

        usages = self._collect(context, filters)
        start = (page - 1) * limit
        items = usages[start : start + limit]
        return ModelUsageReferencePage(
            items=items,
            total=len(usages),
            page=page,
            limit=limit,
            has_more=start + len(items) < len(usages),
        )

    def _collect(self, context: RequestContext, filters: ModelUsageFilters) -> tuple[ModelUsage, ...]:
        """Collect, merge, filter, and order every usage the caller may see.

        Precondition: ``context`` carries an active workspace and an account id.
        Postcondition: the result holds one row per ``(app, node, provider,
        model, kind)`` that the caller may see and that satisfies the provider,
        model, model-type, and publication-state filters. The publication-state
        filter runs after merging because it describes the merged row, not the
        workflow version a reference was read from.
        """

        accessible_app_ids = self._visibility.accessible_app_ids(context)
        sources = self._sources.list_workflow_sources(tenant_id=context.active_workspace_id)
        filters = _canonical_filters(filters)
        merged: dict[_UsageKey, _MergedUsage] = {}
        for source, reference in _iter_references(
            sources,
            accessible_app_ids=accessible_app_ids,
            account_id=context.account_id,
            filters=filters,
        ):
            key = _usage_key(source, reference)
            existing = merged.get(key)
            if existing is None:
                merged[key] = _MergedUsage(source=source, reference=reference)
            else:
                existing.add(source, reference)
        usages = (usage.build() for usage in merged.values())
        return tuple(
            sorted(
                (usage for usage in usages if filters.scope.includes(published=usage.published)),
                key=_usage_sort_key,
            )
        )


def _usage_key(source: WorkflowSource, reference: ModelReference) -> _UsageKey:
    return (
        source.app_id,
        reference.provider,
        reference.model,
        reference.model_type,
        reference.kind,
        reference.node_id,
    )


@dataclass(slots=True)
class _MergedUsage:
    """Accumulates one node field's usage across the workflow versions holding it."""

    source: WorkflowSource
    reference: ModelReference
    published: bool = field(default=False)
    dynamic: bool = field(default=False)

    def __post_init__(self) -> None:
        self.published = _is_published(self.source.scope)
        self.dynamic = self.reference.dynamic

    def add(self, source: WorkflowSource, reference: ModelReference) -> None:
        self.published = self.published or _is_published(source.scope)
        self.dynamic = self.dynamic or reference.dynamic

    def build(self) -> ModelUsage:
        source = self.source
        reference = self.reference
        return ModelUsage(
            provider=reference.provider,
            model=reference.model,
            mode=reference.mode,
            model_type=reference.model_type,
            kind=reference.kind,
            app_id=source.app_id,
            app_name=source.app_name,
            app_mode=source.app_mode,
            icon_type=source.icon_type,
            icon=source.icon,
            icon_background=source.icon_background,
            node_id=reference.node_id,
            node_title=reference.node_title,
            node_type=reference.node_type,
            dynamic=self.dynamic,
            published=self.published,
        )


def _iter_references(
    sources: Iterable[WorkflowSource],
    *,
    accessible_app_ids: set[str] | None,
    account_id: str,
    filters: ModelUsageFilters,
) -> Iterable[tuple[WorkflowSource, ModelReference]]:
    """Yield visible, filter-matching references with their source.

    The publication-state filter is deliberately absent here: it is a property of
    the merged usage, so ``_collect`` applies it after merging.
    """

    return (
        (source, reference)
        for source in sources
        if _is_visible(source, accessible_app_ids=accessible_app_ids, account_id=account_id)
        and _matches_app_mode(source, filters)
        for reference in _source_references(source)
        if _matches(reference, filters)
    )


def _matches_app_mode(source: WorkflowSource, filters: ModelUsageFilters) -> bool:
    """Return whether ``source`` belongs to the app type the caller asked for.

    Precondition: ``filters.app_mode`` is either ``None`` or an app mode string
    the transport validated against its enum.
    Postcondition: ``None`` accepts every app type; any other value accepts only
    the matching mode, so an unknown mode matches nothing instead of everything.
    """

    return filters.app_mode is None or source.app_mode == filters.app_mode


def _source_references(source: WorkflowSource) -> tuple[ModelReference, ...]:
    """Return every model selection one source declares.

    Precondition: ``source`` carries either an app-level configuration or a graph.
    Postcondition: an app-level source yields at most one reference (its model
    setting); a graph source yields one reference per node field that stores a
    model selection.
    """

    if source.app_model is not None:
        reference = extract_app_model_reference(source.app_model)
        return (reference,) if reference is not None else ()
    return extract_model_references(source.graph, source.environment_variables)


def _is_published(scope: WorkflowScope | None) -> bool:
    """Return whether the content read from ``scope`` is what production serves.

    Precondition: ``scope`` is the source's workflow version, or ``None`` for an
    app type without one.
    Postcondition: a draft workflow is unpublished; a published workflow and an
    app-level configuration are published, because the latter takes effect as
    soon as it is saved.
    """

    return scope is not WorkflowScope.DRAFT


def _canonical_filters(filters: ModelUsageFilters) -> ModelUsageFilters:
    """Normalize a provider filter the same way graph providers are normalized."""

    if filters.provider is None:
        return filters
    return replace(filters, provider=canonical_provider_id(filters.provider))


def _is_visible(source: WorkflowSource, *, accessible_app_ids: set[str] | None, account_id: str) -> bool:
    """Apply the console app-access rule: unrestricted, whitelisted, or maintained."""

    if accessible_app_ids is None:
        return True
    if source.app_id in accessible_app_ids:
        return True
    return source.maintainer is not None and source.maintainer == account_id


def _matches(reference: ModelReference, filters: ModelUsageFilters) -> bool:
    """Return whether a reference satisfies the model and model-type filters."""

    if filters.model_type is not None and reference.model_type is not filters.model_type:
        return False
    if filters.model is not None and filters.model.casefold() not in reference.model.casefold():
        return False
    return filters.provider is None or reference.provider == filters.provider


def _summarize(usages: Sequence[ModelUsage]) -> tuple[ModelUsageSummary, ...]:
    """Aggregate usages into one summary per provider, model, and model type.

    Precondition: every usage carries its merged publication state.
    Postcondition: for each summary the published and unpublished app counts are
    disjoint and sum to at most ``app_count``; an app that has both a published
    and an unpublished reference for the model counts as published.
    """

    apps: dict[_SummaryKey, set[str]] = {}
    published_apps: dict[_SummaryKey, set[str]] = {}
    modes: dict[_SummaryKey, str | None] = {}
    for usage in usages:
        key: _SummaryKey = (usage.provider, usage.model, usage.model_type)
        apps.setdefault(key, set()).add(usage.app_id)
        if usage.published:
            published_apps.setdefault(key, set()).add(usage.app_id)
        if modes.get(key) is None:
            modes[key] = usage.mode
    summaries = (
        ModelUsageSummary(
            provider=key[0],
            model=key[1],
            mode=modes[key],
            model_type=key[2],
            app_count=len(app_ids),
            unpublished_app_count=len(app_ids - published_apps.get(key, set())),
            published_app_count=len(app_ids & published_apps.get(key, set())),
        )
        for key, app_ids in apps.items()
    )
    return tuple(sorted(summaries, key=_summary_sort_key))


def _summary_sort_key(summary: ModelUsageSummary) -> tuple[int, str, str, str]:
    return (-summary.app_count, summary.provider, summary.model, summary.model_type.value)


def _usage_sort_key(usage: ModelUsage) -> tuple[str, str, str, str, str, str]:
    return (
        usage.app_name.casefold(),
        usage.node_title.casefold(),
        usage.node_id,
        usage.provider,
        usage.model,
        usage.kind.value,
    )
