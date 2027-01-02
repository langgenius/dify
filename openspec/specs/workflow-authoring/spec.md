# Workflow and Chatflow Authoring

## Purpose

Define the observable authoring, validation, variable-definition, versioning, mode-conversion, canvas-comment, real-time collaboration, and natural-language generation behavior for Workflow and Chatflow applications in Dify. Runtime execution, branching, containers, conversation-variable persistence, and pause/resume are owned by [Workflow and Chatflow Execution](../workflow-execution/spec.md); single-node debugging, per-member draft variables, and run output inspection are owned by [Workflow Debugging, Draft Variables, and Output Inspection](../workflow-debugging-and-inspection/spec.md); trigger node quotas, enablement, and callback dispatch are owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md); and Agent V2 node bindings and route authoring are owned by [Agent V2 Workflow Execution](../agent-v2-workflow-execution/spec.md) and [Agent V2 Composer](../agent-v2-composer/spec.md). Tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Authorize workflow authoring, versioning, conversion, comments, and collaboration

Authoring operations SHALL scope to active Workflow and Chatflow apps in the active workspace, hiding missing, cross-workspace, wrong-mode, or internal apps as not found. Without Enterprise RBAC, reading or modifying drafts, variables, versions, conversions, collaboration, and comment writes SHALL require an editing role (`owner`, `admin`, or `editor`), while any member MAY read comments, presence, and AI generation.

#### Scenario: Read-only workspace member can view comments and presence but cannot access drafts without RBAC

- **GIVEN** a workspace with Enterprise RBAC disabled and a member with a non-editing role (`normal` or `dataset_operator`)
- **WHEN** the member views canvas comments, mentionable members, or online collaborator presence versus attempting to read or save the draft, publish a version, or post a comment
- **THEN** viewing comments, mentionable members, and collaborator presence succeeds, while reading or saving the draft, publishing, and posting comments are rejected as forbidden

### Requirement: Distinguish canvas and Console permissions under Enterprise RBAC

With Enterprise RBAC, layout-view permission alone SHALL open a read-only canvas and authorize direct Console draft synchronization. Dedicated variable updates SHALL require app edit permission. Listing and creating comments SHALL require workspace membership and an app in that workspace, without a separate per-app permission check.

#### Scenario: EE - Per-app RBAC separates layout viewing, editing, and release management

- **GIVEN** an Enterprise workspace with RBAC enabled and a non-maintainer member granted only layout-view permission on a Chatflow app
- **WHEN** the member opens the canvas and views version history versus editing variable definitions, modifying version metadata, converting app mode, joining real-time collaboration, or publishing and restoring versions
- **THEN** the member can view the canvas and version history in read-only mode without persisting a starter draft
- **AND** dedicated variable-definition updates, version metadata changes, mode conversion, and real-time collaboration require edit permission, while publishing and restoring versions require release-and-version permission

#### Scenario: EE - Layout viewers can synchronize a draft directly

- **GIVEN** a member with only layout-view permission on an app under Enterprise RBAC
- **WHEN** the member synchronizes a valid graph and features through the Console API with the current draft revision and then attempts a dedicated variable update
- **THEN** the draft sync succeeds and the dedicated variable update is forbidden

#### Scenario: EE - Workspace membership permits listing and creating canvas comments

- **GIVEN** a normal member of a workspace with Enterprise RBAC enabled and no per-app grants
- **WHEN** the member lists comments and posts a valid comment through the Console API
- **THEN** both operations succeed for an app in the active workspace and return not found for an app in another workspace

### Requirement: Initialize mode-specific starter drafts and guard concurrent or empty saves

First-time draft initialization SHALL serialize concurrent requests per app, creating an empty canvas for Workflow and a `Start -> LLM -> Answer` graph for Chatflow. Draft saves SHALL verify the latest graph revision and reject stale graphs as out-of-sync conflicts, while dedicated feature-only and variable-only updates SHALL persist without checking or advancing the graph revision. Clearing a canvas to an empty graph SHALL require explicit confirmation.

#### Scenario: First open initializes mode-specific starter graphs without duplicating concurrent creations

- **GIVEN** a newly created Workflow app and a newly created Chatflow app with no persisted draft
- **WHEN** an authorized editor opens each app (including from two tabs concurrently)
- **THEN** the Workflow app initializes an empty draft graph, the Chatflow app initializes a `Start -> LLM -> Answer` draft graph, and any concurrent duplicate initialization is rejected as a conflict before loading the created draft

