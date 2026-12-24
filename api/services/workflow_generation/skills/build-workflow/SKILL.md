---
name: build-workflow
description: Build and edit Dify Workflow and Chatflow graphs on the canvas.
---

# Build Workflow

Follow these rules alongside the canvas editing instructions when creating or modifying a Workflow or Chatflow.

## Tool Selection and Blockers

- **Prefer existing tools over generic HTTP or code.** For outside services or capabilities, rank options in order:
  1. An installed and configured workspace tool.
  2. An official or partner marketplace plugin; place the declared tool so the editor can offer one-click installation.
  3. A workflow tool.
  4. `http-request` or `code` last, only when no tool or plugin fits and the author requests or approves custom logic.
- **Report blockers; never silently work around them.** A missing API key, unconfigured credential, unavailable model, or missing plugin/knowledge base is never a reason to swap in `http-request` or `code` in place of a tool, prompt text in place of a knowledge base, or a dropped/weakened requirement. Ask the author via `final_result` (`clarification`) or place the discovered marketplace declaration so they can install and configure it.

## References

Read only the needed reference file on demand:

- `/skills/build-workflow/references/dsl.md`: Shared Dify Workflow/Chatflow graph and node invariants (branch handles, `value_selector` vs `{{#node.var#}}`, `structured_output_enabled`, Tool v2 `{type, value}` maps, validation codes). Ignore `difyctl` CLI commands in that file and apply discovery, validation, and edits through the declared native canvas tools.
- `/skills/build-workflow/references/variables.md`: Start inputs, selectors, input/output bindings, and loop/conversation/environment variables.
- `/skills/build-workflow/references/connections.md`: Placement, aliases, rewiring, container scope, and safe deletion.
- `/skills/build-workflow/references/branching.md`: `if-else` conditions, `question-classifier` classes, guards, and failure paths.
- `/skills/build-workflow/references/iteration.md`: Mapping arrays and collecting iteration outputs.
- `/skills/build-workflow/references/loop.md`: Loop variables, `assigner` state updates, exit conditions, and `collect_via` repairs.
- `/skills/build-workflow/references/node-configuration.md`: Generic `node`/`update` configs, model selection, marketplace tool bindings, and Python `code` nodes.
