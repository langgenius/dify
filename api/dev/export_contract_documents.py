"""Export the OpenAPI documents behind `@dify/contracts` to stdout as one JSON object.

`packages/contracts` renders its modules from these documents instead of tracking generated code.
With `--with-sources`, the output is `{"documents": …, "sources": […]}`, where `sources` lists the
repository's Python files that the export read. Edits to other files cannot change the documents.
"""

import argparse
import contextlib
import gc
import inspect
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))


def export_documents() -> dict[str, Any]:
    from dev.export_console_openapi import export_all_with_sources, export_fast_console_with_sources

    return {
        **export_all_with_sources(),
        "fastopenapi-console-openapi.json": export_fast_console_with_sources(),
    }


def repository_sources(imported: Sequence[str]) -> list[str]:
    """Add the modules imported before recording began, and name all by repository path."""
    loaded = [vars(module).get("__file__") for module in tuple(sys.modules.values()) if inspect.ismodule(module)]
    sources = set()
    for filename in (*imported, *loaded):
        if not filename:
            continue
        path = Path(filename)
        if path.is_relative_to(API_ROOT.parent) and ".venv" not in path.parts:
            sources.add(path.relative_to(API_ROOT.parent).as_posix())
    return sorted(sources)


def main(arguments: Sequence[str] = ()) -> None:
    from dev.cached_console_openapi import ignore_local_settings, source_imports

    parser = argparse.ArgumentParser(description="Export the OpenAPI documents behind @dify/contracts.")
    parser.add_argument("--with-sources", action="store_true", help="also list the Python files that were read")
    with_sources = parser.parse_args(arguments).with_sources

    ignore_local_settings()
    imported = source_imports(cache_bytecode=True)
    # Importing controllers may log to stdout, which must contain only the documents.
    with contextlib.redirect_stdout(sys.stderr):
        exported = export_documents()
    if with_sources:
        exported = {"documents": exported, "sources": repository_sources(imported)}
    json.dump(exported, sys.stdout, sort_keys=True)


if __name__ == "__main__":
    # Everything imported stays in use until the end, so collecting garbage only costs time.
    gc.disable()
    main(sys.argv[1:])
    sys.stdout.flush()
    sys.stderr.flush()
    # Skip destroying thousands of modules one by one.
    os._exit(0)
