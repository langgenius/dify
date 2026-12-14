# Agent V2 Backend KnowledgeFS

## Purpose

Define how an Agent investigates configured KnowledgeFS spaces within a run through the sandbox CLI and [Agent Stub](../agent-v2-agent-stub/spec.md). This is separate from standard dataset retrieval. It does not define space administration, ingestion, or background quality classification.

## Requirements

### Requirement: Check KnowledgeFS Readiness Before Model Invocation

A run with KnowledgeFS enabled SHALL use an investigation session scoped to that run. Before invoking the model it SHALL verify that the sandbox CLI supports the required KnowledgeFS protocol and can list the authorized spaces through the gateway. A failed readiness check SHALL fail the run rather than silently switching to standard retrieval.

#### Scenario: Resume in a sandbox with an outdated CLI

- **WHEN** a KnowledgeFS run starts in a reused sandbox whose CLI does not support the required protocol
- **THEN** the run fails before the model is invoked and does not fall back to standard retrieval

### Requirement: Restrict Commands to Authorized Read-Only Operations

The backend SHALL accept only supported read-only KnowledgeFS commands for the active run's signed execution context. Dify SHALL check the selected configuration's space bindings and authorize access before retrieval. The sandbox caller SHALL NOT supply an alternative identity, upstream destination, or grants.

#### Scenario: A space binding changes after the run starts

- **GIVEN** the authorized configuration's KnowledgeFS bindings no longer match those held by the active session
- **WHEN** the sandbox requests a KnowledgeFS command
- **THEN** the command is rejected rather than executing with the stale bindings

### Requirement: Bound and Invalidate Command Execution

The backend SHALL enforce per-run command, concurrency, aggregate time, output and image budgets, as well as a per-command deadline. It SHALL reject replay of a previously admitted command identifier in the same session. A closed session SHALL reject new commands and SHALL NOT deliver late evidence from an in-flight command.

#### Scenario: A command finishes as its owning run ends

- **GIVEN** a retrieval command is still in flight
- **WHEN** the owning run closes its KnowledgeFS session before delivery
- **THEN** the command does not deliver evidence into the closed session

### Requirement: Scope Evidence Receipts to the Investigation

The backend SHALL issue evidence receipts from authorized command results and resolve receipt-based requests only against the current investigation. Restoring conversation history SHALL preserve earlier answers as history without reinstating prior KnowledgeFS tool evidence or model attachments as current evidence.

#### Scenario: Reuse an evidence receipt from a previous turn

- **GIVEN** a prior turn returned a receipt and the next turn restores that conversation's history
- **WHEN** the new investigation attempts to open evidence with the old receipt
- **THEN** it rejects that receipt; the caller must obtain evidence in the current investigation

### Requirement: Deliver Image Evidence Through the Runtime

A KnowledgeFS image read SHALL verify the selected item against authorized evidence and apply image bounds before delivery. An eligible vision model SHALL receive the image through the runtime's trusted result path. Shell text alone SHALL NOT be treated as authenticated evidence or attached as a KnowledgeFS image.

#### Scenario: Print imitation evidence from the shell

- **WHEN** a shell command prints text that imitates a KnowledgeFS image result but the runtime has no corresponding trusted delivery
- **THEN** the shell output does not attach an image to the model request

### Requirement: Report Investigation Attempts Separately From the Run Outcome

For a successful or failed run with recorded KnowledgeFS attempts, the backend SHALL attempt to submit the investigation report after publishing the winning terminal outcome. Report submission SHALL retain the same investigation identity on retry and SHALL NOT change the terminal outcome if reporting fails.

#### Scenario: The report submission fails after a successful answer

- **WHEN** the backend cannot submit the investigation report after publishing run success
- **THEN** the answer and successful terminal outcome remain authoritative

## Verification References

- [KnowledgeFS runtime and Stub tests](../../../dify-agent/tests/local/dify_agent/agent_stub/server/test_knowledge.py) cover session scope, budgets, cancellation, evidence and reporting.
- [Gateway authorization tests](../../../api/tests/unit_tests/services/agent/test_knowledge_gateway.py) exercise authorization at the Dify boundary.
