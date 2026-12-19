"""Exercise real package discovery without altering the production registry."""

from pathlib import Path

import pytest

from adapters.code_based_extension import ExtensionRegistry, scan_extensions
from core.external_data_tool.base import ExternalDataTool
from core.moderation.base import Moderation
from runtime_contracts.code_based_extension import Extensible, ExtensionModule


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Expose a temporary package containing custom implementations for this scan only."""
    root = tmp_path / f"test_catalog_{tmp_path.name}"
    root.mkdir()
    (root / "__init__.py").touch()
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(Extensible, "__module__", f"{root.name}.base")
    return root


def _candidate(root: Path, name: str) -> Path:
    """Install a minimal concrete implementation in a new subdirectory."""
    directory = root / name
    directory.mkdir()
    (directory / f"{name}.py").write_text(
        "from runtime_contracts.code_based_extension import Extensible\nclass Custom(Extensible): pass\n"
    )
    return directory


def test_scan_extensions(package: Path) -> None:
    """Order builtins by position, validate custom schema, and skip incomplete packages."""
    (_candidate(package, "custom") / "schema.json").write_text(
        '{"label": {"en": "Custom"}, "form_schema": [{"variable": "key"}]}'
    )
    (_candidate(package, "second") / "__builtin__").write_text("2")
    (_candidate(package, "first") / "__builtin__").write_text("1")
    (_candidate(package, "dangling") / "__builtin__").symlink_to("missing")
    _candidate(package, "incomplete")
    (package / "empty").mkdir()
    (_candidate(package, "unrelated") / "unrelated.py").write_text("class Other: pass")
    (_candidate(package, "__hidden") / "__hidden.py").write_text("raise RuntimeError")

    entries = scan_extensions(Extensible)

    assert list(entries) == ["dangling", "first", "second", "custom"]
    assert entries["first"].metadata.builtin
    custom = entries["custom"]
    assert not custom.metadata.builtin
    assert custom.metadata.label == {"en": "Custom"}
    assert custom.metadata.form_schema == [{"variable": "key"}]
    instance = custom.implementation("tenant", {"key": "value"})
    assert instance.tenant_id == "tenant"
    assert instance.config == {"key": "value"}


def test_local_extension_overrides_imported_parent_and_reexports_still_work(package: Path) -> None:
    """An imported base implementation must not shadow the configured extension."""
    (package / "shared.py").write_text(
        "from runtime_contracts.code_based_extension import Extensible\nclass Shared(Extensible): pass\n"
    )
    for name in ("derived", "reexport"):
        directory = _candidate(package, name)
        (directory / "schema.json").write_text("{}")
        body = "from ..shared import Shared\n"
        if name == "derived":
            body += "class Derived(Shared): pass\n"
        (directory / f"{name}.py").write_text(body)

    entries = scan_extensions(Extensible)
    assert entries["derived"].implementation.__bases__ == (entries["reexport"].implementation,)


def test_missing_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unavailable base package fails initialization."""
    monkeypatch.setattr(Extensible, "__module__", "unavailable_extension_package.base")
    with pytest.raises(ImportError, match="Could not find package"):
        scan_extensions(Extensible)


def test_module_import_failure(package: Path) -> None:
    """Failures inside an extension must abort startup."""
    (_candidate(package, "broken") / "broken.py").write_text('raise RuntimeError("broken module")')
    with pytest.raises(RuntimeError, match="broken module"):
        scan_extensions(Extensible)


def test_registry_runtime_and_metadata() -> None:
    """The same registration supplies runtime classes and ordered public metadata."""
    registry = ExtensionRegistry()
    with pytest.raises(ValueError, match="Extension Module moderation not found"):
        registry.extension_class(ExtensionModule.MODERATION, "api")
    registry.init()
    for base in (Moderation, ExternalDataTool):
        entries = registry.module_extensions(base.module.value)
        assert any(item.name == "api" and item.builtin for item in entries)
        assert issubclass(registry.extension_class(base.module, "api"), base)
    assert registry.module_extensions("unknown") == ()
    with pytest.raises(ValueError, match="Extension unknown not found"):
        registry.extension_class(ExtensionModule.MODERATION, "unknown")
