# File Handling, Storage Organization, and Access Control

## Purpose

Define the observable behavior of file handling in Dify: shared storage backend and directory organization contracts, internal versus external access and security hardening rules, and the creation, storage, access, and cleanup lifecycle for every file category in the system. Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Configure file storage backends and directory organization

The system SHALL select its primary storage backend from configuration (local filesystem by default, or any supported cloud object-storage provider) and reject unsupported backends on load. Storage-level presigned URLs SHALL be supported only on S3-compatible storage. Workflow run archives and plugin artifacts SHALL use isolated backends, and persisted files SHALL follow deterministic domain directories with tenant isolation (`{tenant_id}`) for workspace data.

#### Scenario: Storage backend selection and isolation

- **GIVEN** a deployment configuring its storage backends
- **WHEN** no primary storage backend is specified, a supported backend is configured (OpenDAL, legacy local alias, Amazon S3, Aliyun OSS, Azure Blob, Baidu OBS, ClickZetta Volume, Google Cloud Storage, Huawei OBS, Oracle OCI, Supabase, Tencent COS, or Volcengine TOS), or an unsupported backend is configured
- **THEN** the default selects local filesystem storage, supported backends initialize normally, unsupported backends fail with a configuration error, storage-level presigned URLs fail on non-S3 backends, and workflow archive storage and plugin storage remain isolated from primary storage

#### Scenario: Primary storage directory tree

- **GIVEN** a deployment operating across all Dify features
- **WHEN** enumerating all files persisted in primary storage
- **THEN** workspace-scoped and deployment-scoped files follow this directory tree:

```text
<primary-storage-root>/
├── upload_files/{tenant_id}/{id}.{ext}                     # User uploads, remote uploads, extracted/generated text, offloaded workflow variables & node I/O, KnowledgeFS staged uploads & query images, IM avatars, imported agent files & icons
├── image_files/{tenant_id}/{id}.{ext}                      # Images extracted from uploaded documents during indexing
├── tools/{tenant_id}/{id}.{ext}                            # Tool outputs, multimodal model-generated images, webhook/plugin uploads, agent-exported files, URL-fetched datasource files, normalized skill archives
├── datasources/{tenant_id}/{id}.{ext}                      # Raw files fetched by online datasource integrations
├── privkeys/{tenant_id}/private.pem                        # Per-tenant private keys (local key management)
├── keyword_files/{tenant_id}/{dataset_id}.txt              # File-backed dataset keyword indexes
├── website_files/{tenant_id}/{provider}/{instance}/
│   ├── {job}.json                                          # Website crawl caches
│   └── {job}.receipt.json                                  # Crawl ownership receipts
├── evaluation_results/{tenant_id}/{id}.xlsx                # Evaluation run spreadsheet reports
├── telemetry/{tenant_id}/{event_id}.json                   # Offloaded enterprise telemetry payloads (> 1 MB)
├── knowledge_fs/
│   └── initial_source_previews/{tenant_id}/{account_id}/{job_id}/{url_hash}.md  # Temporary KnowledgeFS source previews
├── free_plan_tenant_expired_logs/{tenant_id}/{table}/{date}-{timestamp}.json    # Archived expired free-plan records
├── knowledge-fs/
│   ├── objects/{logical_key}                               # KnowledgeFS objects (max 64 MiB; tenant-scoped in logical key)
│   └── object-metadata/{prefix}/{hash}.json                # KnowledgeFS metadata sidecars
├── file_transfers/{transfer_id}                            # Short-lived parked file transfers
├── triggers/
│   ├── {request_id}.raw                                    # Inbound plugin trigger raw requests
│   └── {request_id}.payload                                # Inbound plugin trigger parsed payloads
├── trace_payloads/{YYYY-MM-DD}/
│   ├── events/{event_id}.json                              # Offloaded trace events (> 256 KB)
│   └── exports/{id}.json                                   # Trace retry export payloads
├── ops_trace/{app_id}/{file_id}.json                       # Retired legacy trace payloads (drain/cleanup only)
├── workflow-state-{id}.json                                # Paused workflow execution state
├── .dify_secret_key                                        # Auto-generated fallback signing key
└── {relative_name}.jsonl.gz                                # CLI conversation exports (cloud-storage export mode)
```

#### Scenario: Archive storage and plugin storage directory trees

- **GIVEN** a deployment using workflow run archiving and plugins
- **WHEN** enumerating files in archive storage and plugin storage
- **THEN** archive storage and plugin storage follow these directory trees:

