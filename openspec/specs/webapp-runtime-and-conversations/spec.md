# Web App Runtime and Conversations

## Purpose

Define the observable contract for authenticated published Web App consumption: runtime bootstrap, published parameter and plugin asset retrieval, multi-mode execution and workflow resume event streaming, published chat failure reporting, end-user conversation and message lifecycle, completion saved messages, and Web App file and audio operations. Web App site availability, access policies, Passport issuance, Account login handoffs, personal portal listings, and Guest migration are owned by [Web App Auth and Passport](../webapp-auth-and-passport/spec.md); per-end-user third-party OAuth connections, preflight checks, and connection selections are owned by the dedicated End-User Connections specification; Human Input forms and submission flows are out of scope.

## Requirements

### Requirement: Bootstrap Web App runtime and read published parameters and metadata

Web App runtime reads SHALL require a valid App Passport for an active, published, site-enabled app in a non-archived workspace. Site bootstrap SHALL return app identity, mode, `end_user_id`, site settings (falling back to the default emoji icon if missing, omitting Cloud copyright without entitlement), plan, and logo branding when enabled. Parameters and tool icons SHALL reflect only published snapshots with auth flags and workflow connection requirements.

#### Scenario: Draft edits stay isolated from published Web App parameters and missing icons fall back safely

- **GIVEN** a published Chatflow Web App whose draft workflow has been edited with new input variables without republishing, and whose site image icon file is missing
- **WHEN** a visitor fetches Web App site bootstrap and parameters
- **THEN** site bootstrap falls back to the default emoji icon and parameters reflect only the published version's variables without exposing draft changes

### Requirement: Restrict plugin documentation and assets to published requirements

Web App plugin README and asset lookups SHALL admit only plugins declared in the published app's connection requirements and SHALL reject asset filenames containing path traversal segments (`..`, `.`), empty path segments, backslashes, or control characters.

#### Scenario: Unauthorized plugin or unsafe asset path is rejected

- **GIVEN** a published Web App declaring connection requirements for plugin `A`
- **WHEN** a visitor requests a plugin README for undeclared plugin `B` or an asset named `../secret.txt` for plugin `A`
- **THEN** the undeclared plugin request fails as app unavailable and the unsafe filename is rejected as invalid

### Requirement: Execute published Web Apps across supported modes

Execution SHALL enforce app mode compatibility (`workflow`, `completion`, and `chat`/`agent-chat`/`advanced-chat`/`agent`, with `agent` rejecting `blocking`). Chat SHALL validate supplied `conversation_id` ownership before launching and set `auto_generate_name: false`. With Account Passport enabled, workflow/chatflow launches SHALL recheck ownership and identity fences (`end_user_busy`, `webapp_resources_changed`) and settle unfinished runs on failure.

#### Scenario: Mode mismatches and blocking requests on Agent apps are rejected

- **GIVEN** a published `workflow` Web App and a published `agent` Web App
- **WHEN** a visitor sends a chat request to the `workflow` app or a `blocking` chat request to the `agent` app
- **THEN** the `workflow` app rejects the chat request as not a chat app and the `agent` app rejects blocking mode

In legacy Agent (`agent-chat`) conversations, completing a tool step SHALL preserve rendered attachments, including their download destinations, and keep the answer readable.

#### Scenario: Legacy Agent tool attachments remain available when the tool step completes

- **GIVEN** a legacy Agent tool returns a file during a streamed answer
- **WHEN** the tool step completes
- **THEN** the file remains available for download from that step
- **AND** the answer continues to display

### Requirement: Stream repeated Chatflow Answers progressively inside containers

Published Chatflow executions SHALL display each eligible `Answer` progressively while its upstream model is still producing text and the reply is next in container order.
Each reply SHALL appear once, including when it references an unexecuted outer branch.
A following root `Answer` SHALL appear after the container completes and its replies have been delivered, before workflow completion.

#### Scenario: Loop and Iteration replies stream in order

