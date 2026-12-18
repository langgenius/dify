# Explore Installed Apps

## Purpose

Define the observable contract for workspace-installed applications in Explore: automatic installation provisioning, workspace-scoped admission and Enterprise visibility filtering, cursor pagination and sorting, pinning, parameter and metadata retrieval, multi-mode execution and usage tracking, and account-scoped conversation, message, saved-message, and audio operations. Workspace-credential connection configuration, preflight checks, and credential selection on installed apps are owned by the dedicated End-User Connections specification; Explore recommendation catalogs and trial apps are owned by [Explore Recommendations and Trials](../explore-recommendations-and-trials/spec.md).

## Requirements

### Requirement: Provision workspace installations and filter visible installed apps

Creating a workspace app SHALL provision an installation record in that workspace if absent. Listing installed apps SHALL require workspace authentication and return only active-workspace published installations (published workflow for `workflow`/`advanced-chat`, published model config otherwise; excluding `agent` mode), omitting apps without access settings, `sso_verified` apps, and denied apps, and filtering by `app_id`, literal substring `name`, and `mode`.

#### Scenario: Installed app listing excludes Agent and unpublished apps

- **GIVEN** a workspace with a published Chatflow, an unpublished app, and an `agent` mode app
- **WHEN** a workspace member lists installed apps with `mode=all`
- **THEN** only the published Chatflow appears

#### Scenario: EE - Installed app listing excludes SSO-only and unauthorized apps while filling pages

- **GIVEN** an Enterprise workspace with a permitted published Chatflow interspersed with an `sso_verified` app and an app denying the current member
- **WHEN** the member lists installed apps with `mode=all`
- **THEN** the `sso_verified` and denied apps are omitted while pagination advances past excluded items to fill up to the requested limit

### Requirement: Paginate, sort, and indicate editability on installed apps

Installed-app listing SHALL report each app's `status` (`normal` or `disabled`), retain disabled published apps, and order available apps before disabled apps before default (pinned, `last_used_at` descending nulls last, ID ascending) or `sort_by` (`recently_created`, `earliest_created`, `last_modified`, ID ascending) ordering. Sort-bound cursors SHALL reject cross-order reuse; `editable` SHALL be true only for `owner` or `admin`.

#### Scenario: Available installed apps precede disabled apps with status preserved across pages

- **GIVEN** a workspace with published available and disabled installed apps, including pinned or more recently modified disabled apps
- **WHEN** a workspace member pages through installed apps using default ordering or an explicit `sort_by`
- **THEN** every returned item reports its app `status` (`normal` or `disabled`)
- **AND** all available apps appear before all disabled apps while preserving the selected ordering within each group without duplicates or skipped items

#### Scenario: Reusing a pagination cursor across sort modes is rejected

- **GIVEN** an opaque cursor from a default-sorted installed-apps page
- **WHEN** a caller supplies the default cursor with `sort_by=last_modified`
- **THEN** the mismatched cursor is rejected as invalid

### Requirement: Present quota-locked published apps as unavailable

The published-app catalog SHALL dim quota-locked app cards and show a lock indicator in place of the star control. A quota-locked app that was already starred SHALL remain visible in the starred view. Activating a locked card SHALL open the same plan-limit dialog as Studio without opening the app. The dialog SHALL offer Cloud workspace owners and admins the plan upgrade and direct other users to their workspace owner or an admin.

#### Scenario: A quota-locked published app opens the plan-limit dialog

- **GIVEN** a published app was starred before it became quota-locked
- **WHEN** a workspace member activates the app card from the starred view
- **THEN** the card shows its locked state and provides no star control
- **AND** the member sees the plan-limit dialog with the action for their role and deployment
- **AND** the app runtime stays closed and closing the dialog restores focus to the card

### Requirement: Inspect, pin, and read parameters and tool metadata for installed apps

Single-installation admission SHALL verify workspace membership and user permission, removing orphaned installations whose app was deleted and reporting not found. Detail reads SHALL require published status and report `editable` for `owner`/`admin` only; updates SHALL set `is_pinned` when provided. Parameters and metadata SHALL return published parameters and tool icons (falling back to `{"background": "#252525", "content": "😁"}` on invalid API icons).

