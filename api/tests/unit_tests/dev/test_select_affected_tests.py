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
    digest,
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
    "api/tasks/worker.py": "class Worker:\n    def work(self): ...\n",
    "api/tasks/drive.py": (
        "from tasks.worker import Worker\n\ndef drive():\n    return Worker().work()\n\n"
        "def park():\n    return Worker()\n"
    ),
    "api/tasks/dynamic.py": "@shared_task(queue='a')\ndef cleanup():\n    return 1\n",
    "api/tasks/limits.py": (
        "RETRIES = 1\nWAIT = 1\n\n@shared_task(max_retries=RETRIES)\ndef retried(wait=WAIT):\n    return 1\n"
    ),
    "api/tasks/queued.py": "@shared_task(queue='a')\ndef queued():\n    return 1\n",
    # A guarded relative import runs; a type-only import does not.
    "api/services/optional.py": (
        "try:\n    from .base import Base\nexcept ImportError:\n    Base = None\n\ndef maybe():\n    return Base\n"
    ),
    "api/services/typed.py": (
        "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from services.base import Base\n\n"
        "def typed(value: 'Base'):\n    return value\n"
    ),
    "api/libs/build.py": "def make():\n    return 1\n\nVALUE = make()\n\ndef value():\n    return VALUE\n",
    "api/libs/email_i18n.py": "def render(): ...\n",
    "api/services/loader.py": "def load():\n    return open('plans.yaml')\n",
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
    f"{UNIT}/test_worker.py": "from tasks.worker import Worker\nmock(Worker).work()\n",
    f"{UNIT}/test_idle.py": "from tasks.worker import Worker\n",
    f"{UNIT}/test_drive.py": "def test_drive(): ...\n",
    f"{UNIT}/test_dynamic.py": "import_module('tasks.dynamic')\nassert tasks['tasks.dynamic.cleanup'].queue\n",
    f"{UNIT}/test_retries.py": "from tasks.limits import retried\n",
    f"{UNIT}/test_queue.py": "from tasks.queued import queued\n",
    f"{UNIT}/test_optional.py": "def test_optional(): ...\n",
    f"{UNIT}/test_typed.py": "def test_typed(): ...\n",
    f"{UNIT}/test_value.py": "def test_value(): ...\n",
    f"{UNIT}/test_mail.py": "def test_mail(): ...\n",
    f"{UNIT}/test_load.py": "def test_load(): ...\n",
    f"{UNIT}/test_direct.py": "from libs.limits import OTHER\n",
    f"{UNIT}/test_migrate.py": "PATH = 'migrations/versions'\n",
    f"{UNIT}/configs/test_config.py": "pytest_plugins = ['tests.helpers.plugin']\n",
    "api/tests/e2e_tests/contracts/configs/test_env.py": "def test_env(): ...\n",
    "api/tests/e2e_tests/containers/test_database.py": "from tests.helpers.database import connect\n",
    "api/tests/helpers/plugin.py": "def hook(): ...\n",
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
    "api/tasks/worker.py": {"Worker.work": set()},
    "api/tasks/drive.py": {"drive": {"test_drive.py"}, "park": {"test_idle.py"}},
    "api/tasks/dynamic.py": {"cleanup": set()},
    "api/tasks/limits.py": {"retried": set()},
    "api/tasks/queued.py": {"queued": set()},
    "api/services/optional.py": {"maybe": {"test_optional.py"}},
    "api/services/typed.py": {"typed": {"test_typed.py"}},
    "api/libs/build.py": {"make": set(), "value": {"test_value.py"}},
    "api/libs/email_i18n.py": {"render": {"test_mail.py"}},
    "api/services/loader.py": {"load": {"test_load.py"}},
    "api/configs/app.py": {},
    "api/services/reads_timeout.py": {"wait": {"test_wait.py"}},
}


def _map() -> CoverageMap:
    functions = {
        path: {name: {f"{UNIT}/{test}" for test in tests} for name, tests in executed.items()}
        for path, executed in EXECUTED.items()
    }
    tests = {path for path in SOURCES if _is_test_file(path)}
    return CoverageMap(tests, functions, {"api/libs/build.py": {"make"}}, _digests(SOURCES))


