"""Where the open editors' replacement ids and draft stamps are kept."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final, Protocol

from sqlalchemy.orm import Session, sessionmaker

from repositories.workflow.version_repository import find_draft_workflow
from services.app.open_editors import DraftStamp

_KEY: Final = "draft_replacement:{app_id}"
# Longer than a page stays open. A page that outlives it loads the saved draft once more than it has to.
_LIFE: Final = timedelta(days=30)


class ReplacementRedis(Protocol):
    """The Redis calls the store makes; RedisClientWrapper satisfies it."""

    def get(self, name: str) -> Any: ...
    def setex(self, name: str, time: int | timedelta, value: Any) -> Any: ...
    def delete(self, *names: str) -> Any: ...


class RedisReplacementIds:
    """Precondition: ``redis_client`` returns bytes."""

    def __init__(self, *, redis_client: ReplacementRedis) -> None:
        self._redis = redis_client

    def get(self, app_id: str) -> str | None:
        saved: bytes | None = self._redis.get(_KEY.format(app_id=app_id))
        return None if saved is None else saved.decode()

    def put(self, app_id: str, replacement_id: str) -> None:
        self._redis.setex(_KEY.format(app_id=app_id), _LIFE, replacement_id)

    def remove(self, app_id: str) -> None:
        self._redis.delete(_KEY.format(app_id=app_id))


class SQLAlchemyDraftStamps:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def find(self, *, workspace_id: str, app_id: str) -> DraftStamp | None:
        with self._session_factory() as session:
            draft = find_draft_workflow(session, tenant_id=workspace_id, app_id=app_id)
            return None if draft is None else DraftStamp(graph_hash=draft.unique_hash, updated_at=draft.updated_at)
