import importlib
import importlib.util
import json
import sys
from importlib.machinery import ModuleSpec
from pathlib import Path
from unittest.mock import patch

import pytest

from core.extension.extensible import Extensible


def _make_extension_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pkg_name: str
) -> tuple[Path, type[Extensible]]:
    pkg_dir = tmp_path / pkg_name
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "base.py").write_text(
        "from core.extension.extensible import Extensible\nclass DummyBase(Extensible):\n    pass\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    base_mod = importlib.import_module(f"{pkg_name}.base")
    return pkg_dir, base_mod.DummyBase


def _cleanup_modules(pkg_name: str) -> None:
    for name in [m for m in sys.modules if m == pkg_name or m.startswith(f"{pkg_name}.")]:
        sys.modules.pop(name, None)


class TestExtensible:
    def test_scan_extensions_discovers_builtin_and_schema_extensions_sorted_by_position(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pkg_name = "ext_pkg_scan_success"
        try:
            pkg_dir, base_cls = _make_extension_package(tmp_path, monkeypatch, pkg_name)

            # Builtin extension with explicit position
            ext_b = pkg_dir / "ext_b"
            ext_b.mkdir()
            (ext_b / "__builtin__").write_text("10", encoding="utf-8")
            (ext_b / "ext_b.py").write_text(
                f"from {pkg_name}.base import DummyBase\nclass ExtB(DummyBase):\n    pass\n",
                encoding="utf-8",
            )

            # Non-builtin extension with schema.json
            ext_a = pkg_dir / "ext_a"
            ext_a.mkdir()
            (ext_a / "ext_a.py").write_text(
                f"from {pkg_name}.base import DummyBase\nclass ExtA(DummyBase):\n    pass\n",
                encoding="utf-8",
            )
            (ext_a / "schema.json").write_text(
                json.dumps({"label": {"en": "Test"}, "form_schema": [{"name": "field1"}]}),
                encoding="utf-8",
            )

            # Skipped entries: dunder dir, regular file, dir without <name>.py,
            # dir without Extensible subclass, non-builtin without schema.json
            (pkg_dir / "__pycache__").mkdir(exist_ok=True)
            (pkg_dir / "not_a_dir.txt").write_text("ignored", encoding="utf-8")
            (pkg_dir / "missing_py").mkdir()

            no_subclass = pkg_dir / "no_subclass"
            no_subclass.mkdir()
            (no_subclass / "no_subclass.py").write_text("class Other:\n    pass\n", encoding="utf-8")

            missing_schema = pkg_dir / "missing_schema"
            missing_schema.mkdir()
            (missing_schema / "missing_schema.py").write_text(
                f"from {pkg_name}.base import DummyBase\nclass MissingSchema(DummyBase):\n    pass\n",
                encoding="utf-8",
            )

            importlib.invalidate_caches()
            results = base_cls.scan_extensions()

            assert set(results.keys()) == {"ext_b", "ext_a"}
            assert results["ext_b"].builtin is True
            assert results["ext_b"].position == 10
            assert results["ext_b"].extension_class is not None
            assert results["ext_b"].extension_class.__name__ == "ExtB"
            assert results["ext_a"].builtin is False
            assert results["ext_a"].label == {"en": "Test"}
            assert results["ext_a"].form_schema == [{"name": "field1"}]
            assert results["ext_a"].extension_class is not None
            assert results["ext_a"].extension_class.__name__ == "ExtA"
        finally:
            _cleanup_modules(pkg_name)

    def test_scan_extensions_package_not_found(self) -> None:
        with patch("core.extension.extensible.importlib.util.find_spec", return_value=None):
            with pytest.raises(ImportError, match="Could not find package"):
                Extensible.scan_extensions()

    def test_scan_extensions_module_import_error(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        pkg_name = "ext_pkg_import_err"
        try:
            pkg_dir, base_cls = _make_extension_package(tmp_path, monkeypatch, pkg_name)
            ext = pkg_dir / "broken"
            ext.mkdir()
            (ext / "broken.py").write_text("", encoding="utf-8")

            real_find_spec = importlib.util.find_spec

            def fake_find_spec(name: str, package: str | None = None) -> ModuleSpec | None:
                if name.endswith(".broken.broken"):
                    return None
                return real_find_spec(name, package)

            with patch("core.extension.extensible.importlib.util.find_spec", side_effect=fake_find_spec):
                importlib.invalidate_caches()
                with pytest.raises(ImportError, match="Failed to load module"):
                    base_cls.scan_extensions()
        finally:
            _cleanup_modules(pkg_name)
