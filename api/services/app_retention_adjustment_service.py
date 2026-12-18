"""Application service forwarding owner-only retention adjustment to Billing and hydrating Dify details."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from machinery.context import RequestContext


class AppRetentionAdjustmentFeatureDisabledError(Exception):
    """Raised when Cloud app subscription limits are not enabled for this deployment."""


class BillingAppRetentionCandidateRef(Protocol):
    @property
    def kind(self) -> str: ...

    @property
    def id(self) -> str: ...

    @property
    def status(self) -> str: ...

    @property
    def enabled(self) -> bool: ...


class BillingAppRetentionAdjustmentPayload(Protocol):
    @property
    def can_confirm(self) -> bool: ...

    @property
    def status(self) -> str: ...

    @property
    def phase(self) -> str | None: ...

    @property
    def adjustment_id(self) -> str | None: ...

    @property
    def window_started_at(self) -> datetime | None: ...

    @property
    def deadline_at(self) -> datetime | None: ...

    @property
    def confirmed_at(self) -> datetime | None: ...

    @property
    def limit(self) -> int: ...

    @property
    def total_count(self) -> int: ...

    @property
    def active_count(self) -> int: ...

    @property
    def disabled_count(self) -> int: ...

    @property
    def selected_app_ids(self) -> Sequence[str]: ...

    @property
    def selected_agent_ids(self) -> Sequence[str]: ...

    @property
    def candidates(self) -> Sequence[BillingAppRetentionCandidateRef]: ...


@dataclass(frozen=True)
class AppRetentionCandidateTag:
    """One tenant-scoped tag bound to a retention candidate in its resource pool."""

    id: str
    name: str
    type: str


@dataclass(frozen=True)
class AppRetentionCandidateMetadata:
    """Dify-owned presentation and filter metadata loaded in batch for Billing-ordered candidate IDs."""

    name: str
    mode: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    last_run_at: datetime | None
    updated_at: datetime
    created_at: datetime
    created_by: str | None = None
    author_name: str | None = None
    tags: tuple[AppRetentionCandidateTag, ...] = ()


@dataclass(frozen=True)
class AppRetentionCandidateView:
    """One candidate in Billing's preset order hydrated with Dify display and filter metadata."""

    kind: str
    id: str
    name: str
    mode: str
    icon_type: str | None
    icon: str | None
    icon_background: str | None
    status: str
    enabled: bool
    last_run_at: datetime | None
    updated_at: datetime
    created_at: datetime
    created_by: str | None = None
    author_name: str | None = None
    tags: tuple[AppRetentionCandidateTag, ...] = ()


@dataclass(frozen=True)
class AppRetentionAdjustmentView:
    """Console view combining Billing window/selection truth with hydrated Dify candidate details."""

    can_confirm: bool
    status: str
    adjustment_id: str | None
    window_started_at: datetime | None
    deadline_at: datetime | None
    confirmed_at: datetime | None
    limit: int
    total_count: int
    active_count: int
    disabled_count: int
    selected_app_ids: tuple[str, ...]
    selected_agent_ids: tuple[str, ...]
    candidates: tuple[AppRetentionCandidateView, ...]
    phase: str | None = None


class ConfirmAppRetentionAdjustmentGateway(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        account_id: str,
        adjustment_id: str,
        app_ids: list[str],
        agent_ids: list[str],
    ) -> BillingAppRetentionAdjustmentPayload: ...


class CandidateMetadataLoader(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        app_ids: Sequence[str],
        agent_ids: Sequence[str],
    ) -> Mapping[tuple[str, str], AppRetentionCandidateMetadata]: ...


class AppRetentionAdjustmentService:
    """Delegate retention adjustment state to Billing and hydrate candidate display details from Dify."""

    def __init__(
        self,
        *,
        is_enabled: Callable[[], bool],
        get_adjustment: Callable[[str, str], BillingAppRetentionAdjustmentPayload],
        confirm_adjustment: ConfirmAppRetentionAdjustmentGateway,
        load_candidate_metadata: CandidateMetadataLoader,
        invalidate_billing_cache: Callable[[str], None],
    ) -> None:
        self._is_enabled = is_enabled
        self._get_adjustment = get_adjustment
        self._confirm_adjustment = confirm_adjustment
        self._load_candidate_metadata = load_candidate_metadata
        self._invalidate_billing_cache = invalidate_billing_cache

    def _hydrate(
        self,
        *,
        tenant_id: str,
        reply: BillingAppRetentionAdjustmentPayload,
    ) -> AppRetentionAdjustmentView:
        app_ids = [item.id for item in reply.candidates if item.kind == "app"]
        agent_ids = [item.id for item in reply.candidates if item.kind == "agent"]
        metadata_by_key = (
            self._load_candidate_metadata(tenant_id=tenant_id, app_ids=app_ids, agent_ids=agent_ids)
            if app_ids or agent_ids
            else {}
        )
        hydrated_candidates = tuple(
            AppRetentionCandidateView(
                kind=item.kind,
                id=item.id,
                name=meta.name,
                mode=meta.mode,
                icon_type=meta.icon_type,
                icon=meta.icon,
                icon_background=meta.icon_background,
                status=item.status,
                enabled=item.enabled,
                last_run_at=meta.last_run_at,
                updated_at=meta.updated_at,
                created_at=meta.created_at,
                created_by=meta.created_by,
                author_name=meta.author_name,
                tags=meta.tags,
            )
            for item in reply.candidates
            if (meta := metadata_by_key.get((item.kind, item.id))) is not None
        )
        return AppRetentionAdjustmentView(
            can_confirm=reply.can_confirm,
            status=reply.status,
            phase=reply.phase or None,
            adjustment_id=reply.adjustment_id,
            window_started_at=reply.window_started_at,
            deadline_at=reply.deadline_at,
            confirmed_at=reply.confirmed_at,
            limit=reply.limit,
            total_count=reply.total_count,
            active_count=reply.active_count,
            disabled_count=reply.disabled_count,
            selected_app_ids=tuple(reply.selected_app_ids),
            selected_agent_ids=tuple(reply.selected_agent_ids),
            candidates=hydrated_candidates,
        )

    def get_adjustment(self, context: RequestContext) -> AppRetentionAdjustmentView:
        """Fetch the adjustment window and candidate order from Billing, then hydrate details from Dify."""
        if not self._is_enabled():
            raise AppRetentionAdjustmentFeatureDisabledError("App retention adjustment is unavailable.")
        reply = self._get_adjustment(context.active_workspace_id, context.account_id)
        return self._hydrate(tenant_id=context.active_workspace_id, reply=reply)

    def confirm_adjustment(
        self,
        context: RequestContext,
        *,
        adjustment_id: str,
        app_ids: list[str],
        agent_ids: list[str],
    ) -> AppRetentionAdjustmentView:
        """Confirm the owner's one-time retention selection via Billing, clear local cache, and hydrate details."""
        if not self._is_enabled():
            raise AppRetentionAdjustmentFeatureDisabledError("App retention adjustment is unavailable.")
        reply = self._confirm_adjustment(
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            adjustment_id=adjustment_id,
            app_ids=app_ids,
            agent_ids=agent_ids,
        )
        if reply.phase != "pre_renewal":
            self._invalidate_billing_cache(context.active_workspace_id)
        return self._hydrate(tenant_id=context.active_workspace_id, reply=reply)