def _digests(sources: dict[str, str]) -> dict[str, str]:
    return {path: digest(source) for path, source in sources.items()}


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
        # Functions that still use a removed import now fail.
        ("api/services/uses_max.py", "from libs.limits import MAX\n", "", {"test_capped.py"}),
        # An unused import has side effects. A used one can still stop the module from loading.
        (
            "api/services/uses_max.py",
            "from libs",
            "import handlers\nfrom libs",
            {"test_capped.py", "test_free.py"},
        ),
        (
            "api/services/uses_max.py",
            "def capped",
            "from libs.more import late\n\ndef added():\n    return late\n\ndef capped",
            {"test_capped.py", "test_free.py"},
        ),
        (
            "api/libs/limits.py",
            "def unused():\n    return 0",
            "from libs.more import late\n\ndef unused():\n    return late",
            {"test_free.py"},
        ),
        # A condition decides which definitions exist, and a loop can do more than bind its variable.
        ("api/services/optional.py", "except ImportError", "except ValueError", {"test_optional.py"}),
        (
            "api/services/loader.py",
            "def load",
            "for name in ():\n    register(name)\n\ndef load",
            {"test_load.py"},
        ),
        # A bare statement has effects that no name leads to.
        (
            "api/services/base.py",
            "class Base",
            "register()\nclass Base",
            {"test_child.py", "test_free.py", "test_optional.py"},
        ),
        (
            "api/services/base.py",
            "class Base:",
            "class Base(dict):",
            {"test_child.py", "test_free.py", "test_optional.py"},
        ),
        # A test can read the constant itself.
        ("api/libs/limits.py", "OTHER = 2", "OTHER = 3", {"test_other.py", "test_direct.py"}),
        # No test owns a function that ran during import, but its result has a name.
        ("api/libs/build.py", "return 1", "return 2", {"test_value.py"}),
        ("api/services/added.py", None, "def added(): ...\n", set()),
        ("api/services/plans.yaml", None, None, {"test_load.py"}),
        ("api/locales/email/en-US.json", None, None, {"test_mail.py"}),
        ("api/migrations/versions/a.py", None, "def upgrade(): ...\n", {"test_migrate.py"}),
        # A new override replaces an inherited method that only some tests call on the subclass.
        (
            "api/services/child.py",
            "    def go",
            "    def run(self):\n        return 2\n\n    def go",
            {"test_child.py"},
        ),
        # Existing subclasses do not implement a new abstract method.
        (
            "api/services/base.py",
            "    def run",
            "    @abstractmethod\n    def stop(self): ...\n\n    def run",
            {"test_child.py", "test_free.py", "test_optional.py"},
        ),
        # A read-only property breaks code that assigns the attribute.
        (
            "api/services/base.py",
            "    def run",
            "    @property\n    def size(self) -> int:\n        return 1\n\n    def run",
            {"test_child.py", "test_free.py", "test_optional.py"},
        ),
        # Special methods replace the ones that every class inherits.
        (
            "api/services/base.py",
            "    def run",
            "    def __init__(self, size): ...\n\n    def run",
            {"test_child.py", "test_free.py", "test_optional.py"},
        ),
        # A test can inspect a decorator or a signature without running the function.
        ("api/tasks/queued.py", "queue='a'", "queue='b'", {"test_queue.py"}),
        ("api/tasks/queued.py", "def queued()", "def queued(size)", {"test_queue.py"}),
        ("api/tasks/queued.py", "return 1", "return 2", set()),
        # The test loads the module by its name.
        ("api/tasks/dynamic.py", "queue='a'", "queue='b'", {"test_dynamic.py"}),
        # A constant in a decorator or default changes the function for whoever inspects it.
        ("api/tasks/limits.py", "RETRIES = 1", "RETRIES = 2", {"test_retries.py"}),
        ("api/tasks/limits.py", "WAIT = 1", "WAIT = 2", {"test_retries.py"}),
        # A method's signature matters to code that names the method, its decorators to every user of the class.
        ("api/tasks/worker.py", "def work(self)", "def work(self, size)", {"test_worker.py", "test_drive.py"}),
        (
            "api/tasks/worker.py",
            "    def work",
            "    @final\n    def work",
            {"test_worker.py", "test_drive.py", "test_idle.py"},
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
def test_production_change_selects_the_tests_it_reaches(
    path: str, old: str | None, new: str | None, expected: set[str]
) -> None:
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
        ("api/tests/helpers/plugin.py", "...", "return 1", {"test_config.py"}, False),
        (f"{UNIT}/configs/conftest.py", None, "import pytest\n", {"test_config.py"}, False),
        (f"{UNIT}/configs/data/sample.json", None, None, {"test_config.py"}, False),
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


@pytest.mark.parametrize(("old", "new"), [("yield", "yield 1"), ("import pytest\n", "import pytest\nREADY = 1\n")])
def test_implicit_conftest_change_affects_every_test_below_it(old: str, new: str) -> None:
    selected = _select(f"{UNIT}/conftest.py", old, new).tests
    assert selected == {path for path in SOURCES if path.startswith(f"{UNIT}/") and _is_test_file(path)}


def test_tests_newer_than_the_record_are_selected() -> None:
    coverage_map = _map()
    coverage_map.tests.remove(f"{UNIT}/test_other.py")
    assert _names(_select("api/libs/limits.py", "return 0", "return 9", coverage_map=coverage_map)) == {"test_other.py"}


def test_module_without_a_record_falls_back_to_its_importers() -> None:
    coverage_map = _map()
    del coverage_map.functions["api/services/base.py"]
    selection = _select("api/services/base.py", "return 1", "return 2", coverage_map=coverage_map)
    assert _names(selection) == {"test_child.py", "test_optional.py"}


@pytest.mark.parametrize("path", ["api/uv.lock", "api/services/unknown.yaml", f"{UNIT}/data/unknown.json"])
def test_unexplained_files_run_everything(path: str) -> None:
    sources = {name: text for name, text in SOURCES.items() if not name.startswith(f"{UNIT}/test_")}
    with pytest.raises(RunEverythingError):
        Selector(sources if "data" not in path else {}, _map(), set()).select([Change(path, None, None)])


def test_production_change_without_a_record_runs_everything() -> None:
    change = Change("api/libs/limits.py", "MAX = 1\n", "MAX = 2\n")
    with pytest.raises(RunEverythingError):
        Selector(SOURCES, None, set()).select([change])


@pytest.fixture
def shared_support() -> dict[str, str]:
    """Another suite imports a fixture, and a test imports helpers from a test module."""
    contracts = "api/tests/e2e_tests/contracts"
    return {
        **SOURCES,
        f"{contracts}/conftest.py": "from tests.unit_tests.conftest import account, clean\n",
        f"{contracts}/test_contract.py": "def test_contract(account): ...\n",
        f"{UNIT}/test_free.py": "from tests.unit_tests.test_removed import build\n",
    }


@pytest.mark.parametrize(
    ("old", "new"), [("def account():\n    return 1", "def account():\n    return 2"), ("yield", "yield 1")]
)
def test_fixture_change_reaches_tests_below_an_importing_conftest(
    shared_support: dict[str, str], old: str, new: str
) -> None:
    path = f"{UNIT}/conftest.py"
    before = shared_support[path]
    sources = {**shared_support, path: before.replace(old, new)}
    tests = {name for name in sources if _is_test_file(name)}
    selected = Selector(sources, None, tests).select([Change(path, before, sources[path])]).tests
    assert "api/tests/e2e_tests/contracts/test_contract.py" in selected


def test_newly_imported_autouse_fixture_affects_every_test_below(shared_support: dict[str, str]) -> None:
    path = "api/tests/e2e_tests/contracts/conftest.py"
    before = "from tests.unit_tests.conftest import account\n"
    tests = {name for name in shared_support if _is_test_file(name)}
    selected = Selector(shared_support, None, tests).select([Change(path, before, shared_support[path])]).tests
    assert selected == {name for name in tests if name.startswith("api/tests/e2e_tests/contracts/")}


def test_deleted_test_module_selects_its_surviving_importers(shared_support: dict[str, str]) -> None:
    path = f"{UNIT}/test_removed.py"
    tests = {name for name in shared_support if _is_test_file(name)}
    selection = Selector(shared_support, None, tests, [path]).select([Change(path, "def build(): ...\n", None)])
    assert selection == Selection({f"{UNIT}/test_free.py"}, integration=False)


@pytest.mark.parametrize("through", ["Holder()", "SHARED"])
def test_helper_class_method_affects_the_fixtures_that_use_it(through: str) -> None:
    path = f"{UNIT}/helped/conftest.py"
    before = (
        "class Holder:\n    def ensure(self):\n        return 1\n\nSHARED = Holder()\n\n"
        f"@pytest.fixture\ndef engine():\n    return {through}.ensure()\n\n"
        "@pytest.fixture\ndef other():\n    return 1\n"
    )
    sources = {
        path: before.replace("        return 1", "        return 2"),
        f"{UNIT}/helped/test_engine.py": "def test_engine(engine): ...\n",
        f"{UNIT}/helped/test_other.py": "def test_other(other): ...\n",
    }
    selection = Selector(sources, None, {name for name in sources if _is_test_file(name)}).select(
        [Change(path, before, sources[path])]
    )
    assert selection.tests == {f"{UNIT}/helped/test_engine.py"}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("if FLAG:\n    def pick(): ...\n", "if not FLAG:\n    def pick(): ...\n"),
        ("with guard():\n    def pick(): ...\n", "with other():\n    def pick(): ...\n"),
    ],
)
def test_changed_block_header_selects_the_tests_of_its_module(before: str, after: str) -> None:
    path = "api/libs/picked.py"
    sources = {path: after, f"{UNIT}/test_free.py": ""}
    record = CoverageMap({f"{UNIT}/test_free.py"}, {path: {"pick": {f"{UNIT}/test_free.py"}}}, {}, _digests(sources))
    selection = Selector(sources, record, {f"{UNIT}/test_free.py"}).select([Change(path, before, after)])
    assert selection.tests == {f"{UNIT}/test_free.py"}


