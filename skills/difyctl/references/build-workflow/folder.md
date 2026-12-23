# The app's folder

## Contents

- [What is in it](#what-is-in-it)
- [Rules for editing](#rules-for-editing)
- [`check console_app package`](../operations/check-package.md): read the answer of a check or an import.

## What is in it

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
- Never write a secret value. Accounts, the values of secret variables, and approvals are not in the folder; a tool step shows only its account's name. A secret typed into plain text, such as an HTTP step's headers, is in the folder, and `secret_visible` reports it: keep such a folder private, and tell the human. A person sets them in Dify (you can [choose a saved account](steps/tool.md#choose-the-account-of-a-step) for a step), and an import keeps them while the tool or connection they belong to stays the same. The key of an HTTP step also goes when its address changes, or the variable or step that gives the address. Editing a list inside an Agent's model or tool parameters loses the secrets in that list.
- YAML anchors and aliases (`&x`, `*x`) are refused. When a script writes the file, turn them off.
- Leave `app.mode`, `version` and `kind` as exported.
