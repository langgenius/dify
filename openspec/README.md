# OpenSpec in this repository

Two kinds of specification live here, in separate directories, plus the changes that move them.

| Directory                             | What it holds                                                                                                                                                                            | Shape of an entry                                                                               |
| ------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `specs/<capability>/spec.md`          | **Product design**: the behaviour the product promises today, one capability per folder                                                                                                  | Purpose (the goal) → Requirements (`SHALL`) → Scenarios (`WHEN` / `THEN`, the acceptance cases) |
| `specs/<capability>/coverage-gaps.md` | The scenarios of the capability that no test in this repository fully verifies, each with the reason. Its presence opts the capability in to the coverage check                          | One table row per gap: scenario, `untested` / `upstream` / `partial`, note                      |
| `architecture/<topic>.md`             | **Architecture and code rules for the whole repository**: constraints the team keeps, each distilled from a fix in the history or from a convention the repository documents or enforces | Rule → Why + Evidence (commits, convention source) → Test case                                  |
| `changes/<id>/`                       | A proposed change: proposal, design, spec deltas, tasks. Archived into `changes/archive/` when done, at which point its deltas become part of `specs/`                                   | See `schemas/behavior-driven/`                                                                  |

## Workflow

1. Start from the canonical spec of the capability you are changing. A behaviour change is a
   **change** under `changes/<id>/` with a proposal, a design and delta specs; it is not an edit
   to `specs/` in place. Follow [`.agents/skills/dify-openspec/SKILL.md`](../.agents/skills/dify-openspec/SKILL.md).
2. The design of a change **cites the architecture rule IDs** it relies on (for example
   `DIFY-SEC-01`), and says so explicitly when it needs an exception.
3. A **bug fix** either adds an evidence line to the rule it broke or adds a new rule. A fix
   that teaches nothing says why in its description.
4. When the change is verified, archive it. Every new or changed scenario is referenced by the
   test that verifies it, or listed in `coverage-gaps.md` with a reason, in the same pull request.

## How a scenario is verified

The spec is the only description of behaviour. It never names a test, because a test name written
into a document goes stale the first time the test is renamed and nothing notices. The link points
the other way: **a test names the scenario it verifies.**

```ts
// spec: knowledge-tidy/enable-duplicate-detection-only
it('enables free duplicate detection without token consent when conflicts are unchecked', ...)
```

```python
# spec: knowledge-tidy/conflict-detection-requested-without-acknowledgment
def test_conflict_detection_requires_cost_acknowledgment(): ...
```

- The reference is `<capability>/<scenario slug>`: the folder under `specs/` and the
  `#### Scenario:` title in lower case with every run of other characters replaced by one hyphen.
  It sits in a comment directly above the test (above its decorators, or above `it.each`). A test
  that verifies several scenarios carries several lines.
- **Unit, API and browser tests** verify most scenarios this way.
- **End-to-end tests** are reserved for the few journeys that cross the whole stack. They are
  written as a fenced `gherkin` block under `#### Executable Scenario` inside the requirement they
  verify, and Cucumber runs them straight from the spec (see `e2e/AGENTS.md`). Do not repeat an
  executable scenario as a Markdown `#### Scenario:`.
- **`coverage-gaps.md`** is the only hand-written list, and it holds only what is _not_ verified:
  `untested` (no test), `upstream` (verified only in another repository, which the check cannot
  see) and `partial` (a test references the scenario but does not assert the part in the note).

`python scripts/check_openspec_coverage.py` runs in CI and fails when the two sides disagree:

| Situation                                                                                                                      | Result |
| ------------------------------------------------------------------------------------------------------------------------------ | ------ |
| A test references a scenario or capability that does not exist (the scenario was renamed or removed)                           | fails  |
| A `spec:` comment is not directly above a test                                                                                 | fails  |
| A scenario of an opted-in capability has neither a test nor a gap entry                                                        | fails  |
| A gap entry is `untested` or `upstream` although a test now references the scenario, or names a scenario that no longer exists | fails  |
| A gap entry is `partial` although no test references the scenario                                                              | fails  |

`python scripts/check_openspec_coverage.py --report` prints the full scenario-to-test table. That
table is generated on demand and is never committed. The check proves that a test claims a
scenario, not that its assertions are sufficient; that remains a review question.

## Agent Knowledge Base

Product design, one folder each under `specs/`:

| Capability                                                             | Covers                                                                                    |
| ---------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| [`knowledge-spaces`](specs/knowledge-spaces/spec.md)                   | Listing, creating, opening and deleting a knowledge base; overview; effective permissions |
| [`knowledge-space-settings`](specs/knowledge-space-settings/spec.md)   | Information, visibility and members, access channels, models and retrieval defaults       |
| [`knowledge-upgrade`](specs/knowledge-upgrade/spec.md)                 | Upgrading a classic dataset to an Agent Knowledge Base                                    |
| [`knowledge-documents`](specs/knowledge-documents/spec.md)             | Uploading, listing, bulk and row actions, processing tasks, reindexing                    |
| [`knowledge-document-detail`](specs/knowledge-document-detail/spec.md) | One document: chunks, outline, metadata, revision                                         |
| [`knowledge-sources`](specs/knowledge-sources/spec.md)                 | Data sources: connection, preview, selection, sync                                        |
| [`knowledge-retrieval`](specs/knowledge-retrieval/spec.md)             | Retrieval test: query, modes, evidence, research tasks, history                           |
| [`knowledge-quality`](specs/knowledge-quality/spec.md)                 | Golden questions, bad cases, evaluations                                                  |
| [`knowledge-tidy`](specs/knowledge-tidy/spec.md)                       | Detecting and reviewing copies, overlap and factual conflicts                             |
| [`knowledge-agent-access`](specs/knowledge-agent-access/spec.md)       | Connecting personal agents over MCP: authorization, tokens, access rule, tools            |

## Architecture and code rules

The rules in [`architecture/README.md`](architecture/README.md) (IDs `DIFY-…`) apply to every
change in the repository, not to one capability. The KnowledgeFS backend service keeps its own
rule book in the knowledge-fs repository under `openspec/architecture/` (IDs `KFS-…`).
