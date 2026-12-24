"""An in-memory store for one-shot calls."""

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

    def remove(self, call_id: str) -> bool:
        return self.records.pop(call_id, None) is not None
