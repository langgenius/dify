"""Cloud knowledge request quota and audit persistence."""

import time
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from extensions.ext_database import db
from extensions.ext_redis import redis_client
from models.dataset import RateLimitLog
from services.entities.feature_entities import KnowledgeRateLimitModel
from services.feature_service import FeatureService


class KnowledgeRateLimitExceededError(Exception):
    """The workspace has exhausted its knowledge request quota."""


class KnowledgeRateLimitRedis(Protocol):
    """Redis sorted-set operations used by the knowledge request sliding window."""

    def zadd(self, name: str | bytes, mapping: dict[str | bytes | int | float, float | int | str | bytes]) -> Any: ...

    def zremrangebyscore(self, name: str | bytes, min: float | str, max: float | str) -> Any: ...

    def zcard(self, name: str | bytes) -> Any: ...


def enforce_knowledge_rate_limit(
    tenant_id: str,
    *,
    redis: KnowledgeRateLimitRedis | None = None,
    session_maker: sessionmaker[Session] | None = None,
    get_knowledge_rate_limit: Callable[[str], KnowledgeRateLimitModel] | None = None,
) -> None:
    """Record one knowledge request and reject it when the workspace is over its per-minute quota.

    The audit row for a rejected request is written in its own short-lived session, so the
    caller's request-scoped session is never flushed or committed here. Each dependency can be
    passed in explicitly; omitted ones fall back to the process-wide clients.
    """
    redis = redis or redis_client
    get_knowledge_rate_limit = get_knowledge_rate_limit or FeatureService.get_knowledge_rate_limit

    knowledge_rate_limit = get_knowledge_rate_limit(tenant_id)
    if not knowledge_rate_limit.enabled:
        return

    current_time = int(time.time() * 1000)
    key = f"rate_limit_{tenant_id}"

    redis.zadd(key, {current_time: current_time})

    redis.zremrangebyscore(key, 0, current_time - 60000)

    request_count = redis.zcard(key)

    if request_count > knowledge_rate_limit.limit:
        # add ratelimit record
        rate_limit_log = RateLimitLog(
            tenant_id=tenant_id,
            subscription_plan=knowledge_rate_limit.subscription_plan,
            operation="knowledge",
        )
        audit_session_maker = session_maker or sessionmaker(bind=db.engine, expire_on_commit=False)
        with audit_session_maker.begin() as session:
            session.add(rate_limit_log)
        raise KnowledgeRateLimitExceededError(
            "Sorry, you have reached the knowledge base request rate limit of your subscription."
        )
