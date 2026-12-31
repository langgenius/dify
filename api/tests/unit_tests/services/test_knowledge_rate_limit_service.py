import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.dataset import RateLimitLog
from services.entities.feature_entities import KnowledgeRateLimitModel
from services.knowledge_rate_limit_service import KnowledgeRateLimitExceededError, enforce_knowledge_rate_limit

TENANT_ID = "11111111-1111-1111-1111-111111111111"


class _RecordingRedis:
    def __init__(self, count: int) -> None:
        self.count = count
        self.added: list[tuple[str | bytes, dict[str | bytes | int | float, float | int | str | bytes]]] = []

    def zadd(self, name: str | bytes, mapping: dict[str | bytes | int | float, float | int | str | bytes]) -> int:
        self.added.append((name, mapping))
        return len(mapping)

    def zremrangebyscore(self, name: str | bytes, min: float | str, max: float | str) -> int:
        _ = name, min, max
        return 0

    def zcard(self, name: str | bytes) -> int:
        _ = name
        return self.count


def _rate_limit(limit: int) -> KnowledgeRateLimitModel:
    return KnowledgeRateLimitModel(enabled=True, limit=limit, subscription_plan="team")


def test_over_limit_request_logs_an_audit_row_through_the_session_factory(sqlite_session: Session) -> None:
    redis = _RecordingRedis(count=3)

    with pytest.raises(KnowledgeRateLimitExceededError):
        enforce_knowledge_rate_limit(
            TENANT_ID,
            session=sqlite_session,
            redis=redis,
            get_knowledge_rate_limit=lambda _tenant_id: _rate_limit(limit=2),
        )

    sqlite_session.commit()
    logs = sqlite_session.scalars(select(RateLimitLog)).all()
    assert [(log.tenant_id, log.operation, log.subscription_plan) for log in logs] == [
        (TENANT_ID, "knowledge", "team"),
    ]


def test_request_within_limit_does_not_write_an_audit_row(sqlite_session: Session) -> None:
    redis = _RecordingRedis(count=2)

    enforce_knowledge_rate_limit(
        TENANT_ID,
        session=sqlite_session,
        redis=redis,
        get_knowledge_rate_limit=lambda _tenant_id: _rate_limit(limit=2),
    )

    assert sqlite_session.scalars(select(RateLimitLog)).all() == []
    assert [name for name, _mapping in redis.added] == [f"rate_limit_{TENANT_ID}"]


def test_disabled_rate_limit_returns_before_touching_redis(sqlite_session: Session) -> None:
    redis = _RecordingRedis(count=100)

    enforce_knowledge_rate_limit(
        TENANT_ID,
        session=sqlite_session,
        redis=redis,
        get_knowledge_rate_limit=lambda _tenant_id: KnowledgeRateLimitModel(enabled=False),
    )

    assert redis.added == []
