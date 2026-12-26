from collections.abc import Callable


class PreviewRedis:
    """In-memory expiring strings with atomic compare-and-swap, returning bytes like redis-py."""

    def __init__(self) -> None:
        self.now = 0
        self.values: dict[str, tuple[bytes, int]] = {}

    def set(self, name: str, value: str, *, ex: int) -> None:
        self.values[name] = value.encode(), self.now + ex

    def get(self, name: str) -> bytes | None:
        entry = self.values.get(name)
        return entry[0] if entry and self.now < entry[1] else None

    def register_script(self, script: str) -> Callable[..., int]:
        _ = script

        def compare_and_swap(*, keys: list[str], args: list[str | bytes]) -> int:
            (key,) = keys
            expected = args[0].encode() if isinstance(args[0], str) else args[0]
            if self.get(key) != expected:
                return 0
            if len(args) == 1:
                del self.values[key]
            else:
                assert isinstance(args[1], str)
                self.values[key] = args[1].encode(), self.values[key][1]
            return 1

        return compare_and_swap