def test_setting_reaches_tests_through_constants_and_direct_use() -> None:
    path = "api/configs/app.py"
    named, constant = f"{UNIT}/test_named.py", f"{UNIT}/test_constant.py"
    sources = {
        **SOURCES,
        path: SOURCES[path].replace("TIMEOUT: int = 1", "TIMEOUT: int = 9"),
        "api/services/limit.py": (
            "from configs import dify_config\n\nLIMIT = dify_config.TIMEOUT\n\ndef cap():\n    return LIMIT\n"
        ),
        named: "def test_named(config):\n    config.TIMEOUT = 3\n",
        constant: "def test_constant(): ...\n",
    }
    record = _map()
    record.functions["api/services/limit.py"] = {"cap": {constant}}
    record.tests.update({named, constant})
    record.sources.update(_digests(sources))
    selection = Selector(sources, record, record.tests).select([Change(path, SOURCES[path], sources[path])])
    assert {named, constant, f"{UNIT}/test_wait.py"} <= selection.tests
    assert f"{UNIT}/test_free.py" not in selection.tests


@pytest.mark.parametrize(
    ("added", "registers"),
    [
        ("REGISTRATION = register(run)\n", True),
        ("@signal.connect\ndef receive(): ...\n", True),
        ("@registry.add('x')\nclass Added: ...\n", True),
        ("def helper(value=initialize()): ...\n", True),
        ("def helper(*, value=initialize()): ...\n", True),
        ("class Added(make_base()): ...\n", True),
        ("class Added:\n    entry = register()\n", True),
        ("class Added:\n    @signal.connect\n    def receive(self): ...\n", True),
        # These register nothing, but evaluating them can fail.
        ("LIMIT = settings.MISSING\n", True),
        ("LIMIT = 1 / 0\n", True),
        ("def helper(value=1 / 0): ...\n", True),
        ("def helper(value: Missing): ...\n", True),
        ("def helper(value: str) -> int: ...\n", False),
        ("logger = logging.getLogger(__name__)\n", True),
        ("@dataclass(frozen=True)\nclass Added: ...\n", True),
        # These cannot fail, and nothing uses them yet.
        ("def helper(value=None): ...\n", False),
        ("class Added:\n    @property\n    def size(self): ...\n", False),
        ("LIMIT = 3\n", False),
        ("SIZES: tuple = (1, -2, {'a': []})\n", False),
        ("def helper(): ...\n", False),
    ],
)
def test_added_definition_counts_when_defining_it_runs_code(added: str, registers: bool) -> None:
    path = "api/services/child.py"
    selection = _select(path, "class Child", f"{added}\nclass Child")
    assert _names(selection) == ({"test_child.py"} if registers else set())


