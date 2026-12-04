# File Handling

## Purpose

Define the observable behavior of how files are handled in Dify: file storage organization, internal versus external file access, active-content delivery hardening, opt-in malware scanning, and the creation, storage, access, and cleanup lifecycle for every user, tool, model, knowledge, agent, skill, and transfer file type. Agent V2 authoring, skill validation and precedence, sandbox inspection, and KnowledgeFS query contracts are owned by `agent-v2-config-assets`, `agent-v2-skills`, `agent-v2-sandbox`, and `agent-v2-backend-knowledge-fs` and are cross-referenced here rather than duplicated.

## Requirements

### Requirement: Organize managed files in storage

The system SHALL select primary file storage from configuration (defaulting to OpenDAL on the local filesystem, with `local` as a deprecated alias) and reject unsupported backends on load. Storage-level presigned URLs SHALL work only on S3-compatible storage. Persisted files SHALL follow deterministic domain directories, isolating workspace files under `{tenant_id}` and separating deployment-scoped transfers.

#### Scenario: Storage backend selection

- **GIVEN** a deployment configuring its primary file storage
- **WHEN** no backend is specified, a supported local or cloud object-storage backend is configured, or an unsupported backend is configured
- **THEN** the default selects OpenDAL on the local filesystem (with `local` as a deprecated alias), supported backends initialize normally, unsupported backends fail with a configuration error, and storage-level presigned URLs fail as unsupported on non-S3 backends

#### Scenario: Managed file directory tree

- **GIVEN** a deployment handling all Dify file categories
- **WHEN** enumerating managed files in primary storage
- **THEN** files follow this directory tree:

```text
<primary-storage-root>/
├── upload_files/{tenant_id}/{uuid}.{ext}       # User uploads, remote uploads, extracted/generated text, KnowledgeFS staged uploads & query images, IM avatars, imported agent files & icons
├── image_files/{tenant_id}/{uuid}.{ext}        # Images extracted from uploaded documents during indexing
├── tools/{tenant_id}/{uuid}.{ext}              # Tool outputs, online datasource files, webhook payloads, signed plugin uploads, multimodal model images, agent-exported files, normalized skill archives
├── knowledge-fs/
│   ├── objects/{logical_key}                   # KnowledgeFS objects (workspace-scoped in logical key)
│   └── object-metadata/{prefix}/{hash}.json    # KnowledgeFS metadata sidecars
└── file_transfers/{transfer_id}                # Short-lived parked file transfers (deployment-scoped)
```

### Requirement: Separate internal and external file access with signed links

The system SHALL use the configured external file base URL for browser links and the configured internal base URL (falling back to external) for internal and plugin links. Signed links SHALL require a valid signature within the configured access timeout. Internal fetches of valid standard Dify-signed links SHALL read directly from storage without HTTP loopback, while other URLs SHALL route through the SSRF proxy. Runtime file resolution SHALL enforce workspace and end-user isolation.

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

### Requirement: Enforce opt-in malware scanning before knowledge ingestion

When malware scanning is enabled globally and on a dataset or KnowledgeFS space, uploaded files SHALL be scanned before ingestion. A malware detection verdict SHALL always block ingestion, immediately delete the stored file without a quarantine bucket, and cache the infected verdict permanently per workspace, scanner, and file hash. Scanner authentication or quota errors SHALL always block without retry and mark the scanner in an error state.

#### Scenario: Infected file is blocked and immediately deleted

- **GIVEN** malware scanning is enabled for a dataset (uploaded-file sources) or KnowledgeFS space
- **WHEN** the scanner detects malware in a file
- **THEN** ingestion is blocked, the stored file is deleted immediately, and subsequent uploads matching that workspace, scanner, and file hash are blocked from cache

#### Scenario: Clean verdict caching and policy-driven failure handling

- **GIVEN** an enabled scan policy configuring block-or-allow behavior for unscannable and temporarily unavailable files (both defaulting to block)
- **WHEN** a scan returns clean, unscannable, temporarily unavailable, or an authentication/quota failure
- **THEN** clean verdicts are cached for the configured clean-verdict TTL, unscannable and transient failures follow the configured policy (with dataset indexing retrying in-task and failing the document without re-queue if blocked, and synchronous KnowledgeFS claims returning a retryable scan-pending error), and authentication or quota failures always block without retry and mark the scanner in error

