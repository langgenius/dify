# Change an existing app

Use this path when the app already exists. It reuses the four phases.

## Contents

- [Steps](#steps)
- [Undo the change](#undo-the-change)

## Steps

1. Find the app and confirm with the human that it is the right one.

   ```bash
   difyctl get console_app --name <name> --json
   difyctl get roster_agent --name <name> --json
   ```

   If the app is missing, ask the human for its id.

2. For a Workflow or Chatflow, compare the draft with the live version. The [release check](../operations/check-release.md) does not see every change, so also ask the human whether the draft holds unpublished work:

   ```bash
   difyctl check console_app release --app-id <app_id> --json
   difyctl get console_app version --app-id <app_id> --json
   ```

   If the app was never published, there is no version to go back to, and the first publish makes the whole app live. Tell the human.

   Otherwise note the `id` of the row with `current: true`: that is the live version, the one to go back to. If the draft differs from it, show the human the difference and ask which one to start from. If the human picks live, copy that version into the draft. This replaces the draft:

   ```bash
   difyctl restore console_app version --app-id <app_id> --version-id <version_id> --json
   ```

   For an Agent, read `draft_is_live` in `difyctl describe roster_agent --app-id <app_id>`. When it is false, the draft may have changes that are not live: tell the human. [`agent/standalone.md`](agent/standalone.md) says how to go back to a version.

3. Export the draft twice: `before/` stays untouched, so you can go back to it, and `app/` is the one you edit. If a `before/` is left from an earlier change, ask the human whether you may delete it. If you already have `app/`, export only `before/` and check `app/`: with `valid: true` and an empty `changes` it is up to date; otherwise replace it with a new export.

   ```bash
   difyctl export console_app package --app-id <app_id> --into difyctl/<app-slug>/before --json
   difyctl export console_app package --app-id <app_id> --into difyctl/<app-slug>/app --json
   ```

4. If `difyctl/<app-slug>/` has no `spec.md`, the app was built elsewhere. Rebuild a baseline spec from the folder: the graph, the requirements you can infer, the inputs and outputs. The human confirms it.
5. Run the draft once on an existing case before you edit, so you can tell an old fault from a new one. Skip it when you ran the cases on this same version in this session. Report an old fault; don't fix it unasked. Where an Agent has no draft tests, run the live one.
6. Write the change as a "Change" section in the spec: new, changed and removed requirements and cases. Existing cases become regression cases.
7. Plan only what changes, in slices as usual, and build as in [`build.md`](build.md).
8. At the end, run every old case again, and prove that nothing else changed: export into `tmp/after` and run `diff -r before tmp/after`. Don't compare with `app/`: an export writes out every default. Then hand over as usual.

## Undo the change

Before publishing, import `before/`. It holds no accounts, values of secret variables or approvals: what your change took from a tool or an Agent does not come back with it. Read the warnings, and tell the human what to connect again.

After publishing a Workflow or Chatflow, restore the old live version and publish again, with the human's yes. For an Agent, import `before/`, have the human connect again what it lost, test it, and publish that, if `draft_is_live` was true when you exported it.
