#!/usr/bin/env python3
"""Require App and Agent persistence to go through repositories.app_quota_repository.

Direct ORM instantiation (``App(...)``, ``Agent(...)``), constructor bypasses
(``App.__new__(...)``, ``Agent.__new__(...)``), and SQLAlchemy core/bulk inserts
targeting ``models.model.App`` or ``models.agent.Agent`` are only permitted inside
``api/repositories/app_quota_repository.py`` so every counted Cloud App and Roster
Agent write path enforces authoritative quota admission by construction.

Production Python sources and stubs under ``api/`` are scanned (excluding
``api/tests/``, ``api/migrations/``, and ``api/repositories/app_quota_repository.py``).
Optional paths allow focused local checks; CI scans all of ``api/``.
"""

from __future__ import annotations

import argparse
import ast
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_ROOT = REPO_ROOT / "api"
ALLOWED_MODULE = "api/repositories/app_quota_repository.py"
EXCLUDED_PREFIXES = ("api/tests/", "api/migrations/")
PRUNED_DIR_NAMES = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "node_modules",
        "storage",
        "venv",
    }
)

_APP_TARGETS = frozenset({"models.App", "models.model.App"})
_AGENT_TARGETS = frozenset({"models.Agent", "models.agent.Agent"})
_ALL_MODEL_TARGETS = _APP_TARGETS | _AGENT_TARGETS
_APP_TABLE_TARGETS = frozenset(f"{target}.__table__" for target in _APP_TARGETS)
_AGENT_TABLE_TARGETS = frozenset(f"{target}.__table__" for target in _AGENT_TARGETS)
_ALL_TABLE_TARGETS = _APP_TABLE_TARGETS | _AGENT_TABLE_TARGETS
_INSERT_CALL_NAMES = frozenset({"insert", "pg_insert", "mysql_insert", "sqlite_insert"})

_APP_GUIDANCE = (
    "Use repositories.app_quota_repository.create_app_record "
    "(or create_hidden_agent_runtime_app_record for internal hidden runtime Apps)."
)
_AGENT_GUIDANCE = (
    "Use repositories.app_quota_repository.create_roster_agent_record "
    "(or create_workflow_only_agent_record for non-counted workflow-only Agents)."
)


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    column: int
    message: str


def _normalize_ref(reference: str) -> str:
    if reference == "api.models" or reference.startswith("api.models."):
        return reference.removeprefix("api.")
    return reference


def _resolve_relative_module(file_rel_path: str, module: str | None, level: int) -> str:
    if level <= 0:
        return _normalize_ref(module or "")
    rel = Path(file_rel_path)
    parts = list(rel.parts)
    if parts and parts[0] == "api":
        parts = parts[1:]
    if not parts:
        return _normalize_ref(module or "")
    package_parts = parts[:-1]
    up = level - 1
    if up > len(package_parts):
        base_parts: list[str] = []
    elif up == 0:
        base_parts = package_parts
    else:
        base_parts = package_parts[:-up]
    if module:
        base_parts = [*base_parts, *module.split(".")]
    return _normalize_ref(".".join(base_parts))


def _resolve_expr(node: ast.AST, scopes: list[dict[str, str]]) -> str:
    if isinstance(node, ast.Name):
        for scope in reversed(scopes):
            if node.id in scope:
                return scope[node.id]
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _resolve_expr(node.value, scopes)
        if not parent:
            return ""
        return _normalize_ref(f"{parent}.{node.attr}")
    return ""


def _guidance_for(target: str) -> str:
    if target in _APP_TARGETS or target in _APP_TABLE_TARGETS:
        return _APP_GUIDANCE
    return _AGENT_GUIDANCE


def _entity_label(target: str) -> str:
    if target in _APP_TARGETS or target in _APP_TABLE_TARGETS:
        return "App"
    return "Agent"


