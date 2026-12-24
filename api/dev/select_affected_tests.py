"""Choose the API tests a pull request can affect.

The merge queue runs every test and records which test files executed which functions
(`record`). A pull request combines that record with its own diff (`select`). The merge queue
still runs everything, so a test missed here fails there instead of reaching main.

Selection prefers running too much: a change it cannot explain raises `RunEverythingError`.
Only the standard library is needed to select, because the planning job installs no packages.
See `api/dev/select_affected_tests.md` for the rules and their known gaps.
"""

import argparse
import ast
import builtins
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fnmatch import fnmatchcase
from functools import cached_property
from pathlib import Path

SCHEMA = 2
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
_CONTRACTS = "api/tests/e2e_tests/contracts/"
# Test roots of the integration job. It has no record, so it runs in full or not at all.
_INTEGRATION_ROOTS = (
    "api/tests/e2e_tests/middleware/workflow/",
    "api/tests/e2e_tests/middleware/tools/",
    "api/tests/e2e_tests/containers/",
)
# Test roots of the unit and controller jobs, which the record covers.
_RECORDED_TESTS = re.compile(
    r"api/(?:tests/(?:unit_tests|e2e_tests/contracts)|providers/(?:vdb|trace)/[^/]+/tests/unit_tests)/"
)
_DOTTED_NAME = re.compile(r"[A-Za-z_]\w*(?:\.\w+)+")
# How tests start a child interpreter.
_CHILD_PROCESS = re.compile(r"\bsys\.executable\b|\bmultiprocessing\b|\bProcessPoolExecutor\b|\bos\.fork\b")
# The first matching pattern decides. Targets are test files or directories, production modules
# (every test that executes them), or `text:` (every test file that contains the text).
# `None` runs everything. An empty tuple means that no test reads the file.
_PATH_RULES: tuple[tuple[str, tuple[str, ...] | None], ...] = (
    ("api/uv.lock", None),
    ("api/pyproject.toml", None),
    ("api/pytest.ini", None),
    ("api/dev/pytest_sharding.py", None),
    ("api/dev/select_affected_tests.py", None),
    (".github/workflows/api-tests.yml", None),
    ("api/.importlinter", ()),
    ("api/*.ruff.toml", ()),
    ("api/pyrefly-local-excludes.txt", ()),
    ("api/tests/*pyrefly.toml", ()),
    ("api/dev/*.md", ()),
    # Guides have upper-case names; generated documents that tests read do not.
    ("api/[A-Z]*.md", ()),
    ("api/*/[A-Z]*.md", ()),
    ("api/Dockerfile*", (f"{_CONTRACTS}dev/test_knowledge_fs_ci_workflow.py",)),
    ("api/docker/*", ("text:entrypoint",)),
    ("api/openapi/*", ("api/tests/unit_tests/dev/", "api/tests/unit_tests/controllers/common/test_schema.py")),
    (
        "api/.env.example",
        (f"{_CONTRACTS}configs/", "api/tests/unit_tests/configs/", f"{_CONTRACTS}test_pytest_dify.py"),
    ),
    ("api/locales/email/*", ("api/libs/email_i18n.py",)),
    ("api/templates/*", ("api/libs/email_i18n.py",)),
    ("api/migrations/*", ("text:migrations",)),
    ("docker/*", (_CONTRACTS, "api/tests/unit_tests/configs/")),
    ("scripts/*", (f"{_CONTRACTS}commands/", "api/tests/unit_tests/commands/")),
    (".github/workflows/*", (f"{_CONTRACTS}commands/", f"{_CONTRACTS}dev/")),
    ("packages/image-resources/*", (f"{_CONTRACTS}commands/",)),
    ("dify-agent/pyproject.toml", None),
)


class RunEverythingError(Exception):
    """The change has no trustworthy smaller test set; the message says why."""


@dataclass(frozen=True)
class Definition:
    """A function, or a statement outside functions, reduced to what selection compares."""

    source: str
    names: frozenset[str]
    owner: str | None = None
    defines: frozenset[str] = frozenset()
    # The attribute that an annotated class-level assignment declares.
    attribute: str | None = None
    # Whether running the statement can do more than bind the names in `defines`.
    effects: bool = False
    # Whether defining it runs other code, such as a decorator or the call in `x = register()`.
    calls: bool = False
    # Whether evaluating it on import can fail, which literals and builtins cannot.
    can_fail: bool = False
    # Names that a function's decorators and defaults use on import.
    eager_names: frozenset[str] = frozenset()
    # The name that tests request, if a fixture's decorator sets one.
    fixture: str | None = None
    # What callers and importers of a function can observe without running it.
    decorators: str = ""
    defaults: str = ""
    signature: str = ""

    @property
    def header(self) -> tuple[str, str, str]:
        return self.decorators, self.defaults, self.signature


# Calls and decorators that only build a value. Anything else could register something.
_PURE_CALLS = frozenset(
    {
        "Annotated",
        "ConfigDict",
        "ContextVar",
        "Decimal",
        "Field",
        "Literal",
        "NewType",
        "ParamSpec",
        "Path",
        "StringConstraints",
        "TypeAdapter",
        "TypeVar",
        "abstractmethod",
        "asynccontextmanager",
        "cache",
        "cached_property",
        "cast",
        "classmethod",
        "compile",
        "computed_field",
        "contextmanager",
        "dataclass",
        "dict",
        "field",
        "field_serializer",
        "field_validator",
        "fixture",
        "final",
        "float",
        "frozenset",
        "getLogger",
        "int",
        "len",
        "lru_cache",
        "model_serializer",
        "model_validator",
        "namedtuple",
        "overload",
        "override",
        "property",
        "runtime_checkable",
        "set",
        "setter",
        "sorted",
        "staticmethod",
        "str",
        "super",
        "timedelta",
        "total_ordering",
        "tuple",
        "validator",
        "wraps",
    }
)
# Bases that contribute no method an override could replace.
_NEUTRAL_BASES = frozenset({"ABC", "Generic", "Protocol", "object"})


