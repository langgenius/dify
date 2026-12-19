"""Query deployment-wide metadata after Console account admission."""

from collections.abc import Callable
from dataclasses import dataclass

from runtime_contracts.code_based_extension import ExtensionMetadata


@dataclass(frozen=True, slots=True)
class CodeBasedExtensionService:
    """The catalog supplies ordered metadata without loading executable classes."""

    lookup: Callable[[str], tuple[ExtensionMetadata, ...]]

    def list_extensions(self, module: str) -> tuple[ExtensionMetadata, ...]:
        """Return custom extensions in registry order or reject a missing module.

        An installed module containing only builtins is valid and yields no items.
        """
        entries = self.lookup(module)
        if not entries:
            raise ValueError(f"Extension Module {module} not found")
        return tuple(entry for entry in entries if not entry.builtin)