- **GIVEN** a published Chatflow with an `Answer` inside a Loop or Iteration and a final `Answer` after it
- **WHEN** a visitor sends a message that runs the container for three rounds
- **THEN** the visitor sees the start of each reply before the model finishes generating it
- **AND** the three replies appear exactly once in round order
- **AND** if an `Answer` references a value from a skipped outer branch, the reply omits that value and keeps the text that follows it
- **AND** the final `Answer` appears after the container finishes and before the workflow completes

### Requirement: Stream workflow execution events for end-user runs

Workflow event streaming (`workflow` and `advanced-chat`) SHALL admit only end-user-created runs owned by the caller in that app (reporting unowned or missing runs as not found), returning a single terminal finish event for completed runs or live/snapshot-prefixed SSE events for active runs (remaining open across pauses when `continue_on_pause` is true).

#### Scenario: Workflow event stream enforces run ownership and serves finished or live snapshots

- **GIVEN** a `workflow` Web App with a completed run owned by Visitor A and another run owned by Visitor B
- **WHEN** Visitor A subscribes to events for Visitor A's finished run versus Visitor B's run
- **THEN** Visitor A receives the terminal finish event for their own run and Visitor B's run is reported as not found

### Requirement: Report published chat failure reasons accurately to end users

When a published `chatbot` or `chatflow` answer fails before the server returns a structured error (such as an aborted or dropped network connection), the Web App SHALL display the generic failure reason (`Action failed`). When the server rejects a published chat request with a specific error reason (such as referencing a deleted conversation), the Web App SHALL display the reason returned by the server rather than the generic fallback.

#### Scenario: Connection lost before the answer starts shows the generic failure reason

- **GIVEN** an end user on a published `chatbot` or `chatflow` Web App
- **WHEN** the connection drops before the server returns a structured error for a sent message
- **THEN** the failed answer displays the generic failure reason (`Action failed`)

#### Scenario: Server-reported chat failure displays the server's reason

- **GIVEN** an end user continuing a published `chatflow` conversation that has been deleted
- **WHEN** the end user sends a follow-up message and the server rejects the request with a specific error reason
- **THEN** the failed answer displays the error reason returned by the server rather than the generic fallback

### Requirement: Manage end-user Web App conversations and preserve history across reloads

Chat-mode Web Apps (`chat`, `agent-chat`, `advanced-chat`, `agent`) SHALL let an end user list non-deleted conversations (`last_id`, `limit` 1–100, `pinned`, `sort_by` defaulting to `-updated_at`), delete, rename (manual or auto-generated from first message), and pin/unpin (unpinning an already unpinned conversation succeeds). Conversation history SHALL persist across reloads for the same visitor, while non-chat apps and unowned conversations SHALL be rejected.

#### Scenario: Conversation operations enforce chat mode and end-user isolation

- **GIVEN** a published `workflow` Web App and a published `chat` Web App with a conversation owned by Visitor A
- **WHEN** Visitor A lists conversations on the `workflow` app, or Visitor B attempts to rename, pin, or delete Visitor A's conversation
- **THEN** the `workflow` app rejects the request as not a chat app and Visitor B's operations report the conversation as not found

#### Scenario: Switching back preserves the latest exchange

- **GIVEN** a visitor has received a new answer in an existing conversation with a single thread
- **WHEN** the visitor switches to another conversation and immediately returns
- **THEN** the Web App immediately shows the latest question and answer while checking for updates
- **AND** the visitor can draft a follow-up without losing the draft when history refreshes
- **AND** the follow-up continues from that answer

#### Scenario: Switching back after a resumed answer completes

- **GIVEN** a visitor reopens a paused conversation and the workflow resumes and finishes
- **WHEN** the visitor switches away and returns while history is refreshing
- **THEN** the completed answer remains visible and the Web App does not resume the finished workflow again

#### Scenario: Editing a paused question keeps the new branch visible

- **GIVEN** a visitor edits a question whose answer is paused
- **WHEN** the edited question receives a completed answer
- **THEN** the Web App stays on the new answer until the visitor selects another branch
- **AND** the visitor can still select the original branch to resume the paused workflow

### Requirement: Inspect messages, submit feedback, and generate follow-up questions

