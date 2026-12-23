# An Agent's settings

The same settings are used in both places:

- **Standalone Agent:** `app.yaml` holds one Agent under `agent_packages`. Edit its `soul`. Its name, icon and description are under `app`.
- **Agent step in a Workflow or Chatflow:** the step names its Agent, and the Agent's settings are under `agent_packages`.

## An Agent step

```yaml
# workflow.graph.nodes
- id: writer
  data:
    type: agent
    version: '2'
    agent_node_kind: dify_agent
    title: Writer
    agent_task: 'Answer {{#sys.query#}} from {{#search_web.text#}}'
    agent_binding: { binding_type: inline_agent, package_ref: writer }

# top level of app.yaml
agent_packages:
  writer:
    metadata: { name: Writer }
    soul: { ... }
```

- `package_ref` is the name under `agent_packages`, and the folder name under `agents/`. Never rename it. A later export may write it in another form (`travel_desk` as `travel-desk`); your own folder stays right.
- `agent_task` says what to do in this run. Its outputs (`agent_declared_outputs`), routes and `continue_agent_session` are on the step too, not in `agent_job`. `soul.prompt.system_prompt` says who the Agent is.
- In a run the Agent sees `{{#…#}}` as written, with the values listed beside the task. That is not a broken reference.
- Later steps read its reply as `{{#writer.text#}}`.
- A step can use a standalone Agent instead, which other apps can share. It then needs no entry in `agent_packages`:

  ```yaml
  agent_binding:
    binding_type: roster_agent
    agent: { app_id: <app_id>, name: Travel desk }
  ```

  - Take `app_id` from `difyctl get roster_agent --name <name> --json`, or from the answer that created the Agent. Never guess one. `app_id` decides; `name` is only there to read.
  - The step runs the Agent's published version. If it was never published, the check says `agent_unusable`: ask the human before you publish it. When you build both, take the Agent through all four phases first, in its own working folder.
  - A link that shows an `agent_id` instead is to an Agent that is not shared with you. Leave it as it is.
  - Change that Agent in its own folder, never here. A change goes live, once published, in every app that uses it, before those apps are tested with it: tell the human, and run their cases right after.
  - If you don't know yet which Agent to use, write only `name`. The step is then saved without an Agent and can't run, and the check says `agent_not_chosen`. Ask the human which one they want.
  - Ask the human whether to share one Agent or give the step its own (`inline_agent`) when the plan doesn't say.

## Settings under `soul`

Write only the ones you need. An export shows many more, such as `human`, `sandbox`, `memory` and `misc_legacy`: leave them as they are. A new standalone Agent already has a model.

```yaml
prompt:
  system_prompt: You answer questions about returns. Be brief.
model:
  plugin_id: langgenius/openai
  model_provider: langgenius/openai/openai
  model: <model>
tools:
  dify_tools:
    - { provider_type: plugin, provider_id: langgenius/tavily/tavily, tool_name: tavily_search }
knowledge:
  sets:
    - id: returns
      name: Returns
      datasets: [{ id: <knowledge base id> }]
      query: { mode: generated_query }
      retrieval: { mode: multiple, top_k: 4, reranking_enable: false }
config_skills: [{ name: refunds }]
config_files: [{ name: prices.csv }]
```

- **Model:** from a row of `difyctl get model --model-type llm`. `model_provider` is its `provider`, and `plugin_id` is the first two parts of that.
- **Tool:** `provider_id` and `tool_name` are the `provider` and `name` from `difyctl get tool`. Use `provider_type: plugin` for a plugin's tool (its provider has two `/`), and the row's own `provider_type` otherwise.
- **Knowledge base:** ids come from `difyctl get dataset`.
- **Skill:** a folder `skills/<name>/` with a `SKILL.md` whose frontmatter has `name` and `description`, plus `{ name: <name> }` in `config_skills`. You need both; to remove it, take it out of both and out of the prompt.
- **File:** the file in `files/`, plus `{ name: <file name> }` in `config_files`. You need both; remove it the same way.
- Name a skill or file in the prompt as `[§skill:<name>§]` or `[§file:<name>§]`, so the Agent knows when to use it. The check of a standalone Agent warns when the name does not exist; on an Agent step, check it yourself.
- **Shared skills** in `workspace_skills/` are read only here. Change them as workspace skills. Choose which ones a standalone Agent uses with `difyctl set roster_agent skill --app-id <app_id>`; send every `skill_ids` it should keep, from `difyctl get roster_agent skill`. To take them away from an Agent step, write `workspace_skills: []` and delete their folders.
- A command-line tool can need a person's approval in Dify. Changing its command takes the approval away.

## Testing

`difyctl test roster_agent --app-id <app_id> --query "<message>" --json` runs the draft of a standalone Agent. It replaces the human's own preview chat in Dify; to continue a test, pass the answer's `conversation_id`.

`agent_preview_unavailable` means this Dify edition can't test a standalone Agent's draft. Then check and import every slice, and tick it without a run. The first real test is after publishing: tell the human before you ask for the yes to publish, then run every case on the live Agent.

An Agent's answer has no `run_id`. Record its `message_id`.
