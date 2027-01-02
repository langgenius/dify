"""Exercise the real ast-grep gate, including constructor aliases and false positives."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT = REPO_ROOT / "scripts" / "check_no_spec_mock.py"


def scan(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "sample.py"
    path.write_text(source)
    return subprocess.run([sys.executable, str(SCRIPT), str(path)], text=True, capture_output=True, check=False)


def test_rejects_spec_constructors(tmp_path: Path) -> None:
    constructors = [
        "Mock",
        "MagicMock",
        "AsyncMock",
        "NonCallableMock",
        "NonCallableMagicMock",
        "mock.Mock",
        "mocker.MagicMock",
    ]
    argument_lists = ["spec=Model", "name='value', spec_set=Model", "Model", "Model, name='value'"]
    files: list[Path] = []
    for idx, (constructor, arguments) in enumerate((c, a) for c in constructors for a in argument_lists):
        path = tmp_path / f"case_{idx:02d}.py"
        path.write_text(f"value = {constructor}({arguments})\n", encoding="utf-8")
        files.append(path)

    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], text=True, capture_output=True, check=False)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "no-spec-mock" in output
    for path in files:
        assert f"{path.name}:1:" in output, f"Missing violation for {path.name}: {path.read_text()}"


def test_rejects_aliases_and_multiline_calls(tmp_path: Path) -> None:
    sources = [
        "from unittest.mock import Mock as Fake\nvalue = Fake(spec=Model)\n",
        "from unittest.mock import (MagicMock as Fake, patch)\nvalue = Fake(Model)\n",
        "factory = mock.AsyncMock\nvalue = factory(spec_set=Client)\n",
        "from unittest import mock as doubles\nvalue = doubles.NonCallableMock(Model)\n",
        "value = Mock(**{'spec': Model})\n",
        'value = Mock(**{"name": "fixture", "spec_set": Model})\n',
        "value = unittest.mock.MagicMock(\n    name='value',\n    spec=Model,\n)\n",
        "value = Mock(\n    # A positional argument is also a spec.\n    Model,\n)\n",
    ]
    files: list[Path] = []
    for idx, source in enumerate(sources):
        path = tmp_path / f"alias_{idx:02d}.py"
        path.write_text(source, encoding="utf-8")
        files.append(path)

    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], text=True, capture_output=True, check=False)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "no-spec-mock" in output
    for path in files:
        assert path.name in output, f"Missing violation for {path.name}: {path.read_text()}"


def test_allows_non_spec_mocks_and_unrelated_syntax(tmp_path: Path) -> None:
    sources = [
        "value = Mock()\n",
        "value = Mock(name='value', return_value=Model())\n",
        "value = MagicMock(side_effect=RuntimeError('failed'))\n",
        "value = Mock(return_value=factory(spec=Model))\n",
        "value = Mock(\n    # A method return value is allowed.\n    return_value=Model(),\n)\n",
        "value = Mock(**kwargs)\n",
        "value = MagicMock(**{'return_value.run.return_value': iter([])})\n",
        "from unittest.mock import Mock as Fake\nvalue = Fake(return_value=3)\n",
        "value = Mock(**{'return_value': {'spec': Model}})\n",
        "value = create_autospec(Port, instance=True, spec_set=True)\n",
        "value = Schema(spec=Model)\n",
        "from other_library import Mock as Builder\nvalue = Builder(spec=Model)\n",
        "# value = Mock(spec=Model)\ntext = 'MagicMock(Model)'\n",
    ]
    for idx, source in enumerate(sources):
        (tmp_path / f"allowed_{idx:02d}.py").write_text(source, encoding="utf-8")

    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_checks_existing_calls_without_a_diff(tmp_path: Path) -> None:
    result = scan(tmp_path, "def existing_fixture():\n    return Mock(\n        spec=Model,\n    )\n")
    assert result.returncode == 1
    assert "sample.py:2:" in result.stdout + result.stderr


def test_missing_scan_path_fails(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "missing")], text=True, capture_output=True, check=False
    )
    assert result.returncode != 0


def test_directory_scan_reports_direct_and_aliased_violations(tmp_path: Path) -> None:
    (tmp_path / "clean.py").write_text("value = Mock(return_value=1)\n", encoding="utf-8")
    (tmp_path / "allowed_alias.py").write_text(
        "from unittest.mock import Mock as Allowed\nvalue = Allowed(return_value=1)\n",
        encoding="utf-8",
    )
    (tmp_path / "direct_violation.py").write_text("value = MagicMock(spec=Model)\n", encoding="utf-8")
    (tmp_path / "alias_violation.py").write_text(
        "factory = mock.AsyncMock\nvalue = factory(spec_set=Client)\n",
        encoding="utf-8",
    )

    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], text=True, capture_output=True, check=False)
    output = result.stdout + result.stderr

    assert result.returncode == 1, output
    assert "direct_violation.py:1:" in output
    assert "alias_violation.py:2:" in output
    assert "clean.py" not in output
    assert "allowed_alias.py" not in output


def test_directory_scan_passes_when_no_candidates_violate(tmp_path: Path) -> None:
    (tmp_path / "clean.py").write_text("value = Mock(return_value=1)\n", encoding="utf-8")
    (tmp_path / "allowed_alias.py").write_text(
        "from unittest.mock import Mock as Allowed\nvalue = Allowed(return_value=1)\n",
        encoding="utf-8",
    )

    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
