## MODIFIED Requirements

### Requirement: Agent V2 Node Identity and Availability

The Agent V2 node SHALL use the `dify_agent` node-kind discriminator and version `2`. In both Workflow and Chatflow, the editor SHALL offer New Agent when the global New Agent setting is enabled and Classic Agent when it is disabled.

#### Scenario: Validate an Agent V2 payload

- **WHEN** the Agent V2 node schema receives a payload with `agent_node_kind: dify_agent` but a version other than `2`
- **THEN** validation rejects the payload

#### Scenario: Agent V2 is enabled without Chatflow opt-in

- **WHEN** the global New Agent setting is enabled and the former Chatflow-specific setting is absent or disabled
- **THEN** users can add a New Agent node from the node selector in both Workflow and Chatflow

#### Scenario: New Agent is disabled

- **WHEN** the global New Agent setting is disabled
- **THEN** the node selector offers Classic Agent in both Workflow and Chatflow