#### Scenario: Saved draft canvas edits survive reload and control draft runs

- **GIVEN** an initialized Workflow draft whose configuration produces an initial result
- **WHEN** an editor updates a node on the canvas, saves the draft, reloads the editor, and runs a draft test (while another stale tab attempts to save an older graph revision, or updates features or conversation variables alone without advancing the graph revision before a non-collaborative save with the matching graph revision)
- **THEN** the reloaded editor retains the saved configuration, the draft test returns the updated result, the stale graph save is rejected as out of sync, and the matching-graph non-collaborative save replaces concurrent feature and conversation-variable edits while preserving untouched environment variables (whereas collaborative graph saves preserve both)

#### Scenario: Clearing a canvas to an empty graph requires explicit confirmation

- **GIVEN** a Workflow draft containing existing nodes
- **WHEN** an unconfirmed save (such as an automatic background or page-unload save) submits an empty graph versus an explicitly confirmed clear-canvas save
- **THEN** the unconfirmed empty save is rejected without clearing the draft, while the confirmed save persists the empty draft

### Requirement: Validate graph topology, mode compatibility, and publication readiness

Graph validation SHALL ignore sticky notes, forbid combining `Start` with triggers, reject cycles and cross-container edges, and enforce mode-compatible nodes, unique `End` output names, and valid references. Publication SHALL enforce trigger/tool authentication, Cloud branch-depth limits and evaluation rules, and warn about exclusive branches.

#### Scenario: Invalid topology, cross-container connections, and mode-incompatible nodes are rejected

- **GIVEN** a Workflow or Chatflow graph being connected or validated for import or release
- **WHEN** the graph combines `Start` and a trigger node, wires an inner container node directly to an outer node, creates a cycle, uses `Answer` in Workflow or `End` in Chatflow, or declares duplicate output names across `End` nodes
- **THEN** validation rejects the graph or connection

#### Scenario: Incompatible authentication and excessive Cloud branch depth block publication

- **GIVEN** a draft with end-user tool authentication on a Workflow Tool or trigger workflow, or a reachable branch exceeding a Cloud plan's maximum depth
- **WHEN** an editor publishes the draft
- **THEN** publication fails before creating a version

#### Scenario: Referencing an exclusively branched node without an aggregator warns without blocking publication

- **GIVEN** a runnable draft where a conditional branch executes a producer node on only one path and a downstream `End` node references that producer directly without a `Variable Aggregator`
- **WHEN** an editor publishes the draft
- **THEN** publication succeeds and returns an advisory variable-reference warning

#### Scenario: EE - Publishing or converting an evaluation workflow enforces edition, plan, mode, and node rules

- **GIVEN** an Enterprise deployment (or a paid Cloud workspace) with Evaluation enabled
- **WHEN** an editor publishes a draft as an evaluation workflow, or converts an active published Workflow between `standard` and `evaluation` kinds (requiring release-and-version permission in both directions)
- **THEN** publishing or converting to `evaluation` succeeds only for a Workflow app that has no trigger or Human Input nodes and declares at least one `End` output (failing as not found if unpublished, succeeding idempotently when already in the target kind, and leaving the active version unchanged if denied or validation fails), while Chatflow apps, Community deployments, and Cloud Sandbox workspaces are rejected

### Requirement: Check credentials before publishing

Draft saves SHALL allow incomplete tool credentials. Publication SHALL require complete tool credentials on all deployments. Only Enterprise deployments SHALL additionally check model availability and credential policy as defined in [Credential Management](../credential-management/spec.md).

#### Scenario: Incomplete tool credentials allow draft saves but block publication

- **GIVEN** a draft with incomplete tool credentials on any deployment
- **WHEN** an editor saves the draft versus publishing it
- **THEN** saving the incomplete tool draft succeeds, while publication fails before creating a version

#### Scenario: EE - An inactive model or invalid load-balancing credential blocks publication

- **GIVEN** an Enterprise workflow whose `LLM` node selects an inactive model or has a load-balancing entry that violates credential policy
- **WHEN** an editor publishes the draft
- **THEN** publication fails before creating a version even if other load-balancing entries are valid

### Requirement: Validate mode-specific workflow features

Workflow apps SHALL support file upload, text-to-speech, and content moderation features. Chatflow apps SHALL additionally support opening statements (with suggested starter questions), follow-up question suggestions, speech-to-text, and citation attribution. Legacy image-upload settings SHALL automatically normalize into unified file-upload settings.

#### Scenario: Mode-specific features validate per app type and legacy image settings normalize