class _InstantiationChecker(ast.NodeVisitor):
    def __init__(self, *, rel_path: str) -> None:
        self._rel_path = rel_path
        initial_scope: dict[str, str] = {}
        if rel_path == "api/models/model.py":
            initial_scope["App"] = "models.model.App"
        elif rel_path == "api/models/agent.py":
            initial_scope["Agent"] = "models.agent.Agent"
        self._scopes: list[dict[str, str]] = [initial_scope]
        self.violations: list[Violation] = []

    def _bind(self, name: str, target: str) -> None:
        self._scopes[-1][name] = _normalize_ref(target)

    def _unbind(self, name: str) -> None:
        self._scopes[-1][name] = name

    def _record(self, node: ast.Call, message: str) -> None:
        self.violations.append(
            Violation(
                path=self._rel_path,
                line=node.lineno,
                column=node.col_offset + 1,
                message=message,
            )
        )

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            module_name = _normalize_ref(alias.name)
            if alias.asname:
                self._bind(alias.asname, module_name)
            else:
                top_level = alias.name.split(".", 1)[0]
                self._bind(top_level, _normalize_ref(top_level))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        base = _resolve_relative_module(self._rel_path, node.module, node.level)
        for alias in node.names:
            if alias.name == "*":
                continue
            local_name = alias.asname or alias.name
            qualified = f"{base}.{alias.name}" if base else alias.name
            self._bind(local_name, qualified)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        self._bind_assignment(node.targets, node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.annotation is not None:
            self.visit(node.annotation)
        if node.value is not None:
            self.visit(node.value)
            self._bind_assignment([node.target], node.value)

    def _bind_assignment(self, targets: Iterable[ast.expr], value: ast.expr) -> None:
        for target in targets:
            if isinstance(target, ast.Name):
                resolved = _resolve_expr(value, self._scopes)
                if resolved:
                    self._bind(target.id, resolved)
                else:
                    self._unbind(target.id)
            elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(
                value, (ast.Tuple, ast.List)
            ):
                if len(target.elts) == len(value.elts):
                    for elt_target, elt_value in zip(
                        target.elts, value.elts, strict=True
                    ):
                        self._bind_assignment([elt_target], elt_value)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._visit_arguments(node.args)
        if node.returns is not None:
            self.visit(node.returns)
        param_scope: dict[str, str] = {}
        for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
            param_scope[arg.arg] = arg.arg
        if node.args.vararg is not None:
            param_scope[node.args.vararg.arg] = node.args.vararg.arg
        if node.args.kwarg is not None:
            param_scope[node.args.kwarg.arg] = node.args.kwarg.arg
        self._scopes.append(param_scope)
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._scopes.pop()

    def _visit_arguments(self, args: ast.arguments) -> None:
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
            if arg.annotation is not None:
                self.visit(arg.annotation)
        if args.vararg is not None and args.vararg.annotation is not None:
            self.visit(args.vararg.annotation)
        if args.kwarg is not None and args.kwarg.annotation is not None:
            self.visit(args.kwarg.annotation)
        for default in args.defaults:
            self.visit(default)
        for default in args.kw_defaults:
            if default is not None:
                self.visit(default)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword)
        # Rebinding a local class name (e.g. unrelated ``class App``) shadows imported names
        # except for the canonical ORM model declarations themselves.
        is_canonical_model = (
            self._rel_path == "api/models/model.py" and node.name == "App"
        ) or (self._rel_path == "api/models/agent.py" and node.name == "Agent")
        if not is_canonical_model:
            self._unbind(node.name)
        self._scopes.append({})
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._scopes.pop()

    def visit_Call(self, node: ast.Call) -> None:
        resolved_func = _resolve_expr(node.func, self._scopes)
        if resolved_func in _ALL_MODEL_TARGETS:
            entity = _entity_label(resolved_func)
            self._record(
                node,
                f"no-direct-app-or-agent-instantiation: do not instantiate {entity} directly. "
                f"{_guidance_for(resolved_func)}",
            )
        elif resolved_func.endswith(".__new__"):
            owner = resolved_func.removesuffix(".__new__")
            if owner in _ALL_MODEL_TARGETS:
                entity = _entity_label(owner)
                self._record(
                    node,
                    f"no-direct-app-or-agent-instantiation: do not construct {entity} via __new__. "
                    f"{_guidance_for(owner)}",
                )
            elif owner == "object" and node.args:
                target = _resolve_expr(node.args[0], self._scopes)
                if target in _ALL_MODEL_TARGETS:
                    entity = _entity_label(target)
                    self._record(
                        node,
                        f"no-direct-app-or-agent-instantiation: do not construct {entity} via object.__new__. "
                        f"{_guidance_for(target)}",
                    )
        elif resolved_func.endswith(".__table__.insert"):
            owner = resolved_func.removesuffix(".__table__.insert")
            if owner in _ALL_MODEL_TARGETS:
                entity = _entity_label(owner)
                self._record(
                    node,
                    f"no-direct-app-or-agent-instantiation: do not insert into {entity}.__table__ directly. "
                    f"{_guidance_for(owner)}",
                )
        else:
            self._check_bulk_or_core_insert(node, resolved_func)

        self.generic_visit(node)

    def _check_bulk_or_core_insert(self, node: ast.Call, resolved_func: str) -> None:
        leaf = resolved_func.rsplit(".", 1)[-1] if resolved_func else ""
        if leaf in _INSERT_CALL_NAMES:
            target_arg: ast.expr | None = node.args[0] if node.args else None
            if target_arg is None:
                for kw in node.keywords:
                    if kw.arg == "table":
                        target_arg = kw.value
                        break
            if target_arg is not None:
                resolved_target = _resolve_expr(target_arg, self._scopes)
                if (
                    resolved_target in _ALL_MODEL_TARGETS
                    or resolved_target in _ALL_TABLE_TARGETS
                ):
                    entity = _entity_label(resolved_target)
                    self._record(
                        node,
                        f"no-direct-app-or-agent-instantiation: do not insert {entity} rows via SQLAlchemy insert(). "
                        f"{_guidance_for(resolved_target)}",
                    )
        elif leaf == "bulk_insert_mappings":
            mapper_arg: ast.expr | None = node.args[0] if node.args else None
            if mapper_arg is None:
                for kw in node.keywords:
                    if kw.arg == "mapper":
                        mapper_arg = kw.value
                        break
            if mapper_arg is not None:
                resolved_target = _resolve_expr(mapper_arg, self._scopes)
                if resolved_target in _ALL_MODEL_TARGETS:
                    entity = _entity_label(resolved_target)
                    self._record(
                        node,
                        f"no-direct-app-or-agent-instantiation: do not bulk-insert {entity} rows directly. "
                        f"{_guidance_for(resolved_target)}",
                    )


