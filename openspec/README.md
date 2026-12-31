# OpenSpec in this repository

Two kinds of specification live here, in separate directories.

| Directory                             | What it holds                                                                                                                                                   | Shape of an entry                                                                               |
| ------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `specs/<capability>/spec.md`          | **Product design**: the behaviour the product promises today, one capability per folder                                                                         | Purpose (the goal) → Requirements (`SHALL`) → Scenarios (`WHEN` / `THEN`, the acceptance cases) |
| `specs/<capability>/coverage-gaps.md` | The scenarios of the capability that no test in this repository fully verifies, each with the reason. Its presence opts the capability in to the coverage check | One table row per gap: scenario, `untested` / `partial`, note                                   |
| `architecture/<topic>.md`             | [Backend and cross-service invariants](architecture/README.md) for `api/`, service boundaries, deployment and CI                                                | Rule → Why → Evidence → Check                                                                   |
| `architecture/frontend/<topic>.md`    | [Frontend invariants](architecture/frontend/README.md) for data, editing, asynchronous work, interaction, rendering and testing                                 | Rule → Why → Evidence → Check                                                                   |

`changes/archive/` keeps the change folders that were archived before specs were edited in place.
New changes do not add files under `changes/`.

## Workflow

Follow [`.agents/skills/dify-openspec/SKILL.md`](../.agents/skills/dify-openspec/SKILL.md).

1. Propose a behaviour change by **editing the affected spec in `specs/` directly** on the pull
   request branch; add a new folder there for a new capability. The proposal summary and the
   design go in the pull request description.
2. For a major feature, open a separate spec pull request for review first and keep it unmerged
   until the implementation is verified; the spec lands with the implementation. A small change
   carries its spec edit in the implementation pull request.
3. When a backend or cross-service change relies on or deliberately bends an invariant in
   `openspec/architecture/`, reference the rule ID (for example `DIFY-SEC-01`) in the pull
   request description. Keep routine bug-fix notes in the pull request.
4. Before the implementation lands, every new or changed scenario is referenced by the test that
   verifies it, or listed in `coverage-gaps.md` with a reason. A spec pull request that precedes
   its implementation lists its new scenarios as `untested`; the implementation removes those
   entries as it adds the tests. End-to-end tests live under `e2e/features/` and are added with
   the implementation, not at proposal time.

## Which repository owns a requirement

A requirement is written in the repository whose code produces the outcome, and is verified by
that repository's tests.

- **Here** (`specs/knowledge-*`): what Dify does around the knowledge service. What a page shows
  and asks, client-side validation, what the console API validates and authorises, the feature
  switch, upload staging, the upgrade of classic datasets, and agent access over OAuth and MCP.
- **In the knowledge-fs repository** (`openspec/specs/`): what the KnowledgeFS service decides or
  does. How documents are parsed, indexed and published, what a scan or an evaluation computes,
  when a model is called, what retrieval returns, how decisions survive a new revision,
  service-side limits, quotas, conflicts and idempotency.

A behaviour that spans both is split: the service rule there, the page's reaction to it here. A
Dify spec points to the KnowledgeFS spec it relies on by repository and path, and neither
repository lists the other's tests as proof.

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
- **End-to-end tests** are reserved for the few journeys that cross the whole stack. They live
  as `.feature` files under `e2e/features/` (see `e2e/AGENTS.md`) and link back to the Markdown
  scenarios they verify with `# spec: <capability>/<scenario-slug>` directly above `Scenario:`
  or `Scenario Outline:` (and any `@tag` lines).
- **`coverage-gaps.md`** is the only hand-written list, and it holds only what is _not_ verified:
  `untested` (no test) and `partial` (a test references the scenario but does not assert the
  part named in the note).

`python scripts/check_openspec_coverage.py` runs in CI and fails when the two sides disagree:

| Situation                                                                                                        | Result |
| ---------------------------------------------------------------------------------------------------------------- | ------ |
| A test references a scenario or capability that does not exist (the scenario was renamed or removed)             | fails  |
| A `spec:` comment is not directly above a test                                                                   | fails  |
| A scenario of an opted-in capability has neither a test nor a gap entry                                          | fails  |
| A gap entry is `untested` although a test now references the scenario, or names a scenario that no longer exists | fails  |
| A gap entry is `partial` although no test references the scenario                                                | fails  |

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

The [architecture index](architecture/README.md) covers durable backend, cross-service and
[frontend invariants](architecture/frontend/README.md). Frontend rules (`DIFY-FE-…`) describe
outcomes that apply across features. Implementation contracts stay with
[Web](../web/AGENTS.md), its [guides](../web/docs/) and [Console service](../web/service/console/README.md),
and with [Dify UI](../packages/dify-ui/AGENTS.md) and its [component documentation](../packages/dify-ui-docs/content/).

The KnowledgeFS backend service keeps its own rule book in the knowledge-fs repository under
`openspec/architecture/` (IDs `KFS-…`).
