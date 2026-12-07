import re

from configs import dify_config

type RedisKeyArg = str | bytes | bytearray | memoryview

_REDIS_GLOB_SPECIAL_RE = re.compile(r"([\\*?\[\]])")


def normalize_redis_key_prefix(prefix: str | None) -> str:
    """Normalize the configured Redis key prefix for consistent runtime use."""
    if prefix is None:
        return ""
    return prefix.strip()


def get_redis_key_prefix() -> str:
    """Read and normalize the current Redis key prefix from config."""
    return normalize_redis_key_prefix(dify_config.REDIS_KEY_PREFIX)


def serialize_redis_name(name: str, prefix: str | None = None) -> str:
    """Convert a logical Redis name into the physical name used in Redis."""
    normalized_prefix = get_redis_key_prefix() if prefix is None else normalize_redis_key_prefix(prefix)
    if not normalized_prefix:
        return name
    return f"{normalized_prefix}:{name}"


def _prepend_redis_prefix(name: RedisKeyArg, prefix: str) -> str | bytes:
    """Prepend a nonempty prefix and separator, preserving text and binary key semantics."""
    if isinstance(name, str):
        return f"{prefix}:{name}"
    return f"{prefix}:".encode() + (name if isinstance(name, bytes) else bytes(name))


def serialize_redis_name_arg(name: RedisKeyArg, prefix: str | None = None) -> RedisKeyArg:
    """Use config for None; an empty prefix preserves name, while prefixed binary keys become bytes."""
    normalized_prefix = get_redis_key_prefix() if prefix is None else normalize_redis_key_prefix(prefix)
    return _prepend_redis_prefix(name, normalized_prefix) if normalized_prefix else name


def serialize_redis_name_args(names: tuple[RedisKeyArg, ...], prefix: str | None = None) -> tuple[RedisKeyArg, ...]:
    """Map logical keys to physical names in order, or return the tuple unchanged without a prefix."""
    normalized_prefix = get_redis_key_prefix() if prefix is None else normalize_redis_key_prefix(prefix)
    if not normalized_prefix:
        return names
    return tuple(_prepend_redis_prefix(name, normalized_prefix) for name in names)


def deserialize_redis_name_arg(name: str | bytes, prefix: str | None = None) -> str | bytes:
    """Remove at most one configured namespace from a Redis result, preserving str or bytes."""
    normalized_prefix = get_redis_key_prefix() if prefix is None else normalize_redis_key_prefix(prefix)
    if not normalized_prefix:
        return name
    namespace = f"{normalized_prefix}:"
    return name.removeprefix(namespace) if isinstance(name, str) else name.removeprefix(namespace.encode())


def _escape_redis_glob(value: str) -> str:
    """Escape Redis glob metacharacters so matching treats the input as literal text."""
    return _REDIS_GLOB_SPECIAL_RE.sub(r"\\\1", value)


def serialize_redis_match_pattern(match: RedisKeyArg | None, prefix: str | None = None) -> RedisKeyArg | None:
    """Match within the literal prefix (None matches all); without a prefix return match unchanged.

    Prefixes on shared Redis must be distinct and never start with another prefix followed by ':'.
    """
    normalized_prefix = get_redis_key_prefix() if prefix is None else normalize_redis_key_prefix(prefix)
    if not normalized_prefix:
        return match
    return _prepend_redis_prefix("*" if match is None else match, _escape_redis_glob(normalized_prefix))