def is_scanned_path(rel_path: str) -> bool:
    normalized = rel_path.replace("\\", "/")
    if not normalized.startswith("api/"):
        return False
    if not normalized.endswith((".py", ".pyi")):
        return False
    if normalized == ALLOWED_MODULE:
        return False
    return not normalized.startswith(EXCLUDED_PREFIXES)


def check_source(source: str, *, rel_path: str) -> list[Violation]:
    tree = ast.parse(source, filename=rel_path)
    checker = _InstantiationChecker(rel_path=rel_path)
    checker.visit(tree)
    return checker.violations


def iter_python_files(paths: Iterable[Path]) -> list[Path]:
    files: list[Path] = []
    for raw_path in paths:
        path = raw_path if raw_path.is_absolute() else (REPO_ROOT / raw_path)
        if not path.exists():
            raise RuntimeError(f"Scan path does not exist: {raw_path}")
        if path.is_file():
            files.append(path)
        else:
            for root, dirnames, filenames in os.walk(path):
                dirnames[:] = sorted(
                    dirname
                    for dirname in dirnames
                    if dirname not in PRUNED_DIR_NAMES and not dirname.startswith(".")
                )
                root_path = Path(root)
                for filename in sorted(filenames):
                    if filename.endswith((".py", ".pyi")):
                        files.append(root_path / filename)
    return files


def scan_paths(paths: Iterable[Path]) -> list[Violation]:
    violations: list[Violation] = []
    for file_path in iter_python_files(paths):
        resolved = file_path.resolve()
        try:
            rel_path = resolved.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            rel_path = file_path.as_posix()
            if not rel_path.endswith((".py", ".pyi")):
                continue
        else:
            if not is_scanned_path(rel_path):
                continue
        source = file_path.read_text(encoding="utf-8")
        violations.extend(check_source(source, rel_path=rel_path))
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="Files or directories to scan (default: api/).",
    )
    args = parser.parse_args()
    paths = args.paths or [API_ROOT]
    try:
        violations = scan_paths(paths)
    except (OSError, RuntimeError, SyntaxError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2

    if violations:
        for violation in violations:
            sys.stderr.write(
                f"{violation.path}:{violation.line}:{violation.column}: {violation.message}\n"
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
