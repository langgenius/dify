# Workflow Point and Talk

## Purpose

Let Workflow and Chatflow authors request small edits at a chosen canvas location.

## Requirements

### Requirement: Deployment availability

Point and Talk SHALL be enabled by default across deployments and MAY be disabled by deployment configuration.

#### Scenario: Disable Point and Talk for a deployment

- **WHEN** Point and Talk is disabled in deployment configuration
- **THEN** workspace feature discovery reports Point and Talk as unavailable across editions
- **AND** Workflow and Chatflow editors hide the AI sparkles toolbar entry and mount no Point and Talk session
- **AND** Point and Talk dictation and fragment generation requests are rejected as unavailable without invoking speech recognition or language models

### Requirement: Anchored editing

An author SHALL be able to click a canvas location to type an instruction. With a default speech-to-text model, the author MAY also hold to speak and release to start generation automatically. Generation SHALL use the workspace model, a limited canvas snapshot and read-only tool discovery. The editor SHALL apply valid incoming edits directly to the editable canvas without a summary or confirmation.

#### Scenario: Stream edits before completion

- **WHEN** the first operation arrives while more operations are still being generated
- **THEN** a valid edit immediately enters the real draft, collaboration and undo flows
- **AND** one model response may stream several ordered operations; operations requiring a later dependency are applied together once valid
- **AND** a generation accepts up to 64 editing operations across individual calls and batches, independently of discovery calls
- **AND** only native editing tool calls can change the draft or finish an edit; assistant text cannot issue operations
- **AND** finishing never reapplies earlier operations; stopping or disconnecting preserves applied edits and discards pending operations
- **AND** automatic placement avoids overlapping nearby nodes without rearranging unrelated canvas content

#### Scenario: Complete a simple chain in one response

- **GIVEN** the workspace model supports low reasoning effort, the editing assistant defaults to low and lets the author select a supported effort for subsequent edits in this browser without changing the workspace default or generated node settings
- **WHEN** the model returns a complete ordered chain of nodes and links without needing discovery
- **THEN** the editor can show each complete, valid operation while the rest is arriving and finish without another model request
- **AND** partial operations are never applied, a changed or truncated response cannot replay accepted edits, and retries include only remaining work

#### Scenario: Follow new nodes and connections

- **WHEN** the agent adds a node or connects two nodes
- **THEN** the viewport follows the new node or the midpoint of the new connection in the visible canvas, keeping the author's zoom level
- **AND** a successful edit leaves the last addition in view; cancellation, clarification or failure restores the starting viewport

#### Scenario: Add a fragment

- **WHEN** the author requests a search followed by an LLM with named structured fields
- **THEN** the first new node appears at the original canvas point, the search output feeds the linked LLM, and the requested fields are configured

#### Scenario: Place a canvas note explaining design rationale

- **WHEN** the assistant creates a multi-step flow or the author asks to document the design on the canvas
- **THEN** the assistant can place a non-executable sticky note on the canvas explaining the design rationale without connecting edges to it or failing graph reachability checks
- **AND** notes cannot be placed inside loop or iteration containers or linked to executable nodes

#### Scenario: Open voice input in either editor

- **WHEN** an author selects the AI sparkles icon in the left toolbar of an editable Workflow or Chatflow with speech recognition configured
- **THEN** the location picker offers click to type and hold to speak
- **AND** clicking the canvas opens a chat input box with a press-and-hold voice control on its right side

#### Scenario: Type without speech recognition

- **WHEN** the workspace has no default speech-to-text model or its availability is still unknown
- **THEN** the AI sparkles entry remains available in both editors and a click on the canvas opens the text composer
- **AND** the picker and composer hide voice controls and offer only text input, including for clarifications, and holding never requests microphone access

#### Scenario: Follow speech and processing at the chosen point

- **WHEN** the author opens the picker with speech recognition configured, holds on the canvas and releases after speaking
- **THEN** a microphone cursor gives way to a live spectrum that contracts to a circular loading indicator with a dotted ripple until processing finishes
- **AND** the indicator stays at the chosen point while edits and layout changes stream in; its visible cancel action stops further edits

#### Scenario: Inspect generation activity

