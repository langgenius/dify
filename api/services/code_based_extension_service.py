"""Query deployment-wide metadata after Console account admission."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ExtensionMetadata:
    """Registry metadata with absent labels and form schemas represented by None."""

    name: str
    builtin: bool
    label: dict[str, Any] | None = None
    form_schema: list[dict[str, Any]] | None = None


@dataclass(frozen=True, slots=True)
class CodeBasedExtensionService:
    """The catalog supplies ordered metadata without loading executable classes."""

    lookup: Callable[[str], tuple[ExtensionMetadata, ...]]

    def list_extensions(self, module: str) -> tuple[ExtensionMetadata, ...]:
        """Return custom extensions in registry order and propagate lookup errors for missing modules.

        An installed module containing only builtins is valid and yields no items.
        """
        return tuple(entry for entry in self.lookup(module) if not entry.builtin)
