# File Handling

## Purpose

Define the observable behavior of how files are handled in Dify: workspace-isolated storage, managed file reference formats and validation, internal versus external file access, active-content delivery hardening, opt-in malware scanning, and the creation, internal/external access, and cleanup lifecycle for each file category. Agent V2 configuration validation, skill validation and precedence, and sandbox inspection are owned by `agent-v2-config-assets`, `agent-v2-skills`, and `agent-v2-sandbox` and are cross-referenced here rather than duplicated.

## Requirements

### Requirement: Isolate managed files per workspace

The system SHALL persist managed files in the configured file storage backend (defaulting to local filesystem storage) and reject unsupported storage configurations when loaded. Workspace-owned files SHALL be isolated per workspace so one workspace cannot resolve or overwrite another workspace's files. Storage-level presigned links SHALL be supported only on S3-compatible storage.

#### Scenario: Workspace isolation and storage configuration

- **GIVEN** a deployment configuring its file storage
- **WHEN** no storage backend is specified, an unsupported backend is configured, or a storage-level presigned link is requested on a non-S3 backend
- **THEN** the default uses local filesystem storage, unsupported backends fail with a configuration error, non-S3 presigned link requests fail as unsupported, and workspace-owned files remain isolated per workspace

### Requirement: Separate internal and external file access with signed links

The system SHALL use the external file base URL for browser links and the internal base URL (falling back to external) for internal and plugin links. Signed links SHALL require a valid signature within the configured access timeout. Internal fetches of valid standard Dify-signed links SHALL read directly from storage without HTTP loopback, while other URLs SHALL route through the SSRF proxy. Runtime resolution SHALL enforce workspace and end-user isolation.

#### Scenario: Internal versus external link generation and re-signing

- **GIVEN** distinct external and internal file base URLs are configured
- **WHEN** a managed file is passed to a plugin, returned to a browser client, or re-signed in a stored message for external display
- **THEN** plugins receive a signed link rooted at the internal base URL, browsers receive a signed link rooted at the external base URL, opaque managed file references remain backward-compatible with legacy raw UUIDs, and message re-signing refreshes legitimately signed expired links while ignoring forged links

#### Scenario: Expired, tampered, or cross-tenant access is denied

- **GIVEN** a signed file link or a runtime file lookup
- **WHEN** the timestamp exceeds the configured access timeout, the signature or parameters are altered, signature parameters are missing, a scoped authorization nonce fails live verification, or a caller resolves a file belonging to another workspace or ungranted end-user
- **THEN** general upload-preview surfaces deny invalid or expired links with an opaque not-found failure, tool-file downloads and signed plugin uploads reject invalid or expired links as forbidden, missing signature parameters fail validation, and cross-tenant or unauthorized end-user lookups fail without returning file bytes

#### Scenario: Loopback short-circuit, SSRF proxying, and multimodal delivery

- **GIVEN** an internal workflow, tool, or model invocation reading a file
- **WHEN** fetching a valid standard Dify-signed link versus a scoped external-agent link, an invalid/expired Dify link, or a third-party URL, or serializing a file for a multimodal model
- **THEN** valid standard Dify-signed links load directly from storage without HTTP loopback, scoped external-agent links and invalid/expired Dify links fall through to the SSRF proxy alongside third-party URLs (with request-scoped cookies), and multimodal inputs send files as base64 (default) or external URLs per deployment configuration

### Requirement: Managed file references lifecycle

The system SHALL emit opaque canonical file references (`dify-file-ref:` prefix) across managed upload and tool file producers, validate reference ownership on persistence, resolve references within workspace scope for internal consumers, and expose signed links or scoped tokens rather than raw storage keys to external consumers.

#### Scenario: Reference generation across managed file producers

