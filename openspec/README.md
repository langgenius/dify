# OpenSpec in this repository

Two kinds of specification live here, in separate directories, plus the changes that move them.

| Directory | What it holds | Shape of an entry |
| --- | --- | --- |
| `specs/<capability>/spec.md` | **Product design**: the behaviour the product promises today, one capability per folder | Purpose (the goal) → Requirements (`SHALL`) → Scenarios (`WHEN` / `THEN`, the acceptance cases) |
| `specs/<capability>/verification.md` | Which automated test proves each scenario today, what is not covered, and the scenarios that most deserve an executable end-to-end test | One table row per scenario |
| `architecture/<topic>.md` | **Architecture and code rules for the whole repository**: constraints the team keeps, each distilled from a fix in the history or from a convention the repository documents or enforces | Rule → Why + Evidence (commits, convention source) → Test case |
| `changes/<id>/` | A proposed change: proposal, design, spec deltas, tasks. Archived into `changes/archive/` when done, at which point its deltas become part of `specs/` | See `schemas/behavior-driven/` |

## Workflow

1. Start from the canonical spec of the capability you are changing. A behaviour change is a
   **change** under `changes/<id>/` with a proposal, a design and delta specs; it is not an edit
   to `specs/` in place. Follow [`.agents/skills/dify-openspec/SKILL.md`](../.agents/skills/dify-openspec/SKILL.md).
2. The design of a change **cites the architecture rule IDs** it relies on (for example
   `DIFY-SEC-01`), and says so explicitly when it needs an exception.
3. A **bug fix** either adds an evidence line to the rule it broke or adds a new rule. A fix
   that teaches nothing says why in its description.
4. When the change is verified, archive it; the canonical spec and its `verification.md` are
   updated in the same pull request.

## Agent Knowledge Base

Product design, one folder each under `specs/`:

| Capability | Covers |
| --- | --- |
| [`knowledge-spaces`](specs/knowledge-spaces/spec.md) | Listing, creating, opening and deleting a knowledge base; overview; effective permissions |
| [`knowledge-space-settings`](specs/knowledge-space-settings/spec.md) | Information, visibility and members, access channels, models and retrieval defaults |
| [`knowledge-upgrade`](specs/knowledge-upgrade/spec.md) | Upgrading a classic dataset to an Agent Knowledge Base |
| [`knowledge-documents`](specs/knowledge-documents/spec.md) | Uploading, listing, bulk and row actions, processing tasks, reindexing |
| [`knowledge-document-detail`](specs/knowledge-document-detail/spec.md) | One document: chunks, outline, metadata, revision |
| [`knowledge-sources`](specs/knowledge-sources/spec.md) | Data sources: connection, preview, selection, sync |
| [`knowledge-retrieval`](specs/knowledge-retrieval/spec.md) | Retrieval test: query, modes, evidence, research tasks, history |
| [`knowledge-quality`](specs/knowledge-quality/spec.md) | Golden questions, bad cases, evaluations |
| [`knowledge-tidy`](specs/knowledge-tidy/spec.md) | Detecting and reviewing copies, overlap and factual conflicts |
| [`knowledge-agent-access`](specs/knowledge-agent-access/spec.md) | Connecting personal agents over MCP: authorization, tokens, access rule, tools |

## Architecture and code rules

The rules in [`architecture/README.md`](architecture/README.md) (IDs `DIFY-…`) apply to every
change in the repository, not to one capability. The KnowledgeFS backend service keeps its own
rule book in the knowledge-fs repository under `openspec/architecture/` (IDs `KFS-…`).