@dataclass
class Module:
    functions: dict[str, Definition] = field(default_factory=dict)
    statements: dict[str, Definition] = field(default_factory=dict)
    # Bound name -> (module, original name, whether only type checkers see it).
    imports: dict[str, tuple[str, str | None, bool]] = field(default_factory=dict)
    # Imports that run with the module: (bound name, module, original name).
    loads: set[tuple[str, str, str | None]] = field(default_factory=set)
    # What runs on import, in order, each with the names that it uses and that are bound before it.
    layout: list[tuple[str, frozenset[str]]] = field(default_factory=list)
    # Every import in the file, including those inside functions.
    edges: list[tuple[str, str | None, str]] = field(default_factory=list)
    # Class -> the names of its bases, with those of nested classes.
    bases: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))

    @property
    def defined(self) -> frozenset[str]:
        top_level = {name for name in self.functions if "." not in name}
        return frozenset(top_level.union(*(item.defines for item in self.statements.values())))

    def uses(self, name: str) -> bool:
        return any(name in item.names for item in (*self.functions.values(), *self.statements.values()))


def _names(node: ast.AST) -> frozenset[str]:
    found: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            found.add(child.id)
        elif isinstance(child, ast.Attribute):
            found.add(child.attr)
        # Quoted annotations and `patch("module.name")` targets are references too.
        elif isinstance(child, ast.Constant) and isinstance(child.value, str) and len(child.value) <= 120:
            if " " not in child.value or "|" in child.value or "[" in child.value:
                found.update(_IDENTIFIER.findall(child.value))
    return frozenset(found)