@pytest.mark.parametrize(
    ("added", "expected"),
    [("register()\n", {"test_inside.py"}), ("import handlers\n", {"test_inside.py"}), ("LIMIT = 1\n", set())],
)
def test_package_initializer_affects_the_modules_below_it(added: str, expected: set[str]) -> None:
    path, inside, outside = "api/libs/pack/__init__.py", f"{UNIT}/test_inside.py", f"{UNIT}/test_outside.py"
    sources = {
        path: added,
        "api/libs/pack/deep/module.py": "def run(): ...\n",
        "api/libs/packed.py": "def run(): ...\n",
        inside: "",
        outside: "",
    }
    functions = {
        path: dict[str, set[str]](),
        "api/libs/pack/deep/module.py": {"run": {inside}},
        "api/libs/packed.py": {"run": {outside}},
    }
    record = CoverageMap({inside, outside}, functions, {}, _digests(sources))
    assert _names(Selector(sources, record, {inside, outside}).select([Change(path, "", added)])) == expected


@pytest.mark.parametrize(
    ("path", "old", "new", "expected"),
    [
        ("api/tests/helpers/__init__.py", "", "register()\n", {"test_wait.py", "test_config.py", "test_database.py"}),
        (
            "api/tests/helpers/__init__.py",
            "",
            "import handlers\n",
            {"test_wait.py", "test_config.py", "test_database.py"},
        ),
        (f"{UNIT}/configs/__init__.py", "", "register()\n", {"test_config.py"}),
        (f"{UNIT}/configs/__init__.py", "", "def helper(value=MISSING): ...\n", {"test_config.py"}),
        (f"{UNIT}/configs/__init__.py", "", "def helper(value=1): ...\n", set()),
        # Adding an empty initializer runs nothing.
        (f"{UNIT}/configs/__init__.py", None, "", set()),
    ],
)
def test_test_package_initializer_affects_everything_below_it(
    path: str, old: str | None, new: str, expected: set[str]
) -> None:
    sources = {**SOURCES, path: new}
    affected = Selector(sources, None, {name for name in sources if _is_test_file(name)})._affected_by(
        Change(path, old, new)
    )
    assert {name.rsplit("/", 1)[1] for name in affected} == expected


@pytest.mark.parametrize(
    ("base", "expected"), [("Hooked", {"test_module.py", "test_registry.py"}), ("Plain", {"test_module.py"})]
)
def test_new_subclass_counts_when_its_base_registers_it(base: str, expected: set[str]) -> None:
    path, registry = "api/libs/pipelines.py", "api/libs/registry.py"
    before = f"from libs.registry import {base}\n\ndef run(): ...\n\nclass Old({base}): ...\n"
    after = f"{before}\nclass Middle(Old): ...\n\nclass New(Middle, serves=int): ...\n"
    module_test, registry_test = f"{UNIT}/test_module.py", f"{UNIT}/test_registry.py"
    sources = {
        path: after,
        registry: (
            "class Hooked:\n    def __init_subclass__(cls, **options): ...\n\nclass Plain: ...\n\n"
            "def find():\n    return Hooked, Plain\n"
        ),
        module_test: "",
        registry_test: "",
    }
    functions = {
        path: {"run": {module_test}},
        registry: {"Hooked.__init_subclass__": set[str](), "find": {registry_test}},
    }
    record = CoverageMap({module_test, registry_test}, functions, {}, _digests(sources))
    selection = Selector(sources, record, {module_test, registry_test}).select([Change(path, before, after)])
    assert _names(selection) == expected


@pytest.mark.parametrize("before", ["import pytest\n", None])
def test_fixture_is_followed_by_its_declared_name(before: str | None) -> None:
    path = f"{UNIT}/inner/conftest.py"
    after = (
        "import pytest\n\n@pytest.fixture(name='tmp_path')\ndef _directory():\n    return 2\n\n"
        "@pytest.fixture(name='nested')\ndef _nested(tmp_path):\n    return tmp_path\n"
    )
    tests = {
        f"{UNIT}/inner/test_direct.py": "def test_direct(tmp_path): ...\n",
        f"{UNIT}/inner/test_nested.py": "def test_nested(nested): ...\n",
        f"{UNIT}/inner/test_neither.py": "def test_neither(): ...\n",
    }
    # Without `before`, the implementation of the existing fixture changes instead.
    old = before if before is not None else after.replace("return 2", "return 1")
    selection = Selector({path: after, **tests}, None, set(tests)).select([Change(path, old, after)])
    assert _names(selection) == {"test_direct.py", "test_nested.py"}


