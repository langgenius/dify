#!/usr/bin/env python3
"""Reject spec-based mock constructors in the API, including unchanged files.

Use real model/SDK instances or concrete test fakes. The rule covers explicit
spec/spec_set keywords, positional specs, qualified constructors, import aliases,
and direct constructor aliases. It does not prohibit ordinary method mocks or
create_autospec. Optional paths allow a focused local scan; CI scans all of api/.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from ast_grep_guard import REPO_ROOT, resolve_ast_grep_command, rule_path

# Linear O(N) prefilter rules mirroring the three branches of
# scripts/ast_grep_rules/no_spec_mock.yml without its per-call full-module
# traversal (`inside: {kind: module, stopBy: end}` -> `has: {stopBy: end}`),
# which makes scanning all of api/ quadratic in file size.
#
# Any file matching no_spec_mock.yml must contain either a direct spec-based
# mock constructor call or a mock import/assignment alias declaration. Only
# candidate files from this pass are scanned with the full no_spec_mock.yml
# rule so diagnostics, line numbers, and exit codes remain identical.
_PREFILTER_RULES = """\
id: no-spec-mock-direct
language: python
severity: info
message: Candidate direct spec-based mock constructor call.
rule:
  all:
    - pattern: $CALLEE($$$ARGS)
    - has:
        field: function
        regex: '(^|\\.)(Mock|MagicMock|AsyncMock|NonCallableMock|NonCallableMagicMock)$'
    - has:
        field: arguments
        has:
          any:
            - all:
                - kind: keyword_argument
                - has:
                    field: name
                    regex: ^spec(_set)?$
            - all:
                - kind: dictionary_splat
                - has:
                    kind: dictionary
                    has:
                      kind: pair
                      has:
                        field: key
                        regex: ^['"]spec(_set)?['"]$
            - not:
                any:
                  - kind: keyword_argument
                  - kind: dictionary_splat
                  - kind: comment
                  - regex: '^[(),]$'
---
id: no-spec-mock-alias-decl
language: python
severity: info
message: Candidate mock constructor alias declaration.
rule:
  any:
    - all:
        - pattern:
            context: from unittest.mock import $ORIGINAL as $CALLEE
            selector: aliased_import
        - has:
            field: name
            regex: '^(Mock|MagicMock|AsyncMock|NonCallableMock|NonCallableMagicMock)$'
        - inside:
            kind: import_from_statement
            has:
              field: module_name
              regex: '^unittest\\.mock$'
    - all:
        - pattern: $CALLEE = $ORIGINAL
        - has:
            field: right
            regex: '(^|\\.)(Mock|MagicMock|AsyncMock|NonCallableMock|NonCallableMagicMock)$'
"""


def find_candidate_files(ast_grep_cmd: Sequence[str], paths: Sequence[Path]) -> list[str]:
    completed = subprocess.run(
        [
            *ast_grep_cmd,
            "scan",
            "--inline-rules",
            _PREFILTER_RULES,
            "--json=compact",
            *(str(path) for path in paths),
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if completed.returncode not in (0, 1):
        raise RuntimeError(completed.stderr.strip() or completed.stdout.strip() or "ast-grep command failed")
    if not completed.stdout.strip():
        return []

    raw_matches = json.loads(completed.stdout)
    return sorted(
        {match["file"] for match in raw_matches if isinstance(match, dict) and isinstance(match.get("file"), str)}
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="Files or directories to scan (default: api/).")
    args = parser.parse_args()
    paths = args.paths or [REPO_ROOT / "api"]
    try:
        for path in paths:
            if not path.exists():
                raise RuntimeError(f"Scan path does not exist: {path}")
        ast_grep_cmd = resolve_ast_grep_command()
        candidate_files = find_candidate_files(ast_grep_cmd, paths)
        if not candidate_files:
            return 0
        return subprocess.run(
            [
                *ast_grep_cmd,
                "scan",
                "--rule",
                str(rule_path("no_spec_mock.yml")),
                "--report-style",
                "short",
                *candidate_files,
            ],
            check=False,
        ).returncode
    except (OSError, RuntimeError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