```text
<archive-storage-root>/
├── workflow-runs/v2/tenant_prefix={prefix}/tenant_id={tenant_id}/year={YYYY}/month={MM}/
│   └── ...                                                 # Archived run bundles and manifests
└── {download_root}/tenant_prefix={prefix}/tenant_id={tenant_id}/year={YYYY}/month={MM}/{download_id}/
    └── {execution_id}.zip                                  # Prepared archive export downloads

<plugin-storage-root>/
├── {installed_plugins_root}/{plugin_unique_id}             # Installed plugins (global)
├── {package_cache_root}/{plugin_unique_id}                 # Cached plugin packages (global)
├── {media_cache_root}/{sha256}.{ext}                       # Cached plugin media assets (global)
└── {persistence_root}/{tenant_id}/{plugin_checksum}/{key}  # Tenant-isolated plugin key-value storage (default 100 MB quota)
```

### Requirement: Separate internal and external file access with signed links

The system SHALL use the external file base URL for browser links and the internal base URL (falling back to external) for internal and plugin links. Signed links SHALL require a valid signature within the access timeout (default 300s). Internal fetches of valid Dify-signed links SHALL read directly from storage without HTTP loopback, while external URLs SHALL route through the SSRF proxy. Runtime file resolution SHALL enforce workspace and end-user isolation.

#### Scenario: Internal versus external link generation and re-signing

- **GIVEN** distinct external and internal file base URLs are configured
- **WHEN** a managed file is passed to a plugin, returned to a browser client, or re-signed in a stored message for external display
- **THEN** plugins receive a signed link rooted at the internal base URL, browsers receive a signed link rooted at the external base URL, opaque managed file references remain backward-compatible with legacy raw UUIDs, and message re-signing refreshes legitimately signed expired links while ignoring forged links

#### Scenario: Expired, tampered, or cross-tenant access is denied

- **GIVEN** a signed file link or a runtime file lookup
- **WHEN** the timestamp exceeds the access timeout, the signature or parameters are altered, a scoped authorization nonce fails live verification, or a caller resolves a file belonging to another workspace or ungranted end-user
- **THEN** access is denied (`403` for invalid/expired signed links; resolution failure without returning bytes for cross-tenant or unauthorized end-user lookups)

#### Scenario: Loopback short-circuit, SSRF proxying, and multimodal delivery

- **GIVEN** an internal workflow, tool, or model invocation reading a file
- **WHEN** fetching a valid Dify-signed link versus a third-party URL, or serializing a file for a multimodal model
- **THEN** valid Dify-signed links load directly from storage without HTTP loopback, third-party URLs route through the SSRF proxy with request-scoped cookies and bounded response reading, and multimodal inputs send files as base64 (default) or external URLs per deployment configuration

### Requirement: Harden file delivery against active-content attacks

All file preview and download responses SHALL emit `X-Content-Type-Options: nosniff` and harden active content (HTML, XML, SVG, SVGZ, or missing MIME types) by forcing sandboxed attachment downloads except where inline `.svg` (never `.svgz`) is explicitly allowed under a script-free sandbox Content-Security-Policy. Audio and video previews SHALL advertise byte-range support (`Accept-Ranges: bytes`).

#### Scenario: HTML and attachment downloads are forced into a sandbox

- **GIVEN** an uploaded HTML, XML, SVGZ, or missing-MIME file requested via a valid preview link, or any file requested as an explicit attachment download
- **WHEN** the response is returned
- **THEN** headers include `X-Content-Type-Options: nosniff`, `Content-Type: application/octet-stream`, `Content-Disposition: attachment`, and `Content-Security-Policy: default-src 'none'; sandbox`

#### Scenario: Inline SVG is sandboxed only on permitted endpoints