#### Scenario: Non-admin sees editable as false and orphaned installations clean up on access

- **GIVEN** a workspace member with `normal` role accesses a published installed app, and another installation whose backing app was deleted
- **WHEN** the member inspects the published installation and then accesses the orphaned installation
- **THEN** the published installation reports `editable: false` and the orphaned installation is removed and reported as not found

### Requirement: Execute installed apps and record installation usage

Installed-app execution SHALL enforce mode matching (`completion`, `chat`/`agent-chat`/`advanced-chat`, `workflow`) and task stop. Chat and completion runs SHALL force `auto_generate_name: false` and persist `last_used_at` before invoking the runtime (surviving generation failures), whereas workflow runs SHALL not update `last_used_at`. Chat `connection_revision` or `connections` inputs SHALL be rejected outside `advanced-chat`.

#### Scenario: Execution requires active workspace membership

- **GIVEN** a member has requested speech in an installed application
- **WHEN** the account is suspended, the membership ends or the installing workspace closes before execution
- **THEN** the model is not invoked

#### Scenario: Chat and completion runs record usage even on runtime failure while workflow runs do not

- **GIVEN** an installed `chat` app and an installed `workflow` app each with `last_used_at` unset
- **WHEN** an account invokes chat generation (which fails in the runtime) and invokes workflow execution
- **THEN** the `chat` installation records a non-null `last_used_at` whereas the `workflow` installation's `last_used_at` remains unchanged

#### Scenario: Connection selections on non-Chatflow installed apps are rejected

- **GIVEN** an installed `chat` app
- **WHEN** a member submits a chat request containing `connections` or `connection_revision`
- **THEN** the request is rejected with a connection configuration error

### Requirement: Manage installed-app conversations, messages, saved messages, and audio

Conversation management (`last_id`, `limit` 1–100, `pinned`, `-updated_at`; rename requiring `name` when `auto_generate` is false; delete; pin/unpin) SHALL accept only `chat`, `agent-chat`, and `advanced-chat` apps for the calling account. Message listing, feedback, `more-like-this` (`completion` only), suggested questions (`chat`/`agent-chat`/`advanced-chat`), saved messages (`completion` only), and ASR/TTS audio SHALL enforce mode and ownership rules.

#### Scenario: Conversation management rejects non-chat apps and manual rename requires a name

- **GIVEN** an installed `workflow` app and an installed `chat` app with an owned conversation
- **WHEN** a member lists conversations on the `workflow` app or calls rename on the `chat` app with `auto_generate=false` and no `name`
- **THEN** the `workflow` request is rejected as not a chat app and the rename fails as requiring a name

### Requirement: Enforce published speech settings and message ownership

Speech synthesis MUST respect the installed application's published feature switch even when the caller supplies a voice. Only messages from the caller's live conversations in that application are eligible for speech.

#### Scenario: Speech requires an explicit boolean switch

- **GIVEN** an installed application whose published speech setting is missing or has a non-boolean value
- **WHEN** a member requests transcription or synthesis
- **THEN** the affected feature stays disabled and the model is not called

#### Scenario: An installed app rejects disabled speech with an explicit voice

- **GIVEN** an installed application with text-to-speech disabled
- **WHEN** a member supplies a voice and requests speech
- **THEN** the application owner's model is not called

#### Scenario: Installed audio rechecks the original installation

- **GIVEN** an account admitted to an installed app
- **WHEN** the installation is removed, moved to another workspace or redirected to another app while a speech request is parsed
- **THEN** the request returns installed app not found without calling the model

#### Scenario: EE - Installed speech requires current user permission

- **GIVEN** an account with an existing installation
- **WHEN** user access is revoked during a speech request
- **THEN** the request is denied without invoking a speech model

#### Scenario: Installed Agent audio requires a live publication

- **GIVEN** an installed Agent app bound to an archived Agent or a version that has never been published
- **WHEN** a user requests transcription or speech
- **THEN** no model is invoked, even when the older application settings enable audio
- **AND** edits to a later draft leave a valid active publication available

#### Scenario: Plugin failures keep internal details private

- **WHEN** speech generation fails with a private plugin diagnostic
- **THEN** the user receives a generic internal error without the diagnostic
