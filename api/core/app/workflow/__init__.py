"""Workflow integration; file I/O must not initialize the node registry."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.workflow.node_factory import DifyNodeFactory

__all__ = ["DifyNodeFactory"]


def __getattr__(name: str) -> type[DifyNodeFactory]:
    """Preserve the factory export without importing it for file-only consumers."""
    if name == "DifyNodeFactory":
        from core.workflow.node_factory import DifyNodeFactory

        return DifyNodeFactory
    raise AttributeError(name)
