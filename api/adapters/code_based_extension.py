"""Load trusted deployment packages once and keep executable classes out of Console reads."""

import importlib.util
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from core.external_data_tool.base import ExternalDataTool
from core.moderation.base import Moderation
from runtime_contracts.code_based_extension import Extensible, ExtensionMetadata, ExtensionModule

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Registration:
    metadata: ExtensionMetadata
    implementation: type[Extensible]
    position: int | None  # Custom extensions follow all positioned builtins.


def _load(package: str, directory: Path, base: type[Extensible]) -> _Registration | None:
    """Load a candidate in a trusted package, skipping incomplete entries and propagating load errors."""
    name = directory.name
    files = {path.name for path in directory.iterdir()}
    if f"{name}.py" not in files:
        logger.warning("Missing %s.py file in %s, Skip.", name, directory)
        return None

    position = None
    if "__builtin__" in files:
        marker = directory / "__builtin__"
        position = int(marker.read_text(encoding="utf-8").strip()) if marker.exists() else 0

    module_name = f"{package}.{name}.{name}"
    spec = importlib.util.find_spec(module_name)
    if not spec or not spec.loader:
        raise ImportError(f"Failed to load module {module_name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    implementations = [
        obj for obj in vars(module).values() if isinstance(obj, type) and issubclass(obj, base) and obj is not base
    ]
    if not implementations:
        logger.warning("Missing subclass of %s in %s, Skip.", base.__name__, module_name)
        return None

    # Prefer the extension defined here over its imported parent, but allow pure re-exports.
    implementation = next((cls for cls in implementations if cls.__module__ == module_name), implementations[0])

    schema = {}
    if position is None:
        path = directory / "schema.json"
        if not path.exists():
            logger.warning("Missing schema.json file in %s, Skip.", directory)
            return None
        schema = json.loads(path.read_text(encoding="utf-8"))

    return _Registration(
        ExtensionMetadata(
            name=name, builtin=position is not None, label=schema.get("label"), form_schema=schema.get("form_schema")
        ),
        implementation,
        position,
    )


def scan_extensions(base: type[Extensible]) -> dict[str, _Registration]:
    """Scan the base class package in discovery order, putting positioned builtins first.

    Invalid package, module or schema data aborts initialization as before.
    """
    package = base.__module__.rpartition(".")[0]
    try:
        spec = importlib.util.find_spec(package)
        if not spec or not spec.origin:
            raise ImportError(f"Could not find package {package}")
        entries = [
            entry
            for directory in Path(spec.origin).parent.iterdir()
            if not directory.name.startswith("__") and directory.is_dir()
            if (entry := _load(package, directory, base)) is not None
        ]
    except Exception:
        logger.exception("Error scanning extensions")
        raise

    entries.sort(key=lambda entry: (entry.position is None, entry.position))
    return {entry.metadata.name: entry for entry in entries}


class ExtensionRegistry:
    """One deployment catalog serves runtime factories and read-only discovery."""

    def __init__(self) -> None:
        """Start empty until application startup loads the configured packages."""
        self._modules: dict[str, dict[str, _Registration]] = {}

    def init(self) -> None:
        """Scan both runtime packages at startup and propagate discovery failures."""
        for base in (Moderation, ExternalDataTool):
            self._modules[base.module.value] = scan_extensions(base)

    def module_extensions(self, module: str) -> tuple[ExtensionMetadata, ...]:
        """Read ordered metadata without invoking extensions. Unknown modules have no entries."""
        return tuple(entry.metadata for entry in self._modules.get(module, {}).values())

    def extension_class(self, module: ExtensionModule, extension_name: str) -> type:
        """Resolve a runtime class by module and name, preserving each missing-entry error."""
        entries = self._modules.get(module.value)
        if not entries:
            raise ValueError(f"Extension Module {module} not found")
        if extension_name not in entries:
            raise ValueError(f"Extension {extension_name} not found")
        return entries[extension_name].implementation
