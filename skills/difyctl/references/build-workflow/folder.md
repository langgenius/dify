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

- **Write only what you decide.** A setting you leave out keeps its saved value, or gets the default on a new step. The server also adds positions, connection ids and default handles.
- To empty a setting, write it empty (`[]`, `""`). Leaving it out does not clear it.
- **Never change the id of an existing step.** The id is how the server finds the saved step with its account and history. A new step gets any unique id, such as `search_web`.
- To remove a step, delete it and its connections. The same for an Agent: delete its settings and its files.
- Never write a secret value. Accounts, secret values and approvals are not in the folder. A person sets them in Dify, and an import keeps them.
- Leave `app.mode`, `version` and `kind` as exported.

## Steps and connections

In `app.yaml`, under `workflow.graph`:

```yaml
nodes:
  - id: search_web
    data: { type: tool, title: Search the web, ... }
edges:
  - { source: start, target: search_web }
```

- `data` comes from `difyctl describe node_type --node-type <type>`: its fields and its `version`. For a tool, use the ready step below.
- An edge from a step with branches also needs `sourceHandle`:
  - if-else: the case's `case_id`, or `false` for else;
  - question classifier: the class's `id`;
  - human input: the `user_actions` id, or `__timeout`;
  - a step with `error_strategy: fail-branch`: `fail-branch` for the failure.
- Give every branch an edge, including `false` and `__timeout`.
- Read another step's output as `{{#<node_id>.<var>#}}` in text, and `[<node_id>, <var>]` in a `value_selector`.
- End node output names must be unique across all End nodes.
- An LLM node's `model` is the `node_model` of a row from `difyctl get model --model-type llm`, as the plan names it.
- To get structured output from an LLM node, write `structured_output_enabled: true` next to `structured_output`. The node type's schema calls it `structured_output_switch_on`; the server accepts both, but the console reads only `structured_output_enabled`.
- A knowledge-retrieval node starts from a row's `node_data` in `difyctl get knowledge_base`.
- Don't use `datasource` or `knowledge-index` nodes. They belong to knowledge pipelines.

A new Workflow is empty. A new Chatflow is `start` → `llm` (no model yet) → `answer` (`{{#llm.text#}}`).

## Tool step

```bash
difyctl describe tool --provider <provider> --name <tool> --json
```

- Copy the answer's `step` into the node's `data`. Fill every `null`. Keep the inputs you need and leave out the rest.
- Every value is `{type, value}`: `{type: constant, value: 5}`, `{type: mixed, value: "{{#node_id.var#}}"}`, or `{type: variable, value: [node_id, var]}`.
- The answer's `outputs` names what later steps can read.
- Some tools catch their own error and return it as normal text. The step then reports `succeeded` and its `fail-branch` never runs, so read the tool's output in a test, not only its status.

## The check answer

Check and import give the same answer; import adds `saved`.

- `changes`: what the save changes in the draft. **Read it every time.** If it lists something you did not change, someone else edited the draft: export again into a new folder and redo your edit there. Never import over it.
- `savable: false`: import refuses the folder. Fix the errors.
- `valid: false` with `savable: true`: it can be saved, but not run or published as it is.
- `issues`: each has a `code`, a `severity`, a `message`, and where it is (`path`, `node_id`, `loc`). Fix every `error`. Read every `warning`; these need the human:
  - `needs_connecting`, `account_lost`: a person must connect an account, enter a secret or approve a command in Dify. Say which.
  - `plugin_missing`, `resource_unavailable`: a plugin, model or tool this workspace lacks or has no key for.
  - `settings_kept`: you changed a step and left settings out, so the saved ones stay. Check that they still fit.
  - `changes_at_once`: the Agent's name, icon or description goes live with the import, before publishing.