- **GIVEN** a draft containing legacy image-upload configuration
- **WHEN** features are read or updated on a Workflow app versus a Chatflow app
- **THEN** legacy image upload settings normalize into file-upload limits and allowed types, Workflow retains file upload, text-to-speech, and moderation settings, and Chatflow additionally retains opening statements, follow-up suggestions, speech-to-text, and citations

### Requirement: Manage environment variables and preserve masked secrets

Workflows and Chatflows SHALL support uniquely named `string`, `number`, `secret`, and `llm` environment variables within the variable size limit, rejecting file types. Secret values SHALL be encrypted at rest, masked server-side in read responses and in editor and inspector views, blanked on DSL export unless secret export is requested, and preserved unchanged when saving a masked placeholder (or re-importing a matching blanked secret) while updating name or description.

#### Scenario: Updating environment variables preserves masked secrets and rejects duplicate names or invalid placeholders

- **GIVEN** a draft with a stored secret variable `API_KEY` and a string variable `REGION`
- **WHEN** an editor renames `API_KEY` while echoing its masked placeholder, adds an `llm` environment variable whose chat/completion mode matches referencing `LLM` nodes, and deletes `REGION`
- **THEN** the renamed secret keeps its original stored value, `REGION` is removed, and the `llm` variable is saved
- **AND** duplicate names are rejected. In the console a plain string equal to the mask is saved literally on replacement or patch. The OpenAPI variable setter rejects that placeholder for a non-secret variable or an identifier without a stored secret

### Requirement: Define Chatflow conversation variables and keep canvas references synchronized

Conversation variable definitions SHALL be available only on Chatflow apps (reporting Workflow apps as not found), supporting `string`, `number`, `boolean`, `object`, and typed array variables with unique names, descriptions up to 255 characters, and default values within the variable size limit. Renaming or deleting a conversation variable in the Chatflow editor SHALL update or clear matching variable selectors on canvas nodes.

#### Scenario: Conversation variables enforce Chatflow mode, description length limits, and selector updates

- **GIVEN** a Chatflow app and a Workflow app
- **WHEN** an editor defines a conversation variable with a 255-character description on the Chatflow app and renames it, versus submitting a 256-character description or defining conversation variables on the Workflow app
- **THEN** the Chatflow variable is saved and its rename updates canvas references, the 256-character description fails validation, and the Workflow app rejects the request as not found

### Requirement: Publish immutable numbered versions and isolate live traffic from draft edits

Publishing a draft SHALL accept an optional version title (up to 20 characters) and release notes (up to 100 characters), assign a monotonically increasing per-app version number that is never reused after deletion, snapshot the draft's graph, features, variables, and agent bindings into an immutable release, and atomically switch the app's active version while isolating live traffic from subsequent draft edits.

#### Scenario: First publication creates an immutable numbered snapshot

- **GIVEN** an unpublished Workflow app with a valid runnable draft
- **WHEN** an authorized member publishes the workflow for the first time with an optional title and release notes within length limits
- **THEN** the app becomes published at version `#1` with an immutable snapshot, while titles over 20 characters or release notes over 100 characters are rejected

#### Scenario: Published executions remain isolated from draft edits until republished

- **GIVEN** a published Workflow or Chatflow app whose active version returns `"PublishedResult"`
- **WHEN** an editor changes the draft to return `"UpdatedResult"` without publishing, an external visitor runs the published app, and the editor then publishes the update and the visitor runs the app again
- **THEN** the visitor receives `"PublishedResult"` before republication and `"UpdatedResult"` after republication under the next version number

### Requirement: Browse, annotate, protect, delete, and restore workflow versions

Version history SHALL return empty before first publication and thereafter paginate newest-first, supporting named-only or self-authored filtering and title/release-notes edits. Version deletion SHALL forbid deleting the draft, the active published version, or any version published as a Workflow Tool. Restoring a published version SHALL copy its graph, features, bindings, and stored secrets into the mutable draft without changing the active published version.

#### Scenario: Active and tool-bound versions are protected from deletion while older versions restore cleanly to draft

- **GIVEN** an app with version `#1` (holding secret `TOKEN = "v1"` and published as a Workflow Tool), `#2` (unused historical version), and `#3` (active version holding `TOKEN = "v2"`)
- **WHEN** an editor attempts to filter history by another member, delete `draft`, `#3`, or `#1`, deletes `#2`, and restores `#1`
- **THEN** foreign-author filtering and deleting `draft`, `#3`, or `#1` are rejected, `#2` is deleted without reusing `#2` on future releases, and restoring `#1` copies `#1`'s graph, features, and `"v1"` secret into the mutable draft while `#3` remains the live published version