- **WHEN** an edit is being generated
- **THEN** a compact waveform at the chosen point reflects recent model output and falls quiet when output pauses
- **AND** an output token rate appears only when the model reports token counts; stream updates are never counted as tokens
- **AND** the author can inspect elapsed time and the last three authoring tool calls, including running state and completed durations, by hovering over or activating the activity indicator
- **AND** Escape dismisses the activity details without cancelling generation
- **AND** a compact window shows recent recognized step types from validated edit calls; unsupported steps, private reasoning, tool arguments and results are never displayed
- **AND** activity never applies edits and resets for each generation without interfering with cancellation

#### Scenario: Bind the current chat message

- **WHEN** the author requests the current user message as input
- **THEN** Chatflow can bind the chat query without a synthetic source node, while Workflow rejects that reference

#### Scenario: Configure an explicit processing chain

- **WHEN** a Workflow author requests a user input, query refinement, search, ranking in Python and the top results as output
- **THEN** the editor can turn the start placeholder into a user input, bind each step, and expose the code result without running the code or changing unrelated nodes

#### Scenario: Search with a structured planning result

- **WHEN** a search tool inside a loop consumes a declared field of an upstream LLM's structured output
- **THEN** the binding preserves the complete field path and resolves the producer to its canvas ID
- **AND** undeclared fields and producers outside the execution path are rejected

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
- **AND** no selection is required; a distant selection does not outweigh a closer compatible match, and a click can indicate space for creation
- **AND** an explicit target takes precedence over proximity, which alone never requests deletion or exposes additional node settings

#### Scenario: Consult workflow guides and inspect the snapshot

- **WHEN** an edit needs more detail than the nearby summaries
- **THEN** the assistant can read task-independent topic guides and shared DSL invariants on demand, inspect a node's connections and available bindings, locate consumers of an output and check the snapshot for structural issues
- **AND** authoring guidance ranks installed workspace tools and official or partner marketplace integrations ahead of generic HTTP or code steps and requires clarifying missing integrations, credentials or resources rather than silently substituting workarounds
- **AND** lookups reflect edits already applied to the generation's private draft, expose no additional literal settings, and cannot see concurrent edits by other authors

#### Scenario: Discover workspace knowledge bases for retrieval

- **WHEN** an author asks to retrieve from a workspace knowledge base
- **THEN** the assistant can search accessible workspace knowledge bases by name or description without reading document contents or credentials
- **AND** completion rejects a newly configured knowledge retrieval step that does not select at least one knowledge base

#### Scenario: Inspect redacted node configuration before editing

- **WHEN** an author asks to incrementally update an existing node's rules, prompt, schema or code
- **THEN** the assistant can inspect a bounded, secret-redacted view of that node's editable settings so existing unrelated entries are preserved
- **AND** platform-managed secrets, authorization headers, cookies and secret tool or trigger inputs remain excluded from the inspected configuration

#### Scenario: Validate unconnected branches and duplicate end outputs

- **WHEN** a generation creates or edits a branching step, a failure-branch strategy or multiple Workflow End steps
- **THEN** completion reports any unconnected branch handle (including else, classifier classes, human-input timeout and failure branches) and any duplicate End output variable name so the assistant can repair the draft in the same generation

#### Scenario: Inspect available variables and search distant nodes

- **WHEN** an author edits a complex or large canvas exceeding the local snapshot
- **THEN** the assistant can search nodes across the private draft by title, identifier or type and query which upstream, container-scoped, environment and conversation variables and types are legally readable at the target scope, without disclosing secret values

#### Scenario: Bind typed tool parameters with credential awareness

- **WHEN** an author adds a tool with non-string parameters or chooses among installed tools
- **THEN** tool discovery reports whether each installed tool requires workspace credentials and exposes non-secret parameter types
- **AND** the assistant can bind non-secret string, numeric, boolean, selection and variable-typed tool parameters while secret tool inputs remain blocked

#### Scenario: Keep platform-managed secrets outside model context

- **GIVEN** a workflow uses secret environment variables, HTTP authorization or plugin inputs marked as secret
- **WHEN** the author asks the assistant to inspect, edit, clarify or repair the workflow
- **THEN** the assistant receives no platform-managed secret values through prompts, task files, tool definitions, tool results or diagnostics
- **AND** the assistant may see variable references without resolving their secret values
- **AND** unrelated edits preserve the existing secret configuration

#### Scenario: Finish after discovery is exhausted

