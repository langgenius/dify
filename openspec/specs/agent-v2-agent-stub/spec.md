# Agent V2 Agent Stub

## Purpose

Define how a sandbox uses Agent Stub to access Dify-managed files and Agent configuration. This is distinct from Console working-directory operations and does not define request schemas or deployment configuration. See [Backend KnowledgeFS](../agent-v2-backend-knowledge-fs/spec.md) for read-only knowledge commands through the Stub.

## Requirements

### Requirement: Verify downloaded configuration images

The sandbox SHALL fail a configuration image download when the response cannot represent the requested image.

#### Scenario: Reject an invalid configuration file download

- **WHEN** a configuration image download returns a login page as a successful response
- **THEN** the operation reports failure and does not install the page as an image

### Requirement: Derive Scope From Signed Execution Context

Agent Stub SHALL authenticate a sandbox request before delegating the operation. It SHALL use the signed execution context, not caller-supplied tenant, user, Agent or configuration-version identifiers, to determine its scope. Invalid, expired or missing authorization SHALL NOT grant access to Dify resources.

#### Scenario: Override the Agent scope when reading configuration

- **GIVEN** a sandbox holds authorization for one Agent and its configuration version
- **WHEN** the caller attempts to select a different Agent or configuration version in the request
- **THEN** the request does not read configuration outside the signed scope

### Requirement: Delegate File Transfer Authorization to Dify

For regular file transfers, Agent Stub SHALL request an upload or download URL from Dify using the authenticated caller identity. For configuration asset downloads it SHALL use the signed configuration scope. It SHALL NOT issue a transfer URL when the required context is missing or Dify rejects the request.

#### Scenario: Request a regular upload without user identity

- **WHEN** a sandbox requests a file upload using a valid execution context with no user identity
- **THEN** the Stub rejects the request without asking Dify to issue an upload URL

### Requirement: Preserve Remote Download URLs

For a remote URL download, Agent Stub SHALL return an absolute HTTP or HTTPS URL from Dify unchanged. It SHALL reject an invalid remote URL rather than reinterpret it as a Dify-managed file path. For managed sandbox downloads it SHALL resolve Dify's file URI against the sandbox file service.

#### Scenario: Receive an absolute URL for a remote file

- **WHEN** Dify authorizes a remote file download and returns an absolute HTTPS URL
- **THEN** the sandbox receives that URL without substituting the sandbox file service host

### Requirement: Write Configuration Only to the Caller's Personal Build Draft

Configuration reads SHALL resolve the version selected in the signed context. Configuration writes through the Stub SHALL target only the caller's writable Personal Build Draft; neither the shared draft nor a published snapshot can be updated through this surface. A successful write SHALL NOT publish the draft.

#### Scenario: Update the prompt from a published run

- **WHEN** a sandbox authorized for a published snapshot attempts to update its prompt through the Stub
- **THEN** the write is rejected and the published snapshot remains unchanged

### Requirement: Preserve and Replace Saved Prompt Text

Reading a saved prompt SHALL return the original text with mentions unexpanded. Writing a prompt SHALL replace only the saved prompt text; an empty string SHALL clear it. Already assembled runs SHALL retain their input, while subsequent requests built from the edited draft use the saved prompt.

#### Scenario: Clear the personal draft prompt

- **GIVEN** a personal Build Draft has saved prompt text and an already assembled run uses it
- **WHEN** the caller saves an empty prompt through the Stub
- **THEN** a subsequent read returns empty text and the previously assembled run retains its original input

## Verification References

- [Stub configuration tests](../../../dify-agent/tests/local/dify_agent/agent_stub/server/test_agent_stub_config.py) and [token tests](../../../dify-agent/tests/local/dify_agent/agent_stub/server/tokens/test_agent_stub.py) cover signed scope and prompt handling.
- [Stub file tests](../../../dify-agent/tests/local/dify_agent/agent_stub/server/test_agent_stub_files.py) cover scoped transfer requests and remote URL handling.
