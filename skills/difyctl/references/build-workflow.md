# Build a Workflow, Chatflow or Agent

Dify gives you the app as a folder of files. You edit, check and import it. The server fills in what it manages and says what is wrong.

## Contents

Four phases, each with a gate. Never skip one.

1. [`spec.md`](build-workflow/spec.md): agree what the app must do. Gate: the human approves `spec.md`.
2. [`plan.md`](build-workflow/plan.md): decide every node and config. Gate: the human approves `plan.md` and chooses how to build.
3. [`build.md`](build-workflow/build.md): build it slice by slice. Gate: each slice passes its tests and review.
4. [`handover.md`](build-workflow/handover.md): final checks, publish, open access. Gate: the human says yes to going live.

When you need them:

- [`change.md`](build-workflow/change.md): the app already exists. Read it first.
- [`folder.md`](build-workflow/folder.md): before you edit the folder.
- [`steps.md`](build-workflow/steps.md): before you write steps and connections.
- [`agent.md`](build-workflow/agent.md): the app is an Agent or has an Agent step.

Below: [Three kinds of app](#three-kinds-of-app), [Rules](#rules), [Workspace](#workspace).

## Three kinds of app

- **Workflow** and **Chatflow**: the pages write `console_app <mode>`. `<mode>` is `workflow` for a Workflow and `advanced_chat` for a Chatflow.
- **Standalone Agent**, with its own chat: write `roster_agent` where the pages write `console_app` or `console_app <mode>`, as in `export roster_agent package`. An Agent can also be one step of a Workflow or Chatflow.

If the server lacks `export.console_app.package`, stop: tell the human this Dify is too old and needs an update.

## Rules

- Requirement ids (`R1`, `R2`, …) from the spec run through the plan, the build and the final report.
- One writer per draft at a time. An import replaces the whole draft.
- Nothing goes live without the human's yes. Exception: an app's name, icon and description change as soon as you import, so ask before you import such a change.
- **Report problems; never work around them.** When something blocks the agreed design, stop and tell the human what you found and the options. Examples: a tool that isn't configured, a missing credential or plugin, a requirement a node can't meet, a check you can't pass. Never swap in a substitute on your own: an HTTP Request or Code node in place of a tool, prompt text in place of a knowledge base, a dropped or weakened requirement.
- **Every change from the approved spec or plan needs the human's yes before you build it.** List each one: what changes, why, and what it costs. "Use defaults" or "go" approves only the options you already showed with your recommendation. It never approves a substitute you didn't show.
- **Prefer an existing tool; the human picks.** For each outside service or model, rank the options: an installed and configured tool, then an official or partner plugin, then a workflow tool. HTTP Request or Code comes last. A missing key is not a reason to pick HTTP Request or Code: ask the human to add it in Dify.
- **Build logic from steps, not code.** Use a Code step only for what no other step can do, and say in the plan why it is needed. [`steps/logic.md`](build-workflow/steps/logic.md) lists the step for each job.

## Workspace

Everything you write for one app goes in `difyctl/<app-slug>/` in the current folder, and nowhere else. Every other file a command saves goes in `tmp/`, which you delete at the end. Subagents use the same folder.

```text
spec.md, plan.md   what was agreed, and how far the build is
app/               the app's folder, the one you edit and import
before/            only when you change an existing app: the draft as it was
tmp/               everything else: test inputs, downloads, zips, scripts, extra exports
```
