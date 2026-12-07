# Minimal Harness A/B Validation

Offline tooling for SPEC.md Success Criterion 6: it compares the `standard` and
`minimal` harness profiles on the same task set and flags when a **weak-tier**
model regresses past an agreed threshold. This module is opt-in and is not part
of CI.

## What it does

Given a task set and a set of recorded Agent run outcomes, the script:

1. Scores each `(task, profile, model)` cell with a deterministic checker
   (`exact` / `contains` / `regex`).
2. Aggregates mean score, turns, tokens, cost, and mean context-peak fraction
   per `(profile, model)`.
3. Applies the weak-tier guard: for every `weak`-tier model,
   `minimal.mean_score >= standard.mean_score - allowed_drop` (default `0.05`).
4. Writes a Markdown report (and optional JSON), exiting non-zero on a violation.

Report columns mirror the paper ablation: score, cost/tokens, turns, and
context peak, per profile and model.

## Running against the shipped examples

From the repository root:

Run from the `api/` directory so the `core` package is importable (the
`example` paths are then relative to `api/`):

```bash
cd api

uv run --project . python -m core.evaluation.minimal_harness_ab \
  --taskset core/evaluation/minimal_harness_ab/examples/tasks.json \
  --runs core/evaluation/minimal_harness_ab/examples/runs.json \
  --out /tmp/minimal_harness_report.md \
  --json-out /tmp/minimal_harness_report.json
```

From the repository root, set `PYTHONPATH` instead:

```bash
PYTHONPATH=api uv run --project api python -m core.evaluation.minimal_harness_ab \
  --taskset api/core/evaluation/minimal_harness_ab/examples/tasks.json \
  --runs api/core/evaluation/minimal_harness_ab/examples/runs.json \
  --out /tmp/minimal_harness_report.md
```

The examples use a `frontier-model` and a `weak-model` and pass the guard.

## How runs are collected

Report generation is decoupled from how runs are produced through the
`AgentRunner` protocol. To evaluate real models:

1. Add one model per tier (`frontier`, `weak`) to the task-set `models` list.
2. For each `(task, profile, model)`, run the Agent App once with that harness
   profile, then record a `RunOutcome` (final output, turns, tokens in/out,
   context peak tokens and window, elapsed, optional cost).
3. Write the outcomes to a `{"runs": [...]}` JSON file and pass it via `--runs`.

A live collector can implement `AgentRunner` against
`clients.agent_backend.AgentBackendRunClient` (create a run with the standard or
minimal harness profile, stream events, read `RunSucceededEventData` usage) and
feed the resulting `RunOutcome` objects to `evaluate(...)` directly.

## Guarantees

- The runner fails fast (`MissingRunError`) if any `(task, profile, model)` cell
  is missing, so an incomplete matrix can never produce a misleading report.
- Scoring never calls an external model; the report is reproducible offline.