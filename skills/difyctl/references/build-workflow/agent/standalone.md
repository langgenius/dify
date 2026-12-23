# Test, hand over and restore a standalone Agent

## Contents

- [Test the draft](#test-the-draft)
- [Hand over](#hand-over)
- [Versions](#versions)
- [Shared skills](#shared-skills)

## Test the draft

`difyctl test roster_agent --app-id <app_id> --query "<message>" --json` runs the draft. It replaces the human's own preview chat in Dify; to continue a test, pass the answer's `conversation_id`. The answer has no `run_id`: record its `message_id`.

`agent_preview_unavailable` means this Dify edition can't test a draft. Then check and import every slice, and tick it without a run. Tell the human before you ask for the yes to publish, then run every case on the live Agent.

## Hand over

Follow the hand-over steps with these differences:

- Release: there is no release check. Check the folder once more: `valid` must be true, `changes` empty, and no `not_publishable` issue.
- Publish: the first time, this also turns on its web page and its Service API. Tell the human before the yes.

  ```bash
  difyctl publish roster_agent --app-id <app_id> --version-note "<what changed>" --json
  ```

  Then `difyctl describe roster_agent --app-id <app_id>` says `draft_is_live: true`. The first publish is version 2.

- Access: the same operations with `agent` at the end, such as `difyctl set webapp agent`.
- Smoke test: `difyctl run roster_agent --app-id <app_id> --query "<message>" --json`.

## Versions

`difyctl get roster_agent version` lists them. `difyctl restore roster_agent version` copies one into the draft, and you publish again to make it live. The draft keeps its shared skills: check them before you publish. Your `app/` is out of date after a restore: export again. Use either a restore or an import of `before/` to go back, not both.

## Shared skills

`difyctl get roster_agent skill --app-id <app_id>` lists the workspace skills it uses. `difyctl set roster_agent skill` replaces the list in the draft: send every `skill_ids` it should keep. Then:

1. Export the folder again, so it shows the skill.
2. Name the skill in the prompt as `[§skill:<name>§]`, and import.
3. Publish the Agent, with the human's yes. Until then the live Agent keeps its old list.