- **GIVEN** a managed file produced as a workspace upload (user uploads, remote URLs, online datasources, or extracted knowledge segment attachments) or a workspace tool file (tool/plugin outputs, workflow-node binary outputs, signed plugin uploads, inbound webhooks, or agent sandbox exports)
- **WHEN** a workflow, runtime, or agent-facing file reference is constructed
- **THEN** the system emits an opaque canonical `dify-file-ref:` reference encoding the record identity (wrapping legacy raw UUIDs into canonical format when constructing agent runtime requests)

#### Scenario: Storage and write-time persistence validation

- **GIVEN** a workflow or application payload persisted for a workspace containing an explicit upload reference, an untyped canonical reference in execution results, or a Markdown/HTML file-preview link in free text
- **WHEN** the payload is validated and stored
- **THEN** explicit upload references and canonical references in configs or inputs fail persistence unless they resolve to an upload file owned by the workspace
- **AND** untyped canonical references in workflow or node execution results succeed if they resolve to either an upload file or a tool file owned by the workspace, while missing or cross-workspace IDs fail persistence
- **AND** free-text preview links are tolerated when missing or unowned rather than failing the write

#### Scenario: Internal consumption

- **GIVEN** an internal consumer (workflow node, RAG retrieval, plugin, or agent sandbox) resolving a canonical `dify-file-ref:` reference, a malformed `dify-file-ref:` value, or a legacy raw record UUID
- **WHEN** the reference is resolved for internal execution or download
- **THEN** canonical-only contracts (such as agent file export and download) accept only valid canonical references and reject raw UUIDs and malformed canonical-prefixed values
- **AND** backward-compatible internal resolvers accept both valid canonical references and historical raw UUIDs while rejecting malformed canonical-prefixed values, resolving bytes within workspace and end-user scope (via direct storage reads or internal/sandbox signed links)

#### Scenario: External consumption

- **GIVEN** a managed file referenced in a response, message, or download exposed to an external client (browser, WebApp, Service API, OpenAPI, or deployed app)
- **WHEN** the file is serialized or fetched externally
- **THEN** external clients receive signed external URLs (re-signed on message serialization) or surface-specific tokens rather than raw storage keys, and external fetches enforce signature, expiration, workspace/end-user authorization, and active-content hardening

### Requirement: Harden file delivery against active-content attacks

Signed file-preview, tool-download, workspace-logo, and Service API message-file preview surfaces SHALL prevent MIME sniffing and force active content (HTML, XML, XSL/XSLT, any `+xml` subtype, SVG, SVGZ, or missing MIME types) into sandboxed attachment downloads, except where inline `.svg` (never `.svgz`) is explicitly allowed under a script-free sandbox policy. Upload and message preview surfaces SHALL support byte-range requests for allowlisted media types.

#### Scenario: Active content is forced into a sandboxed download while passive attachments stay unaltered

- **GIVEN** an active-content file (HTML, XML, XSL/XSLT, `+xml`, SVGZ, or missing MIME type) or a passive file (such as a PDF) requested via a hardened file-delivery surface
- **WHEN** the response is returned
- **THEN** active content is forced to an opaque binary attachment download under a script-free sandbox policy with MIME sniffing disabled
- **AND** passive files disable MIME sniffing without adding a sandbox policy, and tool-file attachment downloads preserve their original media type

#### Scenario: Inline SVG is sandboxed only on permitted surfaces

- **GIVEN** a valid `.svg` image requested on a surface permitting inline SVG (image preview, workspace logo, or inline tool/Service API preview) versus general file preview or an explicit attachment download
- **WHEN** each response is returned
- **THEN** permitted surfaces serve the SVG inline under a script-free sandbox policy, while general file preview and explicit attachment downloads force an opaque binary attachment download

#### Scenario: Deployed-app file delivery restricts inline rendering without CSP

- **GIVEN** a file requested via deployed-app file delivery with a valid per-file token
- **WHEN** the file is a permitted raster image (PNG, JPEG, GIF, or WEBP) versus any other media type
- **THEN** MIME sniffing is disabled, permitted raster images render inline, and all other types are forced to an opaque binary attachment download without emitting a Content-Security-Policy

