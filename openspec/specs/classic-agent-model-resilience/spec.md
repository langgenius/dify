# Classic Agent Model Resilience

## Purpose

Let a classic ReAct or Function Calling Agent use another model when a provider fails,
while preserving its conversation and the results of completed tools.

## Requirements

### Requirement: Keep Operational Routing Separate From Application Publication

An Agent SHALL accept a nonempty, ordered list of distinct model profiles only
from authorized operators. The policy SHALL be disabled by default. Each profile SHALL retain its own
provider, model and validated model parameters. Policies and profiles SHALL be scoped
to the Agent's workspace. Policy updates SHALL NOT require republishing the Agent.
An application without an enabled policy SHALL retain its current model.

#### Scenario: Keep the published model by default

- **WHEN** an Agent has no enabled policy
- **THEN** it continues using its published model and existing credential behavior

#### Scenario: Update routing without republishing

- **WHEN** an authorized operator activates a valid new policy revision
- **THEN** subsequent model requests resolve the new revision without republishing applications
- **AND** a request already in progress retains its original policy revision

#### Scenario: Reject an invalid policy update

- **WHEN** a proposed policy is empty, repeats a profile or references a profile outside the workspace
- **THEN** activation fails and the previously active policy stays in effect

#### Scenario: Use profile-specific parameters

- **WHEN** recovery selects a different profile
- **THEN** the replacement request uses that profile's validated parameters
- **AND** incompatible parameters from the preceding model are not carried across

### Requirement: Exhaust Eligible Credentials Before Switching Models

Each profile SHALL use the existing model credential owner and eligible credential
pool. The Agent policy SHALL NOT contain raw API keys. Credential
eligibility and cooldown SHALL continue to be enforced by that owner. Only exhaustion
of eligible credentials for a model request permits moving to the next configured
profile for a recoverable operational failure.

#### Scenario: A model still has a working credential

- **WHEN** the selected model's first credential fails and another eligible credential succeeds
- **THEN** the model remains selected and the request succeeds

### Requirement: Bound and Classify Profile Failover

Each request SHALL consider each profile at most once in configured order. Only
provider quota exhaustion, rate limiting, provider credential rejection, connection
failure and provider unavailability SHALL permit automatic failover. Invalid requests,
context overflow, permission denial, moderation refusal, cancellation and unclassified
failures SHALL stop the request.

#### Scenario: Classify a failed request

- **GIVEN** all eligible credentials for the primary model have been rate limited
- **WHEN** no response chunk has been delivered
- **THEN** the next compatible profile is tried for this request

#### Scenario: Stop on a permission or policy denial

- **WHEN** the caller lacks access or moderation rejects the request
- **THEN** the Agent does not send the request to another model

#### Scenario: Exhaust the profile sequence

- **WHEN** the last configured profile fails
- **THEN** execution stops with the failure rather than attempting the primary profile again

### Requirement: Preserve Response and Tool Execution Boundaries

Recovery SHALL replace only the failed model request. It SHALL NOT replay completed
tools, restart the Agent or discard its authorized conversation.
After the first response chunk, including a partial tool call, failure SHALL propagate
without switching profiles. A replacement model SHALL be validated against the actual
tool, modality and context requirements before use.

#### Scenario: Stop failover after response delivery

- **WHEN** a model request has already begun delivering a response and then fails
- **THEN** no replacement profile is selected

#### Scenario: Preserve completed tool effects

- **GIVEN** a tool created ticket 64193 and the next model request exhausted its credentials
- **WHEN** an eligible fallback completes the response
- **THEN** it uses ticket 64193 in the same conversation and the tool has run once

#### Scenario: Reject an incompatible fallback

- **WHEN** a fallback cannot support the required tool protocol, modalities or context
- **THEN** it receives no request and the next eligible profile is considered
- **AND** the request fails with a safe reason if no compatible profile remains

### Requirement: Record Model Attempts Without Exposing Secrets

Logs SHALL correlate each attempted profile with its Agent message and any parent
workflow execution, policy revision, safe failure reason, duration and reported usage.
Raw keys and provider secret payloads SHALL NOT be recorded. Failover SHALL NOT
convert authorization or moderation denial into successful execution.

#### Scenario: Inspect a successful fallback

- **WHEN** a secondary profile succeeds after the primary fails
- **THEN** logs identify both attempts and the selected profile without exposing credentials
