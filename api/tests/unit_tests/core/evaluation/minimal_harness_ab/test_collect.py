"""Live collection scaffold: matrix iteration, failure capture, adapter mapping."""

from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

import core.evaluation.minimal_harness_ab as package
from core.evaluation.minimal_harness_ab.collect import (
    AgentBackendRunner,
    collect_main,
    collect_runs,
    load_agent_runner,
    write_runs,
)
from core.evaluation.minimal_harness_ab.models import (
    EvalTask,
    HarnessProfile,
    ModelSpec,
    ModelTier,
    RunOutcome,
)
from core.evaluation.minimal_harness_ab.taskset import load_runs, load_taskset

EXAMPLES = Path(package.__file__).parent / "examples"


def _task(task_id: str = "t") -> EvalTask:
    return EvalTask(id=task_id, prompt="p")


def _model(name: str = "m") -> ModelSpec:
    return ModelSpec(name=name, tier=ModelTier.FRONTIER)


class _RecordingRunner:
    """An AgentRunner that records calls and optionally raises."""

    def __init__(self, *, error: Exception | None = None, mismatched: bool = False) -> None:
        self.calls: list[tuple[str, HarnessProfile, str]] = []
        self._error = error
        self._mismatched = mismatched

    def run(self, task: EvalTask, *, profile: HarnessProfile, model: ModelSpec) -> RunOutcome:
        self.calls.append((task.id, profile, model.name))
        if self._error is not None:
            raise self._error
        return RunOutcome(
            task_id="wrong" if self._mismatched else task.id,
            profile=profile,
            model=model.name,
            output="ok",
        )


class _FakeClient:
    """Minimal AgentBackendRunClient returning scripted events."""

    def __init__(self, events: list[SimpleNamespace]) -> None:
        self._events = events
        self.requests: list[object] = []

    def create_run(self, request: object) -> SimpleNamespace:
        self.requests.append(request)
        return SimpleNamespace(run_id="run-1")

    def stream_events(self, run_id: str) -> Iterator[SimpleNamespace]:
        assert run_id == "run-1"
        return iter(self._events)


def _request_factory(calls: list[tuple[str, HarnessProfile, str]] | None = None) -> Callable[..., str]:
    def build(task: EvalTask, *, profile: HarnessProfile, model: ModelSpec) -> str:
        if calls is not None:
            calls.append((task.id, profile, model.name))
        return "request"

    return build


def test_collect_runs_covers_the_full_matrix_in_order() -> None:
    runner = _RecordingRunner()

    outcomes = collect_runs(
        tasks=[_task()],
        models=[_model("a"), _model("b")],
        runner=runner,
    )

    assert [call[1] for call in runner.calls] == [
        HarnessProfile.STANDARD,
        HarnessProfile.MINIMAL,
        HarnessProfile.STANDARD,
        HarnessProfile.MINIMAL,
    ]
    assert [outcome.model for outcome in outcomes] == ["a", "a", "b", "b"]
    assert len(outcomes) == 4


def test_collect_runs_records_a_failed_cell_instead_of_aborting() -> None:
    runner = _RecordingRunner(error=RuntimeError("boom"))

    outcomes = collect_runs(
        tasks=[_task()],
        models=[_model()],
        runner=runner,
        profiles=(HarnessProfile.MINIMAL,),
    )

    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert (outcome.task_id, outcome.profile, outcome.model) == ("t", HarnessProfile.MINIMAL, "m")
    assert outcome.error == "RuntimeError: boom"


def test_collect_runs_rejects_a_mismatched_outcome_cell() -> None:
    with pytest.raises(ValueError, match="while collecting"):
        collect_runs(tasks=[_task()], models=[_model()], runner=_RecordingRunner(mismatched=True))


def test_collect_runs_reports_each_outcome() -> None:
    seen: list[RunOutcome] = []
    collect_runs(
        tasks=[_task()],
        models=[_model()],
        runner=_RecordingRunner(),
        profiles=(HarnessProfile.MINIMAL,),
        on_outcome=seen.append,
    )
    assert [outcome.profile for outcome in seen] == [HarnessProfile.MINIMAL]


def test_write_runs_round_trips_through_load_runs(tmp_path: Path) -> None:
    outcomes = [
        RunOutcome(task_id="t", profile=HarnessProfile.MINIMAL, model="m", output="ok", tokens_in=3),
        RunOutcome(task_id="t", profile=HarnessProfile.STANDARD, model="m", output="ok"),
    ]
    path = tmp_path / "runs.json"

    write_runs(path, outcomes)

    assert load_runs(path) == outcomes


