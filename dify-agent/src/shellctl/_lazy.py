"""Lazy public-export helpers for shellctl package modules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from importlib import import_module
from typing import Any


def lazy_getattr(module_name: str, exports: Mapping[str, str], name: str, namespace: dict[str, Any]) -> Any:
    if name not in exports:
        raise AttributeError(f"module {module_name!r} has no attribute {name!r}")
    module = import_module(exports[name])
    value = getattr(module, name)  # guard-ignore: no-new-getattr -- lazy export proxy
    namespace[name] = value
    return value


def lazy_dir(namespace: Mapping[str, Any], all_exports: Sequence[str]) -> list[str]:
    return sorted(set(namespace) | set(all_exports))
