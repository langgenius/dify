"""Live collection scaffold for the minimal-harness A/B validation.

The offline evaluator consumes recorded ``RunOutcome`` objects. This module
produces those recordings by running every ``(task, profile, model)`` cell
against a live backend through the shared ``AgentRunner`` boundary, capturing a
per-cell failure as an errored outcome instead of aborting the whole matrix.

Deployment specifics (which Agent App to run, which model binding to use, how to
set the harness profile on the request) stay behind the injected runner, so this
module owns only matrix iteration, failure capture, and serialization.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from .models import EvalTask, HarnessProfile, ModelSpec, RunOutcome
from .runner import AgentRunner
from .taskset import RecordedRuns, load_taskset

if TYPE_CHECKING:
    from dify_agent.protocol import AgentRunUsage, CreateRunRequest

    from clients.agent_backend.client import AgentBackendRunClient

DEFAULT_PROFILES: tuple[HarnessProfile, ...] = (HarnessProfile.STANDARD, HarnessProfile.MINIMAL)


class RequestFactory(Protocol):
    """Build the ``CreateRunRequest`` for one A/B cell.

    The factory owns deployment-specific inputs (Agent App id, model binding,
    conversation scope) and must apply the requested harness profile, including
    forcing compaction off for ``minimal``.
    """

    def __call__(
        self,
        task: EvalTask,
        *,
        profile: HarnessProfile,
        model: ModelSpec,
    ) -> CreateRunRequest:
        """Return a fully built run request for exactly this cell."""
        ...


def collect_runs(
    *,
    tasks: Sequence[EvalTask],
    models: Sequence[ModelSpec],
    runner: AgentRunner,
    profiles: Sequence[HarnessProfile] = DEFAULT_PROFILES,
    on_outcome: Callable[[RunOutcome], None] | None = None,
) -> list[RunOutcome]:
    """Run every ``(task, profile, model)`` cell and return one outcome each.

    Postcondition: the result has exactly ``len(tasks) * len(models) *
    len(profiles)`` entries in task/model/profile order. A runner exception for
    one cell becomes an errored ``RunOutcome`` for that cell, so the matrix stays
    complete and the report can score the failure instead of crashing.
    """
    outcomes: list[RunOutcome] = []
    for task in tasks:
        for model in models:
            for profile in profiles:
                outcome = _collect_cell(runner, task, profile=profile, model=model)
                outcomes.append(outcome)
                if on_outcome is not None:
                    on_outcome(outcome)
    return outcomes


def _collect_cell(
    runner: AgentRunner,
    task: EvalTask,
    *,
    profile: HarnessProfile,
    model: ModelSpec,
) -> RunOutcome:
    """Run one cell, converting failures into an errored outcome for that cell."""
    try:
        outcome = runner.run(task, profile=profile, model=model)
    except Exception as exc:
        return RunOutcome(
            task_id=task.id,
            profile=profile,
            model=model.name,
            error=f"{type(exc).__name__}: {exc}",
        )

    actual = (outcome.task_id, outcome.profile, outcome.model)
    expected = (task.id, profile, model.name)
    if actual != expected:
        raise ValueError(f"Runner returned outcome for {actual!r} while collecting {expected!r}")
    return outcome


def write_runs(path: str | Path, outcomes: Sequence[RunOutcome]) -> None:
    """Write outcomes as a ``{"runs": [...]}`` file consumable by ``load_runs``."""
    payload = RecordedRuns(runs=list(outcomes)).model_dump(mode="json")
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


class AgentBackendRunner:
    """Collect cells from a live backend through the public run protocol.

    ``request_factory`` builds each ``CreateRunRequest``; this runner only creates
    the run, streams its terminal event, and maps the reported usage onto a
    ``RunOutcome``. The public protocol reports tokens, cost, and latency but not
    turn count or context occupancy, so those stay at their defaults unless a
    deployment-specific runner overrides them.
    """

    def __init__(
        self,
        *,
        client: AgentBackendRunClient,
        request_factory: RequestFactory,
    ) -> None:
        self._client = client
        self._request_factory = request_factory

    def run(self, task: EvalTask, *, profile: HarnessProfile, model: ModelSpec) -> RunOutcome:
        """Create one run, stream to its terminal event, and record the result."""
        request = self._request_factory(task, profile=profile, model=model)
        started = time.monotonic()
        created = self._client.create_run(request)

        output = ""
        usage: AgentRunUsage | None = None
        error: str | None = None
        terminal_seen = False
        for event in self._client.stream_events(created.run_id):
            if event.type == "run_succeeded":
                terminal_seen = True
                output = _output_text(event.data.output)
                usage = event.data.usage
                break
            if event.type == "run_failed":
                terminal_seen = True
                error = event.data.error
                usage = event.data.usage
                break
            if event.type == "run_cancelled":
                terminal_seen = True
                error = event.data.reason or event.data.message or "run cancelled"
                break
        elapsed = time.monotonic() - started

        if not terminal_seen:
            error = "stream ended without a terminal event"

        return RunOutcome(
            task_id=task.id,
            profile=profile,
            model=model.name,
            output=output,
            tokens_in=getattr(usage, "prompt_tokens", 0) or 0,
            tokens_out=getattr(usage, "completion_tokens", 0) or 0,
            elapsed_seconds=elapsed,
            cost_usd=_cost_usd(usage),
            error=error,
        )


def load_agent_runner(spec: str) -> AgentRunner:
    """Instantiate an adapter from a ``module:factory`` spec.

    The factory takes no arguments and returns an ``AgentRunner``. This keeps
    deployment credentials and app identifiers out of the evaluation module.
    """
    module_name, separator, factory_name = spec.partition(":")
    if not separator or not module_name or not factory_name:
        raise ValueError(f"Adapter spec {spec!r} must look like 'module:factory'")
    factory = getattr(importlib.import_module(module_name), factory_name)
    runner = factory()
    if not callable(getattr(runner, "run", None)):
        raise TypeError(f"Adapter factory {spec!r} did not return an AgentRunner with run()")
    return runner


def _output_text(output: object) -> str:
    """Render a terminal run output as text for deterministic scoring."""
    if output is None:
        return ""
    if isinstance(output, str):
        return output
    try:
        return json.dumps(output, ensure_ascii=False, sort_keys=True)
    except TypeError:
        return str(output)


def _cost_usd(usage: AgentRunUsage | None) -> float | None:
    """Return the reported total price as a float, or ``None`` when absent."""
    if usage is None:
        return None
    return float(usage.total_price)


def _parse_profiles(value: str) -> tuple[HarnessProfile, ...]:
    """Parse a comma-separated profile list for the CLI."""
    try:
        profiles = tuple(HarnessProfile(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    if not profiles:
        raise argparse.ArgumentTypeError("at least one profile is required")
    return profiles


def collect_main(argv: list[str] | None = None, *, runner: AgentRunner | None = None) -> int:
    """Run the full matrix through a live adapter and write a recorded-runs file.

    Returns ``0`` when every cell ran and ``1`` when at least one cell recorded an
    error; the offline evaluator still consumes the file either way.
    """
    parser = argparse.ArgumentParser(description="Collect live Agent runs for the minimal-harness A/B validation.")
    parser.add_argument("--taskset", required=True, help="Path to the task-set JSON file.")
    parser.add_argument("--out", required=True, help="Path to write the recorded-runs JSON file.")
    parser.add_argument(
        "--adapter",
        default=None,
        help="Adapter factory as 'module:factory' returning an AgentRunner.",
    )
    parser.add_argument(
        "--profiles",
        type=_parse_profiles,
        default=DEFAULT_PROFILES,
        help="Comma-separated harness profiles to collect (default: standard,minimal).",
    )
    args = parser.parse_args(argv)

    if runner is None:
        if not args.adapter:
            parser.error("--adapter is required when no runner is injected")
        runner = load_agent_runner(args.adapter)

    task_set = load_taskset(args.taskset)

    def report(outcome: RunOutcome) -> None:
        status = "error" if outcome.error else "ok"
        sys.stdout.write(f"[{outcome.profile.value}] {outcome.task_id} / {outcome.model}: {status}\n")

    outcomes = collect_runs(
        tasks=task_set.tasks,
        models=task_set.models,
        runner=runner,
        profiles=args.profiles,
        on_outcome=report,
    )
    write_runs(args.out, outcomes)

    errored = sum(1 for outcome in outcomes if outcome.error)
    sys.stdout.write(f"Wrote {len(outcomes)} cell(s) to {args.out}; {errored} error(s)\n")
    return 1 if errored else 0


if __name__ == "__main__":
    sys.exit(collect_main())
