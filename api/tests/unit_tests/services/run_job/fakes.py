"""In-memory fakes shared by the run job tests."""

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass
class InMemoryRedis:
    """Implements only the Redis methods RedisRunJobStore calls; expires lists every EXPIRE written."""

    # Redis TTL's answer for a key that does not exist.
    MISSING_TTL = -2

    values: dict[str, str] = field(default_factory=dict)
    hashes: dict[str, dict[str, str]] = field(default_factory=dict)
    ttls: dict[str, int] = field(default_factory=dict)
    expires: list[tuple[str, int]] = field(default_factory=list)

    def set(self, name: str, value: str, ex: int | None = None) -> bool:
        self.values[name] = value
        if ex is not None:
            self.ttls[name] = ex
        return True

    def hset(self, name: str, *, mapping: Mapping[str, str]) -> int:
        self.hashes.setdefault(name, {}).update(mapping)
        return len(mapping)

    def hgetall(self, name: str) -> dict[bytes, bytes]:
        if name in self.values:
            raise TypeError("WRONGTYPE Operation against a key holding the wrong kind of value")
        return {key.encode(): value.encode() for key, value in self.hashes.get(name, {}).items()}

    def expire(self, name: str, time: int) -> bool:
        exists = name in self.hashes or name in self.values
        if exists:
            self.ttls[name] = time
            self.expires.append((name, time))
        return exists

    def ttl(self, name: str) -> int:
        if name not in self.hashes and name not in self.values:
            return self.MISSING_TTL
        return self.ttls[name]

    def hsetnx(self, name: str, key: str, value: str) -> int:
        fields = self.hashes.setdefault(name, {})
        if key in fields:
            return 0
        fields[key] = value
        return 1

    def exists(self, *names: str) -> int:
        return sum(name in self.hashes or name in self.values for name in names)

    def delete(self, *names: str) -> int:
        removed = 0
        for name in names:
            removed += self.hashes.pop(name, None) is not None
            removed += self.values.pop(name, None) is not None
            self.ttls.pop(name, None)
        return removed