- **WHEN** the assistant exhausts bounded discovery or keeps repeating the same queries without editing
- **THEN** it retains the current draft and can still submit edits, correct completion errors or clarify the request
- **AND** further queries cannot run indefinitely or consume the remaining editing opportunities

#### Scenario: Edit and validate a private draft

- **WHEN** generation starts with the current editable graph
- **THEN** the service applies each tool call to a private copy, preserves an incomplete intermediate graph, and returns only changed nodes and connections to the canvas
- **AND** an invalid group leaves that copy unchanged and reports the failure to the assistant
- **AND** completion checks the resulting graph for new invalid connections, cycles, unreachable steps, invalid configurations and unavailable variables and allows corrections in the same generation
- **AND** the model only receives bounded summaries; the canvas retains ownership of layout, history, synchronization and conflict detection

#### Scenario: Apply dependent edits together

- **WHEN** the assistant groups related changes such as rewiring a path, replacing a consumer's variable or placing an isolated root step into a container
- **THEN** the editor stages the entire group before applying it once; an invalid member leaves the group unapplied
- **AND** replacing a reference requires an existing binding and an available upstream output, preserves unrelated settings and affects only the named consumer
- **AND** the editor retains its existing graph checks and author-controlled repair flow

#### Scenario: Choose a workspace model

- **WHEN** an author asks which chat models are available or requests a particular model for an LLM, classifier or parameter extractor
- **THEN** the agent consults active, non-deprecated workspace models and uses the exact provider and model name, without disclosing credentials
- **AND** an unavailable choice requires clarification instead of silently substituting an unrelated model
- **AND** without a model selection, new nodes use the workspace default and existing nodes retain their model when other settings change

#### Scenario: Edit existing nodes

- **WHEN** the author requests a move or connection between identified top-level nodes
- **THEN** the editor preserves their identities and unrelated content and records the edit as one undoable action

#### Scenario: Edit a targeted node in place

- **WHEN** an author points at a node and asks to change its settings
- **THEN** the editor resolves “this node” to the targeted node even when titles repeat and retains its identity, position, connections and unspecified settings
- **AND** if another edit changes the target's settings during generation, the stale change is rejected

#### Scenario: Edit the full node catalog

- **WHEN** an author requests a node available in their editor or a change to its settings
- **THEN** the editor uses the same defaults and node availability as manual editing, preserves unspecified settings on existing nodes, and creates container entry points automatically

#### Scenario: Map results inside an iteration

- **WHEN** an author asks to map the top results to their content and combine them as Markdown
- **THEN** the editor binds the current item inside the iteration, collects the child output and feeds the collected array to the external formatter
- **AND** new children use the requested container-relative position or the chosen point inside an existing container and the container expands to fit
- **AND** a child of another container cannot consume the current item

#### Scenario: Repair a container entry link

- **WHEN** an iteration or loop entry is linked to an isolated step just generated without a parent
- **THEN** the editor can place that step inside the container and validate the link together, preserving its identity and settings
- **AND** a container's `start` handle resolves to its verified automatic entry node, without changing the meaning of branch handles on other nodes
- **AND** a previously existing top-level step requires explicit placement inside the container as part of the link repair
- **AND** a rejected link identifies both scopes and leaves the draft unchanged; connected steps, protected nodes, steps referenced outside the container and steps in other containers cannot be silently moved

#### Scenario: Update loop state and evaluate exit conditions

- **WHEN** an assignment inside a loop updates a declared loop variable
- **THEN** completion checks the writable destination separately from the input and permits exit conditions to read loop state and child outputs
- **AND** initial values may depend on previously initialized variables, but cannot use later declarations or body outputs
- **AND** missing variables, invalid destinations and unavailable input sources remain errors

#### Scenario: Add loop, conversation and environment variables

- **WHEN** the author asks to add a loop variable, a conversation variable in Chatflow or a non-secret environment variable
- **THEN** the assistant can declare the variable with its name, type and initial value without overwriting existing variables in that scope, and bind downstream nodes or assignments to it in the same edit
- **AND** secret and LLM environment variables cannot be created; existing secret values remain outside model context and unchanged
- **AND** conversation variables are rejected in Workflow mode, duplicate variable names in the same scope are rejected, and loop variables require an existing or newly created loop container
- **AND** added conversation and environment variables are applied to the editor state and persisted alongside the workflow without losing unrelated variables

#### Scenario: Repair a branch inside a loop

