# An Agent's settings

## Contents

- [Where they are](#where-they-are)
- [Settings under soul](#settings-under-soul)
- [Own or shared skill](#own-or-shared-skill): look in the workspace before you write one.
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
- **Own skill:** a folder `skills/<name>/` with a `SKILL.md` whose frontmatter has `name` and `description`, plus `{ name: <name> }` in `config_skills`. You need both; to remove it, take it out of both and out of the prompt.
- **File:** the file in `files/`, plus `{ name: <file name> }` in `config_files`. You need both; remove it the same way.
- Name a skill or file in the prompt as `[§skill:<name>§]` or `[§file:<name>§]`, so the Agent knows when to use it. The check of a standalone Agent warns when the name does not exist; on an Agent step, its node test lists what it found under `mentioned_skill_names` and `mentioned_file_names`. When you add one, also change any prompt rule that forbids using it, such as "answer only from the file".
- A command-line tool can need a person's approval in Dify. Changing its command takes the approval away.

## Own or shared skill

The workspace keeps shared skills that any Agent can use. Dify calls this the Skill Hub.

1. Look there first: `difyctl get skill --keyword <word> --json`. Show the human what fits.
2. Something fits: use it, and don't copy it into `skills/`. Its `latest_published_version_id` must not be null, or the Agent runs without it and nothing says so.
3. Nothing fits: write an own skill. When other Agents need it too, offer to [create a workspace skill](../workspace-skills.md) instead.

- **Standalone Agent:** add it as [`agent/standalone.md`](agent/standalone.md#shared-skills) says, not in the folder.
- **Agent step:** its own Agent can't be given a shared skill from here. Use a standalone Agent that has it, or ask the human to add it in Dify.
- An Agent always runs the latest published version of a shared skill. Publishing a change reaches every Agent that uses it at once: tell the human first.
- `workspace_skills/` in the folder only shows them. An own skill can't have the name of a shared one.
