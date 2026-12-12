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

#### Executable Scenarios

```gherkin
@apps @core
Feature: Use a shared workflow app

  @unauthenticated
  Scenario: Access a shared workflow app without authentication
    Given a workflow app has been published and shared via API
    When I open the shared app URL
    Then the shared app page should be accessible

  @unauthenticated
  Scenario: Run a shared workflow app without authentication
    Given a workflow app has been published and shared via API
    When I open the shared app URL
    And I run the shared workflow app
    Then the shared workflow run should succeed
```

#### Scenario: Mode mismatches and blocking requests on Agent apps are rejected

- **GIVEN** a published `workflow` Web App and a published `agent` Web App
- **WHEN** a visitor sends a chat request to the `workflow` app or a `blocking` chat request to the `agent` app
- **THEN** the `workflow` app rejects the chat request as not a chat app and the `agent` app rejects blocking mode

### Requirement: Stream repeated Chatflow Answers progressively inside containers

Published Chatflow executions SHALL display each eligible `Answer` progressively while its upstream model is still producing text and the reply is next in container order.
Each reply SHALL appear once, including when it references an unexecuted outer branch.
A following root `Answer` SHALL appear after the container completes and its replies have been delivered, before workflow completion.

#### Executable Scenarios

```gherkin
@apps @chatflow @web-app-runtime @core @fake-model @unauthenticated
Feature: Live replies from repeated Chatflow Answers
  Scenario Outline: A published <container> streams a <template> reply before its producer finishes
    Given a published Chatflow repeats a "<template>" Answer in a "<container>" with a controlled streaming model
    When I open the shared app URL
    And I send "container-stream" to the published Chatflow
    Then each round should display its first selected token before its producer finishes
    And all three replies should appear once in order before the final Answer and workflow completion

    Examples:
      | container | template            |
      | Loop      | simple              |
      | Iteration | simple              |
      | Loop      | skipped outer value |
      | Iteration | skipped outer value |
```

### Requirement: Stream workflow execution events for end-user runs

Workflow event streaming (`workflow` and `advanced-chat`) SHALL admit only end-user-created runs owned by the caller in that app (reporting unowned or missing runs as not found), returning a single terminal finish event for completed runs or live/snapshot-prefixed SSE events for active runs (remaining open across pauses when `continue_on_pause` is true).

#### Scenario: Workflow event stream enforces run ownership and serves finished or live snapshots

- **GIVEN** a `workflow` Web App with a completed run owned by Visitor A and another run owned by Visitor B
- **WHEN** Visitor A subscribes to events for Visitor A's finished run versus Visitor B's run
- **THEN** Visitor A receives the terminal finish event for their own run and Visitor B's run is reported as not found

### Requirement: Report published chat failure reasons accurately to end users

When a published `chatbot` or `chatflow` answer fails before the server returns a structured error (such as an aborted or dropped network connection), the Web App SHALL display the generic failure reason (`Action failed`). When the server rejects a published chat request with a specific error reason (such as referencing a deleted conversation), the Web App SHALL display the reason returned by the server rather than the generic fallback.

#### Executable Scenarios

```gherkin
@apps @web-app-runtime @core @unauthenticated
Feature: Published chat answer failures
  Scenario Outline: A connection lost before the answer starts shows the generic reason in a <app type>
    Given a shared "<app type>" app has been created via API
    When I open the shared app URL
    And the connection drops while I send "connection-drop-marker" to the published chat
    Then the failed answer should show the generic failure reason

    Examples:
      | app type |
      | chatbot  |
      | chatflow |

  Scenario: A failure reported by the server shows the server's reason
    Given a shared "chatflow" app has been created via API
    When I open the shared app URL
    And I send "before-deletion-marker" to the published chat
    Then the published Chatflow should answer "Echo: before-deletion-marker"
    When the conversation is deleted in another tab
    And I send "after-deletion-marker" to the published chat
    Then the failed answer should show the reason the server returned
```

### Requirement: Manage end-user Web App conversations and preserve history across reloads

Chat-mode Web Apps (`chat`, `agent-chat`, `advanced-chat`, `agent`) SHALL let an end user list non-deleted conversations (`last_id`, `limit` 1–100, `pinned`, `sort_by` defaulting to `-updated_at`), delete, rename (manual or auto-generated from first message), and pin/unpin (unpinning an already unpinned conversation succeeds). Conversation history SHALL persist across reloads for the same visitor, while non-chat apps and unowned conversations SHALL be rejected.

#### Executable Scenario

```gherkin
@apps @chatflow @web-app-runtime @core @unauthenticated
Feature: Published Chatflow conversation history
  Scenario: An anonymous visitor resumes a conversation after reloading
    Given a model-free echo Chatflow has been published via API
    When I open the shared app URL
    And I send "first-history-marker" to the published Chatflow
    Then the published Chatflow should answer "Echo: first-history-marker"
    When I refresh the current page
    Then the published Chatflow should answer "Echo: first-history-marker"
    When I send "second-history-marker" to the published Chatflow
    Then the published Chatflow should answer "Echo: second-history-marker"
    When I refresh the current page
    Then the published Chatflow should answer "Echo: first-history-marker"
    And the published Chatflow should answer "Echo: second-history-marker"
```

#### Scenario: Conversation operations enforce chat mode and end-user isolation

- **GIVEN** a published `workflow` Web App and a published `chat` Web App with a conversation owned by Visitor A
- **WHEN** Visitor A lists conversations on the `workflow` app, or Visitor B attempts to rename, pin, or delete Visitor A's conversation
- **THEN** the `workflow` app rejects the request as not a chat app and Visitor B's operations report the conversation as not found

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