- **WHEN** a child branch targets an isolated root step with the loop explicitly selected as its parent
- **THEN** the editor preserves the branch handle and validates placement together with its links
- **AND** if a downstream prompt uses the tool's text, repair can explicitly route it through the unique existing loop assignment that collects that text, together with the tool-to-assignment link
- **AND** when an occupied loop entry leads to a single unused decision branch and one matching assignment, the author can preview and confirm that route locally without another model request; a changed draft requires revalidation
- **AND** an ambiguous collection, unsupported reference or invalid connection leaves the affected nodes and links unchanged

#### Scenario: Insert a guard on an existing path

- **WHEN** an author requests that malicious input fail before an existing processing chain
- **THEN** the direct connection is replaced with a decision whose rejected path terminates with an error and whose allowed path continues through the original chain with its bindings intact
- **AND** an unknown branch or missing original connection prevents the entire change

#### Scenario: Remove a branch and reconnect its surviving path

- **WHEN** an author asks to remove a decision and its rejection path and connect Start directly to the original consumer
- **THEN** the specified nodes and their incident links disappear together, the remaining path is reconnected and unrelated nodes are preserved
- **AND** disconnecting alone keeps both nodes, and a protected node, stale deletion or dangling variable reference prevents the entire edit
- **AND** deleting a container removes its automatic entry and children once, even if listed separately across frames; the entry cannot be deleted independently

#### Scenario: Ask the agent to repair a failed edit

- **WHEN** the editor cannot apply a generated edit
- **THEN** the author sees the failure at the chosen point and can stop or send the diagnostic to the agent
- **AND** stopping sends nothing; each repair requires an explicit choice and uses the same instruction, clarification context, chosen point and a fresh canvas snapshot
- **AND** the agent receives a bounded diagnostic identifying the failed check and relevant operation when known, without a raw stack trace or the rejected configuration
- **AND** previously applied edits remain in the fresh snapshot and the agent corrects the outstanding work without repeating them

#### Scenario: Confirm a replacement for a deleted reply source

- **WHEN** deleting a single step would leave an Answer referencing its output and the linear path has one unambiguous upstream output
- **THEN** the author can preview the deletion, replacement output and resulting connection before confirming them together
- **AND** no output is substituted silently; ambiguous sources or a changed draft leave the deletion unapplied

#### Scenario: Check references at completion

- **WHEN** editing temporarily leaves a consumer bound to a deleted output
- **THEN** the service streams the edits across model turns without requiring a complete graph or issuing repair feedback
- **AND** only when the assistant requests completion does the service check the accumulated edits against known references and report remaining issues instead of finishing
- **AND** the assistant can append missing edits or ask which value to use without replaying the deletion
- **AND** repeated failures are bounded, and the editor still validates the current draft before committing

#### Scenario: Resolve a missing link alias at completion

- **WHEN** a link uses an alias before its node is defined
- **THEN** the editor can defer it and the assistant may define the missing node in a later frame
- **AND** at completion an unresolved endpoint is reported to the assistant, which can explicitly bind the alias to an existing node, supply the requested creation or clarify the target without replaying the link
- **AND** no binding may override an existing node ID or alias

#### Scenario: Bind variables inside a prompt

- **WHEN** an LLM prompt includes a declared input placeholder or an inline node output selector
- **THEN** the editor preserves its position, resolves aliases using the same scope and upstream checks as explicit bindings and avoids appending the same input again
- **AND** unknown, inaccessible or malformed selectors are rejected

#### Scenario: Reject invalid edits

- **WHEN** an operation refers to an unknown node or unavailable tool, or would introduce a cycle
- **THEN** the invalid operation and any pending dependent changes are not applied

### Requirement: Independent tasks

Each canvas interaction SHALL start a fresh task. A clarification belongs to the same interaction and uses its original chosen point and a fresh canvas snapshot. Each generation MAY use temporary files. Task files and conversation history MUST NOT be accessible to another interaction.

#### Scenario: Clarify by voice or text

- **WHEN** the model needs more information to perform an edit
- **THEN** the author sees the submitted request and the model's explanation above a chat input box where they can reply by text or, when speech recognition is configured, by pressing and holding the voice control on the right side of the input box, without editing prior messages
- **AND** the composer expands from the original chosen point, staying inside the canvas near its edges, and contracts back to the processing indicator there when the author sends text or releases after speaking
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
