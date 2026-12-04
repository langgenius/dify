# File Handling, Storage Organization, and Access Control

## Purpose

Define the observable behavior of file handling in Dify: storage isolation and directory organization, internal versus external access and active-content hardening, opt-in malware scanning, and the creation, storage, access, and cleanup lifecycle for each file category. Agent V2 authorization, skill validation, sandbox context, and KnowledgeFS query contracts are owned by `agent-v2-config-assets`, `agent-v2-skills`, `agent-v2-sandbox`, and `agent-v2-backend-knowledge-fs` and are cross-referenced here rather than duplicated. Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Configure file storage backends and directory organization

The system SHALL select primary storage from configuration, defaulting to OpenDAL on the local filesystem (`local` is a deprecated alias), and reject unsupported backends on load. Storage-level presigned URLs SHALL be supported only on S3-compatible storage. Workflow archives and plugin artifacts SHALL use isolated backends, and persisted files SHALL follow deterministic domain directories with tenant isolation (`{tenant_id}`).

#### Scenario: Storage backend selection and isolation

- **GIVEN** a deployment configuring its storage backends
- **WHEN** no primary storage backend is specified, a supported local or cloud object-storage backend is configured, or an unsupported backend is configured
- **THEN** the default selects OpenDAL on the local filesystem (with `local` accepted as a deprecated alias), supported backends initialize normally, unsupported backends fail with a configuration error, storage-level presigned URLs fail as unsupported on non-S3 backends, and workflow archive storage and plugin storage remain isolated from primary storage

#### Scenario: Primary storage directory tree

- **GIVEN** a deployment operating across all Dify features
- **WHEN** enumerating files persisted in primary storage
- **THEN** workspace-scoped and deployment-scoped files follow this directory tree:

```text
<primary-storage-root>/
├── upload_files/{tenant_id}/{uuid}.{ext}                   # User uploads, remote uploads, extracted/generated text, offloaded workflow variables & node I/O, KnowledgeFS staged uploads & query images, IM avatars, imported agent files & icons
├── image_files/{tenant_id}/{uuid}.{ext}                    # Images extracted from uploaded documents during indexing
├── tools/{tenant_id}/{uuid}.{ext}                          # Tool outputs, online datasource files, multimodal model images, webhook/plugin uploads, agent-exported files, normalized skill archives
├── privkeys/{tenant_id}/private.pem                        # Per-tenant private keys (local key management)
├── keyword_files/{tenant_id}/{dataset_id}.txt              # File-backed dataset keyword indexes
├── website_files/{tenant_id}/{provider}/{instance}/
│   ├── {job}.json                                          # Website crawl caches (Firecrawl only)
│   └── {job}.receipt.json                                  # Crawl ownership receipts (all website crawlers)
├── evaluation_results/{tenant_id}/{uuid}.xlsx              # Evaluation run spreadsheet reports
├── telemetry/{tenant_id}/{event_id}.json                   # Offloaded enterprise telemetry payloads (> 1 MiB)
├── knowledge_fs/
│   └── initial_source_previews/{tenant_id}/{account_id}/{job_id}/{url_hash}.md  # Temporary KnowledgeFS source previews
├── free_plan_tenant_expired_logs/{tenant_id}/{table}/{date}-{timestamp}.json    # Archived expired free-plan records
├── conversation-log-exports/                               # Asynchronous conversation log exports
├── agent-log-exports/                                      # Asynchronous agent log exports
├── workflow-log-exports/                                   # Asynchronous workflow log exports
├── knowledge-fs/
│   ├── objects/{logical_key}                               # KnowledgeFS objects (max 64 MiB; tenant-scoped in logical key)
│   └── object-metadata/{prefix}/{hash}.json                # KnowledgeFS metadata sidecars
├── file_transfers/{transfer_id}                            # Short-lived parked file transfers
├── triggers/
│   ├── {request_id}.raw                                    # Inbound plugin trigger raw requests
│   └── {request_id}.payload                                # Inbound plugin trigger parsed payloads
├── trace_payloads/{YYYY-MM-DD}/
│   ├── events/{event_id}.json                              # Offloaded trace events (> 256 KiB)
│   └── exports/{uuid}.json                                 # Trace retry export payloads
├── ops_trace/{app_id}/{file_id}.json                       # Retired legacy trace payloads (drain/cleanup only)
├── workflow-state-{uuid}.json                              # Paused workflow execution state
├── .dify_secret_key                                        # Auto-generated fallback signing key
└── {relative_name}.csv                                     # CLI app log exports written to cloud storage
```

