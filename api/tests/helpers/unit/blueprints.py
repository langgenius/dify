"""Fresh copies of the blueprint singletons that ``extensions.ext_blueprints.init_app`` registers.

Once a blueprint has been registered on any app, Flask refuses the ``after_request`` hookup that
``flask_cors.CORS`` does. Other tests register the production singletons on throwaway apps, so a
test that runs ``init_app`` swaps them for never-registered copies first.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable

import pytest
from flask import Blueprint

# Modules whose `bp` attribute `ext_blueprints.init_app` registers. Keep in sync with its imports.
BLUEPRINT_MODULES: tuple[str, ...] = (
    "controllers.console",
    "controllers.files",
    "controllers.inner_api",
    "controllers.mcp",
    "controllers.openapi",
    "controllers.service_api",
    "controllers.trigger",
    "controllers.web",
)


def replace_blueprints(monkeypatch: pytest.MonkeyPatch, modules: Iterable[str]) -> dict[str, Blueprint]:
    """Swap each module's ``bp`` for an empty copy with the same name and prefix, by module name."""
    fresh: dict[str, Blueprint] = {}
    for module_name in modules:
        module = importlib.import_module(module_name)
        original = module.bp
        replacement = Blueprint(original.name, original.import_name, url_prefix=original.url_prefix)
        monkeypatch.setattr(module, "bp", replacement)
        fresh[module_name] = replacement
    return fresh
