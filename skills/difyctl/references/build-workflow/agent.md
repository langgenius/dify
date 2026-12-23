# An Agent's settings

## Contents

- [Where they are](#where-they-are)
- [Settings under soul](#settings-under-soul)
- [`agent/step.md`](agent/step.md): an Agent as a step of a Workflow or Chatflow.
- [`agent/standalone.md`](agent/standalone.md): test, hand over and restore a standalone Agent.

## Where they are

- **Standalone Agent:** `app.yaml` holds one Agent under `agent_packages`. Its name, icon and description are under `app`.
- **Agent step:** the step names its Agent, whose settings are under `agent_packages`.

## Settings under soul

Write only the ones you need under `soul`. An export shows many more, such as `human`, `sandbox`, `memory` and `misc_legacy`: leave them as they are. A new standalone Agent already has a model.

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
- Name a skill or file in the prompt as `[§skill:<name>§]` or `[§file:<name>§]`, so the Agent knows when to use it. The check of a standalone Agent warns when the name does not exist; on an Agent step, its node test lists what it found under `mentioned_skill_names` and `mentioned_file_names`. When you add one, also change any prompt rule that forbids using it, such as "answer only from the file".
- **Shared skills** in `workspace_skills/` are read only here. Change them as workspace skills.
- A command-line tool can need a person's approval in Dify. Changing its command takes the approval away.