### Requirement: User-uploaded files lifecycle

User-uploaded files across upload surfaces (Console, WebApp, Service API, OpenAPI, Human-Input forms, deployed apps, and remote URL ingestion) SHALL share a validation policy, persist under `upload_files/{tenant_id}/`, enforce surface-appropriate delivery controls, and be reclaimed safely via reference counting.

#### Scenario: Creation

- **GIVEN** an authenticated caller uploading a file directly or submitting a remote URL for ingestion
- **WHEN** the upload is validated against filename rules (rejecting `/` and `\`; truncating overly long filenames using the segment before the first dot plus extension), the extension blocklist, dataset document-type restrictions, and configured per-category size limits
- **THEN** valid direct uploads succeed and return file metadata, valid remote-URL uploads fetch through the SSRF proxy with bounded streaming and also return a signed access URL, and invalid filenames, blocked extensions, disallowed dataset types, or oversized uploads are rejected without writing to storage

#### Scenario: Storage

- **GIVEN** a validated user upload or remote-fetched file
- **WHEN** persisted
- **THEN** bytes are stored under `upload_files/{tenant_id}/{uuid}.{ext}` (using an independent storage UUID, except reserved uploads and agent-package imports which reuse the record identifier) with a content hash recorded internally and an optional source URL

#### Scenario: Access

- **GIVEN** a persisted user-uploaded file
- **WHEN** accessed externally or internally
- **THEN** general previews require a valid signed link, Service API message-file preview requires an app token and verifies message ownership for that app, account avatar delivery requires Console authentication for the assigned avatar, deployed-app delivery requires a per-file token, and configured workspace logos are served publicly

#### Scenario: Cleanup

- **GIVEN** a stored user upload referenced by datasets, documents, segments, conversations, or apps
- **WHEN** a referencing record is deleted
- **THEN** reference-counted reclamation retains the file until its last reference is removed, and app deletion preserves account-owned uploads

### Requirement: Extracted document images and KnowledgeFS files lifecycle

Images extracted from uploaded documents during indexing and KnowledgeFS document files SHALL isolate workspace data, delegate KnowledgeFS agent access to `agent-v2-backend-knowledge-fs`, and clean up files when knowledge resources are deleted or expire.

#### Scenario: Creation

- **GIVEN** document indexing or a KnowledgeFS file upload
- **WHEN** files are extracted or staged
- **THEN** embedded images from PDF, Word, and Excel documents are extracted (with cross-run deterministic deduplication for PDF, single-pass deduplication for Excel, and none for Word; markdown image downloads subject to their configured size cap), and KnowledgeFS enforces allowed staged-upload document types, optional malware scanning, and its maximum object size limit

#### Scenario: Storage

- **GIVEN** extracted document images or KnowledgeFS files
- **WHEN** persisted in primary storage
- **THEN** extracted images are stored under `image_files/{tenant_id}/{uuid}.{ext}`, KnowledgeFS staged uploads and query images under `upload_files/{tenant_id}/{uuid}.{ext}`, and KnowledgeFS objects and metadata sidecars under `knowledge-fs/objects/` and `knowledge-fs/object-metadata/`

#### Scenario: Access

- **GIVEN** stored extracted images or KnowledgeFS files
- **WHEN** accessed by users or agents
- **THEN** extracted images are served via signed preview links, and KnowledgeFS documents and vision-gated image evidence follow the read-only `/knowledge` virtual namespace and budget rules defined in `agent-v2-backend-knowledge-fs`

#### Scenario: Cleanup

- **GIVEN** deleted datasets, documents, segments, or expired KnowledgeFS staged uploads
- **WHEN** deletion or scheduled cleanup runs
- **THEN** extracted images are reclaimed via reference counting, expired KnowledgeFS staged uploads are cleaned up, and temporary local extraction or batch-download ZIP files are removed on completion or error

### Requirement: Tool and online datasource files lifecycle

Files produced by tools, image-generation plugins, online datasources, and inbound webhooks SHALL be persisted under `tools/{tenant_id}/`, served via signed links, and cleaned up according to their owning app or conversation lifecycle.

#### Scenario: Creation

- **GIVEN** a tool, image-generation plugin, or online datasource returning binary bytes or a URL, or an inbound webhook file payload
- **WHEN** the file is ingested
- **THEN** binary payloads are stored directly and URLs are fetched (resolving Dify-signed URLs locally and external URLs through the SSRF proxy)

#### Scenario: Storage

- **GIVEN** validated tool, online datasource, or webhook files
- **WHEN** persisted in primary storage
- **THEN** bytes are stored under `tools/{tenant_id}/{uuid}.{ext}`

#### Scenario: Access

- **GIVEN** a persisted tool, datasource, or webhook file
- **WHEN** accessed by internal services, plugins, or external clients
- **THEN** access requires a valid signed link rooted at the internal base URL for plugins or the external base URL for browsers, with active-content hardening applied

#### Scenario: Cleanup

- **GIVEN** app-exclusive or conversation-linked tool files
- **WHEN** the owning app or conversation is deleted
- **THEN** conversation-linked tool files are deleted with the conversation, and app-exclusive end-user tool files are deleted when the app is deleted while account-owned files are preserved

### Requirement: Signed plugin runtime uploads lifecycle

Signed plugin runtime uploads SHALL authenticate each upload request using a signed URL before persisting bytes under `tools/{tenant_id}/`.

#### Scenario: Creation

- **GIVEN** a plugin runtime upload request carrying signed parameters
- **WHEN** the request is validated
- **THEN** the system verifies the signature, expiration, owning user existence, and any signed maximum-size constraint, rejecting invalid, expired, or oversized requests without writing to storage

#### Scenario: Storage, access, and cleanup

- **GIVEN** an accepted plugin runtime upload
- **WHEN** persisted, accessed, or cleaned up
- **THEN** it is stored under `tools/{tenant_id}/{uuid}.{ext}` and follows the same signed-link access and app/conversation cleanup rules as other tool files

### Requirement: Model-created files and transient audio lifecycle

Multimodal language model image outputs SHALL be persisted under `tools/{tenant_id}/` and attached to assistant messages, whereas Text-to-Speech (TTS) outputs and Speech-to-Text (STT) inputs SHALL remain transient in memory without writing to persistent storage.

#### Scenario: Creation

- **GIVEN** a multimodal model returning an image (by URL or base64), a TTS request, or an STT upload
- **WHEN** processed
- **THEN** model-generated images are persisted without a conversation binding and linked to the assistant message, TTS streams audio directly without storage writes, and STT validates an audio media type and its maximum in-memory size limit (rejecting oversized or unsupported audio before invoking the model)

#### Scenario: Storage

- **GIVEN** model-created media
- **WHEN** handled by the runtime
- **THEN** multimodal model images are stored under `tools/{tenant_id}/{uuid}.{ext}`, while TTS and STT audio are never written to object storage

#### Scenario: Access

- **GIVEN** a persisted multimodal model image
- **WHEN** the assistant message is returned to clients
- **THEN** the image is exposed via a fresh external signed link (re-signed on message serialization)

#### Scenario: Cleanup

- **GIVEN** persisted multimodal model images or transient audio buffers
- **WHEN** conversations or apps are deleted, or audio requests finish
- **THEN** conversation deletion does not reclaim model images, app deletion removes end-user-generated model images while retaining account-owned ones, and transient TTS/STT buffers are discarded when the request completes

### Requirement: Agent configuration files lifecycle

Agent configuration files SHALL reference workspace-owned files under `upload_files/{tenant_id}/` or `tools/{tenant_id}/` across version-scoped configurations (with authoring, validation, and write-guard behavior owned by `agent-v2-config-assets`) without deleting underlying blobs when references are removed.

#### Scenario: Creation and storage

- **GIVEN** a configuration file update validated under `agent-v2-config-assets`
- **WHEN** saved on a configuration version
- **THEN** the configuration stores version-scoped references to existing workspace files under `upload_files/{tenant_id}/` or `tools/{tenant_id}/` without duplicating blobs

#### Scenario: Access

- **GIVEN** an agent configuration version with referenced files
- **WHEN** inspected, previewed, or downloaded
- **THEN** available files are served within the authorized workspace and version scope, references marked missing at DSL/package import time fail preview or download as missing, and files whose backing record disappears later fail preview or download as not found

#### Scenario: Cleanup

- **GIVEN** a configuration file reference removed or replaced in a draft
- **WHEN** the configuration is updated
- **THEN** only the reference is removed and the underlying stored file is left intact so other versions or snapshots remain unaffected

### Requirement: Skill files lifecycle

Workspace reusable skills and directly attached agent skills SHALL store normalized `.zip` archives as immutable files under `tools/{tenant_id}/`, with package validation, normalization, and runtime resolution precedence owned by `agent-v2-skills`.

#### Scenario: Creation and storage

- **GIVEN** a directly attached skill archive or a workspace skill draft published under `agent-v2-skills`
- **WHEN** persisted
- **THEN** workspace drafts store inline text or referenced tool files, and every directly attached skill or published workspace skill version is stored as an immutable `.zip` archive under `tools/{tenant_id}/{uuid}.{ext}` with a manifest and content hash

#### Scenario: Access

- **GIVEN** an agent bound to workspace skills and directly attached skills
- **WHEN** skills are resolved at runtime
- **THEN** skill availability, published-only resolution, and precedence follow `agent-v2-skills`

#### Scenario: Cleanup

- **GIVEN** a workspace skill that is deleted
- **WHEN** deletion runs
- **THEN** the skill's database records are removed so runtime resolution omits the deleted skill, while its archived blobs remain in `tools/{tenant_id}/` and are excluded from automated orphan reclamation

### Requirement: Agent-created files lifecycle

Agent-created files exported from sandboxes SHALL be uploaded via signed requests into `tools/{tenant_id}/`, managed files imported by agents SHALL resolve through the sandbox file base URL, and Console inspection of agent or workflow-node sandboxes SHALL follow the context-isolation and safety rules owned by `agent-v2-sandbox`.

#### Scenario: Creation and storage

- **GIVEN** an agent exporting a file created during execution
- **WHEN** the export runs
- **THEN** the file is uploaded via a signed upload request into `tools/{tenant_id}/{uuid}.{ext}` and returns a canonical file reference plus an optional external download link, while unexported files remain only in the active execution workspace until retirement

#### Scenario: Access

- **GIVEN** an agent downloading a managed file or a Console user inspecting an agent or workflow-node sandbox
- **WHEN** download or inspection runs
- **THEN** agent downloads resolve managed links through the sandbox file base URL (passing validated remote URLs unchanged) with sanitized, deduplicated filenames, and Console listing, reading, and downloading follow the context-isolation, file-safety, and signed-attachment rules in `agent-v2-sandbox`

#### Scenario: Cleanup

- **GIVEN** a completed workflow run or retired agent workspace
- **WHEN** workspace retirement and scheduled collection run
- **THEN** retired execution workspaces are collected and removed, while exported files follow tool-file lifecycle rules

### Requirement: Transient file transfers lifecycle

OpenAPI and CLI transient file transfers SHALL park single files or validated ZIP folders under `file_transfers/{transfer_id}` guarded by a query-parameter transfer token verified against a one-way digest, enforcing configured TTL, size, per-owner eviction, and concurrency caps.

#### Scenario: Creation and storage

- **GIVEN** an OpenAPI or CLI caller creating a transient file transfer
- **WHEN** validated against configured size, per-owner (evicting expired then oldest), and concurrency caps
- **THEN** valid single files or ZIP folders are stored under `file_transfers/{transfer_id}` with the secret transfer token stored only as a one-way digest, while oversized or invalid ZIP payloads are rejected

#### Scenario: Access and cleanup

- **GIVEN** a parked transient transfer
- **WHEN** accessed before expiry or swept after expiry
- **THEN** access requires the matching query-parameter transfer token verified in constant time before TTL expiration, and scheduled retention sweeps purge expired transfers and orphaned objects under `file_transfers/`
