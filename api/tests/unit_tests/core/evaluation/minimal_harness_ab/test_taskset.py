"""JSON boundary loading for task sets and recorded runs."""

import json
from pathlib import Path

from core.evaluation.minimal_harness_ab.models import HarnessProfile
from core.evaluation.minimal_harness_ab.taskset import load_runs, load_taskset


def test_load_taskset_reads_tasks_and_models(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    path.write_text(
        json.dumps(
            {
                "tasks": [{"id": "t1", "prompt": "do it"}],
                "models": [{"name": "m", "tier": "weak"}],
            }
        ),
        encoding="utf-8",
    )
    task_set = load_taskset(path)
    assert task_set.tasks[0].id == "t1"
    assert task_set.models[0].name == "m"


def test_load_runs_reads_outcomes(tmp_path: Path) -> None:
    path = tmp_path / "runs.json"
    path.write_text(
        json.dumps({"runs": [{"task_id": "t1", "profile": "minimal", "model": "m"}]}),
        encoding="utf-8",
    )
    runs = load_runs(path)
    assert runs[0].profile is HarnessProfile.MINIMAL
