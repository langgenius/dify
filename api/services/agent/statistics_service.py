"""Compute Agent monitoring metrics from detached, account-local daily aggregates."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal

from machinery.context import RequestContext
from services.agent.observability_contracts import AgentStatisticsAggregate, AgentStatisticsQuery, AgentStatisticsStore


@dataclass(frozen=True, slots=True)
class AgentStatisticsMetrics:
    """Monitoring totals and rates for a day or the full requested period."""

    total_messages: int
    total_conversations: int
    total_end_users: int
    total_tokens: int
    total_price: str
    currency: str
    average_session_interactions: float
    average_response_time: float
    tokens_per_second: float
    user_satisfaction_rate: float


@dataclass(frozen=True, slots=True)
class AgentStatisticsReport:
    """The selected source's period totals and chronological daily metrics."""

    source: str
    summary: AgentStatisticsMetrics
    daily: tuple[tuple[str, AgentStatisticsMetrics], ...]


def _aggregate(rows: Collection[AgentStatisticsAggregate]) -> AgentStatisticsAggregate:
    """Sum source-day counts and weight latency by messages without rounding.

    Conversation and user counts are distinct within each source-day only.
    An empty interval contributes zero to every metric.
    """
    messages = sum(row.message_count for row in rows)
    weighted_latency = sum(row.avg_latency * row.message_count for row in rows)
    return AgentStatisticsAggregate(
        message_count=messages,
        conversation_count=sum(row.conversation_count for row in rows),
        end_user_count=sum(row.end_user_count for row in rows),
        token_count=sum(row.token_count for row in rows),
        total_price=sum((row.total_price for row in rows), Decimal(0)),
        avg_latency=weighted_latency / messages if messages else 0,
        latency_sum=sum(row.latency_sum for row in rows),
        answer_tokens=sum(row.answer_tokens for row in rows),
        like_count=sum(row.like_count for row in rows),
    )


def _merge_by_day(
    first: Mapping[str, AgentStatisticsAggregate], second: Mapping[str, AgentStatisticsAggregate]
) -> dict[str, AgentStatisticsAggregate]:
    """Combine matching local dates, keeping dates present in only one input in chronological order."""
    return {
        day: _aggregate([source[day] for source in (first, second) if day in source])
        for day in sorted(first.keys() | second.keys())
    }


def _metrics(row: AgentStatisticsAggregate) -> AgentStatisticsMetrics:
    """Convert one aggregate to Console units and rates, using zero for empty denominators."""
    return AgentStatisticsMetrics(
        total_messages=row.message_count,
        total_conversations=row.conversation_count,
        total_end_users=row.end_user_count,
        total_tokens=row.token_count,
        total_price=str(row.total_price),
        currency="USD",
        average_session_interactions=round(row.message_count / row.conversation_count, 2)
        if row.conversation_count
        else 0,
        average_response_time=round(row.avg_latency * 1000, 4),
        tokens_per_second=round(row.answer_tokens / row.latency_sum, 4) if row.latency_sum else 0,
        user_satisfaction_rate=round(row.like_count * 100 / row.message_count, 2) if row.message_count else 0,
    )


class AgentStatisticsService:
    """Build the monitoring report after the workspace-scoped read has completed."""

    def __init__(self, *, store: AgentStatisticsStore) -> None:
        self._store = store

    def summary(self, context: RequestContext, agent_id: str, query: AgentStatisticsQuery) -> AgentStatisticsReport:
        """Return the admitted Agent's report, propagating lookup and filter errors from the store."""
        rows = self._store.read_daily_statistics(context, agent_id, query)
        # Preserve the order of weighted averages at rounding boundaries.
        workflows = _merge_by_day(rows.workflow, rows.chatflow)
        daily = _merge_by_day(rows.webapp, workflows)
        totals = _aggregate(daily.values())
        if rows.total_end_users is not None:
            # The card reports unique people over the range, not a sum of daily uniques.
            totals = replace(totals, end_user_count=rows.total_end_users)
        return AgentStatisticsReport(
            source=query.source or "all",
            summary=_metrics(totals),
            daily=tuple((day, _metrics(row)) for day, row in daily.items()),
        )