- **GIVEN** a valid `.svg` image requested on an endpoint that permits inline SVG (image preview, workspace logo, or inline tool/Service API preview) versus general file preview or an attachment download
- **WHEN** each response is returned
- **THEN** permitted endpoints serve `image/svg+xml` inline with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox`, while general file preview and attachment downloads force `application/octet-stream` downloads

### Requirement: Enforce opt-in malware scanning before knowledge ingestion

When malware scanning is enabled globally and on a dataset or KnowledgeFS space, files SHALL be scanned before ingestion. A malware detection verdict SHALL always block ingestion, immediately delete the stored file without a quarantine bucket, and cache the infected verdict permanently per workspace, scanner, and file hash. Scanner authentication or quota errors SHALL always block without retry and mark the scanner in an error state.

#### Scenario: Infected file is blocked and immediately deleted

- **GIVEN** malware scanning is enabled for a dataset or KnowledgeFS space
- **WHEN** the scanner detects malware in a file
- **THEN** ingestion is blocked, the stored file is deleted immediately, and subsequent uploads matching that workspace, scanner, and file hash are blocked from cache

#### Scenario: Clean verdict caching and policy-driven failure handling

- **GIVEN** an enabled scan policy configuring block-or-allow behavior for unscannable and temporarily unavailable files (both defaulting to block)
- **WHEN** a scan returns clean, unscannable, temporarily unavailable, or an authentication/quota failure
- **THEN** clean verdicts are cached for the configured TTL (default 24 hours), unscannable and transient failures follow the configured policy (retrying asynchronously for dataset indexing and returning retryable pending status for synchronous KnowledgeFS claims), and authentication or quota failures always block without retry and mark the scanner in error

### Requirement: User-uploaded files lifecycle

User-uploaded files across all upload surfaces (Console, WebApp, Service API, OpenAPI, Human-Input forms, deployed apps, and remote URL ingestion) SHALL share a single validation policy, persist under `upload_files/{tenant_id}/`, enforce surface-appropriate access controls on delivery, and be reclaimed safely via reference counting.

#### Scenario: Creation

- **GIVEN** an authenticated caller uploading a file directly or submitting a remote URL for ingestion
- **WHEN** the upload is validated against filename rules (rejecting `/` and `\`; truncating stems over 200 characters), the extension blocklist, dataset document-type restrictions, and category size limits (defaults: 15 MiB general, 10 MiB image, 50 MiB audio, 100 MiB video, 2 MiB chunk attachment, 50 MiB skill archive)
- **THEN** valid uploads succeed with status `201`, a content hash, and a signed access link (remote URLs fetched via the SSRF proxy with bounded streaming)
- **AND** invalid filenames or blocked extensions fail with `400`, disallowed dataset file types fail with `415`, and oversized uploads fail with `413` without writing to storage

#### Scenario: Storage

- **GIVEN** a validated user upload or remote-fetched file
- **WHEN** persisted
- **THEN** bytes are stored under `upload_files/{tenant_id}/{id}.{ext}` with a content hash and optional source URL

#### Scenario: Access

- **GIVEN** a persisted user-uploaded file
- **WHEN** accessed externally or internally
- **THEN** general previews require a valid signed link, Service API message-file preview requires an app token and verifies message ownership for that app, account avatar delivery requires Console authentication for the assigned avatar, deployed-app file delivery requires a per-file token and renders only PNG/JPEG/GIF/WEBP inline, and configured workspace logos are served publicly

#### Scenario: Cleanup

- **GIVEN** a stored user upload referenced by datasets, documents, segments, conversations, or apps
- **WHEN** a referencing record is deleted
- **THEN** reference-counted reclamation retains the file until its last reference is removed, and app deletion preserves account-owned uploads

### Requirement: Knowledge and document files lifecycle

Knowledge-domain files — extracted document images, dataset keyword indexes, website crawl caches and ownership receipts, and KnowledgeFS objects, staged uploads, and source previews — SHALL isolate workspace data, enforce KnowledgeFS read-only agent access, and clean up associated blobs when knowledge resources are deleted or expire.

#### Scenario: Creation

- **GIVEN** document indexing, website crawling, or KnowledgeFS upload and preview jobs
- **WHEN** artifacts are generated
- **THEN** embedded images from PDF, Word, and Excel documents are extracted with deterministic deduplication identity, file-backed keyword indexes are serialized per dataset, website crawls write cache and receipt pairs, KnowledgeFS staged uploads enforce allowed document types and optional malware scanning, and KnowledgeFS objects enforce a 64 MiB maximum size

#### Scenario: Storage

- **GIVEN** generated knowledge and document artifacts
- **WHEN** persisted in primary storage
- **THEN** extracted images are stored under `image_files/{tenant_id}/`, keyword indexes under `keyword_files/{tenant_id}/`, website crawl caches and receipts under `website_files/{tenant_id}/`, KnowledgeFS staged uploads and query images under `upload_files/{tenant_id}/`, KnowledgeFS source previews under `knowledge_fs/initial_source_previews/{tenant_id}/`, and KnowledgeFS objects and metadata sidecars under `knowledge-fs/objects/` and `knowledge-fs/object-metadata/`

#### Scenario: Access

- **GIVEN** stored knowledge and document files
- **WHEN** accessed by users or agents
- **THEN** extracted images are served via signed preview links, KnowledgeFS documents are exposed to agents exclusively as a read-only virtual `/knowledge` namespace within per-run budgets (rejecting stale space configurations with `409`), and KnowledgeFS image evidence is delivered out-of-band after hash verification only when the agent's model supports vision

#### Scenario: Cleanup

- **GIVEN** deleted datasets, documents, segments, or expired crawl/staging artifacts
- **WHEN** deletion or scheduled cleanup runs
- **THEN** extracted images are reclaimed via reference counting, dataset keyword indexes and unshared website crawl caches are deleted, unreferenced website crawl receipts older than 48 hours are swept, KnowledgeFS staged uploads expire after 24 hours, and temporary local extraction or batch-download ZIP files are removed on completion or error

### Requirement: Tool, datasource, and plugin runtime files lifecycle

Files produced by tools, image-generation plugins, webhooks, signed plugin runtime uploads, and online datasource integrations SHALL be persisted under tenant-scoped `tools/{tenant_id}/` or `datasources/{tenant_id}/` directories, served via signed links, and cleaned up when owning apps or conversations are deleted.

#### Scenario: Creation

- **GIVEN** a tool or plugin returning binary bytes or an image URL, an inbound webhook payload, a signed plugin runtime upload, or an online datasource returning raw file bytes
- **WHEN** the file is ingested
- **THEN** tool and webhook outputs are persisted (fetching Dify-signed URLs locally and external URLs via the SSRF proxy), signed plugin uploads verify signature, expiration, owning user, and any signed maximum-size cap (rejecting invalid requests without writing), and raw datasource payloads are persisted as datasource files

#### Scenario: Storage

- **GIVEN** validated tool, webhook, plugin, or datasource files
- **WHEN** persisted in primary storage
- **THEN** tool outputs, webhook payloads, plugin runtime uploads, and URL-fetched datasource files are stored under `tools/{tenant_id}/{id}.{ext}`, and raw online datasource files are stored under `datasources/{tenant_id}/{id}.{ext}`

#### Scenario: Access

- **GIVEN** a persisted tool or datasource file
- **WHEN** accessed by internal services, plugins, or external clients
- **THEN** access requires a valid signed link rooted at the internal base URL for plugins or the external base URL for browsers, applying active-content hardening (allowing sandboxed inline `.svg` unless downloaded as an attachment)

#### Scenario: Cleanup

- **GIVEN** app-exclusive tool files or conversation-linked tool files
- **WHEN** the owning app or conversation is deleted
- **THEN** app-exclusive and conversation-linked tool files are deleted from storage before database references are removed

### Requirement: Model-created files and transient audio lifecycle

Multimodal language model image outputs SHALL be persisted under `tools/{tenant_id}/` and attached to assistant messages, whereas Text-to-Speech (TTS) outputs and Speech-to-Text (STT) inputs SHALL remain transient in memory without writing to persistent storage.

#### Scenario: Creation

- **GIVEN** a multimodal model returning an image (by URL or base64), a TTS request, or an STT upload
- **WHEN** processed
- **THEN** model-generated images are persisted and linked to the assistant message, TTS streams audio directly over HTTP or server-sent events, and STT validates an audio MIME type and a 30 MiB maximum size in memory (rejecting oversized or unsupported audio before invoking the model)

#### Scenario: Storage

- **GIVEN** model-created media
- **WHEN** handled by the runtime
- **THEN** multimodal model images are stored under `tools/{tenant_id}/{id}.{ext}`, while TTS and STT audio are never written to object storage

#### Scenario: Access

- **GIVEN** a persisted multimodal model image
- **WHEN** the assistant message is returned to clients
- **THEN** the image is exposed via a fresh external signed link (re-signed on message serialization)

#### Scenario: Cleanup

- **GIVEN** multimodal model images or transient audio buffers
- **WHEN** owning apps or conversations are deleted, or audio requests finish
- **THEN** persisted model images follow tool-file cleanup on app or conversation deletion, and transient TTS/STT buffers are discarded immediately after the request completes

### Requirement: Agent configuration files lifecycle

Agent configuration files SHALL be version-scoped across immutable published snapshots, shared drafts, and personal owner-only build drafts, referencing workspace-owned files with single-segment filenames without deleting underlying blobs when references are removed.

#### Scenario: Creation

- **GIVEN** a Console batch update or an agent-initiated config write
- **WHEN** configuration files are added or updated
- **THEN** Console writes are permitted on shared drafts and owned build drafts but rejected (`403`) on published snapshots, agent-initiated writes are permitted exclusively on the caller's own build draft, and batch updates validate all entries atomically (rejecting cross-tenant files or filenames containing `/`, `\`, `.`, `..`, or control characters)

#### Scenario: Storage

- **GIVEN** accepted agent configuration file references
- **WHEN** saved on a configuration version
- **THEN** the configuration stores version-scoped references to existing workspace files under `upload_files/{tenant_id}/` or `tools/{tenant_id}/` without duplicating blobs

#### Scenario: Access

- **GIVEN** an agent configuration version with referenced files
- **WHEN** inspected, previewed, or downloaded
- **THEN** available files are served within the authorized workspace and version scope, while references whose underlying stored file no longer exists remain listed as missing and fail preview or download with `409`

#### Scenario: Cleanup

- **GIVEN** a configuration file reference removed or replaced in a draft
- **WHEN** the configuration is updated
- **THEN** only the reference is removed and the underlying stored file is left intact so other versions or snapshots are unaffected

### Requirement: Skill files lifecycle

Workspace reusable skills and directly attached agent skills SHALL validate and normalize `.zip` or `.skill` archives into immutable files under `tools/{tenant_id}/`, serving only published workspace skill versions at runtime with direct agent skills taking precedence by name.

#### Scenario: Creation

- **GIVEN** an uploaded `.zip` or `.skill` archive or a published workspace skill draft
- **WHEN** validated and normalized
- **THEN** archives within limits (50 MiB compressed, 200 MiB uncompressed, 5000 entries, 1 MiB `SKILL.md`) with valid UTF-8 YAML frontmatter (`name` in lowercase hyphenated format up to 64 characters, non-empty `description` up to 1024 characters) are normalized relative to the shallowest `SKILL.md`
- **AND** archives containing `..`, absolute paths, backslashes, null bytes, excessive uncompressed size, or invalid `SKILL.md` metadata are rejected without writing to storage

#### Scenario: Storage

- **GIVEN** a normalized skill archive or workspace skill draft
- **WHEN** persisted
- **THEN** workspace drafts store inline text or referenced tool files, and every directly attached skill or published workspace skill version is stored as an immutable `.zip` archive under `tools/{tenant_id}/{id}.{ext}` with a manifest and content hash

#### Scenario: Access

- **GIVEN** an agent bound to workspace skills and directly attached skills
- **WHEN** skills are resolved at runtime
- **THEN** workspace skills resolve exclusively to their latest published version (never unpublished drafts) and directly attached skills override same-named workspace skills

#### Scenario: Cleanup

- **GIVEN** a workspace skill that is deleted
- **WHEN** deletion runs
- **THEN** its skill archive files are removed from storage while published agent references that lose their backing file surface as missing (`409`)

### Requirement: Agent-created files lifecycle

Agent-created files exported from sandboxes SHALL be uploaded via signed requests into `tools/{tenant_id}/`, managed files imported by agents SHALL resolve through the sandbox file base URL, and Console inspection of agent or workflow-node sandboxes SHALL enforce exact product-context isolation and regular-file safety.

#### Scenario: Creation

- **GIVEN** an agent exporting a file created during execution
- **WHEN** the export runs
- **THEN** the file is uploaded via a signed upload request into `tools/{tenant_id}/` and returns a canonical file reference plus an optional external download link

#### Scenario: Storage

- **GIVEN** files created by an agent during a run
- **WHEN** retained in the agent's workspace or exported to Dify
- **THEN** exported files are persisted in primary storage under `tools/{tenant_id}/{id}.{ext}`, while unexported files live only in the active execution workspace until retirement

#### Scenario: Access

- **GIVEN** an agent downloading a managed file or a Console user inspecting an agent or workflow-node sandbox
- **WHEN** download or inspection runs
- **THEN** agent downloads resolve managed links through the sandbox file base URL (passing validated remote URLs unchanged) with sanitized, deduplicated filenames
- **AND** Console listing, reading, and downloading authorize strictly for the exact requested product context (no fallback to another context), do not follow symlinks, reject reading FIFOs or special files with `400`, and stage downloads under `tools/{tenant_id}/` to return a signed external attachment link

#### Scenario: Cleanup

- **GIVEN** a completed workflow run or retired agent workspace
- **WHEN** workspace retirement and scheduled collection run
- **THEN** retired execution workspaces are collected and removed, while exported files follow tool-file lifecycle rules

### Requirement: Transient transfers, runtime offloads, and exports lifecycle

Transient file transfers, runtime execution offloads, inbound trigger payloads, trace and telemetry payloads, evaluation reports, app packages, compliance downloads, and workflow run archives SHALL each follow their domain-specific storage, access, and retention rules without leaking temporary local files.

#### Scenario: Creation

- **GIVEN** an OpenAPI/CLI file transfer, paused workflow state, large workflow variable or node I/O offload, inbound plugin trigger, oversized trace (> 256 KB) or telemetry (> 1 MB) payload, evaluation report, app package export, compliance download, or workflow run archive export
- **WHEN** created
- **THEN** transient transfers validate single files or ZIP folders within size (default 32 MiB), per-owner (default 20, evicting expired then oldest), and concurrency (default 2 per process) caps; app packages bundle referenced icons, skills, and files; workflow archive downloads sanitize CSV formulas; and Cloud compliance downloads rate-limit per account and workspace

#### Scenario: Storage

- **GIVEN** these operational and export artifacts
- **WHEN** persisted
- **THEN** transient transfers live under `file_transfers/{transfer_id}`, paused workflow states at `workflow-state-{id}.json`, workflow variable/node offloads under `upload_files/{tenant_id}/`, trigger payloads under `triggers/`, trace payloads under `trace_payloads/{YYYY-MM-DD}/`, telemetry under `telemetry/{tenant_id}/`, evaluation reports under `evaluation_results/{tenant_id}/`, free-plan expired log archives under `free_plan_tenant_expired_logs/{tenant_id}/`, CLI exports as `{relative_name}.jsonl.gz`, and paid-plan workflow run archives and export ZIPs in isolated archive storage
- **AND** Cloud compliance downloads do not read or write local or object storage

#### Scenario: Access

- **GIVEN** persisted transfers, reports, exports, or compliance documents
- **WHEN** accessed
- **THEN** transient transfers require a matching bearer token verified against a one-way digest, evaluation reports and archive downloads require authorized workspace access, and Cloud compliance downloads return a time-limited external URL proxied from billing

#### Scenario: Cleanup

- **GIVEN** expired transient transfers, resumed or timed-out workflow pauses, delivered traces, deleted apps or evaluation runs, or finished export jobs
- **WHEN** completion, deletion, or scheduled retention runs
- **THEN** expired and orphaned `file_transfers/` objects (default 30-minute TTL) are purged, `trace_payloads/` are deleted on delivery or swept after 2 days, paused workflow states are deleted on resume or timeout, app deletion cleans app-exclusive pauses, offloads, legacy `ops_trace/`, and archive bundles before database removal while preserving shared triggers and tenant telemetry, and all local temporary export/archive files are deleted upon completion or error

### Requirement: Plugin service files lifecycle

Plugin packages, cached plugin media assets, and plugin key-value persistence data SHALL be managed exclusively in the plugin service's isolated storage backend with tenant isolation for plugin key-value data.

#### Scenario: Creation

- **GIVEN** a plugin package upload, plugin installation, media asset extraction, or plugin key-value write
- **WHEN** processed by the plugin service
- **THEN** plugin packages and bundles enforce configured maximum package and bundle sizes, media assets are content-addressed, and tenant plugin key-value writes enforce the configured per-plugin storage quota (default 100 MB)

#### Scenario: Storage

- **GIVEN** persisted plugin artifacts
- **WHEN** stored in plugin storage
- **THEN** installed plugins, cached packages, and cached media assets are stored globally under their configured plugin storage directories, and plugin key-value entries are isolated under `{persistence_root}/{tenant_id}/{plugin_checksum}/{key}`

#### Scenario: Access

- **GIVEN** a request for a plugin icon, extracted plugin asset, or plugin key-value entry
- **WHEN** served
- **THEN** plugin icons and assets are served through the workspace plugin asset interface with cache headers, and plugin key-value reads are scoped strictly to the requesting workspace and plugin

#### Scenario: Cleanup

- **GIVEN** a plugin uninstallation or key-value deletion
- **WHEN** cleanup runs
- **THEN** removed plugin entries are deleted from plugin storage without affecting primary storage or archive storage
