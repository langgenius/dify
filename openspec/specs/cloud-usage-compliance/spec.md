# Cloud Compliance Document Downloads

## Purpose

Define when a Cloud workspace member can request a compliance document and how repeated requests affect download availability.

## Requirements

### Requirement: Enforce resource-specific access and watermarking

For a new compliance download, Cloud SHALL require both an eligible workspace role and an eligible plan for the requested document. Where the document requires a watermark, the delivered copy SHALL be watermarked. Cloud SHALL record the outcome of an authorized download attempt.

#### Scenario: The role and plan must both qualify

- **GIVEN** a document is restricted to owners of Team workspaces
- **WHEN** a Team administrator, a Professional owner and a Team owner independently request that document
- **THEN** only the Team owner qualifies and neither denied requester receives a link

#### Scenario: A protected document is delivered as a marked copy

- **GIVEN** a qualifying owner selects a document requiring a watermark
- **WHEN** generation and delivery of the download link succeed
- **THEN** the link retrieves a watermarked copy and the download is recorded as successful

#### Scenario: A generation failure is visible

- **GIVEN** a qualifying owner requests a protected document
- **WHEN** the watermarked copy cannot be prepared
- **THEN** the download is recorded as failed and no usable link is returned

### Requirement: Reuse completed links without bypassing the download limit

Cloud SHALL apply the console download limit per account and workspace. The console SHALL count a request only after it obtains a valid link. For a matching account, workspace and document, a completed result can be reused within its validity window.

#### Scenario: A completed download can be reused

- **GIVEN** a member has a recent valid link and can still request downloads
- **WHEN** the member requests the same document in the same workspace while reuse is allowed
- **THEN** the member receives the existing result without preparing another copy

#### Scenario: A concurrent request reports work in progress

- **GIVEN** a document is still being prepared for an account and workspace
- **WHEN** the same member requests the same document again before preparation finishes
- **THEN** the second request reports that processing is in progress and does not start a second preparation

#### Scenario: An unsuccessful link request preserves the allowance

- **GIVEN** the account has one permitted download request left in this workspace
- **WHEN** link retrieval fails or returns an invalid response and the member then obtains a valid link
- **THEN** the failed attempt consumes no allowance, the successful request consumes the last one and a further request is limited
