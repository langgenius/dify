# Workflow Agent V2 node

This file scopes the Workflow Agent V2 node: `agent_node_kind: 'dify_agent'`, `version: '2'`, and `BlockEnum.AgentV2`.

Agent state ownership and editor composition rules live in [Agent V2 frontend].

## Node boundary

- Keep Agent V2 separate from legacy workflow Agent. The node consumes `agent_node_kind: 'dify_agent'` and `version: '2'` payloads and `BlockEnum.AgentV2` where the graph type is already migrated. Do not bridge Agent V2 to legacy `agent_strategy_*` behavior or data shapes.
- Configure overlays stay with the feature component that owns the interaction and compose Dify UI primitives.
- Workflow hosts pass resource identity and binding callbacks instead of assembling editor internals. Template preview composes the configuration surface.

[Agent V2 frontend]: ../../../../../features/agent-v2/AGENTS.md
