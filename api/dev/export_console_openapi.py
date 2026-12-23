"""Export community Console schemas to stdout for the OpenAPI content mapper."""

import contextlib
import inspect
import json
import linecache
import re
import sys
from pathlib import Path
from typing import Any

# The line that starts a definition, after its decorators.
DEFINITION = re.compile(r"(\s*)(?:async\s+def|def|class)\b")


def source_location(target: Any) -> dict[str, Any] | None:
    """Locate the actual class or function definition, skipping decorators."""
    target = inspect.unwrap(target) if callable(target) else target
    if inspect.isclass(target):
        # Read the class itself: a dynamically created one would inherit the line of its base.
        start = vars(target).get("__firstlineno__")
        filename = vars(sys.modules.get(target.__module__, object)).get("__file__")
    elif inspect.isfunction(target) or inspect.ismethod(target):
        start = target.__code__.co_firstlineno
        filename = target.__code__.co_filename
    else:
        return None
    if not start or not filename:
        # Dynamically created or native handlers have no navigable Python source.
        return None
    lines = linecache.getlines(filename)[start - 1 :]
    if not lines:
        return None
    indentation = len(lines[0]) - len(lines[0].lstrip())
    for offset, line in enumerate(lines):
        definition = DEFINITION.match(line)
        if definition and len(definition[1]) == indentation:
            return {"file": str(Path(filename).resolve()), "line": start + offset}
        if offset == 0 and not line.lstrip().startswith("@"):
            # Neither a decorator nor a definition, such as a lambda.
            return None
    return None


def resolve_source_type(source: str) -> Any:
    """Resolve registered identities only, including nested classes and generic origins."""
    parts = source.split("[", 1)[0].split(".")
    for end in range(len(parts) - 1, 0, -1):
        target = sys.modules.get(".".join(parts[:end]))
        if target is None:
            continue
        for part in parts[end:]:
            if not inspect.ismodule(target) and not inspect.isclass(target):
                return None
            target = vars(target).get(part)
        return target if inspect.isclass(target) else None
    return None


def attach_source_location(document: dict[str, Any], path: str, method: str, handler: Any) -> None:
    """Attach editor-only origins to exported operations, leaving live schemas unchanged."""
    operation = document["paths"].get(path, {}).get(method.lower())
    if isinstance(operation, dict) and (location := source_location(handler)):
        operation["x-source-location"] = location


def attach_api_sources(document: dict[str, Any], api: Any) -> None:
    """Annotate exported RESTX models and operations from their registered Python owners."""
    from flask_restx.swagger import extract_path

    from controllers.common.schema import registered_schema_sources

    schemas = document.get("components", {}).get("schemas", {})
    for namespace in api.namespaces:
        for name, source in registered_schema_sources(namespace).items():
            if name in schemas and (location := source_location(resolve_source_type(source))):
                schemas[name]["x-source-location"] = location
        for resource in namespace.resources:
            cls = resource.resource
            for url in api.ns_urls(namespace, resource.urls):
                for method in cls.methods:
                    handler = getattr(cls, method.lower(), None)  # guard-ignore: no-new-getattr -- HTTP method
                    attach_source_location(document, extract_path(url), method, handler)


def export_all_with_sources() -> dict[str, dict[str, Any]]:
    """Export every RESTX surface with editor metadata, without writing spec files."""
    from dev.generate_swagger_specs import SPEC_TARGETS, _target_apis, export_specs

    documents = export_specs()
    apis = _target_apis()
    for target in SPEC_TARGETS:
        attach_api_sources(documents[target.filename], apis[target.route])
    return documents


def export_fast_console_with_sources() -> dict[str, Any]:
    """Export the FastOpenAPI Console routes with editor metadata."""
    from controllers.fastopenapi import console_router
    from dev.generate_fastopenapi_specs import export_fastopenapi_specs

    document = export_fastopenapi_specs()["fastopenapi-console-openapi.json"]
    for path, method, handler in console_router.get_routes():
        attach_source_location(document, f"/console/api{path}", method, handler)
    return document


def main() -> None:
    # Backend initialization may log to stdout. Keep the protocol output pure JSON.
    with contextlib.redirect_stdout(sys.stderr):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from dev.generate_swagger_specs import export_console_spec

        documents = {"console": export_console_spec(), "fast": export_fast_console_with_sources()}
        from controllers.console import api

        attach_api_sources(documents["console"], api)
    json.dump(documents, sys.stdout, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
