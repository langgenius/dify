"""Typed domain errors for pluggable AgentLoop sandbox backends."""

from __future__ import annotations


class SandboxError(RuntimeError):
    """Base error for AgentLoop sandbox backend operations."""


class SandboxCreateError(SandboxError):
    """Raised when provisioning a new sandbox instance fails."""


class SandboxAcquireError(SandboxError):
    """Raised when connecting to or waking an existing sandbox fails."""


class SandboxLostError(SandboxAcquireError):
    """Raised when an existing sandbox is confirmed expired or deleted."""


class SandboxDestroyError(SandboxError):
    """Raised when destroying a sandbox or snapshot fails."""


class SandboxSnapshotError(SandboxError):
    """Raised when capturing or restoring a sandbox home snapshot fails."""


class SandboxSnapshotTooLargeError(SandboxSnapshotError):
    """Raised when a sandbox home snapshot exceeds backend size limits."""


__all__ = [
    "SandboxAcquireError",
    "SandboxCreateError",
    "SandboxDestroyError",
    "SandboxError",
    "SandboxLostError",
    "SandboxSnapshotError",
    "SandboxSnapshotTooLargeError",
]
