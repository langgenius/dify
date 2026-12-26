# check console_app release

## Contents

- [Before a publish](#before-a-publish)
- [What it does not see](#what-it-does-not-see)

## Before a publish

Run your acceptance cases first, so `tested` covers the current draft. Fix every item in `issues`. If `tested` fails, run the draft again. Go on only when `ready` is true.

## What it does not see

- `ready` means the last test ended without an error. It does not read the outputs, and an earlier case that failed does not show. Read what each step that acts outside the app answered (`difyctl get run node` with `--node-id`): it can [succeed without doing its work](../build-workflow/steps/failure.md#a-step-that-succeeds-without-doing-its-work). That is a fault: fix it, or tell the human.
- `changes` lists the steps, features and environment variable names that differ from the published version. It never lists a changed variable value or a conversation variable: name those from your own edits.
- Whether a [human-input](../build-workflow/steps/human-input.md) step reaches anyone. Run it on the live app.
- `agent_binding` in `fields` means an Agent's own settings changed, but not which. For a standalone Agent it can also mean only that the Agent was published again since; the live app already runs that version.
