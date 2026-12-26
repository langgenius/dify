"""Detached target shared by Console app, Agent and log operations."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AppReference:
    id: str
    name: str
    mode: str
    bound_agent_id: str | None
