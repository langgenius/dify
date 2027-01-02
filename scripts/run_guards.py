#!/usr/bin/env python3
"""Run every backend static guard and report all failures.

Preconditions: Run from a Dify checkout with Git and the Python environment used for the guards.
The default mode inspects committed changes against a base revision. `--staged` inspects the
index instead. A guard that violates the repository contract exits non-zero; the runner reports
every guard's result instead of stopping at the first failure.

Postconditions: Every guard is attempted once. Exit code 0 means every guard passed, 1 means at
least one guard reported a violation, and 2 means a guard failed to run or the base revision
could not be resolved. Original guard output is preserved.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[1]
GUARD_DIR = REPO_ROOT / "scripts"


class Guard(NamedTuple):
    script: str
    uses_diff: bool = True


# Keep this order aligned with the Python Style job in .github/workflows/style.yml.
GUARDS: tuple[Guard, ...] = (
    Guard("check_no_new_getattr.py"),
    Guard("check_no_new_controller_sqlalchemy.py"),
    Guard("check_no_new_session_mock.py"),
    Guard("check_no_new_global_db_session.py"),
    Guard("check_no_spec_mock.py", uses_diff=False),
    Guard("check_no_new_base_model.py"),
    Guard("check_no_new_cast.py"),
    Guard("check_no_new_deployment_edition.py"),
    Guard("check_no_new_constructor_bypass.py"),
    Guard("check_no_new_multi_string_literal.py"),
    Guard("check_no_new_in_function_type_adapter.py"),
    Guard("check_no_new_test_doubles.py"),
)


def _git_output(*args: str) -> str | None:
    """Return stripped Git stdout, or None when Git is unavailable or the command fails."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def resolve_base_rev(explicit: str | None) -> str:
    """Resolve the committed comparison base or raise when no valid base exists.

    Preconditions: REPO_ROOT is a Git checkout.
    Postconditions: Returns a revision accepted by the guard scripts. When explicit is provided
    it must exist; otherwise returns the merge-base with upstream/main, origin/main, or main.
    """
    if explicit:
        if _git_output("rev-parse", "--verify", f"{explicit}^{{commit}}") is None:
            raise RuntimeError(
                f"base revision does not resolve to a commit: {explicit}"
            )
        return explicit

    attempted = []
    for ref in ("upstream/main", "origin/main", "main"):
        base = _git_output("merge-base", "HEAD", ref)
        if base is not None:
            return base
        attempted.append(ref)
    joined = ", ".join(attempted)
    raise RuntimeError(
        f"could not resolve a merge base using {joined}; "
        "pass --base-rev <rev>, set GUARD_BASE_REV, or use --staged"
    )


def _run_guard(guard: Guard, *, staged: bool, base_rev: str | None) -> int:
    """Run one guard and return its exit code.

    Preconditions: guard.uses_diff implies staged is True or base_rev is not None.
    Postconditions: Returns the guard exit code, or 2 when the guard could not be executed.
    """
    script_path = GUARD_DIR / guard.script
    if not script_path.is_file():
        print(f"guard script not found: {script_path}", file=sys.stderr, flush=True)
        return 2

    command = [sys.executable, str(script_path)]
    if guard.uses_diff:
        if staged:
            command.append("--staged")
        elif base_rev is None:
            print(
                f"missing base revision for {guard.script}", file=sys.stderr, flush=True
            )
            return 2
        else:
            command.extend(("--base-rev", base_rev))

    print(f"=== {guard.script} ===", flush=True)
    try:
        return subprocess.run(command, cwd=REPO_ROOT, check=False).returncode
    except OSError as exc:
        print(f"could not start {guard.script}: {exc}", file=sys.stderr, flush=True)
        return 2


def overall_exit_code(codes: list[int]) -> int:
    """Return 2 for a check error, 1 for violations, and 0 when every guard passed.

    Preconditions: codes contains one exit code per attempted guard.
    Postconditions: The most severe outcome wins, matching the guard contract.
    """
    if any(code not in (0, 1) for code in codes):
        return 2
    if any(code == 1 for code in codes):
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--staged",
        action="store_true",
        help="Inspect staged changes instead of committed changes.",
    )
    mode.add_argument(
        "--base-rev",
        help="Compare committed HEAD changes with this revision. Defaults to GUARD_BASE_REV, "
        "then the merge base with upstream/main, origin/main, or main.",
    )
    args = parser.parse_args()

    env_base_rev = os.environ.get("GUARD_BASE_REV") or None
    if args.staged and (args.base_rev or env_base_rev):
        print(
            "--staged cannot be combined with --base-rev or GUARD_BASE_REV",
            file=sys.stderr,
        )
        return 2

    base_rev = None
    if not args.staged:
        try:
            base_rev = resolve_base_rev(args.base_rev or env_base_rev)
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    mode_label = (
        "staged changes" if args.staged else f"committed changes against {base_rev}"
    )
    print(f"Running {len(GUARDS)} backend guards ({mode_label}).", flush=True)

    codes = [
        _run_guard(guard, staged=args.staged, base_rev=base_rev) for guard in GUARDS
    ]
    print("\nGuard summary:", flush=True)
    for guard, code in zip(GUARDS, codes, strict=True):
        status = "PASS" if code == 0 else "FAIL" if code == 1 else "ERROR"
        print(f"{status} {guard.script} (exit {code})", flush=True)

    return overall_exit_code(codes)


if __name__ == "__main__":
    raise SystemExit(main())
