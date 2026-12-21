"""In-memory Redis command handling for tests that patch the client's ``execute_command``."""

from fnmatch import fnmatchcase
from hashlib import sha1
from operator import itemgetter

from redis import RedisError
from redis.lock import Lock


def _as_bytes(value: object) -> bytes:
    return value if isinstance(value, bytes) else str(value).encode()


class RedisCommandEmulator:
    """Serve the string, list and sorted-set commands the tested stores send."""

    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.lists: dict[str, list[bytes]] = {}
        self.sorted_sets: dict[str, dict[str, float]] = {}
        self.failing: set[str] = set()

    def __call__(self, command: str, *args: object, **_kwargs: object) -> object:
        if command in self.failing:
            raise RedisError(f"{command} unavailable")
        key = str(args[0]) if args else ""
        if command == "EVALSHA":
            from services.account import adapters

            digest, count, raw_key, *values = args
            assert count == 1
            key = str(raw_key)
            if digest in {
                sha1(adapters._RELEASE_INVITATION_ACCEPTANCE_LUA.encode()).hexdigest(),
                sha1(Lock.LUA_RELEASE_SCRIPT.encode()).hexdigest(),
            }:
                if self.values.get(key) != _as_bytes(values[0]):
                    return 0
                del self.values[key]
                return 1
            if digest == sha1(adapters._REVOKE_ACCEPTED_INVITATION_SUBJECT_LUA.encode()).hexdigest():
                if self.values.get(key) not in (None, b"revoked", _as_bytes(values[0])):
                    return 0
            else:
                assert digest == sha1(adapters._REVOKE_INVITATION_SUBJECT_LUA.encode()).hexdigest()
            self.values[key] = b"revoked"
            return 1
        if command == "GET":
            return self.values.get(key)
        if command in {"SETEX", "SET"}:
            if command == "SET" and "NX" in args and key in self.values:
                return None
            value = args[2] if command == "SETEX" else args[1]
            self.values[key] = _as_bytes(value)
            return b"OK"
        if command == "DEL":
            return sum(int(self.values.pop(str(name), None) is not None) for name in args)
        if command == "SCAN":
            pattern = "*"
            for index, arg in enumerate(args):
                token = arg.decode() if isinstance(arg, bytes) else str(arg)
                if token.upper() == "MATCH" and index + 1 < len(args):
                    raw_pattern = args[index + 1]
                    pattern = raw_pattern.decode() if isinstance(raw_pattern, bytes) else str(raw_pattern)
                    break
            matched = [name.encode() for name in self.values if fnmatchcase(name, pattern)]
            return 0, matched
        if command == "LPUSH":
            entries = self.lists.setdefault(key, [])
            for value in args[1:]:
                entries.insert(0, _as_bytes(value))
            return len(entries)
        if command == "RPOP":
            entries = self.lists.get(key, [])
            return entries.pop() if entries else None
        if command == "PTTL":
            return 3_600_000 if key in self.values else -2
        if command == "ZADD":
            members = self.sorted_sets.setdefault(key, {})
            pairs = args[1:]
            members.update({str(pairs[i + 1]): float(str(pairs[i])) for i in range(0, len(pairs), 2)})
            return 1
        if command == "ZREM":
            return int(self.sorted_sets.get(key, {}).pop(str(args[1]), None) is not None)
        if command == "ZREMRANGEBYSCORE":
            members = self.sorted_sets.get(key, {})
            maximum = float(str(args[2]))
            self.sorted_sets[key] = {member: score for member, score in members.items() if score > maximum}
            return 0
        if command == "ZRANGEBYSCORE":
            minimum = str(args[1])
            members = self.sorted_sets.get(key, {})
            entries = sorted(members.items(), key=itemgetter(1))
            if minimum.startswith("("):
                entries = [(member, score) for member, score in entries if score > float(minimum[1:])]
            return [(member.encode(), score) for member, score in entries]
        if command == "EXPIRE":
            return 1
        raise AssertionError(f"unexpected Redis command {command}")
