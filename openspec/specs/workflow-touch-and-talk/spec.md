# Workflow Touch and Talk

## Purpose

Let Workflow and Chatflow authors request small edits at a chosen canvas location.

## Requirements

### Requirement: Anchored editing

An author SHALL be able to hold on an empty canvas location in voice mode and release to start generation automatically, or click to type an instruction. Generation SHALL use the workspace model, a limited canvas snapshot and read-only tool discovery. The editor SHALL display incoming operations on the canvas and commit a valid completed sequence as one undoable edit without a summary or confirmation.

#### Scenario: Stream edits before completion

- **WHEN** the first operation arrives while more operations are still being generated
- **THEN** the canvas shows it immediately and cancellation or an incomplete stream leaves the draft unchanged

#### Scenario: Add a fragment

- **WHEN** the author requests a search followed by an LLM with named structured fields
- **THEN** the first new node appears at the original canvas point, the search output feeds the linked LLM, and the requested fields are configured

#### Scenario: Open voice input in either editor

- **WHEN** an author opens an editable Workflow or Chatflow canvas in pointer mode
- **THEN** the microphone in the left toolbar opens the same location picker

#### Scenario: Follow speech and processing at the touch point

- **WHEN** the author enters voice mode, holds on the canvas and releases after speaking
- **THEN** a microphone cursor gives way to a live spectrum that contracts to a circular loading indicator with a dotted ripple until processing finishes

#### Scenario: Bind the current chat message

- **WHEN** the author requests the current user message as input
- **THEN** Chatflow can bind the chat query without a synthetic source node, while Workflow rejects that reference

#### Scenario: Configure an explicit processing chain

- **WHEN** a Workflow author requests a user input, query refinement, search, ranking in Python and the top results as output
- **THEN** the editor can turn the start placeholder into a user input, bind each step, and expose the code result without running the code or changing unrelated nodes

#### Scenario: Install a missing integration

- **WHEN** a requested tool is missing and a matching marketplace integration is available
- **THEN** the editor builds the requested fragment using the marketplace declaration and independently offers one-click installation to authorized authors
- **AND** dismissing the offer leaves the fragment intact, installation never replays the request, and canvas undo never uninstalls a plugin

#### Scenario: Edit a large canvas locally

- **WHEN** a canvas exceeds 150 nodes or 500 links and an author requests a local change
- **THEN** the editor sends a bounded snapshot prioritizing the focus, nearby nodes, container context and direct dependencies
- **AND** every included link has both endpoints in the snapshot and editing preserves unrelated nodes and links outside it

#### Scenario: Resolve nearby references

- **WHEN** an author points near several nodes and refers to a nearby step
- **THEN** visible candidates are presented nearest first by Euclidean distance to the node bounds, including children at their canvas positions
- **AND** an explicit target takes precedence over proximity, which alone never requests deletion or exposes additional node settings

#### Scenario: Edit existing nodes

- **WHEN** the author requests a move or connection between identified top-level nodes
- **THEN** the editor preserves their identities and unrelated content and records the edit as one undoable action

#### Scenario: Edit a touched node in place

- **WHEN** an author touches a node and asks to change its settings
- **THEN** the editor resolves “this node” to the touched node even when titles repeat and retains its identity, position, connections and unspecified settings
- **AND** if another edit changes the target's settings during generation, the stale change is rejected

#### Scenario: Edit the full node catalog

- **WHEN** an author requests a node available in their editor or a change to its settings
- **THEN** the editor uses the same defaults and node availability as manual editing, preserves unspecified settings on existing nodes, and creates container entry points automatically

#### Scenario: Map results inside an iteration

- **WHEN** an author asks to map the top results to their content and combine them as Markdown
- **THEN** the editor binds the current item inside the iteration, collects the child output and feeds the collected array to the external formatter
- **AND** new children use the requested container-relative position or the touch point inside an existing container and the container expands to fit
- **AND** a child of another container cannot consume the current item

#### Scenario: Insert a guard on an existing path

- **WHEN** an author requests that malicious input fail before an existing processing chain
- **THEN** the direct connection is replaced with a decision whose rejected path terminates with an error and whose allowed path continues through the original chain with its bindings intact
- **AND** an unknown branch or missing original connection prevents the entire change

#### Scenario: Remove a branch and reconnect its surviving path

- **WHEN** an author asks to remove a decision and its rejection path and connect Start directly to the original consumer
- **THEN** the specified nodes and their incident links disappear together, the remaining path is reconnected and unrelated nodes are preserved
- **AND** disconnecting alone keeps both nodes, and a protected node, stale deletion or dangling variable reference prevents the entire edit

#### Scenario: Reject invalid edits

- **WHEN** an operation refers to an unknown node or unavailable tool, or would introduce a cycle
- **THEN** no part of the proposed edit is applied

### Requirement: Independent tasks

Each request SHALL start a fresh task with the current touch point, available node types, node and container summaries, positions, outputs and links. The agent MAY keep temporary files within that task. Task files and conversation history MUST NOT be accessible to another task, including after a failed or cancelled request.

#### Scenario: Repeat dictation on a changed canvas

- **WHEN** an author dictates again after editing the canvas
- **THEN** the agent sees the updated canvas and cannot read the previous task's notes or messages