### Requirement: Convert Basic Chatbot and Completion apps into Chatflow and Workflow drafts

Mode conversion SHALL accept only `completion` apps (converting to Workflow) and basic/expert `chat` apps (converting to Chatflow) with valid model settings and non-empty prompts, reporting other modes as not found. Conversion SHALL create a new unpublished app with an equivalent linear draft graph (`Start`, optional external-data-tool and knowledge-retrieval nodes, `LLM`, and `End` or `Answer`) and compatible features while leaving the original app untouched.

#### Scenario: Convert a Completion or Basic Chat app into a new Workflow or Chatflow draft

- **GIVEN** an existing `completion` or basic `chat` app configured with input variables, a prompt template, model settings, and optional datasets or external API data tools
- **WHEN** an authorized editor converts it to Workflow or Chatflow orchestration (or attempts conversion on an `agent-chat` or already-`workflow` app)
- **THEN** a new unpublished Workflow or Chatflow app is created with an equivalent linear draft graph (omitting Knowledge Retrieval in Workflow mode if no query variable is configured, and inheriting Enterprise Web App access mode) while the source app remains intact, and unsupported modes fail as not found

### Requirement: Manage canvas comment threads, mentions, author-only edits, and one-way resolution

Canvas comments SHALL belong to the app across draft edits, releases, and restores, ordered newest-first with non-blank bodies up to 1,000 characters. Mentions SHALL reject malformed identifiers, ignore non-workspace users, and notify only newly mentioned workspace members other than the actor. Editing, moving, or deleting a comment or reply SHALL be restricted to its creator, and resolving a thread SHALL be a one-way idempotent transition that still allows replies.

#### Scenario: Comments validate mentions, enforce strict creator-only edits and deletes, and resolve idempotently

- **GIVEN** Editor A posts a comment mentioning Workspace Member B, an external user UUID, and Editor A themselves
- **WHEN** Workspace Owner C attempts to edit, move, or delete Editor A's comment, Editor B resolves the thread, Editor C resolves it again, Editor A adds a reply, and another request submits a malformed mention ID
- **THEN** only Member B receives a mention notification, Owner C's edit/move/delete is rejected as forbidden, Editor B's resolution attribution is preserved across Editor C's idempotent resolve call while Editor A's reply succeeds, and the malformed mention fails validation

### Requirement: Coordinate real-time collaborative canvas editing

Real-time collaboration SHALL require collaboration mode to be enabled and, on Cloud, a paid plan. Sessions SHALL require edit permission, track online collaborators across RBAC-accessible apps (within per-request app-ID batch limits), elect an active visible leader tab (transferring leadership away from hidden tabs when a visible tab exists), relay live edits, and persist follower graph saves via the leader without overwriting concurrent feature or variable changes.

#### Scenario: Visible tab assumes leadership for collaborative graph saves while Cloud Sandbox is denied

- **GIVEN** collaboration mode is enabled and Editor A (leader) and Editor B (follower) are editing the same canvas
- **WHEN** Editor A's tab becomes hidden while Editor B's tab remains visible and Editor B triggers a save, versus an editor joining collaboration on a Cloud Sandbox workspace
- **THEN** leadership transfers to Editor B's visible tab and graph persistence preserves concurrent feature and variable settings, while the Cloud Sandbox join is rejected as not entitled

### Requirement: Generate and refine Workflow and Chatflow drafts from natural-language instructions

Natural-language generation SHALL accept a non-blank instruction and optional target-output description (each up to 10,000 characters) for Workflow, Chatflow, or automatic mode classification, validating generated graphs for structural integrity, references, and installed workspace tools. Applying a generated graph to a new app SHALL roll back app creation if initial draft save fails, and refining an existing app SHALL enforce draft concurrency while preserving features and variables.

#### Scenario: Natural-language generation validates instructions and tools and preserves variables when refining a draft

- **GIVEN** an authenticated member generating or refining a workflow from natural language
- **WHEN** the member submits a blank or 10,001-character instruction, generates a graph referencing an uninstalled tool, or applies a valid refined graph to an existing Chatflow draft with configured variables and features
- **THEN** blank and oversized instructions are rejected, unknown tools are reported as validation errors, and applying a valid refinement updates the draft graph under concurrency protection while keeping existing features and variables intact