#### Scenario: Cloud archive storage directory trees

- **GIVEN** a Cloud deployment with paid-plan workflow run archiving enabled
- **WHEN** enumerating files in the separate archive and export buckets
- **THEN** archive bundles and prepared export downloads follow these separate bucket trees:

```text
<archive-bucket>/
├── workflow-runs/v2/tenant_prefix={prefix}/tenant_id={tenant_id}/year={YYYY}/month={MM}/shard={NN}-of-{NN}/bundle={id}/
│   └── ...                                                 # V2 monthly archived run bundles and manifests
└── {tenant_id}/app_id={app_id}/workflow_run_id={run_id}/
    └── archive.v1.0.zip                                    # Legacy v1 per-run archives (still read and cleaned on app delete)

<export-bucket>/
└── workflow-runs/downloads/v1/tenant_prefix={prefix}/tenant_id={tenant_id}/year={YYYY}/month={MM}/{download_id}/
    └── {execution_id}.zip                                  # Prepared archive export downloads
```

#### Scenario: Plugin service storage directory tree

- **GIVEN** a deployment running the separate plugin service (`dify-plugin-daemon`)
- **WHEN** enumerating plugin storage directories owned by the plugin service
- **THEN** the plugin service organizes its storage under configured global roots (defaulting to `plugin/` for installed plugins, `plugin_packages/` for cached packages, and `assets/` for cached media assets) plus a tenant-isolated persistence root for plugin key-value data

### Requirement: Separate internal and external file access with signed links

The system SHALL use the external file base URL for browser links and the internal base URL (falling back to external) for internal and plugin links. Signed links SHALL require a valid signature within the access timeout (default 300 seconds). Internal fetches of valid standard Dify-signed links SHALL read directly from storage without HTTP loopback, while other URLs SHALL route through the SSRF proxy. Runtime file resolution SHALL enforce workspace and end-user isolation.

#### Scenario: Internal versus external link generation and re-signing

- **GIVEN** distinct external and internal file base URLs are configured
- **WHEN** a managed file is passed to a plugin, returned to a browser client, or re-signed in a stored message for external display
- **THEN** plugins receive a signed link rooted at the internal base URL, browsers receive a signed link rooted at the external base URL, opaque managed file references remain backward-compatible with legacy raw UUIDs, and message re-signing refreshes legitimately signed expired links while ignoring forged links

#### Scenario: Expired, tampered, or cross-tenant access is denied

- **GIVEN** a signed file link or a runtime file lookup
- **WHEN** the timestamp exceeds the access timeout, the signature or parameters are altered, signature parameters are missing, a scoped authorization nonce fails live verification, or a caller resolves a file belonging to another workspace or ungranted end-user
- **THEN** general upload-preview endpoints deny invalid or expired links with an opaque not-found failure, tool-file downloads and signed plugin uploads reject invalid or expired links as forbidden, missing signature parameters fail validation, and cross-tenant or unauthorized end-user lookups fail without returning file bytes

#### Scenario: Loopback short-circuit, SSRF proxying, and multimodal delivery

- **GIVEN** an internal workflow, tool, or model invocation reading a file
- **WHEN** fetching a valid standard Dify-signed link versus a scoped external-agent link, an invalid/expired Dify link, or a third-party URL, or serializing a file for a multimodal model
- **THEN** valid standard Dify-signed links load directly from storage without HTTP loopback, scoped external-agent links and invalid/expired Dify links are not short-circuited and fall through to the SSRF proxy alongside third-party URLs (with request-scoped cookies), and multimodal inputs send files as base64 (default) or external URLs per deployment configuration

### Requirement: Harden signed file delivery against active-content attacks

Signed file-delivery and message-file preview responses SHALL emit `X-Content-Type-Options: nosniff` and harden active content (HTML, XML, XSL/XSLT, any `+xml` subtype, SVG, SVGZ, or missing MIME types) by forcing sandboxed attachment downloads except where inline `.svg` (never `.svgz`) is explicitly allowed under a script-free sandbox Content-Security-Policy. Upload and message preview endpoints SHALL advertise byte-range support (`Accept-Ranges: bytes`) for their allowlisted media MIME types.