@pytest.mark.parametrize("module", ["class Kind(StrEnum):\n    A = 'a'\n", "def unused(): ...\n"])
def test_new_import_in_a_module_nobody_executes_reaches_its_importers(module: str) -> None:
    path = "api/libs/kinds.py"
    direct, through = f"{UNIT}/test_direct_import.py", f"{UNIT}/test_through_import.py"
    after = f"import missing\n\n{module}\ndef helper():\n    return missing\n"
    sources = {
        path: after,
        "api/libs/uses_kinds.py": "from libs import kinds\n\ndef use(): ...\n",
        direct: "from libs.kinds import helper\n",
        through: "",
    }
    executed = {
        path: {"unused": set[str]()} if "unused" in module else {},
        "api/libs/uses_kinds.py": {"use": {through}},
    }
    record = CoverageMap({direct, through}, executed, {}, _digests(sources))
    assert Selector(sources, record, record.tests).select([Change(path, module, after)]).tests == {direct, through}


@pytest.mark.parametrize(("source", "expected"), [("register()\n", {"test_inside.py"}), ("", set())])
def test_added_package_initializer_affects_existing_modules(source: str, expected: set[str]) -> None:
    path, module, inside = "api/libs/pack/__init__.py", "api/libs/pack/module.py", f"{UNIT}/test_inside.py"
    sources = {path: source, module: "def run(): ...\n", inside: ""}
    record = CoverageMap({inside}, {module: {"run": {inside}}}, {}, _digests(sources))
    assert _names(Selector(sources, record, {inside}).select([Change(path, None, source)])) == expected
    if expected:
        with pytest.raises(RunEverythingError):
            Selector(sources, None, {inside}).select([Change(path, None, source)])


@pytest.mark.parametrize(
    ("method", "registers"),
    [
        ("    @signal.connect\n    def receive(self): ...\n", True),
        ("    def receive(self, value=initialize()): ...\n", True),
        ("    def receive(self): ...\n", False),
    ],
)
def test_method_added_to_an_existing_class_counts_when_defining_it_runs_code(method: str, registers: bool) -> None:
    selection = _select("api/services/base.py", "    def run", f"{method}\n    def run")
    assert _names(selection) == ({"test_child.py", "test_free.py", "test_optional.py"} if registers else set())


@pytest.mark.parametrize(
    ("decorator", "expected"),
    [
        ("@APP.teardown_appcontext", {"test_request.py", "test_other.py"}),
        ("@pytest.fixture(scope='session')", {"test_request.py"}),
        ("@contextmanager", {"test_request.py"}),
    ],
)
def test_registered_conftest_callback_affects_every_test_below(decorator: str, expected: set[str]) -> None:
    path = f"{UNIT}/inner/conftest.py"
    before = f"import pytest\n\n{decorator}\ndef clean():\n    return 1\n"
    after = before.replace("return 1", "return 2")
    tests = {f"{UNIT}/inner/test_request.py": "def test_request(clean): ...\n", f"{UNIT}/inner/test_other.py": ""}
    selection = Selector({path: after, **tests}, None, set(tests)).select([Change(path, before, after)])
    assert _names(selection) == expected


@pytest.mark.parametrize("functions", [{"unused": set[str]()}, {}])
def test_deleted_module_selects_the_tests_of_its_importers(functions: dict[str, set[str]]) -> None:
    path, direct, through = "api/libs/gone.py", f"{UNIT}/test_direct_import.py", f"{UNIT}/test_through_import.py"
    sources = {
        "api/libs/uses_gone.py": "import libs.gone\n\ndef use(): ...\n",
        direct: "import libs.gone\n",
        through: "",
    }
    record = CoverageMap({direct, through}, {path: functions, "api/libs/uses_gone.py": {"use": {through}}}, {}, {})
    selector = Selector(sources, record, record.tests, [path])
    old = "def unused(): ...\n" if functions else "KIND = 1\n"
    assert selector.select([Change(path, old, None)]).tests == {direct, through}


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("def idle(value=None): ...\n", "def idle(value=initialize()): ...\n", True),
        ("def idle(value=None): ...\n", "def idle(value=MISSING): ...\n", True),
        ("def idle(): ...\n", "@signal.connect\ndef idle(): ...\n", True),
        ("@signal.connect\ndef idle(): ...\n", "def idle(): ...\n", True),
        ("@signal.connect\ndef idle(): ...\n", "", True),
        ("def idle(): ...\n", "", False),
        ("def idle(value): ...\n", "def idle(value: Missing): ...\n", True),
        # The body does not run on import.
        ("def idle(value=None): ...\n", "def idle(value=None):\n    return 1\n", False),
    ],
)
def test_changed_definition_counts_when_defining_it_runs_code(before: str, after: str, expected: bool) -> None:
    path, test = "api/libs/plugins.py", f"{UNIT}/test_plugins.py"
    used = "def load(): ...\n"
    record = CoverageMap({test}, {path: {"load": {test}, "idle": set()}}, {}, _digests({path: "", test: ""}))
    selector = Selector({path: after + used, test: ""}, record, {test})
    assert selector.select([Change(path, before + used, after + used)]).tests == ({test} if expected else set())


