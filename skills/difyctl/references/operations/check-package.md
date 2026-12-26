# check and import console_app package

## Contents

- [The answer](#the-answer)
- [Issues that need the human](#issues-that-need-the-human)

## The answer

Check and import answer the same way; import adds `saved`, and may say again what an Agent still needs connected.

- `changes`: what the save changes in the draft. **Read it every time.** If it lists something you did not change, someone else edited the draft, or gave a standalone Agent another shared skill: export again into `tmp/`, redo your edit there, and make it the new `app/`. Never import over it.
- `savable: false`: import refuses the folder. Fix the errors.
- `valid: false` with `savable: true`: it can be saved, but not run or published as it is.
- `issues`: each has a `code`, a `severity`, a `message`, and where it is (`path`, `node_id`, `loc`). Fix every `error`. Read every `warning`.

## Issues that need the human

- `needs_connecting`: something an Agent uses lacks its account, secret value, approval, contact or knowledge base; the message says which. A tool then uses the workspace's default account. Tell the human if there is none, and about everything else they must set in Dify. The check says so only before the first import.
- `agent_not_chosen` and `agent_unusable`: an Agent step has no Agent, or names a standalone Agent that is not published or not shared with you. See [`agent/step.md`](../build-workflow/agent/step.md).
- `account_lost`: a step no longer has its account. [Choose a saved one](../build-workflow/steps/tool.md#choose-the-account-of-a-step), or ask a person to connect one in Dify.
- `resource_unavailable`: a model or tool this workspace lacks or has no key for. A missing plugin is an error, `plugin_missing`.
- `branch_unconnected`: a branch has no edge yet. That is expected only while a later slice adds it.
- `output_skippable`: a step reads a value that another branch can skip, so it can be empty. Handle the empty value in that step, or join the branches with a variable-aggregator step. Publishing gives the same warning.
- `changes_at_once`: the Agent's name, icon or description goes live with the import, before publishing.