#### Scenario: Active content is forced into a sandboxed download while passive attachments stay unaltered

- **GIVEN** an active-content file (HTML, XML, XSL/XSLT, `+xml`, SVGZ, or missing MIME type) or a passive file (such as a PDF) requested via a signed preview or tool-file download link
- **WHEN** the response is returned
- **THEN** active content is forced to `Content-Type: application/octet-stream`, `Content-Disposition: attachment`, and `Content-Security-Policy: default-src 'none'; sandbox` alongside `X-Content-Type-Options: nosniff`
- **AND** passive files emit `X-Content-Type-Options: nosniff` without adding a CSP, and tool-file attachment downloads preserve their original `Content-Type`

#### Scenario: Inline SVG is sandboxed only on permitted endpoints

- **GIVEN** a valid `.svg` image requested on an endpoint that permits inline SVG (image preview, workspace logo, or inline tool/Service API preview) versus general file preview or an explicit attachment download
- **WHEN** each response is returned
- **THEN** permitted endpoints serve `image/svg+xml` inline with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox`, while general file preview and attachment downloads force `application/octet-stream` downloads

### Requirement: Enforce opt-in malware scanning before knowledge ingestion

When malware scanning is enabled globally and on a dataset or KnowledgeFS space, uploaded files SHALL be scanned before ingestion. A malware detection verdict SHALL always block ingestion, immediately delete the stored file without a quarantine bucket, and cache the infected verdict permanently per workspace, scanner, and file hash. Scanner authentication or quota errors SHALL always block without retry and mark the scanner in an error state.

#### Scenario: Infected file is blocked and immediately deleted

- **GIVEN** malware scanning is enabled for a dataset (uploaded-file sources) or KnowledgeFS space
- **WHEN** the scanner detects malware in a file
- **THEN** ingestion is blocked, the stored file is deleted immediately, and subsequent uploads matching that workspace, scanner, and file hash are blocked from cache

#### Scenario: Clean verdict caching and policy-driven failure handling

- **GIVEN** an enabled scan policy configuring block-or-allow behavior for unscannable and temporarily unavailable files (both defaulting to block)
- **WHEN** a scan returns clean, unscannable, temporarily unavailable, or an authentication/quota failure
- **THEN** clean verdicts are cached for the configured TTL (default 24 hours), unscannable and transient failures follow the configured policy (with dataset indexing retrying in-task up to the configured attempt limit and failing the document without re-queue if blocked, and synchronous KnowledgeFS claims returning a retryable scan-pending error), and authentication or quota failures always block without retry and mark the scanner in error

### Requirement: User-uploaded files lifecycle

User-uploaded files across upload surfaces (Console, WebApp, Service API, OpenAPI, Human-Input forms, deployed apps, and remote URL ingestion) SHALL share a validation policy, persist under `upload_files/{tenant_id}/`, enforce surface-appropriate delivery controls, and be reclaimed safely via reference counting.

#### Scenario: Creation

- **GIVEN** an authenticated caller uploading a file directly or submitting a remote URL for ingestion
- **WHEN** the upload is validated against filename rules (rejecting `/` and `\`; when the full filename exceeds 200 characters, truncating the segment before the first dot to 200 characters plus extension), the extension blocklist, dataset document-type restrictions, and category size limits (defaults: 15 MiB general, 10 MiB image, 50 MiB audio, 100 MiB video)
- **THEN** valid uploads succeed and return file metadata and a signed access link (with remote URLs fetched through the SSRF proxy using bounded streaming)
- **AND** invalid filenames, blocked extensions, disallowed dataset file types, and oversized uploads are rejected without writing to storage

#### Scenario: Storage

- **GIVEN** a validated user upload or remote-fetched file
- **WHEN** persisted
- **THEN** bytes are stored under `upload_files/{tenant_id}/{uuid}.{ext}` (using an independent storage UUID, except reserved uploads and agent-package imports which reuse the record identifier) with a content hash recorded internally and an optional source URL

#### Scenario: Access

- **GIVEN** a persisted user-uploaded file
- **WHEN** accessed externally or internally
- **THEN** general previews require a valid signed link, Service API message-file preview requires an app token and verifies message ownership for that app, account avatar delivery requires Console authentication for the assigned avatar, deployed-app file delivery requires a per-file token and renders only PNG/JPEG/GIF/WEBP inline, and configured workspace logos are served publicly

#### Scenario: Cleanup

- **GIVEN** a stored user upload referenced by datasets, documents, segments, conversations, or apps
- **WHEN** a referencing record is deleted
- **THEN** reference-counted reclamation retains the file until its last reference is removed, and app deletion preserves account-owned uploads

### Requirement: Knowledge and document files lifecycle

Knowledge-domain files — extracted document images, dataset keyword indexes, website crawl caches and ownership receipts, and KnowledgeFS objects, staged uploads, and source previews — SHALL isolate workspace data, enforce KnowledgeFS read-only agent access (per `agent-v2-backend-knowledge-fs`), and clean up associated files when knowledge resources are deleted or expire.

#### Scenario: Creation

- **GIVEN** document indexing, website crawling, or KnowledgeFS upload and preview jobs
- **WHEN** artifacts are generated
- **THEN** embedded images from PDF, Word, and Excel documents are extracted (with cross-run deterministic deduplication for PDF, single-pass deduplication for Excel, and none for Word; markdown image downloads capped at 2 MiB), file-backed keyword indexes are serialized per dataset, Firecrawl writes crawl cache and receipt pairs while WaterCrawl and JinaReader write receipts only, and KnowledgeFS enforces allowed staged-upload document types, optional malware scanning, and a 64 MiB maximum object size

#### Scenario: Storage

- **GIVEN** generated knowledge and document artifacts
- **WHEN** persisted in primary storage
- **THEN** extracted images are stored under `image_files/{tenant_id}/`, keyword indexes under `keyword_files/{tenant_id}/`, website crawl caches and receipts under `website_files/{tenant_id}/`, KnowledgeFS staged uploads and query images under `upload_files/{tenant_id}/`, KnowledgeFS source previews under `knowledge_fs/initial_source_previews/{tenant_id}/`, and KnowledgeFS objects and metadata sidecars under `knowledge-fs/objects/` and `knowledge-fs/object-metadata/`

#### Scenario: Access

- **GIVEN** stored knowledge and document files
- **WHEN** accessed by users or agents
- **THEN** extracted images are served via signed preview links, and KnowledgeFS documents and vision-gated image evidence follow the read-only `/knowledge` virtual namespace and budget rules defined in `agent-v2-backend-knowledge-fs`

#### Scenario: Cleanup

- **GIVEN** deleted datasets, documents, segments, or expired crawl or staging artifacts
- **WHEN** deletion or scheduled cleanup runs
- **THEN** extracted images are reclaimed via reference counting, dataset keyword indexes and unshared Firecrawl caches are deleted, unreferenced website crawl receipts older than 48 hours are swept, KnowledgeFS staged uploads expire after 24 hours, and temporary local extraction or batch-download ZIP files are removed on completion or error

### Requirement: Tool, datasource, and plugin runtime files lifecycle

Files produced by tools, image-generation plugins, online datasources, webhooks, and signed plugin runtime uploads SHALL be persisted under `tools/{tenant_id}/`, served via signed links, and cleaned up according to their owning app or conversation lifecycle.

#### Scenario: Creation

- **GIVEN** a tool, image-generation plugin, or online datasource returning binary bytes or a URL, an inbound webhook payload, or a signed plugin runtime upload
- **WHEN** the file is ingested
- **THEN** tool, datasource, and webhook outputs are persisted (fetching Dify-signed URLs locally and external URLs via the SSRF proxy), and signed plugin uploads verify signature, expiration, owning user, and any signed maximum-size cap (rejecting invalid requests without writing)

#### Scenario: Storage

- **GIVEN** validated tool, online datasource, webhook, or plugin runtime files
- **WHEN** persisted in primary storage
- **THEN** bytes are stored under `tools/{tenant_id}/{uuid}.{ext}`

#### Scenario: Access

- **GIVEN** a persisted tool or datasource file
- **WHEN** accessed by internal services, plugins, or external clients
- **THEN** access requires a valid signed link rooted at the internal base URL for plugins or the external base URL for browsers, applying active-content hardening (allowing sandboxed inline `.svg` unless downloaded as an attachment)

#### Scenario: Cleanup

- **GIVEN** app-exclusive or conversation-linked tool files
- **WHEN** the owning app or conversation is deleted
- **THEN** conversation-linked tool files are deleted with the conversation, and app-exclusive end-user tool files are deleted when the app is deleted while account-owned files are preserved

### Requirement: Model-created files and transient audio lifecycle

Multimodal language model image outputs SHALL be persisted under `tools/{tenant_id}/` and attached to assistant messages, whereas Text-to-Speech (TTS) outputs and Speech-to-Text (STT) inputs SHALL remain transient in memory without writing to persistent storage.

#### Scenario: Creation

- **GIVEN** a multimodal model returning an image (by URL or base64), a TTS request, or an STT upload
- **WHEN** processed
- **THEN** model-generated images are persisted without a conversation binding and linked to the assistant message, TTS streams audio directly over HTTP or server-sent events, and STT validates an audio MIME type and a 30 MiB maximum size in memory (rejecting oversized or unsupported audio before invoking the model)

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

Agent configuration files SHALL reference workspace-owned files under `upload_files/{tenant_id}/` or `tools/{tenant_id}/` across version-scoped configurations (with full version and write-guard behavior owned by `agent-v2-config-assets`) without deleting underlying blobs when references are removed.

#### Scenario: Creation

- **GIVEN** a configuration file update on an agent draft or build draft
- **WHEN** validated against the version write guards in `agent-v2-config-assets`
- **THEN** filenames are trimmed of leading/trailing whitespace, rejected if empty, equal to `.` or `..`, containing `/`, `\`, or ASCII control characters below `U+0020`, and batch updates validate all entries atomically within the workspace

#### Scenario: Storage

- **GIVEN** accepted agent configuration file references
- **WHEN** saved on a configuration version
- **THEN** the configuration stores references to existing workspace files under `upload_files/{tenant_id}/` or `tools/{tenant_id}/` without duplicating blobs

#### Scenario: Access

- **GIVEN** an agent configuration version with referenced files
- **WHEN** inspected, previewed, or downloaded
- **THEN** available files are served within the authorized workspace and version scope, references marked missing at DSL/package import time fail preview or download as missing, and files whose backing record disappears later fail preview or download as not found

#### Scenario: Cleanup

- **GIVEN** a configuration file reference removed or replaced in a draft
- **WHEN** the configuration is updated
- **THEN** only the reference is removed and the underlying stored file is left intact so other versions or snapshots remain unaffected

### Requirement: Skill files lifecycle

Workspace reusable skills and directly attached agent skills SHALL store normalized `.zip` archives as immutable files under `tools/{tenant_id}/`, following the skill authoring, validation, and runtime precedence contracts owned by `agent-v2-skills`.

#### Scenario: Creation

- **GIVEN** a directly attached skill archive or a workspace skill import/publish
- **WHEN** validated and normalized per `agent-v2-skills`
- **THEN** directly attached skills accept `.zip`/`.skill` archives (50 MiB compressed, 200 MiB uncompressed, 5000 entries, 1 MiB `SKILL.md`), rejecting `..`, backslashes, absolute paths, null bytes, and invalid `SKILL.md` frontmatter
- **AND** workspace skill imports enforce archive size, entry-count, `..`, null-byte, and frontmatter validation while normalizing backslashes and stripping leading slashes instead of rejecting them

#### Scenario: Storage

- **GIVEN** a workspace skill draft or a published/attached skill archive
- **WHEN** persisted
- **THEN** workspace drafts store inline text or referenced tool files, and every directly attached skill or published workspace skill version is stored as an immutable `.zip` archive under `tools/{tenant_id}/{uuid}.{ext}` with a manifest and content hash

#### Scenario: Access

- **GIVEN** an agent bound to workspace skills and directly attached skills
- **WHEN** skills are resolved at runtime
- **THEN** workspace skills resolve exclusively to their latest published version and directly attached skills take precedence by name as specified in `agent-v2-skills`

#### Scenario: Cleanup

- **GIVEN** a workspace skill that is deleted
- **WHEN** deletion runs
- **THEN** the skill's database records are removed so runtime resolution omits the deleted skill, while its archived blobs remain in `tools/{tenant_id}/` and are excluded from automated orphan reclamation

### Requirement: Agent-created files lifecycle

Agent-created files exported from sandboxes SHALL be uploaded via signed requests into `tools/{tenant_id}/`, managed files imported by agents SHALL resolve through the sandbox file base URL, and Console inspection of agent or workflow-node sandboxes SHALL follow the context-isolation and safety rules owned by `agent-v2-sandbox`.

#### Scenario: Creation

- **GIVEN** an agent exporting a file created during execution
- **WHEN** the export runs
- **THEN** the file is uploaded via a signed upload request into `tools/{tenant_id}/` and returns a canonical file reference plus an optional external download link

#### Scenario: Storage

- **GIVEN** files created by an agent during a run
- **WHEN** retained in the active execution workspace or exported to Dify
- **THEN** exported files are persisted in primary storage under `tools/{tenant_id}/{uuid}.{ext}`, while unexported files live only in the active execution workspace until retirement

#### Scenario: Access

- **GIVEN** an agent downloading a managed file or a Console user inspecting an agent or workflow-node sandbox
- **WHEN** download or inspection runs
- **THEN** agent downloads resolve managed links through the sandbox file base URL (passing validated remote URLs unchanged) with sanitized, deduplicated filenames, and Console listing, reading, and downloading enforce the exact product-context isolation, symlink/special-file safety, and signed-attachment staging defined in `agent-v2-sandbox`

#### Scenario: Cleanup

- **GIVEN** a completed workflow run or retired agent workspace
- **WHEN** workspace retirement and scheduled collection run
- **THEN** retired execution workspaces are collected and removed, while exported files follow tool-file lifecycle rules

### Requirement: Transient file transfers lifecycle

OpenAPI and CLI transient file transfers SHALL park single files or validated ZIP folders under `file_transfers/{transfer_id}` guarded by a query-parameter transfer token verified against a one-way digest, enforcing TTL, size, per-owner eviction, and concurrency caps.

#### Scenario: Creation

- **GIVEN** an OpenAPI or CLI caller creating a transient file transfer
- **WHEN** validated against size (default 32 MiB), per-owner count (default 20, evicting expired then oldest), and per-process concurrency (default 2) caps
- **THEN** valid single files or ZIP folders are accepted and return a transfer identifier and secret transfer token, while oversized or invalid ZIP payloads are rejected

#### Scenario: Storage

- **GIVEN** an accepted transient transfer
- **WHEN** persisted
- **THEN** bytes are stored under `file_transfers/{transfer_id}` and the transfer token is stored only as a one-way digest

#### Scenario: Access

- **GIVEN** a parked transient transfer
- **WHEN** downloaded or uploaded using the transfer token
- **THEN** access requires the matching query-parameter transfer token verified in constant time before the transfer's TTL (default 30 minutes) expires

#### Scenario: Cleanup

- **GIVEN** expired or orphaned transient transfers
- **WHEN** scheduled retention sweeps run
- **THEN** expired transfers and orphaned objects under `file_transfers/` are purged from storage

### Requirement: Runtime offloads, triggers, and observability payloads lifecycle

Paused workflow states, offloaded workflow variables and node I/O, inbound plugin trigger payloads, oversized trace events, and enterprise telemetry payloads SHALL persist under their domain directories in primary storage and follow their respective retention rules.

#### Scenario: Creation

- **GIVEN** a paused workflow, an oversized workflow variable or node execution I/O payload, an inbound plugin trigger request, a trace event exceeding 256 KiB, or an enterprise telemetry payload exceeding 1 MiB
- **WHEN** offloaded to primary storage
- **THEN** the runtime writes the payload to storage and records its reference on the corresponding operational record or job

#### Scenario: Storage

- **GIVEN** persisted operational and observability payloads
- **WHEN** stored in primary storage
- **THEN** paused workflow states live at `workflow-state-{uuid}.json`, workflow variable and node I/O offloads under `upload_files/{tenant_id}/`, trigger requests under `triggers/`, trace events and retry exports under `trace_payloads/{YYYY-MM-DD}/`, and enterprise telemetry under `telemetry/{tenant_id}/`

#### Scenario: Access

- **GIVEN** persisted operational payloads
- **WHEN** read by Dify workers or services
- **THEN** payloads are read internally by workflow resumption, execution inspection, trigger processing, trace delivery, and telemetry ingestion without exposing public download links

#### Scenario: Cleanup

- **GIVEN** resumed or timed-out workflow pauses, delivered or expired trace payloads, or deleted apps
- **WHEN** completion, app deletion, or scheduled sweeps run
- **THEN** paused workflow states are deleted on resume or timeout, `trace_payloads/` are deleted after delivery or swept after 2 days, and asynchronous app-deletion cleanup removes app-exclusive pauses, unshared offloads, and retired `ops_trace/` objects while retaining shared trigger payloads and tenant telemetry

#### Scenario: EE - Enterprise telemetry offload

- **GIVEN** an Enterprise deployment emitting a telemetry payload larger than 1 MiB
- **WHEN** the telemetry gateway processes the payload
- **THEN** the payload is offloaded to `telemetry/{tenant_id}/{event_id}.json` for downstream enterprise metric ingestion

### Requirement: Exports, packages, and workflow run archives lifecycle

Evaluation reports, app packages, asynchronous log exports, CLI cloud-storage log exports, Cloud compliance downloads, and paid-plan workflow run archives SHALL enforce workspace authorization, sanitize exported CSV formulas, and clean up temporary local assembly files.

#### Scenario: Creation and storage of workspace exports and packages

- **GIVEN** an evaluation report, an app package export, an asynchronous conversation/agent/workflow log export, or a CLI cloud-storage log export
- **WHEN** generated
- **THEN** evaluation spreadsheets are stored under `evaluation_results/{tenant_id}/`, asynchronous log exports under `conversation-log-exports/`, `agent-log-exports/`, or `workflow-log-exports/`, CLI cloud-storage exports as `{relative_name}.csv`, and app packages bundle referenced icons, skills, and files using temporary local files removed on completion or error

#### Scenario: Access and cleanup of workspace exports

- **GIVEN** persisted evaluation reports, log exports, or free-plan expired log archives
- **WHEN** accessed or deleted
- **THEN** downloads require authorized workspace access, evaluation reports are deleted when their evaluation run is deleted, and expired free-plan database records are archived under `free_plan_tenant_expired_logs/{tenant_id}/` before database removal

#### Scenario: Cloud compliance document download

- **GIVEN** a Cloud workspace requesting a compliance document within per-account and per-workspace rate limits
- **WHEN** the request is processed
- **THEN** Dify requests the external download URL from the billing service and returns that URL directly to the caller without reading or writing local or object storage

#### Scenario: Cloud paid-plan workflow run archives and exports

- **GIVEN** a Cloud deployment with paid-plan workflow run archiving enabled
- **WHEN** monthly bundles are archived, archive CSV ZIP downloads are prepared, or an app or archive month is deleted
- **THEN** v2 monthly bundles are stored in the archive bucket, prepared downloads sanitize CSV formulas and write ZIPs to the separate export bucket (removing temporary local files on completion or error), monthly archive deletion removes v2 bundles and exports, and asynchronous app deletion cleans only legacy v1 per-app archives after workflow run records are removed

### Requirement: Plugin service files lifecycle

Plugin packages, cached plugin media assets, and plugin key-value persistence data SHALL be managed exclusively in the separate plugin service's isolated storage backend with tenant isolation for plugin key-value data.

#### Scenario: Creation

- **GIVEN** a plugin package or bundle upload, plugin installation, media asset extraction, or plugin key-value write
- **WHEN** processed by Dify and the plugin service
- **THEN** uploaded packages and bundles enforce configured maximum package and bundle sizes, media assets are content-addressed in plugin storage, and tenant plugin key-value writes enforce the plugin service's configured storage quota

#### Scenario: Storage

- **GIVEN** persisted plugin artifacts
- **WHEN** stored by the plugin service
- **THEN** installed plugins, cached packages, and cached media assets are stored globally under the plugin service's configured directories, and plugin key-value entries are isolated per workspace and plugin

#### Scenario: Access

- **GIVEN** a request for a plugin icon, an extracted plugin asset, or a plugin key-value entry
- **WHEN** served
- **THEN** plugin icon delivery is unauthenticated (scoped by caller-supplied `tenant_id`) and sets cache headers, extracted plugin assets require authenticated workspace access without cache headers, and plugin key-value reads are scoped strictly to the requesting workspace and plugin

#### Scenario: Cleanup

- **GIVEN** a plugin uninstallation or plugin key-value deletion
- **WHEN** cleanup runs in the plugin service
- **THEN** removed plugin artifacts are deleted from plugin storage without affecting primary storage or archive storage