def test_deleted_module_is_followed_through_importers_that_no_test_executes() -> None:
    path, test = "api/libs/gone.py", f"{UNIT}/test_plugins.py"
    sources = {
        "api/libs/middle.py": "import libs.gone\n\ndef idle(): ...\n",
        "api/libs/top.py": "import libs.middle\n\ndef use(): ...\n",
        test: "",
    }
    functions = {
        path: {"unused": set[str]()},
        "api/libs/middle.py": {"idle": set[str]()},
        "api/libs/top.py": {"use": {test}},
    }
    selector = Selector(sources, CoverageMap({test}, functions, {}, {}), {test}, [path])
    assert selector.select([Change(path, "def unused(): ...\n", None)]).tests == {test}


def test_changed_registration_reaches_the_module_even_if_its_name_is_unused() -> None:
    path, test = "api/libs/plugins.py", f"{UNIT}/test_plugins.py"
    before = "ENTRY = registry.register('a')\n\ndef load(): ...\n"
    after = before.replace("'a'", "'b'")
    record = CoverageMap({test}, {path: {"load": {test}}}, {}, _digests({path: after, test: ""}))
    selection = Selector({path: after, test: ""}, record, {test}).select([Change(path, before, after)])
    assert selection.tests == {test}


def test_production_change_runs_tests_that_start_python() -> None:
    path = "api/services/uses_max.py"
    direct, indirect = f"{UNIT}/test_child_process.py", f"{UNIT}/test_worker_process.py"
    forked = f"{UNIT}/test_forked_process.py"
    script = "api/tests/e2e_tests/contracts/commands/test_guard.py"
    sources = {
        **SOURCES,
        path: SOURCES[path].replace("return 0", "return 9"),
        direct: "subprocess.run([sys.executable, '-c', 'import app'])\n",
        "api/tests/helpers/process.py": "def start():\n    return subprocess.run([sys.executable])\n",
        indirect: "from tests.helpers.process import start\n",
        forked: "from multiprocessing import get_context\n",
        script: "subprocess.run([sys.executable, 'scripts/guard.py'])\n",
    }
    record = _map()
    record.tests.update({direct, indirect, forked, script})
    record.sources.update(_digests(sources))
    selector = Selector(sources, record, record.tests)
    production = selector.select([Change(path, SOURCES[path], sources[path])])
    assert production.tests == {f"{UNIT}/test_free.py", direct, indirect, forked}
    helper = "api/tests/helpers/clock.py"
    assert selector.select([Change(helper, "", SOURCES[helper])]).tests == {f"{UNIT}/test_wait.py"}


def test_newer_caller_is_found_through_an_import_alias() -> None:
    path, newer = "api/libs/limits.py", "api/libs/email_i18n.py"
    after = SOURCES[path].replace("return x", "return x + 1")
    caller = "from libs.limits import clamp as cap\n\ndef render():\n    cap(1)\n"
    sources = {**SOURCES, path: after, newer: caller}
    tests = {name for name in sources if _is_test_file(name)}
    selection = Selector(sources, _map(), tests).select([Change(path, SOURCES[path], after)])
    assert _names(selection) == {"test_free.py", "test_mail.py"}


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        # The inherited method is in the repository, so only its callers can notice the override.
        ("Parent", {"called"}),
        ("Middle", {"called"}),
        ("shared.Parent", {"called", "used"}),
        # A dependency's implementation is not in the record, whatever else has the same name.
        ("BaseModel", {"called", "used"}),
        # Nothing was inherited, so nothing changes for existing tests.
        ("Empty", set()),
        ("Protocol", set()),
    ],
)
def test_new_method_reaches_the_callers_of_what_it_overrides(base: str, expected: set[str]) -> None:
    tests = {name: f"{UNIT}/test_{name}.py" for name in ("called", "used", "elsewhere")}
    path = "api/services/model.py"
    before = (
        "from libs import shared\nfrom libs.shared import Empty, Middle, Parent\nfrom pydantic import BaseModel\n"
        f"from typing import Protocol\n\nclass Model({base}):\n    def own(self): ...\n"
    )
    after = before + "\n    def dump(self): ...\n"
    sources = {
        path: after,
        "api/libs/shared.py": (
            "class Parent:\n    def dump(self): ...\n\nclass Middle(Parent): ...\n\nclass Empty: ...\n"
        ),
        "api/libs/unrelated.py": "class Unrelated:\n    def dump(self): ...\n",
        **dict.fromkeys(tests.values(), ""),
    }
    record = CoverageMap(
        set(tests.values()),
        {
            path: {"Model.own": {tests["called"], tests["used"]}},
            "api/libs/shared.py": {"Parent.dump": {tests["called"], tests["elsewhere"]}},
            "api/libs/unrelated.py": {"Unrelated.dump": {tests["elsewhere"]}},
        },
        {},
        _digests(sources),
    )
    selection = Selector(sources, record, set(tests.values())).select([Change(path, before, after)])
    assert selection.tests == {tests[name] for name in expected}


