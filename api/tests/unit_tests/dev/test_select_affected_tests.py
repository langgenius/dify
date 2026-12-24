"""Selection must include every test a change can reach, and run everything when it cannot tell."""

import json
import subprocess
from pathlib import Path

import pytest
from coverage import CoverageData

from dev.select_affected_tests import (
    _INTEGRATION_ROOTS,
    _PATH_RULES,
    Change,
    CoverageMap,
    RunEverythingError,
    Selection,
    Selector,
    _is_test_file,
    main,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
UNIT = "api/tests/unit_tests"

SOURCES = {
    "api/libs/limits.py": "MAX = 1\nOTHER = 2\n\ndef clamp(x):\n    return x\n\ndef unused():\n    return 0\n",
    "api/services/uses_max.py": (
        "from libs.limits import MAX\n\ndef capped():\n    return MAX\n\ndef free():\n    return 0\n"
    ),
    "api/services/derived.py": (
        "from libs import limits\n\nDOUBLE = limits.MAX * 2\n\ndef double():\n    return DOUBLE\n"
    ),
    "api/services/uses_other.py": "from libs.limits import OTHER\n\ndef other():\n    return OTHER\n",
    "api/services/base.py": "class Base:\n    def run(self):\n        return 1\n",
    "api/services/child.py": (
        "from services.base import Base\n\nclass Child(Base):\n    def go(self):\n        return self.run()\n"
    ),
    "api/configs/app.py": "class Config:\n    TIMEOUT: int = 1\n    RETRIES: int = 2\n",
    "api/services/reads_timeout.py": "from configs import dify_config\n\ndef wait():\n    return dify_config.TIMEOUT\n",
    f"{UNIT}/conftest.py": (
        "import pytest\n\n@pytest.fixture\ndef account():\n    return 1\n\n"
        "@pytest.fixture\ndef tenant(account):\n    return account\n\n"
        "@pytest.fixture(autouse=True)\ndef clean():\n    yield\n"
    ),
    f"{UNIT}/test_capped.py": "def test_capped(tenant): ...\n",
    f"{UNIT}/test_free.py": "def test_free(): ...\n",
    f"{UNIT}/test_double.py": "def test_double(): ...\n",
    f"{UNIT}/test_other.py": "def test_other(): ...\n",
    f"{UNIT}/test_child.py": "def test_child(): ...\n",
    f"{UNIT}/test_wait.py": "from tests.helpers.clock import tick\n",
    f"{UNIT}/configs/test_config.py": "def test_config(): ...\n",
    "api/tests/e2e_tests/contracts/configs/test_env.py": "def test_env(): ...\n",
    "api/tests/e2e_tests/containers/test_database.py": "from tests.helpers.database import connect\n",
    "api/tests/helpers/clock.py": "def tick(): ...\n",
    "api/tests/helpers/database.py": "def connect(): ...\n",
}
EXECUTED: dict[str, dict[str, set[str]]] = {
    "api/libs/limits.py": {"clamp": {"test_free.py"}, "unused": set()},
    "api/services/uses_max.py": {"capped": {"test_capped.py"}, "free": {"test_free.py"}},
    "api/services/derived.py": {"double": {"test_double.py"}},
    "api/services/uses_other.py": {"other": {"test_other.py"}},
    "api/services/base.py": {"Base.run": {"test_child.py", "test_free.py"}},
    "api/services/child.py": {"Child.go": {"test_child.py"}},
    "api/configs/app.py": {},
    "api/services/reads_timeout.py": {"wait": {"test_wait.py"}},
}


def _map() -> CoverageMap:
    functions = {
        path: {name: {f"{UNIT}/{test}" for test in tests} for name, tests in executed.items()}
        for path, executed in EXECUTED.items()
    }
    return CoverageMap({path for path in SOURCES if _is_test_file(path)}, functions, {})


def _select(path: str, old: str | None, new: str | None, *, coverage_map: CoverageMap | None = None) -> Selection:
    """Apply one replacement to the sample repository. `old=None` adds the file."""
    before = SOURCES.get(path) if old is not None else None
    after = new if before is None or old is None or new is None else before.replace(old, new)
    assert before is None or before != after
    sources = {**SOURCES, path: after or ""} if path.endswith(".py") else SOURCES
    tests = {name for name in sources if _is_test_file(name)}
    return Selector(sources, coverage_map or _map(), tests).select([Change(path, before, after)])


def _names(selection: Selection) -> set[str]:
    return {path.rsplit("/", 1)[1] for path in selection.tests}


@pytest.mark.parametrize(
    ("path", "old", "new", "expected"),
    [
        # Only the changed function counts, not the rest of its module.
        ("api/services/uses_max.py", "return 0", "return 9", {"test_free.py"}),
        ("api/libs/limits.py", "return 0", "return 9", set()),
        # A constant leads to the functions that use it, also through a module import and a second constant.
        ("api/libs/limits.py", "MAX = 1", "MAX = 5", {"test_capped.py", "test_double.py"}),
        # The same name now comes from another module.
        ("api/services/uses_max.py", "from libs.limits", "from libs.others", {"test_capped.py"}),
        # A bare statement has effects that no name leads to.
        ("api/services/base.py", "class Base", "register()\nclass Base", {"test_child.py", "test_free.py"}),
        # A new override replaces an inherited method that only some tests call on the subclass.
        (
            "api/services/child.py",
            "    def go",
            "    def run(self):\n        return 2\n\n    def go",
            {"test_child.py"},
        ),
        # Settings are found by name; every module shares the settings class.
        (
            "api/configs/app.py",
            "TIMEOUT: int = 1",
            "TIMEOUT: int = 9",
            {"test_wait.py", "test_config.py", "test_env.py"},
        ),
        # A new function is only reachable through other changed code.
        ("api/libs/limits.py", "def unused", "def added(): ...\n\ndef unused", set()),
    ],
)
def test_production_change_selects_the_tests_it_reaches(path: str, old: str, new: str, expected: set[str]) -> None:
    selection = _select(path, old, new)
    assert _names(selection) == expected
    assert selection.integration


@pytest.mark.parametrize(
    ("path", "old", "new", "expected", "integration"),
    [
        (f"{UNIT}/test_free.py", "...", "assert True", {"test_free.py"}, False),
        ("api/tests/helpers/clock.py", "...", "return 1", {"test_wait.py"}, False),
        # Integration tests have no record, so their job runs in full.
        ("api/tests/helpers/database.py", "...", "return 1", set(), True),
        # `tenant` depends on `account`, and only one test requests it.
        (f"{UNIT}/conftest.py", "return 1", "return 2", {"test_capped.py"}, False),
        ("api/.importlinter", None, None, set(), False),
        ("web/app/page.tsx", None, None, set(), False),
    ],
)
def test_test_change_follows_imports_and_fixtures(
    path: str, old: str | None, new: str | None, expected: set[str], integration: bool
) -> None:
    selection = _select(path, old, new)
    assert _names(selection) == expected
    assert selection.integration is integration


def test_autouse_fixture_affects_every_test_below_its_conftest() -> None:
    selected = _select(f"{UNIT}/conftest.py", "yield", "yield 1").tests
    assert selected == {path for path in SOURCES if path.startswith(f"{UNIT}/") and _is_test_file(path)}


def test_tests_newer_than_the_record_are_selected() -> None:
    coverage_map = _map()
    coverage_map.tests.remove(f"{UNIT}/test_other.py")
    assert _names(_select("api/libs/limits.py", "return 0", "return 9", coverage_map=coverage_map)) == {"test_other.py"}


def test_module_without_a_record_falls_back_to_its_importers() -> None:
    coverage_map = _map()
    del coverage_map.functions["api/services/base.py"]
    selection = _select("api/services/base.py", "return 1", "return 2", coverage_map=coverage_map)
    assert _names(selection) == {"test_child.py"}


@pytest.mark.parametrize("path", ["api/uv.lock", "api/services/unknown.yaml", f"{UNIT}/data/unknown.json"])
def test_unexplained_files_run_everything(path: str) -> None:
    sources = {name: text for name, text in SOURCES.items() if not name.startswith(f"{UNIT}/test_")}
    with pytest.raises(RunEverythingError):
        Selector(sources if "data" not in path else {}, _map(), set()).select([Change(path, None, None)])


def test_production_change_without_a_record_runs_everything() -> None:
    change = Change("api/libs/limits.py", "MAX = 1\n", "MAX = 2\n")
    with pytest.raises(RunEverythingError):
        Selector(SOURCES, None, set()).select([change])


def _write_part(directory: Path, suite: str, shard: int, shards: int) -> Path:
    path = directory / f"{suite}-{shard}.json"
    part: dict[str, object] = {"schema": 1, "suite": suite, "shard": shard, "shards": shards}
    part |= {"tests": list[str](), "functions": dict[str, object](), "imported": dict[str, object]()}
    path.write_text(json.dumps(part))
    return path


def test_incomplete_record_is_rejected(tmp_path: Path) -> None:
    parts = [_write_part(tmp_path, "unit", 1, 2), _write_part(tmp_path, "controllers", 1, 1)]
    with pytest.raises(RunEverythingError):
        CoverageMap.load(parts)
    CoverageMap.load([*parts, _write_part(tmp_path, "unit", 2, 2)])


def test_path_rules_point_to_existing_files() -> None:
    """A renamed target would silently turn its rule into a full run, and a stale pattern hides a gap."""
    tracked = subprocess.check_output(["git", "ls-files"], cwd=REPO_ROOT, text=True).splitlines()
    targets = {target for _, targets in _PATH_RULES for target in targets or () if not target.startswith("text:")}
    prefixes = targets | set(_INTEGRATION_ROOTS)
    assert [prefix for prefix in sorted(prefixes) if not any(path.startswith(prefix) for path in tracked)] == []


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    files = {
        ".coveragerc": "[run]\nomit =\n    api/tests/*\n    api/omitted.py\n",
        "api/app.py": (
            "class App:\n"
            "    @property\n    def name(self):\n        return 1\n"
            "    @name.setter\n    def name(self, value):\n        self.x = value\n"
            "def setup():\n    return App()\nAPP = setup()\n"
        ),
        "api/never_imported.py": "def idle():\n    return 1\n",
        "api/omitted.py": "def hidden():\n    return 1\n",
        "api/templates/mail.html": "{% extends 'base' %}\n",
        "api/tests/test_app.py": "def test_app(): ...\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    for command in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run([*git, *command], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_record_reduces_coverage_to_functions(repository: Path) -> None:
    data = CoverageData(str(repository / "coverage-data"))
    app = str(repository / "api/app.py")
    data.set_context("")
    data.add_arcs({app: [(8, 9)]})
    data.set_context("api/tests/test_app.py")
    data.add_arcs({app: [(-7, 7)], str(repository / "api/templates/mail.html"): [(1, 1)]})
    data.write()

    options = ["--suite", "unit", "--shard-index", "1", "--shard-total", "1", "--output", "map/unit-1.json"]
    main(["record", "--data-file", "coverage-data", *options])

    part = json.loads((repository / "map/unit-1.json").read_text())
    assert part["tests"] == ["api/tests/test_app.py"]
    assert part["functions"] == {
        "api/app.py": {"App.name": [], "App.name'": [0], "setup": []},
        "api/never_imported.py": {"idle": []},
    }
    assert part["imported"] == {"api/app.py": ["setup"]}


def test_unreadable_record_runs_everything_instead_of_failing(repository: Path) -> None:
    (repository / "map").mkdir()
    (repository / "map/unit-1.json").write_text("broken")
    main(["select", "--base", "HEAD", "--map-dir", "map", "--output", "selection.json"])
    result = json.loads((repository / "selection.json").read_text())
    assert result["mode"] == "full"
    assert result["integration"] is True
