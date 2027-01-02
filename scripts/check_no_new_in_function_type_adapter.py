"""Reject new in-function pydantic.TypeAdapter(...) calls in API Python files.

Preconditions: Run from the repository root with Git available.
Use --staged for index contents or --base-rev for committed revisions.
Without either option, inspect local API changes against the main merge base.

Postconditions: TypeAdapter(...) calls inside def/async def bodies under api/
(excluding api/tests/) are rejected because constructing TypeAdapter compiles a
new core schema on every invocation. Module-level constants, class-body ClassVar
definitions, @cache/@lru_cache factory functions, and __get_pydantic_core_schema__
hooks remain allowed.
Identical existing occurrences and moves retain their Git baseline; copies fail.
For a justified exception, add `# guard-ignore: no-new-in-function-type-adapter -- <reason>`
on the line where the TypeAdapter(...) call starts.
Exit codes are 0 for success, 1 for violations, and 2 for check failures.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections import Counter
from pathlib import Path

from ast_grep_guard import (
    Match,
    Violation,
    filter_moved_matches,
    has_reasoned_guard_ignore,
    match_key,
    print_violations,
)
from check_no_new_base_model import working_file_versions
from check_no_new_test_doubles import changed_file_versions

RULE_ID = "no-new-in-function-type-adapter"
_CACHE_DECORATOR_NAMES = frozenset({"cache", "lru_cache"})
_EXEMPT_FUNCTION_NAMES = frozenset({"__get_pydantic_core_schema__"})
_PYDANTIC_MODULES = frozenset({"pydantic", "pydantic.type_adapter"})


def _is_cache_decorator(decorator: ast.expr) -> bool:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Name):
        return target.id in _CACHE_DECORATOR_NAMES
    if isinstance(target, ast.Attribute):
        return target.attr in _CACHE_DECORATOR_NAMES
    return False


def _is_exempt_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    if node.name in _EXEMPT_FUNCTION_NAMES:
        return True
    return any(_is_cache_decorator(decorator) for decorator in node.decorator_list)


def _is_type_adapter_call(
    node: ast.Call,
    *,
    direct_names: set[str],
    module_names: set[str],
) -> bool:
    func = node.func
    if isinstance(func, ast.Subscript):
        func = func.value
    if isinstance(func, ast.Name):
        return func.id in direct_names
    if isinstance(func, ast.Attribute) and func.attr == "TypeAdapter":
        if isinstance(func.value, ast.Name):
            return func.value.id in module_names
        if (
            isinstance(func.value, ast.Attribute)
            and func.value.attr == "type_adapter"
            and isinstance(func.value.value, ast.Name)
        ):
            return func.value.value.id in module_names
    return False


def _collect_pydantic_imports(tree: ast.AST) -> tuple[set[str], set[str]]:
    direct_names: set[str] = set()
    module_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in _PYDANTIC_MODULES:
            for alias in node.names:
                if alias.name == "TypeAdapter":
                    direct_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _PYDANTIC_MODULES:
                    module_names.add(alias.asname or alias.name.split(".")[0])
    return direct_names, module_names


def in_function_type_adapters(source: str) -> list[Match]:
    """Parse Python source and return unexempted TypeAdapter(...) calls inside functions."""
    if not source.strip():
        return []
    tree = ast.parse(source)
    direct_names, module_names = _collect_pydantic_imports(tree)
    if not direct_names and not module_names:
        return []

    lines = source.splitlines()
    matches: list[Match] = []

    class _Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self._func_exempt_stack: list[bool] = []

        def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
            self._func_exempt_stack.append(_is_exempt_function(node))
            for stmt in node.body:
                self.visit(stmt)
            self._func_exempt_stack.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._visit_function(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._visit_function(node)

        def visit_Call(self, node: ast.Call) -> None:
            if (
                self._func_exempt_stack
                and not self._func_exempt_stack[-1]
                and _is_type_adapter_call(
                    node, direct_names=direct_names, module_names=module_names
                )
            ):
                source_line = (
                    lines[node.lineno - 1] if 0 < node.lineno <= len(lines) else ""
                )
                if not has_reasoned_guard_ignore(source_line, RULE_ID):
                    segment = (
                        ast.get_source_segment(source, node) or source_line.strip()
                    )
                    matches.append(
                        Match(
                            line_number=node.lineno,
                            source_line=source_line,
                            text=segment,
                            meta_variables={},
                        )
                    )
            self.generic_visit(node)

    _Visitor().visit(tree)
    return matches


def _is_target_path(path: str) -> bool:
    rel = Path(path)
    return rel.is_relative_to("api") and not rel.is_relative_to("api/tests")


def find_new_in_function_type_adapters(
    versions: dict[str, tuple[str, str]],
) -> list[Violation]:
    """Compare complete source versions and return new API violations without changing files.

    Each removed occurrence offsets one identical addition, including moves between files.
    Parse failures propagate to the CLI as check failures.
    """
    removed: Counter[str] = Counter()
    added: list[tuple[str, Match]] = []
    for path, (old_source, new_source) in versions.items():
        if _is_target_path(path):
            existing = Counter(
                match_key(match) for match in in_function_type_adapters(old_source)
            )
            for match in in_function_type_adapters(new_source):
                key = match_key(match)
                if existing[key]:
                    existing[key] -= 1
                else:
                    added.append((path, match))
            removed.update(existing)
    return [
        Violation(
            path,
            match.line_number,
            f"{RULE_ID}: hoist TypeAdapter(...) to module or ClassVar scope (or use @cache) to avoid per-call schema compilation.",
        )
        for path, match in filter_moved_matches(added, removed)
    ]


def main() -> int:
    """Inspect local, staged, or committed changes; return 0, 1, or 2 for success, violations, or failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base-rev", help="Compare this revision with committed HEAD.")
    source.add_argument(
        "--staged", action="store_true", help="Compare staged changes with HEAD."
    )
    args = parser.parse_args()
    try:
        versions = (
            changed_file_versions(args)
            if args.base_rev or args.staged
            else working_file_versions()
        )
        violations = find_new_in_function_type_adapters(versions)
    except (OSError, RuntimeError, SyntaxError) as error:
        sys.stderr.write(f"{error}\n")
        return 2
    print_violations(sorted(violations, key=lambda item: (item.path, item.line_number)))
    return int(bool(violations))


if __name__ == "__main__":
    raise SystemExit(main())
