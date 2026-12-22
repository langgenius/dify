# Build a Workflow, Chatflow or Agent

Dify gives you the app as a folder of ordinary files. You always work the same way: create or export, edit the files, check, import, test, publish. The server fills in what it manages, says what is wrong, and says what a save would change.

Four phases. Each ends with a gate; never skip one, even for a small app.

1. **Spec**: agree what the app must do. Gate: the human approves `spec.md`.
2. **Plan**: decide every node and config. Gate: the human approves `plan.md` and chooses how to build.
3. **Build**: create the app and build it slice by slice. Gate: each slice passes its tests and review.
4. **Hand over**: final checks, then publish and open access. Gate: the human says yes to going live.

## Three kinds of app

- **Workflow** and **Chatflow**: the pages write `console_app <mode>`. `<mode>` is `workflow` for a Workflow and `advanced_chat` for a Chatflow.
- **Standalone Agent**, with its own chat: write `roster_agent` where the pages write `console_app` or `console_app <mode>`. So `export console_app package` becomes `export roster_agent package`, and `run console_app <mode>` becomes `run roster_agent`.

An Agent can also be one step of a Workflow or Chatflow. It is then part of that app's folder.

## Rules

- Requirement ids (`R1`, `R2`, …) from the spec run through the plan, the build and the final report.
- One writer per draft at a time. An import replaces the whole draft.
- Nothing goes live without the human's yes. Exception: an app's name, icon and description change as soon as you import, so ask before you import such a change.
- **Report problems; never work around them.** When something blocks the agreed design, stop and tell the human what you found and the options. Examples: a tool that isn't configured, a missing credential or plugin, a requirement a node can't meet, a check you can't pass. Never swap in a substitute on your own: an HTTP Request or Code node in place of a tool, prompt text in place of a knowledge base, a dropped or weakened requirement.
- **Every change from the approved spec or plan needs the human's yes before you build it.** List each one: what changes, why, and what it costs. "Use defaults" or "go" approves only the options you already showed with your recommendation. It never approves a substitute you didn't show.
- **Prefer an existing tool; the human picks.** For each outside service or model, rank the options: an installed and configured tool, then an official or partner plugin, then a workflow tool. HTTP Request or Code comes last. A missing key is not a reason to pick HTTP Request or Code: ask the human to add it in Dify.
- **Build logic from steps, not code.** Use a Code step only for what no other step can do, and say in the plan why it is needed. [steps.md](build-workflow/steps.md#logic-without-code) lists the step for each job.

## Workspace

Everything you write for one app goes in `difyctl/<app-slug>/` in the current folder, and nowhere else. Give every command that saves another file a path in `tmp/`. At the end you delete `tmp/`; the rest stays for the next change. Subagents use the same folder.

```text
spec.md, plan.md   what was agreed, and how far the build is
app/               the app's folder, the one you edit and import
before/            only when you change an existing app: the draft as it was
tmp/               everything else: test inputs, downloads, zips, scripts, extra exports
```

## Read next

- [`build-workflow/change.md`](build-workflow/change.md): read first when the app already exists.
- [`build-workflow/spec.md`](build-workflow/spec.md): read in the spec phase.
- [`build-workflow/plan.md`](build-workflow/plan.md): read in the plan phase.
- [`build-workflow/build.md`](build-workflow/build.md): read in the build phase.
- [`build-workflow/handover.md`](build-workflow/handover.md): read when the build is done.
- [`build-workflow/folder.md`](build-workflow/folder.md): read before you edit the folder or read a check answer.
- [`build-workflow/steps.md`](build-workflow/steps.md): read before you write steps: a working example, connections, tools and outputs.
- [`build-workflow/agent.md`](build-workflow/agent.md): read when the app is an Agent or has an Agent step.
- Read [`plugins.md`](plugins.md) in the spec phase to find tools, models and knowledge bases, and when a plugin, model, tool or credential is missing.

## Limits

- The server must have `export.console_app.package`. If it does not, stop: tell the human this Dify is too old for building apps from here, and that an update adds it.
- A draft run paused on a human-input node can't be resumed over difyctl.
- Trigger-started workflows (webhook, schedule, plugin) can't be run once published; test the draft instead. The test `inputs` stand in for the event: for a webhook, `{"webhook_data": {"headers": {...}, "query_params": {...}, "body": {...}}}`; for a plugin trigger, the event's fields; a schedule trigger needs none.
- Loop and iteration nodes can't be tested alone; use a full draft run.
- With an app's Service API off you can still find, change, test and publish it. `difyctl run` needs it on: an admin turns it on with `difyctl set service_api --app-id <app_id> --enabled`.