@pytest.mark.parametrize("path", ["api/providers/conftest.py", "api/providers/vdb/conftest.py", "api/conftest.py"])
def test_conftest_outside_a_tests_directory_affects_the_tests_below_it(path: str) -> None:
    test = "api/providers/vdb/sample/tests/unit_tests/test_sample.py"
    before = "import pytest\n"
    after = before + "\n@pytest.fixture(autouse=True)\ndef prepared(): ...\n"
    selection = Selector({**SOURCES, path: after, test: ""}, _map(), {test}).select([Change(path, before, after)])
    assert selection.tests == {test}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("mock = Mock()\nmock.get = 1\n", "mock.get = 1\nmock = Mock()\n"),
        ("def build(): ...\nVALUE = build()\n", "VALUE = build()\ndef build(): ...\n"),
        ("import builder\nVALUE = builder.make()\n", "VALUE = builder.make()\nimport builder\n"),
        ("VALUE = 1\ndef read(value=VALUE): ...\n", "def read(value=VALUE): ...\nVALUE = 1\n"),
    ],
)
def test_moved_statement_counts_as_a_change(before: str, after: str) -> None:
    test = f"{UNIT}/inner/test_request.py"
    conftest = f"{UNIT}/inner/conftest.py"
    selector = Selector({conftest: after, test: ""}, None, {test})
    assert selector.select([Change(conftest, before, after)]).tests == {test}

    module = "api/libs/ordered.py"
    use = "def use():\n    return mock, VALUE\n"
    sources = {module: after + use, test: ""}
    record = CoverageMap({test}, {module: {"use": {test}, "build": set(), "read": set()}}, {}, _digests(sources))
    selection = Selector(sources, record, {test}).select([Change(module, before + use, after + use)])
    assert selection.tests == {test}


def test_reordered_functions_and_imports_select_nothing() -> None:
    before = "import a\nimport b\n\ndef one():\n    return a\n\ndef two():\n    return b\n"
    after = "import b\nimport a\n\ndef two():\n    return b\n\ndef one():\n    return a\n"
    path, test = "api/libs/ordered.py", f"{UNIT}/test_free.py"
    sources = {path: after, test: ""}
    record = CoverageMap({test}, {path: {"one": {test}, "two": {test}}}, {}, _digests(sources))
    assert Selector(sources, record, {test}).select([Change(path, before, after)]).tests == set()


@pytest.mark.parametrize("name", ["account", "tmp_path"])
def test_new_fixture_can_override_one_from_anywhere(name: str) -> None:
    path = f"{UNIT}/inner/conftest.py"
    request, other = f"{UNIT}/inner/test_request.py", f"{UNIT}/inner/test_other.py"
    after = f"import pytest\n\n@pytest.fixture\ndef {name}():\n    return 2\n"
    sources = {**SOURCES, path: after, request: f"def test_request({name}): ...\n", other: ""}
    selected = Selector(sources, None, {request, other}).select([Change(path, "import pytest\n", after)]).tests
    assert request in selected
    # Outer fixtures that use `account` get the override too, so every test below them counts.
    assert (other in selected) == (name == "account")


@pytest.mark.parametrize(
    ("newer", "source", "expected"),
    [
        # The test may have gained any call since it was recorded.
        (f"{UNIT}/test_mail.py", "def test_mail():\n    helper()\n", {"test_free.py", "test_mail.py"}),
        # Production code counts only if it imports the edited file and names what changed.
        (
            "api/libs/email_i18n.py",
            "from libs import limits\n\ndef render():\n    limits.clamp(1)\n",
            {"test_free.py", "test_mail.py"},
        ),
        (
            "api/libs/email_i18n.py",
            "from libs.limits import clamp\nSIZE = clamp(1)\n\ndef render(): ...\n",
            {"test_free.py", "test_mail.py"},
        ),
        ("api/libs/email_i18n.py", "from libs import limits\n\ndef render(): ...\n", {"test_free.py"}),
        ("api/libs/email_i18n.py", "def render(tool):\n    tool.clamp(1)\n", {"test_free.py"}),
        ("api/tests/helpers/clock.py", "from libs.limits import clamp as tick\n", {"test_free.py", "test_wait.py"}),
        ("api/tests/helpers/clock.py", "def tick():\n    return 1\n", {"test_free.py"}),
    ],
)
def test_code_newer_than_the_record_adds_its_tests(newer: str, source: str, expected: set[str]) -> None:
    path = "api/libs/limits.py"
    after = SOURCES[path].replace("return x", "return x + 1")
    sources = {**SOURCES, path: after, newer: source}
    tests = {name for name in sources if _is_test_file(name)}
    assert _names(Selector(sources, _map(), tests).select([Change(path, SOURCES[path], after)])) == expected


@pytest.mark.parametrize(
    ("header", "expected"),
    [("value=MISSING", True), ("value: Missing", True), ("value=1", False), ("value: int", False)],
)
@pytest.mark.parametrize("existing", ["", "def idle(value): ...\n"])
def test_conftest_header_that_can_fail_affects_every_test_below(existing: str, header: str, expected: bool) -> None:
    path, test = f"{UNIT}/inner/conftest.py", f"{UNIT}/inner/test_request.py"
    after = f"def idle({header}): ...\n"
    selection = Selector({path: after, test: ""}, None, {test}).select([Change(path, existing, after)])
    assert selection.tests == ({test} if expected else set())