def _last_name(node: ast.expr) -> str:
    """`c` for `a.b.c`, `c(...)`, and `c[...]`."""
    while isinstance(node, ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _calls(nodes: Iterable[ast.AST]) -> bool:
    return any(
        isinstance(child, ast.Call) and _last_name(child) not in _PURE_CALLS
        for node in nodes
        for child in ast.walk(node)
    )


_SAFE_NODES = (
    ast.Assign,
    ast.AnnAssign,
    ast.Constant,
    ast.Dict,
    ast.List,
    ast.Set,
    ast.Tuple,
    ast.UnaryOp,
    ast.keyword,
    ast.expr_context,
    ast.unaryop,
)


def _can_fail(nodes: Iterable[ast.AST]) -> bool:
    return any(
        not isinstance(child, _SAFE_NODES)
        and not (isinstance(child, ast.Name) and (isinstance(child.ctx, ast.Store) or child.id in vars(builtins)))
        for node in nodes
        for child in ast.walk(node)
    )


def _decorated(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> bool:
    return any(_last_name(decorator) not in _PURE_CALLS for decorator in node.decorator_list)


def _fixture_name(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call) and _last_name(decorator) == "fixture":
            for keyword in decorator.keywords:
                if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
                    return str(keyword.value.value)
    return None


def _blocks(node: ast.If | ast.Try | ast.With) -> list[list[ast.stmt]]:
    if isinstance(node, ast.With):
        return [node.body]
    if isinstance(node, ast.If):
        return [node.body, node.orelse]
    return [node.body, node.orelse, node.finalbody, *(handler.body for handler in node.handlers)]


def _outline(node: ast.If | ast.Try | ast.With) -> str:
    """Everything about a block except the bodies of its definitions, which are compared on their own."""
    headers: list[ast.AST] = []
    if isinstance(node, ast.If):
        headers.append(node.test)
    elif isinstance(node, ast.With):
        headers.extend(node.items)
    else:
        headers.extend(handler.type for handler in node.handlers if handler.type is not None)
    contents = [
        [
            child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) else ast.dump(child)
            for child in block
        ]
        for block in _blocks(node)
    ]
    return f"{type(node).__name__} {[ast.dump(header) for header in headers]} {contents}"


def _is_type_checking(node: ast.stmt) -> bool:
    return isinstance(node, ast.If) and ast.unparse(node.test).endswith("TYPE_CHECKING")


def _import_bindings(node: ast.Import | ast.ImportFrom, package: str) -> Iterator[tuple[str, str, str | None]]:
    """Yield (bound name, module, imported name) with relative imports resolved."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            yield alias.asname or alias.name.split(".")[0], alias.name, None
        return
    module = node.module or ""
    if node.level:
        parents = package.split(".")
        prefix = parents[: len(parents) - node.level + 1]
        module = ".".join([*prefix, *([module] if module else [])])
    for alias in node.names:
        yield alias.asname or alias.name, module, alias.name


def parse_module(source: str, package: str = "") -> Module:
    """Split a file into functions and everything that runs on import.

    A nested function belongs to the function that contains it. Repeated definitions, such as
    property setters, get a `'` suffix, so that `record` and `select` name them alike.
    """
    module = Module()
    bound_names: set[str] = set()

    def add_statement(key: str, definition: Definition) -> None:
        module.statements[key] = definition
        module.layout.append((key, definition.names & bound_names))
        if definition.owner is None:
            bound_names.update(definition.defines)

    def visit(body: Iterable[ast.stmt], prefix: str, owner: str | None, type_checking: bool) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                defaults = [item for item in [*node.args.defaults, *node.args.kw_defaults] if item is not None]
                name = prefix + node.name
                while name in module.functions:
                    name += "'"
                eager = [*node.decorator_list, *defaults]
                annotations = [child.annotation for child in ast.walk(node.args) if isinstance(child, ast.arg)]
                annotations = [item for item in [*annotations, node.returns] if item is not None]
                eager_names = frozenset[str]().union(*map(_names, eager))
                if eager_names:
                    module.layout.append((f"def {name}", eager_names & bound_names))
                if not prefix:
                    bound_names.add(node.name)
                module.functions[name] = Definition(
                    ast.dump(node),
                    _names(node),
                    owner,
                    calls=_decorated(node) or _calls(defaults),
                    can_fail=_can_fail([*eager, *annotations]),
                    eager_names=eager_names,
                    fixture=_fixture_name(node),
                    decorators=str([ast.dump(decorator) for decorator in node.decorator_list]),
                    defaults=str([ast.dump(default) for default in defaults]),
                    signature=f"{type(node).__name__} {ast.dump(node.args)} {node.returns and ast.dump(node.returns)}",
                )
            elif isinstance(node, ast.ClassDef):
                shell = ast.ClassDef(node.name, node.bases, node.keywords, [], node.decorator_list, node.type_params)
                name = owner or node.name
                add_statement(
                    f"{prefix}{ast.dump(shell)}",
                    Definition(
                        "",
                        _names(shell),
                        owner,
                        frozenset({name}),
                        calls=_decorated(node) or _calls([*node.bases, *node.keywords]),
                        can_fail=_can_fail([*node.bases, *node.keywords, *node.decorator_list]),
                    ),
                )
                module.bases[name].update(
                    # A dotted base stays unresolved, because its last part can also name something else here.
                    ast.unparse(base.value if isinstance(base, ast.Subscript) else base)
                    for base in node.bases
                )
                visit(node.body, f"{prefix}{node.name}.", name, type_checking)
            elif isinstance(node, ast.Import | ast.ImportFrom):
                for bound, target, original in _import_bindings(node, package):
                    module.imports[bound] = (target, original, type_checking)
                    if not type_checking:
                        bound_names.add(bound)
                        module.loads.add((bound, target, original))
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue  # A docstring.
            elif isinstance(node, ast.If | ast.Try | ast.With) and any(
                isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Import | ast.ImportFrom)
                for child in ast.walk(node)
            ):
                hidden = type_checking or _is_type_checking(node)
                if not hidden:
                    # Its condition decides which of the definitions below exist.
                    add_statement(
                        f"{prefix}{_outline(node)}",
                        Definition(
                            "",
                            _names(node),
                            owner,
                            frozenset({owner}) if owner else frozenset(),
                            effects=True,
                            can_fail=True,
                        ),
                    )
                for block in _blocks(node):
                    visit(block, prefix, owner, hidden if block is node.body else type_checking)
            else:
                stored = {
                    child.id
                    for child in ast.walk(node)
                    if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store)
                }
                defines = frozenset({owner}) if owner else frozenset(stored)
                attribute = None
                if owner and isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    attribute = node.target.id
                add_statement(
                    f"{prefix}{ast.dump(node)}",
                    Definition(
                        "",
                        _names(node),
                        owner,
                        defines,
                        attribute,
                        effects=not defines
                        or not isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign | ast.TypeAlias),
                        calls=_calls([node]),
                        can_fail=_can_fail([node]),
                    ),
                )

    tree = ast.parse(source)
    visit(tree.body, "", None, False)
    hidden = {
        id(child)
        for node in ast.walk(tree)
        if isinstance(node, ast.If) and _is_type_checking(node)
        for statement in node.body
        for child in ast.walk(statement)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom) and id(node) not in hidden:
            module.edges.extend(
                (target, original, bound) for bound, target, original in _import_bindings(node, package)
            )
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and _DOTTED_NAME.fullmatch(node.value):
            # `import_module("tasks.clean")` and Celery's task lists name modules in strings.
            module.edges.append((node.value, None, ""))
    return module


def function_lines(source: str) -> dict[int, str]:
    """Map each line in a function body to the function's name in `parse_module`.

    Decorators, defaults, and the signature run on import, so they are left out.
    """
    lines: dict[int, str] = {}
    seen: set[str] = set()

    def visit(body: Iterable[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                name = prefix + node.name
                while name in seen:
                    name += "'"
                seen.add(name)
                for line in range(node.body[0].lineno, (node.end_lineno or node.lineno) + 1):
                    lines[line] = name
            elif isinstance(node, ast.ClassDef):
                visit(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, ast.If | ast.Try | ast.With):
                for block in _blocks(node):
                    visit(block, prefix)

    visit(ast.parse(source).body, "")
    return lines


@dataclass
class CoverageMap:
    """Which test files executed which functions on a recent merge queue commit."""

    tests: set[str]
    # Every function of every measured file; an empty set means that no test executed it.
    functions: dict[str, dict[str, set[str]]]
    # Functions that ran while tests were being imported, when no test file owned the execution.
    imported: dict[str, set[str]]
    # Digest of every source file, which shows what changed after the record was made.
    sources: dict[str, str]

    @classmethod
    def load(cls, paths: Sequence[Path]) -> "CoverageMap":
        """Combine the parts of one run. A part that is missing would hide affected tests."""
        merged = cls(set(), {}, {}, {})
        found: dict[str, set[int]] = defaultdict(set)
        totals: dict[str, int] = {}
        for path in paths:
            part = json.loads(path.read_text(encoding="utf-8"))
            if part["schema"] != SCHEMA:
                raise RunEverythingError("the coverage map has another format")
            suite, index, total = part["suite"], part["shard"], part["shards"]
            if totals.setdefault(suite, total) != total:
                raise RunEverythingError("the coverage map mixes shard layouts")
            found[suite].add(index)
            tests = part["tests"]
            merged.tests.update(tests)
            for filename, functions in part["functions"].items():
                known = merged.functions.setdefault(filename, {})
                for name, indexes in functions.items():
                    known.setdefault(name, set()).update(tests[i] for i in indexes)
            merged.sources.update(part["sources"])
            for filename, names in part["imported"].items():
                merged.imported.setdefault(filename, set()).update(names)
        if set(totals) != {"unit", "controllers"} or any(
            found[suite] != set(range(1, total + 1)) for suite, total in totals.items()
        ):
            raise RunEverythingError("no complete coverage map is available")
        return merged


def _changed_statements(old: Module, new: Module) -> list[Definition]:
    """Code run on import that was added, removed, or moved past something it may depend on.

    A function is included only if it moved. Its other changes are compared separately.
    """
    keys = old.statements.keys() ^ new.statements.keys()
    shared = {key for key, _ in old.layout} & {key for key, _ in new.layout}
    before, after = ([item for item in module.layout if item[0] in shared] for module in (old, new))
    if before != after:
        for tag, *spans in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
            if tag != "equal":
                moved = before[spans[0] : spans[1]] + after[spans[2] : spans[3]]
                keys = keys | {key for key, _ in moved}
    return [
        old.statements.get(key) or new.statements.get(key) or new.functions[key.removeprefix("def ")] for key in keys
    ]


def _may_not_load(old: Module, new: Module) -> bool:
    """Whether a changed import or function header can stop the file from loading."""
    return old.loads != new.loads or any(
        item.can_fail and (name not in old.functions or old.functions[name].header != item.header)
        for name, item in new.functions.items()
    )


def digest(source: str) -> str:
    return hashlib.sha256(source.encode()).hexdigest()[:12]


def record(data_file: Path, output: Path, *, suite: str, shard: int, shards: int, root: Path) -> None:
    """Reduce coverage data with test file contexts to the functions each test file executed."""
    from coverage import Coverage, CoverageData

    data = CoverageData(str(data_file))
    data.read()
    tests = sorted(context for context in data.measured_contexts() if context)
    if not tests:
        raise ValueError("Coverage data has no test file contexts; run pytest with --record-coverage-map")
    position = {name: index for index, name in enumerate(tests)}
    omitted = Coverage(config_file=str(root / ".coveragerc"), data_file=None).get_option("run:omit")
    assert isinstance(omitted, list)
    functions: dict[str, dict[str, list[int]]] = {}
    imported: dict[str, list[str]] = {}
    sources = read_sources(root)
    for filename, source in sources.items():
        if _is_support(filename) or any(fnmatchcase(filename, pattern) for pattern in omitted):
            continue
        # A file without coverage data was never even imported, so no test depends on it.
        lines = function_lines(source)
        executed: dict[str, set[str]] = {name: set() for name in lines.values()}
        for line, contexts in data.contexts_by_lineno(str(root / filename)).items():
            if name := lines.get(line):
                executed[name].update(contexts)
        functions[filename] = {
            name: sorted(position[context] for context in contexts if context) for name, contexts in executed.items()
        }
        if during_import := sorted(name for name, contexts in executed.items() if "" in contexts):
            imported[filename] = during_import
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {
                "schema": SCHEMA,
                "suite": suite,
                "shard": shard,
                "shards": shards,
                "tests": tests,
                "functions": functions,
                "imported": imported,
                "sources": {name: digest(source) for name, source in sources.items()},
            },
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )


@dataclass(frozen=True)
class Change:
    path: str
    old: str | None
    new: str | None


@dataclass
class Selection:
    tests: set[str]
    integration: bool


class Selector:
    """Explain each changed file as a set of test files, using the checkout with the change applied."""

    def __init__(
        self,
        sources: Mapping[str, str],
        coverage_map: CoverageMap | None,
        tests: set[str],
        deleted: Iterable[str] = (),
    ) -> None:
        self.sources = sources
        self.map = coverage_map
        self.tests = tests
        self._parsed: dict[str, Module] = {}
        # Results are shared between lookups, so callers must not modify them.
        self._traced: dict[tuple[str, str], set[str]] = {}
        self._called: dict[tuple[str, str, str], set[str]] = {}
        self._closures: dict[str, set[str]] = {}
        self._executed: dict[str, set[str]] = {}
        # Files that still import a deleted module have to be found through its old name.
        self.module_paths = {self._module_name(path): path for path in [*deleted, *sources]}

    @staticmethod
    def _module_name(path: str) -> str:
        inner = path.split("/src/", 1)[1] if "/src/" in path else path.removeprefix("api/")
        return inner.removesuffix(".py").replace("/", ".").removesuffix(".__init__")

    def _package(self, path: str) -> str:
        name = self._module_name(path)
        return name if path.endswith("/__init__.py") else name.rpartition(".")[0]

    def module(self, path: str) -> Module:
        if path not in self._parsed:
            self._parsed[path] = parse_module(self.sources[path], self._package(path))
        return self._parsed[path]

    @cached_property
    def importers(self) -> dict[str, list[tuple[str, str | None, str]]]:
        """Imported file -> (importing file, imported name or None for the module, bound name)."""
        result: dict[str, list[tuple[str, str | None, str]]] = defaultdict(list)
        for path in self.sources:
            for target, original, bound in self.module(path).edges:
                if not bound and _is_support(path) and not _is_test_file(path):
                    # A shared helper that lists packages by name would link them to all of its tests.
                    continue
                if original and (submodule := self.module_paths.get(f"{target}.{original}")):
                    result[submodule].append((path, None, bound))
                elif imported := self.module_paths.get(target):
                    result[imported].append((path, original, bound))
        return result

    @cached_property
    def test_references(self) -> dict[str, set[str]]:
        """Test support file -> files that import it or name it, as `pytest_plugins` does."""
        result: dict[str, set[str]] = defaultdict(set)
        for path, source in self.sources.items():
            if not _is_support(path):
                continue
            for name in re.findall(r"""["'](tests(?:\.\w+)+)["']""", source):
                if target := self.module_paths.get(name):
                    result[target].add(path)
        for target, edges in self.importers.items():
            if _is_support(target):
                result[target].update(path for path, _, _ in edges)
        return result

    def select(self, changes: Sequence[Change]) -> Selection:
        selected: set[str] = set()
        integration = False
        for change in changes:
            tests = self._affected_by(change)
            selected |= tests
            integration |= self._is_production(change.path) and tests is not _NOTHING
            integration |= any(path.startswith(_INTEGRATION_ROOTS) for path in tests)
        if self.map is not None and any(self._is_production(change.path) for change in changes):
            # Main gained these after the record was made, so nothing is known about them.
            selected |= self.tests - self.map.tests
            selected |= self._outdated(self.map, changes)
            selected |= self._starting_python()
        recorded = {path for path in selected & self.tests if _RECORDED_TESTS.match(path)}
        return Selection(recorded, integration)

    def _starting_python(self) -> set[str]:
        """Tests that run code in a child interpreter, which the record cannot see."""
        result: set[str] = set()
        for path, source in self.sources.items():
            # The command tests run repository scripts, which have their own rule.
            if _is_support(path) and _CHILD_PROCESS.search(source) and not path.startswith(f"{_CONTRACTS}commands/"):
                result |= self._test_closure(path)
        return result

    def _outdated(self, record: CoverageMap, changes: Sequence[Change]) -> set[str]:
        """Tests that may reach the change only through code that is newer than the record."""
        edited = {change.path for change in changes}
        newer = {
            path
            for path, source in self.sources.items()
            if path not in edited and record.sources.get(path) != digest(source)
        }
        result = {path for path in newer if _is_test_file(path)}
        for change in changes:
            if not self._is_production(change.path) or not change.path.endswith(".py"):
                continue
            symbols = self._changed_symbols(change)
            symbols |= {bound for _, original, bound in self.importers.get(change.path, ()) if original in symbols}
            # Requiring an import keeps common names, such as `get`, from matching everywhere.
            for path in newer & {importer for importer, _, _ in self.importers.get(change.path, ())}:
                if _is_support(path):
                    result |= self._test_closure(path)
                    continue
                module = self.module(path)
                for name, definition in module.functions.items():
                    if definition.names & symbols:
                        result |= self._executing(path, name)
                if any(statement.names & symbols for statement in module.statements.values()):
                    result |= self._executing_module(path)
        return result

    def _changed_symbols(self, change: Change) -> set[str]:
        """The names by which other code reaches what a change edits."""
        package = self._package(change.path)
        old, new = (
            parse_module(source, package) if source is not None else Module() for source in (change.old, change.new)
        )
        symbols: set[str] = set()
        for name in old.functions.keys() | new.functions.keys():
            if old.functions.get(name) != new.functions.get(name):
                owner, _, method = name.rstrip("'").rpartition(".")
                symbols.add(owner.split(".")[0] if owner and method.startswith("__") else method)
        for statement in _changed_statements(old, new):
            symbols |= {statement.attribute} if statement.attribute else statement.defines
        return symbols

    @staticmethod
    def _is_production(path: str) -> bool:
        """Whether the running application can read the file."""
        return path.startswith(("api/", "docker/")) and not _is_support(path)

    def _affected_by(self, change: Change) -> set[str]:
        path = change.path
        for pattern, targets in _PATH_RULES:
            if fnmatchcase(path, pattern):
                if targets is None:
                    raise RunEverythingError(f"{path} affects every test")
                return self._rule_targets(path, targets) if targets else _NOTHING
        if not path.startswith("api/"):
            return _NOTHING
        if _is_support(path):
            return self._test_change(change)
        if not path.endswith(".py"):
            return self._data_change(path)
        return self._production_change(change)

    def _rule_targets(self, path: str, targets: Iterable[str]) -> set[str]:
        result: set[str] = set()
        for target in targets:
            if target.startswith("text:"):
                word = re.compile(rf"\b{re.escape(target.removeprefix('text:'))}\b")
                found = {
                    test
                    for source, text in self.sources.items()
                    if _is_support(source) and word.search(text)
                    for test in self._test_closure(source)
                }
            elif _is_support(target):
                found = {test for test in self.tests if test.startswith(target)}
            else:
                found = self._executing_module(target)
            if not found:
                raise RunEverythingError(f"the rule for {path} points to {target}, which selects no test")
            result |= found
        return result

    def _data_change(self, path: str) -> set[str]:
        """Tests that reach the code naming a data file."""
        name = path.rsplit("/", 1)[1]
        readers = [source for source, text in self.sources.items() if name in text]
        if not readers:
            raise RunEverythingError(f"no rule or code names {path}")
        result: set[str] = set()
        for reader in readers:
            result |= self._test_closure(reader) if _is_support(reader) else self._reaching_module(reader)
        return result

    # Tests and their support files. Coverage does not measure these, so imports decide.

    def _test_change(self, change: Change) -> set[str]:
        path = change.path
        name = path.rsplit("/", 1)[1]
        if not path.endswith(".py"):
            directory = path.rsplit("/", 2)[0]
            found = {test for test in self.sources if test.startswith(f"{directory}/") and _is_test_file(test)}
            for source, text in self.sources.items():
                if _is_support(source) and name in text:
                    found |= self._test_closure(source)
            if not found:
                raise RunEverythingError(f"no test names {path}")
            return found
        if _is_test_file(path):
            # Another test may import helpers from it.
            return self._test_closure(path)
        if name == "conftest.py":
            return self._conftest_change(change)
        result = set(self._test_closure(path))
        if name == "__init__.py":
            package = self._package(path)
            old, new = (parse_module(source or "", package) for source in (change.old, change.new))
            if _may_not_load(old, new) or _changed_statements(old, new):
                # Importing anything below the package runs this file first.
                directory = path.removesuffix("__init__.py")
                for source in self.sources:
                    if source.startswith(directory):
                        result |= self._test_closure(source)
        return result

    def _test_closure(self, path: str) -> set[str]:
        """The test files that reach a test support file through imports."""
        if path in self._closures:
            return self._closures[path]
        result: set[str] = set()
        seen = {path}
        pending = [path]
        while pending:
            current = pending.pop()
            if _is_test_file(current):
                if current in self.sources:
                    result.add(current)
            elif current.endswith("/conftest.py"):
                result |= self._below(current)
            for importer in self.test_references.get(current, ()):
                if importer not in seen:
                    seen.add(importer)
                    pending.append(importer)
        self._closures[path] = result
        return result

    def _below(self, conftest: str) -> set[str]:
        directory = conftest.rsplit("/", 1)[0]
        return {path for path in self.sources if path.startswith(f"{directory}/") and _is_test_file(path)}

    def _conftest_change(self, change: Change) -> set[str]:
        """Follow changed fixtures to the tests that request them by name."""
        path = change.path
        # Another conftest can import these fixtures, which offers them to the tests below it as well.
        consumers = self._test_closure(path)
        if change.old is None or change.new is None:
            return consumers
        package = self._package(path)
        old, new = parse_module(change.old, package), parse_module(change.new, package)
        if _changed_statements(old, new):
            return consumers
        names = {name for name in old.functions if new.functions.get(name) != old.functions[name]}
        names |= {name for name, origin in old.imports.items() if new.imports.get(name) != origin}
        added = (new.functions.keys() | new.imports.keys()) - old.functions.keys() - old.imports.keys()

        def applies_implicitly(name: str) -> bool:
            if name.startswith("pytest_"):
                return True
            # Other decorators than `fixture` can register a function that no test names.
            return any(
                "'autouse'" in self._fixture_source(module, name)
                or (name in module.functions and module.functions[name].calls)
                for module in (old, new)
            )

        # A helper class is reached through its name, not through the names of its methods.
        names |= {owner for name in names if (owner := name.split(".")[0]) in old.defined}
        names |= {owner for name in added if "." in name and (owner := name.split(".")[0]) in old.defined}

        # A new fixture can override one from an outer conftest, a plugin, or pytest itself.
        names |= {name for name in added if "." not in name}
        while True:
            names |= {
                item.fixture
                for module in (old, new)
                for name, item in module.functions.items()
                if name in names and item.fixture
            }
            if any(applies_implicitly(name) for name in names):
                return consumers
            users = {
                user
                for name, item in new.functions.items()
                if _mentions(item.source, names)
                for user in (name, name.split(".")[0])
            }
            for item in new.statements.values():
                if item.names & names:
                    users |= item.defines
            users -= names
            if not users:
                break
            names |= users
        result: set[str] = set()
        for source, text in self.sources.items():
            if source != path and _is_support(source) and _mentions(text, names):
                result |= self._test_closure(source)
        result &= consumers
        # A new import or function header can stop the file from loading, which any test below it shows.
        return result or (consumers if _may_not_load(old, new) else set())

    def _fixture_source(self, module: Module, name: str) -> str:
        """The definition of a fixture that a conftest defines or imports."""
        if name in module.functions:
            return module.functions[name].source
        target, original, _ = module.imports.get(name, ("", None, False))
        path = self.module_paths.get(target)
        if original is None or path not in self.sources or not _is_support(path):
            return ""
        function = self.module(path).functions.get(original)
        return function.source if function else ""

    # Production code. The record decides for function bodies; names decide for the rest.

    def _record(self) -> CoverageMap:
        if self.map is None:
            raise RunEverythingError("no coverage map is available for a production change")
        return self.map

    def _executing(self, path: str, function: str) -> set[str]:
        """Tests that ran a function. A function newer than the record counts as its whole module."""
        functions = self._record().functions.get(path, {})
        return functions[function] if function in functions else self._executing_module(path)

    def _executing_module(self, path: str) -> set[str]:
        """Tests that ran any function of a module.

        `.coveragerc` omits some modules, others are newer than the record or have no executed function.
        Something has to import such a module to use it, so the tests that run its importers stand in
        for its own.
        """
        record = self._record()
        if path in self._executed:
            return self._executed[path]
        result: set[str] = set()
        seen = {path}
        pending = [path]
        while pending:
            current = pending.pop()
            # Tests may import a module without executing any function of it, such as one with only enums.
            if executed := set[str]().union(*record.functions.get(current, {}).values()):
                result |= executed
                continue
            if current not in self.sources and current not in record.functions:
                raise RunEverythingError(f"{current} was not measured")
            for importer, _, _ in self.importers.get(current, ()):
                if _is_support(importer):
                    result |= self._test_closure(importer)
                elif importer not in seen:
                    seen.add(importer)
                    pending.append(importer)
        self._executed[path] = result
        return result

    def _production_change(self, change: Change) -> set[str]:
        path = change.path
        package = self._package(path)
        old = parse_module(change.old or "", package)
        new = parse_module(change.new or "", package)
        if change.old is None and not (path.endswith("/__init__.py") and (new.layout or new.loads)):
            # Only code that this change also edits can use a new file. The exception is an initializer,
            # which existing modules below it run as soon as it exists.
            return set()
        result: set[str] = set()
        traced: set[str] = set()
        during_import = self._record().imported.get(path, set())
        if change.new is None:
            # Whatever still imports the module fails, even if it uses nothing from it.
            result |= self._reaching_module(path)
        eager = False
        for name, definition in old.functions.items():
            current = new.functions.get(name)
            if current == definition:
                continue
            if current is None and definition.calls:
                # Its registration disappears as well.
                result |= self._reaching_module(path)
            if current and current.signature != definition.signature:
                eager |= current.can_fail
            if current and (current.decorators, current.defaults) != (definition.decorators, definition.defaults):
                eager = True
                if current.calls or definition.calls:
                    # Tests of anything else in the module now see another registration.
                    result |= self._reaching_module(path)
            result |= self._executing(path, name)
            method = name.rsplit(".", 1)[-1].rstrip("'")
            if name in during_import or (current and current.decorators != definition.decorators):
                traced.add(name.split(".")[0])
            elif current is None or current.signature != definition.signature:
                if definition.owner is None or (method.startswith("__") and method.endswith("__")):
                    traced.add(name.split(".")[0])
                else:
                    result |= self._calling(path, definition.owner, method)
        known = old.defined | set(old.imports)
        statements = _changed_statements(old, new)
        for statement in statements:
            defines = statement.defines
            if path.startswith("api/configs/") and statement.attribute:
                result |= self._reading_setting(path, statement.attribute)
                continue
            traced |= defines & known
            if statement.effects or statement.calls:
                # A bare call, such as a registration, has effects that no name leads to.
                result |= self._reaching_module(path)
        for name, origin in old.imports.items():
            # Code that still uses a removed import now fails.
            if not origin[2] and new.imports.get(name) != origin:
                traced.add(name)
        added = [item for name, item in new.functions.items() if name not in old.functions]
        eager |= any(item.can_fail for item in added)
        if any(item.calls for item in added):
            # Defining a function runs its decorators and defaults, which can register something.
            result |= self._reaching_module(path)
        for owner in new.bases.keys() - old.bases.keys():
            result |= self._registering(path, new, owner)
        # A name that keeps its spelling but becomes something else.
        traced |= {name for name in new.functions if name in known and name not in old.functions}
        for name in new.functions.keys() - old.functions.keys():
            owner = new.functions[name].owner
            if owner is None or owner not in old.defined:
                continue
            method = name.rsplit(".", 1)[1]
            decorators = new.functions[name].decorators
            changes_class = any(f"'{kind}'" in decorators for kind in ("abstractmethod", "property", "cached_property"))
            if changes_class or (method.startswith("__") and method.endswith("__")):
                # Python calls special methods implicitly, and every class inherits defaults from `object`.
                # An abstract method stops existing subclasses from being created, and a property can
                # replace an attribute that existing code assigns.
                traced.add(owner)
            else:
                result |= self._overriding(path, new, owner, method)
        loads = old.loads ^ new.loads if change.new is not None else set()
        for bound, _, _ in loads:
            traced.add(bound)
            if not old.uses(bound) and not new.uses(bound):
                # An import that nothing uses is there for its side effects or for other modules.
                result |= self._reaching_module(path)
        for name in traced:
            result |= self._tracing(path, name)
        # Unless it is as simple as a literal, import-time code can stop the module from loading,
        # which only a test that loads it shows.
        eager = eager or bool(loads) or any(statement.can_fail for statement in statements)
        if eager and result.isdisjoint(loading := self._loading(path)):
            result |= loading
        return result

    def _reading_setting(self, path: str, name: str) -> set[str]:
        """Tests that read one setting.

        Every module shares one settings object, so tracing its class would select every test.
        Setting names are unique, which makes the name itself a precise reference.
        """
        result = self._rule_targets(path, ("api/tests/unit_tests/configs/", f"{_CONTRACTS}configs/"))
        for source, text in self.sources.items():
            if not _mentions(text, {name}):
                continue
            if _is_support(source):
                result |= self._test_closure(source)
                continue
            module = self.module(source)
            for function, definition in module.functions.items():
                if name in definition.names:
                    result |= self._executing(source, function)
            for statement in module.statements.values():
                if name in statement.names and statement.attribute != name:
                    for defined in statement.defines:
                        result |= self._tracing(source, defined)
        return result

    def _calling(self, path: str, owner: str, method: str) -> set[str]:
        """Tests that use a class and also reach code naming one of its methods, even if they replace the method."""
        if (path, owner, method) in self._called:
            return self._called[path, owner, method]
        result: set[str] = set()
        for source, text in self.sources.items():
            # The substring check is much cheaper and rules out most files.
            if method not in text or not _mentions(text, {method}):
                continue
            if _is_support(source):
                result |= self._test_closure(source)
                continue
            module = self.module(source)
            for function, definition in module.functions.items():
                if method in definition.names:
                    result |= self._executing(source, function)
            if any(method in statement.names for statement in module.statements.values()):
                result |= self._executing_module(source)
        self._called[path, owner, method] = result & self._tracing(path, owner)
        return self._called[path, owner, method]

    def _ancestors(self, path: str, edited: Module, owner: str) -> tuple[list[tuple[str, str]], bool]:
        """The (file, class) pairs that a class inherits from, and whether that is all of them."""
        found: list[tuple[str, str]] = []
        complete = True
        pending = [(path, owner)]
        while pending:
            current, name = pending.pop()
            module = edited if current == path else self.module(current)
            for base in module.bases.get(name, set()) - _NEUTRAL_BASES:
                target, original, _ = module.imports.get(base, ("", None, False))
                source = self.module_paths.get(target)
                if base in module.bases:
                    ancestor = (current, base)
                elif original is not None and source in self.sources and original in self.module(source).bases:
                    ancestor = (source, original)
                else:
                    complete = False
                    continue
                if ancestor not in found and ancestor != (path, owner):
                    found.append(ancestor)
                    pending.append(ancestor)
        return found, complete

    def _overriding(self, path: str, edited: Module, owner: str, method: str) -> set[str]:
        """Tests that could now call a new method where they called an inherited one before."""
        ancestors, complete = self._ancestors(path, edited, owner)
        if not complete:
            # A dependency's class may define the method, and the record does not contain it.
            return self._tracing(path, owner)
        inherited: set[str] = set()
        for source, name in ancestors:
            if f"{name}.{method}" in (edited if source == path else self.module(source)).functions:
                inherited |= self._executing(source, f"{name}.{method}")
        return inherited & self._tracing(path, owner) if inherited else inherited

    def _registering(self, path: str, edited: Module, owner: str) -> set[str]:
        """Tests that a new class can affect because a base class reacts to being subclassed."""
        result: set[str] = set()
        for source, name in self._ancestors(path, edited, owner)[0]:
            if f"{name}.__init_subclass__" in (edited if source == path else self.module(source)).functions:
                result |= self._reaching_module(path) | self._tracing(source, name)
        return result

    def _loading(self, path: str) -> set[str]:
        """Tests that import a module, or anything in its package if it is the initializer."""
        result = set(self._executing_module(path)) or self._importing(path)
        if path.endswith("/__init__.py"):
            directory = path.removesuffix("__init__.py")
            for source in self.sources:
                if source.startswith(directory) and not _is_support(source):
                    result |= self._executing_module(source)
        return result

    def _importing(self, path: str) -> set[str]:
        """Tests that execute a direct importer of a module."""
        result: set[str] = set()
        for importer, _, _ in self.importers.get(path, ()):
            result |= self._test_closure(importer) if _is_support(importer) else self._executing_module(importer)
        return result

    def _reaching_module(self, path: str) -> set[str]:
        """Tests that execute a module or one of its direct importers."""
        return self._loading(path) | self._importing(path)

    def _tracing(self, path: str, name: str) -> set[str]:
        """Tests that execute a function mentioning a name, followed through imports and definitions."""
        if (path, name) in self._traced:
            return self._traced[path, name]
        result: set[str] = set()
        seen = {(path, name)}
        pending = [(path, name)]

        def follow(target: str, other: str) -> None:
            if (target, other) not in seen:
                seen.add((target, other))
                pending.append((target, other))

        while pending:
            current, symbol = pending.pop()
            if current in self.sources:
                module = self.module(current)
                during_import = self._record().imported.get(current, set())
                for function, definition in module.functions.items():
                    if symbol in definition.names or definition.owner == symbol:
                        result |= self._executing(current, function)
                        if function in during_import or symbol in definition.eager_names:
                            follow(current, function.split(".")[0])
                for statement in module.statements.values():
                    if symbol in statement.names:
                        for defined in statement.defines:
                            follow(current, defined)
                        if statement.effects:
                            result |= self._executing_module(current)
            for importer, original, bound in self.importers.get(current, ()):
                if original not in (None, "*", symbol):
                    continue
                if _is_support(importer):
                    if original == symbol or _mentions(self.sources[importer], {symbol}):
                        result |= self._test_closure(importer)
                else:
                    follow(importer, bound if original == symbol else symbol)
        self._traced[path, name] = result
        return result


# Distinguishes "no test reads this file" from "no test executes this code".
_NOTHING: set[str] = set()


def _mentions(text: str, names: Iterable[str]) -> bool:
    pattern = "|".join(re.escape(name) for name in sorted(names))
    return bool(pattern) and re.search(rf"\b(?:{pattern})\b", text) is not None


def _is_support(path: str) -> bool:
    """Whether a file belongs to the tests rather than to the application."""
    return "/tests/" in path or path.endswith("/conftest.py")


def _is_test_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return "/tests/" in path and name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def _git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=root, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def read_changes(root: Path, base: str) -> list[Change]:
    """The difference between a base commit and the checkout's HEAD, with renames as delete and add."""
    fields = _git(root, "diff", "--name-status", "--no-renames", "-z", base, "HEAD").split("\0")[:-1]
    changes = []
    for status, path in zip(fields[::2], fields[1::2], strict=True):
        if not path.endswith(".py"):
            changes.append(Change(path, None, None))
            continue
        changes.append(
            Change(
                path,
                None if status == "A" else _git(root, "show", f"{base}:{path}"),
                None if status == "D" else _git(root, "show", f"HEAD:{path}"),
            )
        )
    return changes


def read_sources(root: Path) -> dict[str, str]:
    paths = _git(root, "ls-files", "-z", "--", "api/*.py").split("\0")[:-1]
    return {path: (root / path).read_text(encoding="utf-8") for path in paths}


def main(arguments: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    recorder = commands.add_parser("record", help="Reduce one shard's coverage data to a part of the map.")
    recorder.add_argument("--data-file", type=Path, required=True)
    recorder.add_argument("--suite", choices=("unit", "controllers"), required=True)
    recorder.add_argument("--shard-index", type=int, required=True)
    recorder.add_argument("--shard-total", type=int, required=True)
    recorder.add_argument("--output", type=Path, required=True)
    selector = commands.add_parser("select", help="Write the test files that the change from --base can affect.")
    selector.add_argument("--base", required=True)
    selector.add_argument("--map-dir", type=Path, required=True, help="Directory that holds the parts of the map.")
    selector.add_argument("--output", type=Path, required=True)
    options = parser.parse_args(arguments)
    root = Path.cwd()
    if options.command == "record":
        record(
            options.data_file,
            options.output,
            suite=options.suite,
            shard=options.shard_index,
            shards=options.shard_total,
            root=root,
        )
        return
    reason = None
    selection = None
    try:
        parts = sorted(options.map_dir.rglob("*.json")) if options.map_dir.is_dir() else []
        sources = read_sources(root)
        tests = {path for path in sources if _is_test_file(path)}
        coverage_map = CoverageMap.load(parts) if parts else None
        changes = read_changes(root, options.base)
        deleted = [change.path for change in changes if change.path.endswith(".py") and change.new is None]
        selection = Selector(sources, coverage_map, tests, deleted).select(changes)
    except RunEverythingError as error:
        reason = str(error)
    except Exception as error:  # A defect here must cost time, never coverage.
        reason = f"selection failed with {type(error).__name__}: {error}"
        sys.stderr.write(f"::warning::{reason}\n")
    if selection is None:
        result: dict[str, object] = {"mode": "full", "reason": reason, "integration": True}
    else:
        result = {"mode": "partial", "tests": sorted(selection.tests), "integration": selection.integration}
    options.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if selection is None:
        sys.stdout.write(f"All API tests run: {reason}.\n")
    else:
        integration = "run in full" if selection.integration else "are skipped"
        sys.stdout.write(f"{len(selection.tests)} API test files are affected. Integration tests {integration}.\n")


if __name__ == "__main__":
    main()
