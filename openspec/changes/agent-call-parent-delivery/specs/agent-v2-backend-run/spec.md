## ADDED Requirements

### Requirement: Scope Parent Delegation to the Running Agent

Both Agent App and Workflow Agent execution SHALL offer delegation controls scoped to the actual Parent and its authorized Calls. Configured targets SHALL be identified by their stable identities and safe current Card metadata. A saved Agent mention SHALL target the configured identity. An unknown or unauthorized caller, target, or Call SHALL create no delegation side effects.

#### Scenario: A sibling acquires the identifier of an active Call

- **WHEN** it queries, waits on, supplements or stops the Call
- **THEN** the operation provides no history, registers no wait, appends no message and requests no stop

### Requirement: Deliver Actionable Requests to a Matching Wait

A Parent waiting on an active Call SHALL be able to receive its structured request for more input and available artifacts before that Call finishes. Events from other Calls and ordinary progress SHALL leave the wait pending. The Parent SHALL append supplemental input to the original Call without replacing the initial input or creating another Call. A wait timeout SHALL leave the Call active.

#### Scenario: A terminal wins against a pending actionable request

- **WHEN** a Call finishes while its actionable request remains undisclosed
- **THEN** a matching wait observes the terminal and the older request stays in history

#### Scenario: A Parent ends before pending input is requested

- **WHEN** its actionable child message has arrived and the Parent ends before delivery
- **THEN** late child events remain in history
- **AND** the ended Parent is not resumed and its output is preserved

### Requirement: Deliver a Terminal Once Per Parent Model Context

The platform SHALL share delivery state between explicit wait and the next natural model request. The Parent SHALL receive an undisclosed result at most once through those two paths. Recording a terminal, offering it, and confirming a persisted successful model checkpoint SHALL remain distinct.

#### Scenario: A model request fails after a terminal was offered

- **WHEN** a model request that included an offered terminal fails
- **THEN** the terminal remains queryable
- **AND** the failed request does not confirm consumption

### Requirement: Distinguish Output Format Failures

A successful child response SHALL satisfy any result format declared on the Call. Invalid output SHALL have a structured format failure while retaining the returned output and prior interactions. A format check SHALL leave business decisions to the Parent.

#### Scenario: A child returns prose for an object output

- **WHEN** an object output is required and the child returns prose
- **THEN** the Parent receives a format failure and the original prose remains available