### Requirement: Enforce opt-in malware scanning before dataset ingestion

When malware scanning is enabled globally and on a dataset, uploaded files SHALL be scanned before indexing. A malware detection verdict SHALL always block ingestion, immediately delete the stored file without a quarantine bucket, and cache the infected verdict permanently per workspace, scanner, and file hash. Scanner authentication or quota errors SHALL always block without retry and mark the scanner in an error state.

#### Scenario: Infected file is blocked and immediately deleted

- **GIVEN** malware scanning is enabled for a dataset with uploaded-file sources
- **WHEN** the scanner detects malware in an uploaded file
- **THEN** ingestion is blocked, the stored file is deleted immediately, and subsequent uploads matching that workspace, scanner, and file hash are blocked from cache

#### Scenario: Clean verdict caching and policy-driven failure handling

- **GIVEN** an enabled dataset scan policy configuring block-or-allow behavior for unscannable and temporarily unavailable files (both defaulting to block)
- **WHEN** a scan returns clean, unscannable, temporarily unavailable, or an authentication/quota failure
- **THEN** clean verdicts are cached for the configured TTL, unscannable and transient failures follow the configured policy (retrying in-task and failing the document without re-queue if blocked), and authentication or quota failures always block without retry and mark the scanner in error

### Requirement: User-uploaded files lifecycle

User-uploaded files across upload surfaces (Console, WebApp, Service API, OpenAPI, Human-Input forms, deployed apps, and remote URL ingestion) SHALL share a validation policy, enforce surface-appropriate internal and external access controls, and be reclaimed safely via reference counting.

#### Scenario: Creation

