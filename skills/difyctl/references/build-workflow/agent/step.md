# An Agent as a step

## Contents

- [Its own Agent](#its-own-agent)
- [Outputs you name](#outputs-you-name)
- [A standalone Agent in a step](#a-standalone-agent-in-a-step)

Ask the human whether to share a standalone Agent or give the step its own, when the plan doesn't say.

## Its own Agent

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
- `agent_task` says what to do in this run. Its [outputs](#outputs-you-name), routes and `continue_agent_session` are on the step too, not in `agent_job`. `soul.prompt.system_prompt` says who the Agent is.
- In a run the Agent sees `{{#…#}}` as written, with the values listed beside the task. That is not a broken reference.
- Later steps read its reply as `{{#writer.text#}}`.
- It can't be given a [shared skill](../agent.md#shared-skills) from here. When it needs one, ask the human: use a standalone Agent that has it, or add it in Dify. To take shared skills away, write `workspace_skills: []` and delete their folders.

## Outputs you name

When later steps need more than a reply, name the outputs on the step:

```yaml
agent_declared_outputs:
  - { name: ok, type: boolean, description: Whether every claim is right, required: true }
  - {
      name: claims,
      type: array,
      array_item: { type: string },
      description: The claims,
      required: true,
    }
```

`type` is `string`, `number`, `boolean`, `object`, `array` or `file`. `text`, `switch` and `_session` are taken. Then read `[writer, claims]`, not `text`.

## A standalone Agent in a step

Other apps can use the same Agent. The step then needs no entry in `agent_packages`:

```yaml
agent_binding:
  binding_type: roster_agent
  agent: { app_id: <app_id>, name: Travel desk }
```

- Take `app_id` from `difyctl get roster_agent --name <name> --json`, or from the answer that created the Agent. Never guess one. `app_id` decides; `name` is only there to read.
- The step runs the Agent's published version; `agent_config_snapshot_id` in `difyctl get run node` says which one ran. If it was never published, the check says `agent_unusable`: ask the human before you publish it. When you build both, take the Agent through all four phases first, in its own working folder.
- A link that shows an `agent_id` instead is to an Agent that is not shared with you. Leave it as it is.
- Change that Agent in its own folder, never here. A change goes live, once published, in every app that uses it, before those apps are tested with it: tell the human, and run their cases right after.
- If you don't know yet which Agent to use, write only `name`. The step is then saved without an Agent and can't run, and the check says `agent_not_chosen`. Ask the human which one they want.
