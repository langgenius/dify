"""An in-memory store for one-shot calls, with the same compare-and-replace rule as the Redis one."""

from __future__ import annotations

from datetime import timedelta


class MemoryOneShotCallStore:
    def __init__(self) -> None:
        self.records: dict[str, bytes] = {}
        self.lives: dict[str, timedelta] = {}

    def create(self, call_id: str, sealed: bytes, *, life: timedelta) -> None:
        self.records[call_id] = sealed
        self.lives[call_id] = life

    def get(self, call_id: str) -> bytes | None:
        return self.records.get(call_id)

    def replace(self, call_id: str, *, expected: bytes, sealed: bytes) -> bool:
        if self.records.get(call_id) != expected:
            return False
        self.records[call_id] = sealed
        return True

    def remove(self, call_id: str, *, expected: bytes) -> bool:
        if self.records.get(call_id) != expected:
            return False
        del self.records[call_id]
        return True
