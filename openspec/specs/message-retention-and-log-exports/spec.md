# Message retention and log exports

## Purpose

Define which messages expire, how Studio exports conversation logs, and how members retrieve conversation, workflow and Agent export results. [Workflow runs and retention](../workflow-runs-and-retention/spec.md) governs the separate lifecycle of workflow runs and monthly archives.

## Requirements

### Requirement: Apply message retention according to deployment and subscription

When cleanup runs, only messages created before the retention cutoff SHALL be eligible. Self-hosted deployments SHALL apply the configured time window independently of Cloud plans. Cloud SHALL further restrict cleanup to non-exempt Sandbox workspaces with no prior subscription or whose last paid subscription expired strictly more than the configured grace period ago.

#### Scenario: Include the start and exclude the cutoff on self-hosted deployments

- **GIVEN** a self-hosted cleanup window starts on May 1 and ends at the start of June 1
- **WHEN** cleanup runs over messages created at both boundaries and one in between
- **THEN** the message at the start and the one in between are removed while the message at the cutoff remains

#### Scenario: Respect the entire downgrade grace period

- **GIVEN** two non-exempt Cloud Sandbox workspaces have messages older than the retention cutoff
- **WHEN** one has never subscribed and the other reaches exactly the configured grace period since its paid plan expired
- **THEN** the first workspace's old messages are eligible for deletion and the second workspace's are protected
- **AND** after the grace period has elapsed, the second workspace's old messages are eligible if it remains on Sandbox

#### Scenario: Keep protected or unclassified Cloud messages

- **GIVEN** a cleanup window includes old messages from a paid workspace, an exempt Sandbox workspace and an app with unknown workspace or plan
- **WHEN** Cloud cleanup evaluates the window
- **THEN** all three sets of messages are retained

### Requirement: Recover and dismiss the requester's export results

Studio SHALL list live undismissed ready and failed conversation, workflow and Agent exports for the requesting account in its active workspace. It SHALL enforce current role, plan and target access. Dismissal SHALL remove the result from the requester's list without deleting the export.

#### Scenario: Recover only eligible results

- **GIVEN** two administrators requested exports in the same workspace and one administrator also requested an export in another workspace
- **WHEN** the first administrator reopens the current workspace's export results
- **THEN** only that administrator's live, visible results from this workspace are shown
- **AND** an explicit request for a different account or workspace is forbidden

#### Scenario: Dismiss a result while retaining its file

- **GIVEN** an administrator has a ready unexpired export
- **WHEN** the administrator dismisses the result and reloads the list
- **THEN** the result is absent but an authorized download of the live export still succeeds

#### Scenario: Recheck entitlement before acting on a result

- **GIVEN** a requester had a ready export and a failed export before losing the privileged role or the required Cloud paid plan
- **WHEN** the requester reopens results, requests a new download link, dismisses a result or retries the failure
- **THEN** the list is empty and those actions are refused

#### Scenario: EE - Remove inaccessible targets from results

- **GIVEN** a privileged requester with RBAC access to two apps loses log access to one of them
- **WHEN** the requester reloads results
- **THEN** the newly inaccessible app's results are omitted and the other app's results remain visible
- **AND** new link requests, dismissals and retries for the inaccessible target are denied

### Requirement: Limit export retries and signed downloads

Only the requester SHALL be able to retry a live failed export. The retry SHALL preserve its filters and repeated requests SHALL identify the same attempt. A ready export SHALL expire after seven days. Self-hosted signed downloads SHALL require a valid, unexpired link for the exact workspace, kind, target and task, and a live ready export with an available file.

#### Scenario: Retry the same failure from two tabs

- **GIVEN** a requester has a live failed export with date and identity filters
- **WHEN** two tabs request a retry of that failure
- **THEN** both receive the same new attempt with the original filters
- **AND** a different requester or a request to retry a ready export receives no retryable result

#### Scenario: Distinguish link expiry from file expiry

- **GIVEN** an authorized requester has a signed link to a ready self-hosted CSV
- **WHEN** the link expires while the export is still available
- **THEN** the old link is rejected and the requester can obtain a fresh link
- **AND** altering the target invalidates the link and an expired export or missing file cannot be downloaded

### Requirement: Authorize conversation log exports separately from viewing logs

Previewing or starting a conversation log export SHALL require app log access and a workspace owner or administrator role. Cloud SHALL also require a paid plan. Enterprise RBAC grants SHALL NOT replace the workspace role requirement.

#### Scenario: Check plan and role for conversation export

- **GIVEN** a member can view conversation logs
- **WHEN** the member requests a preview or export as an editor, as a Cloud Sandbox administrator and as a paid Cloud administrator
- **THEN** the editor and Sandbox administrator are refused while the paid administrator can proceed

#### Scenario: EE - A log permission alone cannot export conversations

- **GIVEN** an editor has the app's log and annotation permission through RBAC
- **WHEN** the editor requests a conversation export
- **THEN** the request is refused because the editor is neither owner nor administrator

### Requirement: Keep the conversation selection and CSV rows consistent

Conversation exports SHALL apply the Console filters to conversations and include each turn of matching conversations once. Completion exports SHALL emit one row per generation with its saved inputs or legacy prompt. A successful retry of a failed read SHALL preserve rows already written without duplicating them.

#### Scenario: Export the entire matching conversation

- **GIVEN** only one turn of a three-turn conversation contains a search term and another conversation has no match
- **WHEN** an authorized member previews and exports the filtered logs
- **THEN** the preview counts one conversation and three rows and the CSV contains each of its messages once

#### Scenario: Preserve typed completion inputs and older prompts

- **GIVEN** one generation has a numeric zero and a false flag as inputs and an older generation has only a prompt
- **WHEN** the member exports both generations
- **THEN** the CSV has two data rows, preserving zero and false in one and the legacy prompt in the other

#### Scenario: Resume a partially written Chatflow export

- **GIVEN** the export has already written rows when a later read encounters a retryable failure
- **WHEN** the next attempt reads the remaining records successfully
- **THEN** the finished file contains every selected message exactly once