Chat-mode Web Apps SHALL support cursor-paginated message listing (`first_id`, `limit`), submitting or updating `like`/`dislike` feedback (or revoking existing feedback when rating is omitted, failing if absent), and generating suggested follow-up questions when enabled (failing when disabled or on model token-counting errors, while returning an empty list if no usable question-generation model resolves or question generation fails).

#### Scenario: Revoking absent feedback fails and suggested questions degrade gracefully on generation failure

- **GIVEN** a published `chat` Web App with suggested questions enabled and a message with no user feedback
- **WHEN** the end user submits a feedback revocation without prior feedback, and requests suggested follow-up questions when follow-up generation fails
- **THEN** feedback revocation fails as requiring a rating, while suggested questions return an empty list

### Requirement: Support completion more-like-this and saved messages

Completion-mode Web Apps SHALL support "more like this" generation (blocking or streaming when `more_like_this` is enabled) and end-user saved-message listing, saving, and deletion scoped to the end user and app; non-completion apps SHALL reject both surfaces.

#### Scenario: Completion saved messages and more-like-this enforce app mode and feature flags

- **GIVEN** a published `completion` Web App with `more_like_this` disabled and a published `chat` Web App
- **WHEN** an end user requests more-like-this on the `completion` app or accesses saved messages on the `chat` app
- **THEN** the `completion` app rejects more-like-this as disabled and the `chat` app rejects saved-message operations as not a completion app

### Requirement: Upload files, inspect remote files, and convert Web App audio

End users SHALL be able to upload one file per request (rejecting missing, multi-file, nameless, blocked-extension, oversized, or unsupported files, and restricting `source=datasets` to document extensions), inspect remote files (`file_type`, `file_length` defaulting to `-1`) and upload from outbound-validated remote URLs, and run provider-backed speech-to-text (`audio-to-text`) and text-to-audio (optionally validating an owned `message_id`).

#### Scenario: File upload enforces single-file and dataset extension rules

- **GIVEN** a published Web App
- **WHEN** an end user uploads two files in one multipart request or uploads an image with `source=datasets`
- **THEN** the multi-file request fails as too many files and the non-document upload under `datasets` fails as an unsupported file type

### Requirement: Enforce published speech settings and message ownership

Published speech features MUST use the application's own published settings. A requested voice may override the configured voice only when text-to-speech is enabled. A message must belong to the caller's live conversation, including valid transferred guest history. When a workflow-based run speaks its reply automatically, the remaining audio SHALL be delivered before the event that finishes or pauses the run; a failed or stopped run SHALL discard it.

#### Scenario: Automatic speech is complete before the run closes

- **GIVEN** a Chatflow or Workflow app with automatic text-to-speech enabled
- **WHEN** the run succeeds or pauses while audio is still being synthesized
- **THEN** the client receives all remaining audio and the audio end event before the finish or pause event

#### Scenario: Speech recognition accepts common audio media types

- **GIVEN** an end user has access to an app with speech recognition enabled
- **WHEN** they upload an MP3, WAV or M4A recording as `audio/mpeg`, `audio/x-wav` or `audio/mp4` respectively
- **THEN** they can transcribe the recording without overriding the media type

#### Scenario: Web audio rechecks passport access after input parsing

- **GIVEN** a valid Web App passport for a published app
- **WHEN** the site is disabled, its code changes or the end user no longer belongs to the app while a speech request is parsed
- **THEN** the request returns app not found without invoking the model, even if a new publication enables speech

#### Scenario: EE - Web App speech requires current user permission

- **GIVEN** an Enterprise passport admitted before speech input is parsed
- **WHEN** the user's permission is revoked, the access mode changes or the SSO settings invalidate the grant
- **THEN** the request is denied without invoking a speech model

#### Scenario: A voice cannot enable disabled Web App speech

- **GIVEN** a published Web App with text-to-speech disabled
- **WHEN** an end user requests speech with a voice, an empty voice, or no voice
- **THEN** the request fails without calling the model

#### Scenario: Empty replies produce no speech

- **WHEN** the caller requests speech for a missing, inaccessible or whitespace-only reply
- **THEN** the result is null and the model is not invoked
- **AND** an interrupted reply with usable text can still be spoken
- **AND** the player returns to the Play action on a null response and can retry without replaying cached JSON
