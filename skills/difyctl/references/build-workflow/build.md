# Build phase

Start only when the human approved the plan and chose how to build.

## Contents

- [Before the first slice](#before-the-first-slice)
- [Each slice](#each-slice)
- [When something fails](#when-something-fails)
- [Changes to the plan or spec](#changes-to-the-plan-or-spec)

## Before the first slice

When you change an existing app, you already have its folder. Skip creating it and the skeleton slice.

Otherwise create the app once, write its `app_id` into `plan.md`, and export it:

```bash
difyctl create console_app <mode> --name "<name>" --json
difyctl export console_app package --app-id <app_id> --into difyctl/<app-slug>/app --json
```

Build this one app; never make copies. Make any knowledge base the plan names now, as [`create dataset`](../operations/create-dataset.md) says.

## Each slice

1. Edit the files for this slice from the plan. Make no new decisions. Read [`folder.md`](folder.md), [`steps.md`](steps.md) for steps, and [`agent.md`](agent.md) for an Agent.
2. Check the folder. Fix every `error` and check again until `valid` is true. Read `changes` and every `warning` as [`check-package.md`](../operations/check-package.md) says.

   ```bash
   difyctl check console_app package --app-id <app_id> --files difyctl/<app-slug>/app --json
   ```

3. Import it over the draft.

   ```bash
   difyctl import console_app package --app-id <app_id> --files difyctl/<app-slug>/app --json
   ```

   Go on when `saved` is true and you have read its `issues`. It is false when nothing had changed; with `valid: true` go on. Keep editing the same folder; don't export again. When the answer is lost (a timeout, a broken connection), check first: `valid: true` with an empty `changes` means the draft matches your folder.

For a standalone Agent, test as [`agent/standalone.md`](agent/standalone.md) says, then go to step 6.

4. Test each tricky step alone, such as a model step or a tool, with several inputs. Only a full run tests a loop, iteration or human-input step. The test reuses the last full run's values; override them with `--inputs`, all of them when the app never ran. The operation's help explains the keys. For an Agent step in a Chatflow, always pass `--query "<message>"`: without it the test succeeds, but the Agent got no message. A server before 1.21.1 ignores a wrong key and reuses the old value, so check the inputs in the result.

   ```bash
   difyctl test node <mode> --app-id <app_id> --node-id <node_id> --inputs '{"#<node_id>.<var>#": "<value>"}' --json
   ```

5. Run the whole draft on the slice's acceptance cases (a run that pauses on a human-input step [goes on](steps/human-input.md#test-it) when you send its form); check each by its check type. Read the outputs and which branch ran (`difyctl get run node`), not only the status. Chatflow also takes `--query "<message>"`. Leave out `--inputs` when the start node has no variables.

   ```bash
   difyctl test console_app <mode> --app-id <app_id> --inputs '{"<var>": "<value>"}' --json
   ```

6. Review the slice against the plan, and `app.yaml` against the node table. A `code` step that the plan does not give a reason for is a fault.
7. Tick the slice in `plan.md` with its run ids, or the message ids of a standalone Agent. A new session resumes at the first unticked slice.

## When something fails

For a standalone Agent, read the error in its answer. Otherwise find the failed node, then read it with `--node-id` instead of `--brief`:

```bash
difyctl get run node --app-id <app_id> --run-id <run_id> --brief --json
```

A fix that changes the plan or spec follows the next section.

## Changes to the plan or spec

Never build a change first and report it later; ask as the rules in `build-workflow.md` say. On a yes, update the plan (and the spec, if it changes), then the folder. Log it under "Changes during build" with when the human approved it.

The build phase never publishes.
