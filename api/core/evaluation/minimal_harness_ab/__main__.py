"""CLI: build a standard-vs-minimal harness A/B report from recorded runs.

Exit code ``0`` when the weak-tier guard passes and ``1`` when it fails, so the
script can gate a manual release decision without a test runner.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .evaluate import evaluate
from .report import render_markdown, to_json_dict
from .runner import RecordedRunner
from .taskset import load_runs, load_taskset
from .threshold import DEFAULT_ALLOWED_DROP


def main(argv: list[str] | None = None) -> int:
    """Run the offline evaluation and write the Markdown (and optional JSON) report."""
    parser = argparse.ArgumentParser(description="Produce a standard-vs-minimal harness A/B report from recorded runs.")
    parser.add_argument("--taskset", required=True, help="Path to the task-set JSON file.")
    parser.add_argument("--runs", required=True, help="Path to the recorded-runs JSON file.")
    parser.add_argument("--out", required=True, help="Path to write the Markdown report.")
    parser.add_argument("--json-out", default=None, help="Optional path to write the JSON report.")
    parser.add_argument(
        "--allowed-drop",
        type=float,
        default=DEFAULT_ALLOWED_DROP,
        help="Maximum tolerated weak-tier score drop (default: %(default)s).",
    )
    args = parser.parse_args(argv)

    task_set = load_taskset(args.taskset)
    outcomes = load_runs(args.runs)
    report = evaluate(
        tasks=task_set.tasks,
        models=task_set.models,
        runner=RecordedRunner(outcomes),
        allowed_drop=args.allowed_drop,
    )

    Path(args.out).write_text(render_markdown(report), encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(to_json_dict(report), indent=2, sort_keys=True),
            encoding="utf-8",
        )

    status = "PASS" if report.threshold.passed else "FAIL"
    sys.stdout.write(f"Wrote {args.out}; weak-tier guard: {status}\n")
    return 0 if report.threshold.passed else 1


if __name__ == "__main__":
    sys.exit(main())