- **GIVEN** an authenticated caller uploading a file directly or submitting a remote URL for ingestion
- **WHEN** the upload is validated against filename rules (rejecting `/` and `\`; truncating overly long filenames using the segment before the first dot plus extension), the extension blocklist, dataset document-type restrictions, and configured per-category size limits
- **THEN** valid direct uploads persist the file with an internal content hash and return file metadata, valid remote-URL uploads fetch through the SSRF proxy with bounded streaming and also return a signed external URL, and invalid filenames, blocked extensions, disallowed dataset types, or oversized uploads are rejected without writing to storage

#### Scenario: Internal and external access

- **GIVEN** a persisted user-uploaded file
- **WHEN** accessed internally or externally
- **THEN** internal workflows and plugins receive internal signed links or read directly from storage within workspace and end-user scope
- **AND** external previews require a valid signed link, Service API message-file preview requires an app token and verifies message ownership for that app, account avatar delivery requires Console authentication for the assigned avatar, deployed-app delivery requires a per-file token, and configured workspace logos are served publicly

#### Scenario: Cleanup

- **GIVEN** a stored user upload referenced by datasets, documents, segments, conversations, or apps
- **WHEN** a referencing record is deleted
- **THEN** reference-counted reclamation retains the file until its last reference is removed, and app deletion preserves account-owned uploads

### Requirement: Extracted document images lifecycle

Images extracted from uploaded documents during indexing SHALL be stored per workspace, exposed via signed preview links, and reclaimed via reference counting when knowledge resources are deleted.

#### Scenario: Creation

- **GIVEN** a PDF, Word, or Excel document containing embedded images is indexed
- **WHEN** extraction runs
- **THEN** embedded images are persisted per workspace (with cross-run deterministic deduplication for PDF, single-pass deduplication for Excel, and none for Word; markdown image downloads subject to their configured size cap)

#### Scenario: Internal and external access

- **GIVEN** a stored extracted document image
- **WHEN** accessed internally during multimodal indexing/retrieval or externally in document previews
- **THEN** internal RAG indexing and retrieval read the image directly within workspace scope, and external previews require a valid signed link

#### Scenario: Cleanup

- **GIVEN** deleted datasets, documents, or segments
- **WHEN** deletion runs
- **THEN** extracted images are reclaimed via reference counting, and temporary local extraction or batch-download archive files are removed on completion or error

### Requirement: Tool and online datasource files lifecycle

Files produced by tools, image-generation plugins, workflow nodes returning binary outputs, online datasources, and inbound webhooks SHALL be stored per workspace, served via internal or external signed links, and cleaned up according to their owning app or conversation lifecycle.

#### Scenario: Creation

- **GIVEN** a tool, image-generation plugin, workflow node, or online datasource returning binary bytes or a URL, or an inbound webhook file payload
- **WHEN** the file is ingested
- **THEN** binary payloads are stored directly and URLs are fetched (resolving standard Dify-signed URLs locally and external URLs through the SSRF proxy)

#### Scenario: Internal and external access

- **GIVEN** a persisted tool, datasource, or webhook file
- **WHEN** accessed internally or externally
- **THEN** plugins receive a signed link rooted at the internal base URL, external clients receive a signed link rooted at the external base URL, and delivery applies active-content hardening

#### Scenario: Cleanup

- **GIVEN** app-exclusive or conversation-linked tool files
- **WHEN** the owning app or conversation is deleted
- **THEN** conversation-linked tool files are deleted with the conversation, and app-exclusive end-user tool files are deleted when the app is deleted while account-owned files are preserved

### Requirement: Signed plugin runtime uploads lifecycle

Signed plugin runtime uploads SHALL authenticate each upload request using a signed URL before persisting bytes as a workspace tool file.

#### Scenario: Creation

- **GIVEN** a plugin runtime upload request carrying signed parameters
- **WHEN** the request is validated
- **THEN** the system verifies the signature, expiration, owning user existence, and any signed maximum-size constraint, rejecting invalid, expired, or oversized requests without writing to storage

#### Scenario: Internal and external access and cleanup

- **GIVEN** an accepted plugin runtime upload
- **WHEN** accessed or cleaned up
- **THEN** it follows the same internal/external signed-link access and app/conversation cleanup rules as other tool files

### Requirement: Model-created files and transient audio lifecycle

Multimodal language model image outputs SHALL be persisted per workspace and attached to assistant messages, whereas Text-to-Speech (TTS) outputs and Speech-to-Text (STT) inputs SHALL remain transient in memory without writing to persistent storage.

#### Scenario: Creation

- **GIVEN** a multimodal model returning an image (by URL or base64), a TTS request, or an STT upload
- **WHEN** processed
- **THEN** model-generated images are persisted without a conversation binding and linked to the assistant message, TTS streams audio directly without storage writes, and STT validates an audio media type and its maximum in-memory size limit (rejecting oversized or unsupported audio before invoking the model)

#### Scenario: Internal and external access

- **GIVEN** a persisted multimodal model image
- **WHEN** accessed internally or returned in an assistant message to external clients
- **THEN** internal consumers resolve it within workspace scope and external clients receive a fresh external signed link re-signed on message serialization

#### Scenario: Cleanup

- **GIVEN** persisted multimodal model images or transient audio buffers
- **WHEN** conversations or apps are deleted, or audio requests finish
- **THEN** conversation deletion does not reclaim model images, app deletion removes end-user-generated model images while retaining account-owned ones, and transient TTS/STT buffers are discarded when the request completes

### Requirement: Agent configuration files lifecycle

Agent configuration files SHALL reference existing workspace-owned files across version-scoped configurations (with authoring, validation, and write-guard behavior owned by `agent-v2-config-assets`) without duplicating or deleting underlying files when references change.

#### Scenario: Creation

- **GIVEN** a configuration file update validated under `agent-v2-config-assets`
- **WHEN** saved on a configuration version
- **THEN** the configuration stores version-scoped references to existing workspace files without duplicating stored bytes

#### Scenario: Internal and external access

- **GIVEN** an agent configuration version with referenced files
- **WHEN** accessed internally by an agent runtime or externally via Console preview/download
- **THEN** available files are served within the authorized workspace and version scope, references marked missing at DSL/package import time fail preview or download as missing, and files whose backing record disappears later fail preview or download as not found

#### Scenario: Cleanup

- **GIVEN** a configuration file reference removed or replaced in a draft
- **WHEN** the configuration is updated
- **THEN** only the reference is removed and the underlying stored file is left intact so other versions or snapshots remain unaffected

### Requirement: Skill files lifecycle

Workspace reusable skills and directly attached agent skills SHALL store immutable normalized skill archives per workspace, with package validation, normalization, and runtime resolution precedence owned by `agent-v2-skills`.

#### Scenario: Creation

- **GIVEN** a directly attached skill archive or a workspace skill draft published under `agent-v2-skills`
- **WHEN** persisted
- **THEN** workspace drafts store inline text or referenced files, and every directly attached skill or published workspace skill version is stored as an immutable archive with a manifest and content hash

#### Scenario: Internal and external access

- **GIVEN** an agent bound to workspace skills and directly attached skills, or a Console user exporting a skill
- **WHEN** accessed internally at runtime or externally via export
- **THEN** runtime resolution follows the published-only and precedence rules in `agent-v2-skills`, and workspace skill exports serve the authorized workspace archive

#### Scenario: Cleanup

- **GIVEN** a workspace skill that is deleted
- **WHEN** deletion runs
- **THEN** the skill's database records are removed so runtime resolution omits the deleted skill, while its archived files remain in storage and are excluded from automated orphan reclamation

### Requirement: Agent-created files lifecycle

Agent-created files exported from sandboxes SHALL be uploaded via signed requests as workspace tool files, managed files imported by agents SHALL resolve through the sandbox file base URL, and Console inspection of agent or workflow-node sandboxes SHALL follow `agent-v2-sandbox`.

#### Scenario: Creation

- **GIVEN** an agent exporting a file created during execution
- **WHEN** the export runs
- **THEN** the file is uploaded via a signed upload request as a managed workspace file and returns a canonical file reference plus an optional external download link, while unexported files remain only in the active execution workspace until retirement

#### Scenario: Internal and external access

- **GIVEN** an agent downloading a managed file or a Console user inspecting an agent or workflow-node sandbox
- **WHEN** download or inspection runs
- **THEN** agent downloads resolve managed links through the sandbox file base URL (passing validated remote URLs unchanged) with sanitized, deduplicated filenames, and Console listing, reading, and downloading follow the context-isolation, file-safety, and signed-attachment rules in `agent-v2-sandbox`

#### Scenario: Cleanup

- **GIVEN** a completed workflow run or retired agent workspace
- **WHEN** workspace retirement and scheduled collection run
- **THEN** retired execution workspaces are collected and removed, while exported files follow tool-file cleanup rules

### Requirement: Transient file transfers lifecycle

OpenAPI and CLI transient file transfers SHALL park single files or validated ZIP folders behind a query-parameter transfer token verified against a one-way digest, enforcing configured TTL, size, per-owner eviction, and concurrency caps.

#### Scenario: Creation

- **GIVEN** an OpenAPI or CLI caller creating a transient file transfer
- **WHEN** validated against configured size, per-owner (evicting expired then oldest), and concurrency caps
- **THEN** valid single files or ZIP folders are parked with the secret transfer token stored only as a one-way digest, while oversized or invalid ZIP payloads are rejected

#### Scenario: Internal and external access

- **GIVEN** a parked transient transfer
- **WHEN** uploaded to or downloaded from by an external CLI/API caller or consumed internally by an operation
- **THEN** external access requires the matching query-parameter transfer token verified in constant time before TTL expiration

#### Scenario: Cleanup

- **GIVEN** expired or orphaned transient transfers
- **WHEN** scheduled retention sweeps run
- **THEN** expired transfers and orphaned transfer files are purged from storage
