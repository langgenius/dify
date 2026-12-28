"""Use cases of the overview of an Agent Knowledge Base."""

from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceAccess, authorize_request
from services.knowledge_fs.space_overview.contracts import (
    ActivityFilter,
    ActivityPage,
    AttentionList,
    BaseStats,
    CountComparison,
    Health,
    Inventory,
    KnowledgeFSOverviewWindow,
    LinkedApps,
    OverviewStats,
    QueryOutcomes,
    RateComparison,
    SpaceOverviewGateway,
)


class SpaceOverviewService:
    def __init__(self, *, space_access: SpaceAccess, gateway: SpaceOverviewGateway, linked_apps: LinkedApps) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._linked_apps = linked_apps

    def get_stats(
        self, *, context: RequestContext, control_space_id: str, window: KnowledgeFSOverviewWindow
    ) -> OverviewStats:
        """The headline numbers over ``window``, with the apps Dify links to the knowledge base."""
        stats = self._gateway.get_stats(
            grant=authorize_request(
                self._space_access, context, control_space_id, KnowledgeFSOperation.GET_OVERVIEW_STATS
            )
        )
        outcomes = self._gateway.get_query_outcomes(
            grant=authorize_request(
                self._space_access, context, control_space_id, KnowledgeFSOperation.GET_OVERVIEW_QUERY_OUTCOMES
            ),
            window=window,
        )
        linked_apps = self._linked_apps.count_active(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
        )
        return _overview_stats(stats=stats, outcomes=outcomes, linked_apps=linked_apps)

    def get_query_outcomes(
        self, *, context: RequestContext, control_space_id: str, window: KnowledgeFSOverviewWindow
    ) -> QueryOutcomes:
        return self._gateway.get_query_outcomes(
            grant=authorize_request(
                self._space_access, context, control_space_id, KnowledgeFSOperation.GET_OVERVIEW_QUERY_OUTCOMES
            ),
            window=window,
        )

    def get_inventory(self, *, context: RequestContext, control_space_id: str) -> Inventory:
        return self._gateway.get_inventory(
            grant=authorize_request(
                self._space_access, context, control_space_id, KnowledgeFSOperation.GET_OVERVIEW_INVENTORY
            )
        )

    def list_attention(
        self, *, context: RequestContext, control_space_id: str, include_dismissed: bool, limit: int
    ) -> AttentionList:
        return self._gateway.list_attention(
            grant=authorize_request(
                self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_OVERVIEW_ATTENTION
            ),
            include_dismissed=include_dismissed,
            limit=limit,
        )

    def list_activity(
        self, *, context: RequestContext, control_space_id: str, activity_filter: ActivityFilter
    ) -> ActivityPage:
        return self._gateway.list_activity(
            grant=authorize_request(
                self._space_access, context, control_space_id, KnowledgeFSOperation.LIST_OVERVIEW_ACTIVITY
            ),
            activity_filter=activity_filter,
        )

    def get_health(self, *, context: RequestContext, control_space_id: str) -> Health:
        return self._gateway.get_health(
            grant=authorize_request(
                self._space_access, context, control_space_id, KnowledgeFSOperation.GET_OVERVIEW_HEALTH
            )
        )


def _overview_stats(*, stats: BaseStats, outcomes: QueryOutcomes, linked_apps: int) -> OverviewStats:
    current_queries = outcomes.current.query_count
    previous_queries = outcomes.previous.query_count
    query_change = None if previous_queries == 0 else (current_queries - previous_queries) / previous_queries
    latest_sync = stats.current.latest_source_sync_at
    freshness_seconds = (
        None if latest_sync is None else max(0, int((outcomes.generated_at - latest_sync).total_seconds()))
    )
    return OverviewStats(
        answer_rate=RateComparison(
            change_percentage_points=(outcomes.current.answer_rate - outcomes.previous.answer_rate) * 100,
            previous_value=outcomes.previous.answer_rate,
            value=outcomes.current.answer_rate,
        ),
        documents=stats.current.knowledge_count,
        fresh_source_count=stats.current.fresh_source_count,
        freshness_seconds=freshness_seconds,
        generated_at=outcomes.generated_at,
        knowledge_space_id=stats.knowledge_space_id,
        latest_source_sync_at=latest_sync,
        linked_apps=linked_apps,
        queries=CountComparison(change_rate=query_change, previous_value=previous_queries, value=current_queries),
        source_count=stats.current.source_count,
        stale_source_count=stats.current.stale_source_count,
        window=outcomes.window,
    )