def test_new_conftest_import_can_stop_every_test_below_from_loading() -> None:
    path = f"{UNIT}/inner/conftest.py"
    request = f"{UNIT}/inner/test_request.py"
    after = "import pytest\nimport handlers\n"
    selector = Selector({**SOURCES, path: after, request: ""}, None, {request})
    assert selector.select([Change(path, "import pytest\n", after)]).tests == {request}


def test_deleted_module_without_a_record_runs_everything() -> None:
    change = Change("api/libs/gone.py", "def gone():\n    return 1\n", None)
    with pytest.raises(RunEverythingError):
        Selector(SOURCES, _map(), set()).select([change])


def _write_part(directory: Path, suite: str, shard: int, shards: int) -> Path:
    path = directory / f"{suite}-{shard}.json"
    part: dict[str, object] = {"schema": 2, "suite": suite, "shard": shard, "shards": shards}
    part |= {
        "tests": list[str](),
        "functions": dict[str, object](),
        "imported": dict[str, object](),
        "sources": dict[str, object](),
    }
    path.write_text(json.dumps(part))
    return path


def test_incomplete_record_is_rejected(tmp_path: Path) -> None:
    parts = [_write_part(tmp_path, "unit", 1, 2), _write_part(tmp_path, "controllers", 1, 1)]
    with pytest.raises(RunEverythingError):
        CoverageMap.load(parts)
    CoverageMap.load([*parts, _write_part(tmp_path, "unit", 2, 2)])


def test_record_from_another_layout_is_rejected(tmp_path: Path) -> None:
    mixed = [_write_part(tmp_path, "unit", 1, 2), _write_part(tmp_path, "unit", 2, 3)]
    with pytest.raises(RunEverythingError, match="mixes shard layouts"):
        CoverageMap.load(mixed)
    mixed[0].write_text(mixed[0].read_text().replace('"schema": 2', '"schema": 0'))
    with pytest.raises(RunEverythingError, match="another format"):
        CoverageMap.load(mixed)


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
        "api/tests/unit_tests/test_app.py": "def test_app(): ...\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    _commit()
    return tmp_path


def _commit() -> None:
    subprocess.run(["git", "add", "-A"], check=True)
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, "commit", "-qm", "change"], check=True)


def _record(repository: Path, suite: str) -> None:
    data = CoverageData(str(repository / "coverage-data"))
    app = str(repository / "api/app.py")
    data.set_context("")
    data.add_arcs({app: [(8, 9)]})
    data.set_context("api/tests/unit_tests/test_app.py")
    data.add_arcs({app: [(-7, 7)], str(repository / "api/templates/mail.html"): [(1, 1)]})
    data.write()

    options = ["--suite", suite, "--shard-index", "1", "--shard-total", "1", "--output", f"map/{suite}-1.json"]
    main(["record", "--data-file", "coverage-data", *options])


def test_record_reduces_coverage_to_functions(repository: Path) -> None:
    _record(repository, "unit")
    part = json.loads((repository / "map/unit-1.json").read_text())
    assert part["tests"] == ["api/tests/unit_tests/test_app.py"]
    assert part["functions"] == {
        "api/app.py": {"App.name": [], "App.name'": [0], "setup": []},
        "api/never_imported.py": {"idle": []},
    }
    assert part["imported"] == {"api/app.py": ["setup"]}
    assert part["sources"]["api/app.py"] == digest((repository / "api/app.py").read_text())


def test_record_rejects_coverage_without_test_files(repository: Path) -> None:
    data = CoverageData(str(repository / "plain-data"))
    data.add_arcs({str(repository / "api/app.py"): [(8, 9)]})
    data.write()
    options = ["--suite", "unit", "--shard-index", "1", "--shard-total", "1", "--output", "map/unit-1.json"]
    with pytest.raises(ValueError, match="no test file contexts"):
        main(["record", "--data-file", "plain-data", *options])


def test_production_change_without_a_record_reports_why_everything_runs(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = repository / "api/app.py"
    app.write_text(app.read_text().replace("return 1", "return 2"))
    _commit()
    main(["select", "--base", "HEAD^1", "--map-dir", "map", "--output", "selection.json"])
    assert json.loads((repository / "selection.json").read_text())["mode"] == "full"
    assert "no coverage map is available" in capsys.readouterr().out


def test_unreadable_record_runs_everything_instead_of_failing(repository: Path) -> None:
    (repository / "map").mkdir()
    (repository / "map/unit-1.json").write_text("broken")
    main(["select", "--base", "HEAD", "--map-dir", "map", "--output", "selection.json"])
    result = json.loads((repository / "selection.json").read_text())
    assert result["mode"] == "full"
    assert result["integration"] is True


def test_recorded_map_selects_tests_for_a_committed_change(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _record(repository, "unit")
    _record(repository, "controllers")
    app = repository / "api/app.py"
    app.write_text(app.read_text().replace("self.x = value", "self.y = value"))
    (repository / "README.md").write_text("changed")
    _commit()
    main(["select", "--base", "HEAD^1", "--map-dir", "map", "--output", "selection.json"])
    assert json.loads((repository / "selection.json").read_text()) == {
        "mode": "partial",
        "tests": ["api/tests/unit_tests/test_app.py"],
        "integration": True,
    }
    assert capsys.readouterr().out == "1 API test files are affected. Integration tests run in full.\n"
