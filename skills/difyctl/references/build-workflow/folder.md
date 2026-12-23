# The app's folder

```text
app.yaml                           the app: steps, connections, settings, each Agent's settings
agents/<agent>/skills/<skill>/     an Agent's own skills, each with SKILL.md at its root
agents/<agent>/files/<file>        an Agent's own files
agents/<agent>/workspace_skills/   skills shared in the workspace; read only
icons/<icon>                       image icons
```

A standalone Agent's folder is the same without `agents/<agent>/`: its `skills/` and `files/` are at the root.

Only files that belong to the app go in this folder. Keep notes, plans and copies outside it: the check refuses a file nothing uses.

## Rules for editing

- **Write only what you decide.** A setting you leave out keeps its saved value, or gets the default on a new step. The server also adds positions, connection ids and default handles. It never moves a step it has placed. When new steps make the canvas hard to read, set `position: {}` on the steps after them, and they are placed again. Take that line out after the import: while it is there, the step can show up in `changes`.
- To empty a setting, write it empty (`[]`, `""`). Leaving it out does not clear it. A list you do write is the whole list: an entry missing from it is removed. So is `workflow.features`: edit it as exported, since a feature left out of it is switched off.
- **Never change the id of an existing step.** The id is how the server finds the saved step with its account and history. A new step gets any unique id, such as `search_web`.
- To remove a step, delete it and its connections. The same for an Agent: delete its settings and its files.
- Never write a secret value. Accounts, the values of secret variables, and approvals are not in the folder; a tool step shows only its account's name. A secret typed into plain text, such as an HTTP step's headers, is in the folder, and `secret_visible` reports it: keep such a folder private, and tell the human. A person sets them in Dify (which saved account a step uses is [yours to choose](steps.md#choose-the-account-of-a-step)), and an import keeps them while the tool or connection they belong to stays the same. The key of an HTTP step also goes when its address changes, or the variable or step that gives the address. Editing a list inside an Agent's model or tool parameters loses the secrets in that list.
- Leave `app.mode`, `version` and `kind` as exported.

## The check answer

Check and import answer the same way; import adds `saved`, and may say again what an Agent still needs connected.

- `changes`: what the save changes in the draft. **Read it every time.** If it lists something you did not change, someone else edited the draft: export again into `tmp/`, redo your edit there, and make it the new `app/`. Never import over it.
- `savable: false`: import refuses the folder. Fix the errors.
- `valid: false` with `savable: true`: it can be saved, but not run or published as it is.
- `issues`: each has a `code`, a `severity`, a `message`, and where it is (`path`, `node_id`, `loc`). Fix every `error`. Read every `warning`; these need the human:
  - `needs_connecting`: something an Agent uses lacks its account, secret value, approval, contact or knowledge base; the message says which. A tool then uses the workspace's default account. Tell the human if there is none, and about everything else they must set in Dify. The check says so only before the first import.
  - `agent_not_chosen` and `agent_unusable`: an Agent step has no Agent, or names a standalone Agent that is not published or not shared with you. See [agent.md](agent.md).
  - `account_lost`: a step no longer has its account. [Choose a saved one](steps.md#choose-the-account-of-a-step), or ask a person to connect one in Dify.
  - `resource_unavailable`: a model or tool this workspace lacks or has no key for. A missing plugin is an error, `plugin_missing`.
  - `settings_kept`: you changed a step and left settings out, so the saved ones stay. Check that they still fit.
  - `changes_at_once`: the Agent's name, icon or description goes live with the import, before publishing.
