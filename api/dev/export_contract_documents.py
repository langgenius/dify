"""Export the OpenAPI documents behind `@dify/contracts` to stdout as one JSON object.

`packages/contracts` renders its modules from these documents instead of tracking generated code.
`--console` adds the Console documents, for builds that run without Python and need every surface.
"""

import contextlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def export_documents(*, console: bool) -> dict[str, Any]:
    from dev.cached_console_openapi import source_imports

    source_imports()
    from dev.export_console_openapi import export_all_with_sources, export_fast_console_with_sources

    documents = export_all_with_sources()
    if console:
        documents["fastopenapi-console-openapi.json"] = export_fast_console_with_sources()
    return documents


def main(argv: list[str]) -> None:
    # Importing controllers may log to stdout, which must contain only the documents.
    with contextlib.redirect_stdout(sys.stderr):
        exported = export_documents(console="--console" in argv)
    json.dump(exported, sys.stdout, sort_keys=True)


if __name__ == "__main__":
    main(sys.argv[1:])
