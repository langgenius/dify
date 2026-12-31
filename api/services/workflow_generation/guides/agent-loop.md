# Agent Loop (Pure-Workflow Autonomous Agent)

Use `agent-loop` to build autonomous multi-step AI agents natively in Workflow or Chatflow, with
prefix-cache-optimized context management, workspace tools, an isolated Linux sandbox
(`sandbox_exec`, `sandbox_read_file`, `sandbox_write_file`), and Managed Skills.

## Creating an Agent Loop

1. Create the container first with `kind="node"`, `node_type="agent-loop"`:
   - `config.system_prompt`: static system instructions (kept immutable for KV prefix caching).
   - `config.max_steps`: bounded step limit (default `15`).
   - `config.sandbox`: `{"enabled": true, "mode": "persistent"}` in Chatflow or `{"enabled": true, "mode": "ephemeral"}` in Workflow.
   - `config.persist_in_conversation`: `true` in Chatflow to preserve multi-turn context & prefix cache.
   - `config.tools`: list of tool bindings (`id`, `name`, `description`, `provider_type`, `provider_id`, `tool_name`, `llm_parameters`, `bound_parameters`).
   - `config.skills`: list of workspace Managed Skill references (`skill_id`, `name`, `display_name`, `description`) initialized into `.skills/<name>/` on start.
   Creating `agent-loop` automatically creates its entry `alias.start`.

2. Build the ReAct body inside the container (`parent=<agent_loop_alias>`):
   - **Agent LLM**: `kind="node"`, `node_type="llm"`, `parent=<agent_loop_alias>`, `config={"use_loop_context": true, "use_loop_tools": true, "prompt_template": [{"role": "user", "text": "{{#sys.query#}}"}]}` (or `"{{#start.input#}}"` in Workflow).
     On step 0 of each turn, the LLM appends its rendered user message into the enclosing Agent Loop context; on subsequent tool-calling steps it continues directly from the context ledger. It outputs `text`, `has_tool_calls`, `tool_calls`, `tool_calls_summary`, and `finish_reason`.
   - **Branch (`if-else`)**: checks `[<llm>, "has_tool_calls"]` `is` `true`:
     - `has_tools` branch -> **`intent-executor`** (`kind="node"`, `node_type="intent-executor"`, `parent=<agent_loop_alias>`, `config={"tool_calls_selector": ["<llm>", "tool_calls"], "use_enclosing_toolset": true, "execution_mode": "execute", "error_policy": "return_to_model", "auto_append_context": true}`).
     - `false` branch -> in Chatflow, link to an `answer` node (`answer="{{#<llm>.text#}}"`) then `agent-loop-end`; in Workflow, link directly to `agent-loop-end`.
   - **Exit (`agent-loop-end`)**: `kind="node"`, `node_type="agent-loop-end"`, `parent=<agent_loop_alias>` (valid only inside `agent-loop`).

3. Connect `<agent_loop_alias>.start` -> `<llm>` -> `<if_else>` -> (`<intent_exec>` / `<agent_loop_end>`).

4. Outside the container, connect upstream nodes to `<agent_loop_alias>` and consume its outputs:
   - `[<agent_loop_alias>, "text"]` (final assistant response)
   - `[<agent_loop_alias>, "messages"]` (full trajectory array)

## Orchestrating HITL Inside Agent Loop

If the author asks for human approval before tool execution, insert a `human-input-v2` node inside
the `agent-loop` between the `if-else` tool branch and `intent-executor`:
- Display proposed tool calls via `{{#<llm>.tool_calls_summary#}}` in `form_content`.
- Wire the `approve` action handle -> `intent-executor` (`execution_mode="execute"`).
- Wire the `reject` action handle -> a second `intent-executor` (`execution_mode="reject_all"`) so
  the model receives clean rejection tool results and adapts.
