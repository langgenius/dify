"""CLI produces a report file from the shipped examples."""

import json
from pathlib import Path

import core.evaluation.minimal_harness_ab as package
from core.evaluation.minimal_harness_ab.__main__ import main

EXAMPLES = Path(package.__file__).parent / "examples"


def test_main_writes_report_for_shipped_examples(tmp_path: Path) -> None:
    out = tmp_path / "report.md"
    json_out = tmp_path / "report.json"
    code = main(
        [
            "--taskset",
            str(EXAMPLES / "tasks.json"),
            "--runs",
            str(EXAMPLES / "runs.json"),
            "--out",
            str(out),
            "--json-out",
            str(json_out),
        ]
    )
    assert code == 0
    assert "Minimal Harness A/B Validation" in out.read_text(encoding="utf-8")
    assert json.loads(json_out.read_text(encoding="utf-8"))["threshold"]["passed"] is True
