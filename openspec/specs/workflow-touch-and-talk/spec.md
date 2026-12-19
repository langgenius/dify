# Workflow Touch and Talk

## Purpose

Let Workflow and Chatflow authors request small edits at a chosen canvas location.

## Requirements

### Requirement: Anchored editing

An author SHALL be able to hold on an empty canvas location in voice mode and release to start generation automatically, or click to type an instruction. Generation SHALL use the workspace model, a limited canvas snapshot and read-only tool discovery. The editor SHALL apply valid incoming edits directly to the editable canvas without a summary or confirmation.

#### Scenario: Stream edits before completion

- **WHEN** the first operation arrives while more operations are still being generated
- **THEN** a valid edit immediately enters the real draft, collaboration and undo flows
- **AND** the agent emits one operation per tool call; operations requiring a later dependency are applied together once valid
- **AND** finishing never reapplies earlier operations; stopping or disconnecting preserves applied edits and discards pending operations
- **AND** automatic placement avoids overlapping nearby nodes without rearranging unrelated canvas content

#### Scenario: Follow new nodes and connections

- **WHEN** the agent adds a node or connects two nodes
- **THEN** the viewport follows the new node or the midpoint of the new connection in the visible canvas, keeping the author's zoom level
- **AND** a successful edit leaves the last addition in view; cancellation, clarification or failure restores the starting viewport

#### Scenario: Add a fragment

- **WHEN** the author requests a search followed by an LLM with named structured fields
- **THEN** the first new node appears at the original canvas point, the search output feeds the linked LLM, and the requested fields are configured

#### Scenario: Open voice input in either editor

- **WHEN** an author opens an editable Workflow or Chatflow canvas in pointer mode
- **THEN** the microphone in the left toolbar opens the same location picker

#### Scenario: Hide the entry without speech recognition

- **WHEN** the workspace has no default speech-to-text model or its availability is still unknown
- **THEN** neither editor displays the Touch and Talk entry

#### Scenario: Follow speech and processing at the touch point

- **WHEN** the author enters voice mode, holds on the canvas and releases after speaking
- **THEN** a microphone cursor gives way to a live spectrum that contracts to a circular loading indicator with a dotted ripple until processing finishes
- **AND** the indicator stays at the touch point while edits and layout changes stream in; hovering or focusing the circle reveals its cancel action, which stops further edits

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

#### Scenario: Choose a workspace model

- **WHEN** an author asks which chat models are available or requests a particular model for an LLM, classifier or parameter extractor
- **THEN** the agent consults active, non-deprecated workspace models and uses the exact provider and model name, without disclosing credentials
- **AND** an unavailable choice requires clarification instead of silently substituting an unrelated model
- **AND** without a model selection, new nodes use the workspace default and existing nodes retain their model when other settings change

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

#### Scenario: Ask the agent to repair a failed edit

- **WHEN** the editor cannot apply a generated edit
- **THEN** the author sees the failure at the touch point and can stop or send the diagnostic to the agent
- **AND** stopping sends nothing; each repair requires an explicit choice and uses the same instruction, clarification context, touch point and a fresh canvas snapshot
- **AND** the agent receives a bounded diagnostic identifying the failed check and relevant operation when known, without a raw stack trace or the rejected configuration
- **AND** previously applied edits remain in the fresh snapshot and the agent corrects the outstanding work without repeating them

#### Scenario: Reject invalid edits

- **WHEN** an operation refers to an unknown node or unavailable tool, or would introduce a cycle
- **THEN** the invalid operation and any pending dependent changes are not applied

### Requirement: Independent tasks

Each canvas interaction SHALL start a fresh task. A clarification belongs to the same interaction and uses its original touch point and a fresh canvas snapshot. Each generation MAY use temporary files. Task files and conversation history MUST NOT be accessible to another interaction.

#### Scenario: Clarify by voice or text

- **WHEN** the model needs more information to perform an edit
- **THEN** the author sees the submitted request and the model's explanation and can reply by voice or text in an empty composer without editing prior messages
- **AND** the composer expands from the original touch point, staying inside the canvas near its edges, and contracts back to the processing indicator there when the author sends text or stops recording
- **AND** the model receives the original intent and subsequent clarifications with the current draft
- **AND** cancelling discards the conversation and pending changes

### Requirement: Cacheable clarification prompt

The model input SHALL preserve a stable prefix across clarification turns to allow provider-side KV cache reuse. No cache hit is required for correctness.

#### Scenario: Append a clarification without rewriting the prefix

- **WHEN** the author answers another question with unchanged context within the history limit
- **THEN** the ordered tools and all earlier input messages remain identical, followed by the new assistant question and user reply
- **AND** a different interaction starts without those messages

The prompt is structured in this order:

1. The same ordered tool declarations and schemas, and a system message with the editing rules, Workflow or Chatflow mode and tool instructions. No turn count, timestamps, task identifiers or user text enter this prefix.
2. One user message with deterministic JSON: workspace default chat model, current canvas context and original instruction. Small snapshots are inline; larger ones use the focused ID when present and the five nearest summaries. The current snapshot and model catalog are available on demand.
3. Alternating assistant clarification and user reply messages, oldest first, ending with the latest reply. Each message has one JSON field, `clarification` or `instruction`. The latest reply takes precedence over earlier instructions. A user-requested repair appends the editor diagnostic after the last instruction, as data about a rejected attempt.

Only the original exchange and five most recent additional exchanges are retained for follow-up requests. A changed canvas refreshes its context; changing mode, tools or retained history can shorten the reusable prefix. Tool calls and results are appended within a generation only. No prior scratch files, generated operations, provider state or audio are replayed across generations.

#### Scenario: Repeat dictation on a changed canvas

- **WHEN** an author dictates again after editing the canvas
- **THEN** the agent sees the updated canvas and cannot read the previous task's notes or messages