def test_collect_main_writes_a_runs_file_with_an_injected_runner(tmp_path: Path) -> None:
    task_set = load_taskset(EXAMPLES / "tasks.json")
    out = tmp_path / "runs.json"

    code = collect_main(
        ["--taskset", str(EXAMPLES / "tasks.json"), "--out", str(out)],
        runner=_RecordingRunner(),
    )

    assert code == 0
    assert len(load_runs(out)) == len(task_set.tasks) * len(task_set.models) * 2


def test_collect_main_returns_nonzero_when_a_cell_errors(tmp_path: Path) -> None:
    out = tmp_path / "runs.json"

    code = collect_main(
        ["--taskset", str(EXAMPLES / "tasks.json"), "--out", str(out)],
        runner=_RecordingRunner(error=RuntimeError("boom")),
    )

    assert code == 1
    assert all(outcome.error for outcome in load_runs(out))


def test_load_agent_runner_rejects_a_bad_spec() -> None:
    with pytest.raises(ValueError, match="module:factory"):
        load_agent_runner("not-a-spec")


def test_load_agent_runner_requires_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "adapter_module_invalid.py").write_text("def build():\n    return object()\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))

    with pytest.raises(TypeError, match="AgentRunner"):
        load_agent_runner("adapter_module_invalid:build")


def test_load_agent_runner_imports_and_calls_the_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "adapter_module_runner.py").write_text(
        "class Runner:\n    def run(self, task, *, profile, model):\n        return None\n\n"
        "def build():\n    return Runner()\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    runner = load_agent_runner("adapter_module_runner:build")

    assert callable(runner.run)


def _usage() -> SimpleNamespace:
    return SimpleNamespace(prompt_tokens=120, completion_tokens=30, total_price=Decimal("0.004"))


def test_agent_backend_runner_maps_a_successful_run() -> None:
    usage = _usage()
    events = [SimpleNamespace(type="run_succeeded", data=SimpleNamespace(output={"answer": "42"}, usage=usage))]
    client = _FakeClient(events)
    calls: list[tuple[str, HarnessProfile, str]] = []
    runner = AgentBackendRunner(client=client, request_factory=_request_factory(calls))

    outcome = runner.run(_task(), profile=HarnessProfile.MINIMAL, model=_model())

    assert client.requests == ["request"]
    assert calls == [("t", HarnessProfile.MINIMAL, "m")]
    assert outcome.output == '{"answer": "42"}'
    assert (outcome.tokens_in, outcome.tokens_out) == (120, 30)
    assert outcome.cost_usd == pytest.approx(0.004)
    assert outcome.error is None
    assert outcome.elapsed_seconds >= 0


def test_agent_backend_runner_passes_through_string_output() -> None:
    events = [SimpleNamespace(type="run_succeeded", data=SimpleNamespace(output="plain", usage=None))]
    runner = AgentBackendRunner(client=_FakeClient(events), request_factory=_request_factory())

    outcome = runner.run(_task(), profile=HarnessProfile.STANDARD, model=_model())

    assert outcome.output == "plain"
    assert outcome.cost_usd is None


def test_agent_backend_runner_records_a_failed_run() -> None:
    usage = _usage()
    events = [SimpleNamespace(type="run_failed", data=SimpleNamespace(error="model exploded", usage=usage))]
    runner = AgentBackendRunner(client=_FakeClient(events), request_factory=_request_factory())

    outcome = runner.run(_task(), profile=HarnessProfile.MINIMAL, model=_model())

    assert outcome.error == "model exploded"
    assert outcome.output == ""
    assert outcome.tokens_in == 120


def test_agent_backend_runner_records_a_cancelled_run() -> None:
    events = [SimpleNamespace(type="run_cancelled", data=SimpleNamespace(reason="stopped", message=None))]
    runner = AgentBackendRunner(client=_FakeClient(events), request_factory=_request_factory())

    outcome = runner.run(_task(), profile=HarnessProfile.MINIMAL, model=_model())

    assert outcome.error == "stopped"


def test_agent_backend_runner_errors_when_the_stream_has_no_terminal_event() -> None:
    events = [SimpleNamespace(type="run_started", data=SimpleNamespace())]
    runner = AgentBackendRunner(client=_FakeClient(events), request_factory=_request_factory())

    outcome = runner.run(_task(), profile=HarnessProfile.MINIMAL, model=_model())

    assert outcome.error == "stream ended without a terminal event"
