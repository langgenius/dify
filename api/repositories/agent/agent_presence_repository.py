"""Track active Agent editor tabs in Redis."""

import json
import time
from typing import Any

from extensions.ext_redis import redis_client


class AgentPresenceRepository:
    """Redis heartbeats survive workers; dead tabs disappear within 45 seconds."""

    @staticmethod
    def _key(agent_id: str) -> str:
        """Return the deployment-prefixed Redis key through the shared client."""
        return f"agent_collaboration_presence:{agent_id}"

    def update(self, agent_id: str, sid: str, presence: dict[str, Any]) -> list[dict[str, Any]]:
        """Replace a tab's ephemeral location and refresh this room's expiry."""
        key = self._key(agent_id)
        redis_client.hset(key, sid, json.dumps({**presence, "last_seen": time.time()}))
        redis_client.expire(key, 60)
        return self.users(agent_id)

    def remove(self, agent_id: str, sid: str) -> list[dict[str, Any]]:
        """Delete just one socket entry and return the remaining active editors."""
        redis_client.hdel(self._key(agent_id), sid)
        return self.users(agent_id)

    def users(self, agent_id: str) -> list[dict[str, Any]]:
        """Prune stale session entries and exclude heartbeat timestamps from UI data."""
        key = self._key(agent_id)
        users: list[dict[str, Any]] = []
        for sid, raw in redis_client.hgetall(key).items():
            value = json.loads(raw)
            if value.pop("last_seen", 0) > time.time() - 45:
                users.append(value)
            else:
                # A heartbeat racing with pruning must not lose its fresh entry.
                redis_client.eval(
                    "if redis.call('HGET', KEYS[1], ARGV[1]) == ARGV[2] then "
                    "return redis.call('HDEL', KEYS[1], ARGV[1]) end return 0",
                    1,
                    key,
                    sid,
                    raw,
                )
        return users
