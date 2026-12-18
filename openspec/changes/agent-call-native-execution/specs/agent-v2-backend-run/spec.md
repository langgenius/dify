## ADDED Requirements

### Requirement: Execute Native Calls with the Applicable Published Version

A new Native Call SHALL run using its target's current published configuration at dispatch, with actor authorization, Card and material constraints checked for that same version. The Call's authorized continuation SHALL use its original published version and retain the previous Call's result and messages. An unavailable or unauthorized version SHALL produce a reason without substituting a release.

#### Scenario: A target is republished after a Call enters the queue

- **GIVEN** a fresh Native Call has passed admission while version 7 is published
- **WHEN** version 8 is published before the Call is dispatched
- **THEN** dispatch evaluates version 8 and uses version 8 if it remains authorized

#### Scenario: A previous child context is continued after publication changes

- **GIVEN** one child context ran version 7 and a separate fresh context subsequently ran version 8
- **WHEN** the Parent continues the original context within its allowed ownership
- **THEN** the new Call uses version 7 and only the original child history
- **AND** concurrent continuation of that context has one active owner

### Requirement: Isolate the Native Child Context and Preserve Root Ownership

The Native child SHALL receive the selected task and uploads for which it has current access. It SHALL use its own authorized model, tools, knowledge and credentials. It SHALL maintain an independent history. Further delegation by the child SHALL inherit the original execution identity and root deadline while using the child's own configured targets.

#### Scenario: The Parent has private conversation history and unrelated inputs

- **WHEN** the Parent selects a task and calls a published Dify Agent
- **THEN** the child can read its selected inputs and its own applicable history
- **AND** the Parent's private history and other inputs are absent

### Requirement: Deliver Supplements and Actual Native Outcomes

An active Native child SHALL receive authorized supplemental input for its own Call. Asking for input SHALL allow the matching Parent wait to respond before a terminal. The original input and previous messages SHALL be retained. A terminal SHALL reflect the actual native run, and an uncertain submission SHALL preserve its fence.

#### Scenario: An active Native child requests clarification

- **WHEN** the Parent supplies additional input while the child is still active
- **THEN** the child receives the additional input for that Call
- **AND** the original input remains unchanged
