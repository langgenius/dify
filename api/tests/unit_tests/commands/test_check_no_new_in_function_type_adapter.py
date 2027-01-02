from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / "scripts"
SCRIPT_PATH = SCRIPTS_DIR / "check_no_new_in_function_type_adapter.py"


def _load_guard_module() -> ModuleType:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    spec = importlib.util.spec_from_file_location("check_no_new_in_function_type_adapter", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_GUARD = _load_guard_module()


def test_rejects_type_adapter_inside_function_method_and_async_function() -> None:
    source = """
from typing import Any
from pydantic import TypeAdapter

def parse(raw: str) -> dict[str, Any]:
    return TypeAdapter(dict[str, Any]).validate_json(raw)

class Svc:
    async def load(self, raw: str) -> dict[str, Any]:
        return TypeAdapter(dict[str, Any]).validate_json(raw)
"""
    matches = _GUARD.in_function_type_adapters(source)
    assert [m.line_number for m in matches] == [6, 10]


def test_detects_import_aliases_and_module_attribute_calls() -> None:
    source = """
import pydantic as p
from pydantic import TypeAdapter as TA

def f(raw: str):
    a = TA(dict).validate_json(raw)
    b = p.TypeAdapter(dict).validate_json(raw)
    c = TA[dict](dict).validate_json(raw)
    return a, b, c
"""
    matches = _GUARD.in_function_type_adapters(source)
    assert [m.line_number for m in matches] == [6, 7, 8]


def test_allows_module_level_classvar_cache_and_pydantic_schema_hook() -> None:
    source = """
from functools import cache, lru_cache
from typing import Any, ClassVar
from pydantic import TypeAdapter

_MODULE_ADAPTER = TypeAdapter(dict[str, Any])

class Example:
    _CLASS_ADAPTER: ClassVar[TypeAdapter[dict[str, Any]]] = TypeAdapter(dict[str, Any])

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: Any):
        return handler(TypeAdapter(dict[str, Any]).core_schema)

@cache
def cached_adapter(annotation: Any) -> TypeAdapter[Any]:
    return TypeAdapter(annotation)

@lru_cache(maxsize=64)
def lru_cached_adapter(annotation: Any) -> TypeAdapter[Any]:
    return TypeAdapter(annotation)
"""
    assert _GUARD.in_function_type_adapters(source) == []


def test_allows_reasoned_guard_ignore_comment() -> None:
    source = """
from pydantic import TypeAdapter

def dynamic(t: type):
    return TypeAdapter(t)  # guard-ignore: no-new-in-function-type-adapter -- dynamic runtime type
"""
    assert _GUARD.in_function_type_adapters(source) == []


def test_ignores_api_tests_and_preserves_baseline_and_moves() -> None:
    existing_source = """
from pydantic import TypeAdapter

def old(raw: str):
    return TypeAdapter(dict).validate_json(raw)
"""
    new_copy_source = """
from pydantic import TypeAdapter

def old(raw: str):
    return TypeAdapter(dict).validate_json(raw)

def added(raw: str):
    return TypeAdapter(dict).validate_json(raw)
"""
    # Existing call retained -> no violation
    assert _GUARD.find_new_in_function_type_adapters({"api/services/foo.py": (existing_source, existing_source)}) == []

    # Added call in api/tests/ -> ignored
    assert _GUARD.find_new_in_function_type_adapters({"api/tests/unit_tests/test_foo.py": ("", existing_source)}) == []

    # Added copy in api/services/ -> 1 violation
    violations = _GUARD.find_new_in_function_type_adapters({"api/services/foo.py": (existing_source, new_copy_source)})
    assert len(violations) == 1
    assert violations[0].line_number == 8

    # Identical call moved between files -> no violation
    moved = _GUARD.find_new_in_function_type_adapters(
        {
            "api/services/old.py": (existing_source, ""),
            "api/services/new.py": ("", existing_source),
        }
    )
    assert moved == []
