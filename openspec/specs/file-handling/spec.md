# File Handling, Storage Organization, and Access Control

## Purpose

Define the observable behavior of file handling in Dify: how deployments configure file storage, how stored files and sandbox directories are organized, how every category of file is accepted, persisted, served, and cleaned up (user-uploaded files, tool files, datasource files, model-created and transient audio files, agent configuration files, skill archives, agent-created sandbox files, KnowledgeFS files, transient transfers, and exports), and how internal and external file access are separated and secured. Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Configure file storage backends

The system SHALL select its primary file storage backend from the deployment's storage setting (local filesystem by default, or any supported cloud object-storage backend) and reject unsupported backends when configuration is loaded. Storage-level presigned URLs SHALL be supported only on S3-compatible storage. Workflow run archives and plugin artifacts SHALL use their own isolated storage backends.

#### Scenario: Default storage backend uses local filesystem

- **GIVEN** no storage backend setting is specified
- **WHEN** the application loads its configuration
- **THEN** it selects the default local filesystem storage backend

#### Scenario: Supported storage backends and unsupported backend rejection

- **GIVEN** a deployment configuring its primary storage backend
- **WHEN** the backend is one of the supported local or cloud object-storage providers (OpenDAL, legacy local filesystem alias, Amazon S3, Aliyun OSS, Azure Blob, Baidu OBS, ClickZetta Volume, Google Cloud Storage, Huawei OBS, Oracle OCI, Supabase, Tencent COS, or Volcengine TOS)
- **THEN** initialization succeeds for that backend
- **AND** any unsupported storage backend fails initialization with a configuration error

#### Scenario: Storage-level presigned URLs are restricted to S3

- **GIVEN** a non-S3 primary storage backend is active
- **WHEN** a storage-level presigned URL is requested
- **THEN** the operation fails as unsupported

#### Scenario: Archive storage and plugin storage remain isolated from primary storage

- **GIVEN** a deployment with primary storage, workflow archive storage, and plugin storage configured
- **WHEN** workflow run archives or plugin packages, assets, and plugin persistence data are written
- **THEN** workflow run archives are stored only in archive storage and plugin files are stored only in plugin storage

### Requirement: Organize stored files by domain and tenant

Every file persisted in object storage SHALL be placed under a deterministic domain directory, isolating workspace-owned files under a tenant-scoped directory (`{tenant_id}`) so one workspace's files are separated from another's.

#### Scenario: Directory organization in primary storage

- **GIVEN** a deployment operating across all Dify features
- **WHEN** enumerating all files persisted in primary storage
- **THEN** workspace-scoped and deployment-scoped files follow this directory tree:

```text
<primary-storage-root>/
├── upload_files/{tenant_id}/{id}.{ext}                     # User uploads, remote uploads, extracted/generated text, offloaded workflow variables & node I/O, KnowledgeFS staged uploads & query images, IM avatars, imported agent files & icons
├── image_files/{tenant_id}/{id}.{ext}                      # Images extracted from uploaded documents during indexing
├── tools/{tenant_id}/{id}.{ext}                            # Tool outputs, multimodal model-generated images, webhook/plugin uploads, agent-exported sandbox files, URL-fetched datasource files, normalized skill archives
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

#### Scenario: Directory organization in archive storage and plugin storage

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

### Requirement: Validate and persist user-uploaded files

All user upload surfaces (Console, WebApp, Service API, OpenAPI, Human-Input forms, deployed apps, and remote URL ingestion) SHALL enforce a shared upload policy before persisting files under `upload_files/{tenant_id}/`. Uploads SHALL reject path separators in filenames, truncate stems longer than 200 characters, reject blocked extensions, restrict dataset uploads to supported document types, and enforce per-category size limits.

#### Scenario: Valid user upload persists file and returns signed access metadata

- **GIVEN** an authenticated caller uploading a permitted file within its category size limit (defaults: 15 MiB general, 10 MiB image, 50 MiB audio, 100 MiB video, 2 MiB chunk attachment, 50 MiB skill archive)
- **WHEN** the upload succeeds
- **THEN** the file is stored under `upload_files/{tenant_id}/` with a content hash and the response returns status `201` with the file identifier, metadata, and a signed access link

#### Scenario: Disallowed filenames, blocked extensions, and unsupported dataset types are rejected

- **GIVEN** an upload whose filename contains `/` or `\`, whose extension is on the deployment's extension blocklist, or a non-document file uploaded for a dataset
- **WHEN** the upload is validated
- **THEN** the request fails with a client error (`400` for invalid filename or blocked extension, `415` for unsupported dataset file type) and nothing is written to storage

#### Scenario: Oversized upload is rejected

- **GIVEN** a direct upload or remote URL fetch exceeding the configured size limit for its file category
- **WHEN** the upload is processed
- **THEN** the request fails with `413` and nothing is persisted

#### Scenario: Remote URL upload enforces SSRF protection and bounded streaming

- **GIVEN** a caller submits a remote URL for file ingestion
- **WHEN** the system fetches the remote resource
- **THEN** the outbound request routes through the SSRF proxy, stops reading if streamed bytes exceed the category size limit, and stores the file under `upload_files/{tenant_id}/` with its source URL recorded

### Requirement: Persist tool files, datasource files, and signed plugin uploads

Files created by tools, plugins, webhooks, or online datasources SHALL be stored under `tools/{tenant_id}/` or, for raw online datasource payloads, under `datasources/{tenant_id}/`. Signed plugin runtime uploads SHALL verify the request signature, expiration, owning user, and any signed maximum-size constraint before persisting the file.

#### Scenario: Tool binary and image outputs are persisted and exposed as signed links

- **GIVEN** a tool or image-generation plugin returns raw file bytes or an image URL
- **WHEN** the tool output is processed
- **THEN** the content is stored under `tools/{tenant_id}/` (resolving Dify-signed URLs locally and external URLs through the SSRF proxy) and surfaced as a signed file link

#### Scenario: Signed plugin upload enforces signature, expiration, and size cap

- **GIVEN** a plugin runtime upload request
- **WHEN** the signature is invalid or expired, the owning user does not exist, or the payload exceeds the signed maximum size
- **THEN** the upload is rejected without writing to storage

#### Scenario: Online datasource raw files are stored under datasources

- **GIVEN** an online datasource integration returns raw file bytes
- **WHEN** the file is persisted
- **THEN** it is stored under `datasources/{tenant_id}/` and referenced as a datasource file

### Requirement: Handle model-created files, extracted document images, and transient audio

Images generated by multimodal language models SHALL be persisted under `tools/{tenant_id}/` and attached to the assistant response. Images extracted from uploaded documents during indexing SHALL be persisted under `image_files/{tenant_id}/` so repeated indexing reuses existing records. Text-to-Speech (TTS) outputs and Speech-to-Text (STT) inputs SHALL remain transient in memory and SHALL NOT be written to persistent storage.

#### Scenario: Multimodal model image output is persisted as an assistant file

- **GIVEN** a language model returns an image (by URL or base64 data)
- **WHEN** the response is processed
- **THEN** the image is persisted under `tools/{tenant_id}/` and linked to the assistant message for external display

#### Scenario: TTS and STT audio are never written to object storage

- **GIVEN** a text-to-speech or speech-to-text request
- **WHEN** audio generation or transcription runs
- **THEN** TTS streams audio directly over HTTP or server-sent events without storing files, and STT transcribes the in-memory upload without storing files

#### Scenario: STT rejects oversized or unsupported audio

- **GIVEN** a speech-to-text upload larger than 30 MiB or with an unsupported audio MIME type
- **WHEN** the request is validated
- **THEN** the request fails with a validation error before invoking the model

#### Scenario: Document indexing extracts embedded images under image_files

- **GIVEN** a PDF, Word, or Excel document containing embedded images is indexed
- **WHEN** extraction runs
- **THEN** each extracted image is stored under `image_files/{tenant_id}/` (reusing existing records on re-indexing) and referenced in the extracted document text via a preview link

### Requirement: Manage agent configuration files and assets

Agent configuration assets (files, skills, notes, prompts, and environment variables) SHALL be version-scoped across immutable published snapshots, shared drafts, and personal owner-only build drafts. Configuration files SHALL reference workspace-owned files using single-segment filenames. Inside an agent sandbox, configuration assets SHALL appear under `./.dify_conf/`, and agent-initiated config writes SHALL be permitted only against the caller's own build draft.

#### Scenario: Version write guards protect snapshots and shared drafts

- **GIVEN** an agent with a published snapshot, a shared draft, and a personal build draft
- **WHEN** a Console caller attempts to modify a published snapshot, or an agent attempts to modify a published snapshot or shared draft
- **THEN** the write is rejected (`403`), while agent writes to its own build draft succeed

#### Scenario: Batch configuration file updates are atomic and tenant-scoped

- **GIVEN** a batch update of agent configuration files where any file belongs to another workspace or uses a filename containing `/`, `\`, `.`, `..`, or control characters
- **WHEN** the update is processed
- **THEN** the entire batch fails without altering existing configuration files

#### Scenario: Missing configuration asset reference fails download

- **GIVEN** a configuration asset whose underlying stored file no longer exists (removing a config reference does not delete the stored file)
- **WHEN** the asset list is inspected or the asset is downloaded or previewed
- **THEN** the asset is reported as missing and download or preview fails with `409`

#### Scenario: Sandbox materializes configuration assets under .dify_conf

- **GIVEN** an agent with configured files, skills, note, and prompt starting a new run
- **WHEN** configuration assets are pulled into the sandbox
- **THEN** they are materialized in the working directory with prompt-referenced files and skills pulled before first model invocation:

```text
<workspace_dir>/
└── .dify_conf/
    ├── files/
    │   └── <name>                  # Pulled configuration files
    ├── skills/
    │   ├── <name>.zip              # Downloaded skill archive
    │   └── <name>/
    │       ├── SKILL.md            # Extracted skill definition
    │       └── ...                 # Bundled skill files
    ├── note.md                     # Agent configuration note
    └── prompt.md                   # Agent system prompt
```

### Requirement: Validate, normalize, and serve skill archives

Dify SHALL support directly attached agent skills and workspace-level reusable skills, publishing normalized `.zip` skill archives as immutable files under `tools/{tenant_id}/`. Skill archive uploads SHALL enforce size, entry-count, path-safety, and `SKILL.md` metadata validation. At runtime, workspace skills SHALL resolve only to their latest published version, and directly attached skills SHALL override same-named workspace skills.

#### Scenario: Valid skill archive is normalized and published

- **GIVEN** a `.zip` or `.skill` archive within limits (50 MiB compressed, 200 MiB uncompressed, 5000 entries, 1 MiB `SKILL.md`) containing valid UTF-8 YAML frontmatter (`name` in lowercase hyphenated format up to 64 characters, non-empty `description` up to 1024 characters)
- **WHEN** the archive is uploaded or a workspace skill draft is published
- **THEN** entries are normalized relative to the shallowest `SKILL.md` and stored as an immutable `.zip` archive under `tools/{tenant_id}/` with a manifest and content hash

#### Scenario: Unsafe archive paths or invalid SKILL.md are rejected

- **GIVEN** a skill archive containing `..`, an absolute path, backslash, null byte, uncompressed size over 200 MiB, or missing/invalid `SKILL.md` metadata
- **WHEN** validation runs
- **THEN** the upload fails with a validation error and no archive is stored

#### Scenario: Runtime skill resolution excludes unpublished drafts and applies precedence

- **GIVEN** an agent bound to a workspace skill with unpublished draft edits, and a directly attached skill sharing a name with another bound workspace skill
- **WHEN** the agent resolves available skills at runtime
- **THEN** the workspace skill serves its latest published version only, the directly attached skill overrides the same-named workspace skill, and on-demand reads extract bundled files into `./.dify_conf/skills/<name>/`

### Requirement: Manage agent-created sandbox files and transfers

Agent sandboxes SHALL run commands with the working directory and temporary directory set to `workspace_dir` and the home directory set to `home_dir`; home snapshots SHALL capture only `home_dir`. Agents SHALL export sandbox-created files to users via signed uploads stored under `tools/{tenant_id}/` and import managed files via the sandbox file base URL. Console sandbox inspection SHALL authorize strictly by exact product context and enforce regular-file and symlink safety.

#### Scenario: Sandbox directory layout by runtime backend

- **GIVEN** an agent running on a configured sandbox backend
- **WHEN** commands execute in the sandbox
- **THEN** `home_dir` and `workspace_dir` follow the backend layout below, and home snapshots never include `workspace_dir`:

```text
Local backend:
├── /home/dify/<binding_id>/        # home_dir (captured by home snapshots)
└── /workspace/<workspace_id>/      # workspace_dir (cwd & TMPDIR; never in home snapshots)
    └── .dify_conf/

E2B / Enterprise backend:
├── /home/dify/                     # home_dir (captured by home snapshots)
└── /workspace/                     # workspace_dir (cwd & TMPDIR; never in home snapshots)
    └── .dify_conf/

OpenShell backend:
└── /home/dify/                     # home_dir (image-fresh; no snapshots)
    └── workspace/                  # workspace_dir (cwd & TMPDIR)
        └── .dify_conf/
```

#### Scenario: Agent exports a created file and imports a managed file

- **GIVEN** an agent running inside a sandbox
- **WHEN** it exports a file created in `workspace_dir` or downloads a managed file into the sandbox
- **THEN** export uploads the bytes into `tools/{tenant_id}/` and returns a canonical file reference and an optional external download link
- **AND** download resolves managed file links through the sandbox file base URL (passing validated remote URLs unchanged) while sanitizing and deduplicating local filenames

#### Scenario: Console sandbox inspection enforces context isolation and file safety

- **GIVEN** a Console user inspecting an agent or workflow node sandbox
- **WHEN** listing, reading, or downloading files
- **THEN** access is authorized strictly for the requested product context without falling back to any other execution context, symlink traversal is not followed, reading a FIFO or special file fails with `400`, and downloads stage the file under `tools/{tenant_id}/` to return a signed external attachment link

### Requirement: Expose KnowledgeFS files through a read-only virtual namespace

KnowledgeFS documents SHALL be exposed to agents exclusively as a read-only virtual `/knowledge` command namespace rather than a mounted POSIX or FUSE filesystem, backed by KnowledgeFS object storage (64 MiB maximum object size) and staged uploads (24-hour TTL). Image evidence SHALL be delivered out-of-band after hash verification only when the agent's model supports vision.

#### Scenario: KnowledgeFS enforces read-only access, budgets, and vision gating

- **GIVEN** an agent with KnowledgeFS spaces configured
- **WHEN** the agent queries `/knowledge`
- **THEN** only read-only operations are permitted within per-run command and response budgets, stale space configurations are rejected with `409`, and image evidence is delivered out-of-band with verified hashes only if the model supports vision

### Requirement: Separate internal and external file access with signed links

The system SHALL use the configured external file base URL for browser and client links and the configured internal file base URL (falling back to the external base URL) for internal service and plugin links. Managed file references SHALL use an opaque encoded reference format while remaining compatible with legacy raw UUIDs. Signed file links SHALL require a valid HMAC signature and an unexpired timestamp within the configured access timeout (default 300 seconds).

#### Scenario: Plugin parameters receive internal URLs while browsers receive external URLs

- **GIVEN** distinct external and internal file base URLs are configured
- **WHEN** a managed file is passed to a plugin versus returned to a browser client
- **THEN** the plugin receives a signed link rooted at the internal base URL and the browser receives a signed link rooted at the external base URL

#### Scenario: Expired, tampered, or unauthorized signed links are rejected

- **GIVEN** a signed preview, tool download, datasource download, or plugin upload link
- **WHEN** its timestamp exceeds the configured access timeout, its signature or parameters are altered, or a scoped authorization nonce fails live verification
- **THEN** the request is rejected with `403`

#### Scenario: Message re-signing refreshes valid expired links and ignores forged links

- **GIVEN** a stored message or form containing both an expired legitimately signed file link and a forged file link
- **WHEN** the message is prepared for external display
- **THEN** the legitimately signed link is refreshed into a new external signed link, while the forged link is left unsigned

### Requirement: Short-circuit internal fetches, proxy remote URLs, and scope runtime access

Internal fetches of valid Dify-signed links SHALL read directly from storage without HTTP loopback, while all other remote URLs SHALL route through the SSRF proxy with request-scoped cookies and bounded reads. Multimodal model inputs SHALL send files as base64 (default) or external URLs per deployment configuration. Runtime file resolution SHALL enforce tenant isolation and end-user access scoping.

#### Scenario: Internal fetch short-circuits Dify-signed links and proxies external URLs

- **GIVEN** an internal workflow or tool fetches a valid Dify-signed link versus a third-party URL
- **WHEN** the fetch executes
- **THEN** the Dify-signed link is loaded directly from storage without HTTP loopback, and the third-party URL is fetched through the SSRF proxy

#### Scenario: Cross-tenant or unauthorized end-user file access is denied

- **GIVEN** an execution running for workspace A (or end-user X)
- **WHEN** resolution of a file owned by workspace B (or an ungranted file of another end-user) is attempted
- **THEN** resolution fails without returning file content

### Requirement: Harden file delivery against active-content attacks and enforce delivery auth

All file preview and download endpoints SHALL emit `X-Content-Type-Options: nosniff` and harden active content (HTML, XML, SVG, SVGZ, or missing MIME types) by forcing sandboxed attachment downloads except where inline `.svg` (never `.svgz`) is explicitly allowed under a script-free sandbox Content-Security-Policy. Audio and video previews SHALL advertise byte-range support (`Accept-Ranges: bytes`). Every delivery endpoint SHALL enforce its designated authentication model.

#### Scenario: HTML file is forced to sandboxed download

- **GIVEN** an uploaded HTML file requested via a valid signed preview link
- **WHEN** the response is returned
- **THEN** headers include `X-Content-Type-Options: nosniff`, `Content-Type: application/octet-stream`, `Content-Disposition: attachment`, and `Content-Security-Policy: default-src 'none'; sandbox`

#### Scenario: SVG is sandboxed inline on allowed endpoints and forced to attachment otherwise

- **GIVEN** a valid `.svg` image requested on an endpoint that allows inline SVG (image preview, workspace logo, or inline tool/Service API preview) versus general file preview or an explicit attachment download
- **WHEN** each response is returned
- **THEN** allowed endpoints serve `image/svg+xml` inline under a script-free sandbox CSP (`default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox`), while general file preview and attachment requests force `application/octet-stream` downloads

#### Scenario: Delivery endpoints enforce their respective authentication contracts

- **GIVEN** requests to file delivery endpoints
- **WHEN** callers request Service API message-file preview, account avatar delivery, deployed-app file content, or workspace logo
- **THEN** Service API preview requires an app token and verifies the file belongs to a message of that app, account avatar delivery requires Console authentication for the assigned avatar, deployed-app content requires a per-file token and renders only PNG/JPEG/GIF/WEBP inline, and workspace logo is served publicly

### Requirement: Support transient file transfers and specialized exports

Transient file transfers SHALL park single files or ZIP folders under `file_transfers/{transfer_id}` behind a hashed bearer token with configurable TTL, size, per-owner, and concurrency caps. Cloud compliance downloads SHALL rate-limit and proxy an external URL without reading storage. App packages SHALL bundle referenced assets, and workflow archive exports SHALL sanitize CSV formulas.

#### Scenario: Transient file transfer enforces caps, eviction, and bearer authentication

- **GIVEN** an owner already holding the maximum number of active transfers
- **WHEN** a new transfer is created or accessed
- **THEN** expired transfers and then the oldest transfer are evicted to stay within the cap, oversized payloads are rejected, and access requires the matching bearer token

#### Scenario: Cloud compliance download proxies an external URL without storage reads

- **GIVEN** a Cloud workspace requesting a compliance document within rate limits
- **WHEN** the request is processed
- **THEN** the system returns a time-limited external URL obtained from the billing service without reading local or object storage

### Requirement: Enforce opt-in malware scanning before knowledge ingestion

When malware scanning is enabled globally and on a dataset or KnowledgeFS space, files SHALL be scanned before ingestion. A malware detection verdict SHALL always block ingestion, immediately delete the stored file without a quarantine bucket, and cache the infected verdict permanently per workspace, scanner, and file hash. Scanner authentication or quota errors SHALL always block without retry and mark the scanner provider in an error state.

#### Scenario: Infected file is blocked and immediately deleted

- **GIVEN** malware scanning is enabled for a dataset or KnowledgeFS space
- **WHEN** the scanner detects malware in an uploaded file
- **THEN** ingestion is blocked, the file is deleted from storage immediately, and subsequent uploads of the same file hash for that workspace and scanner are blocked from cache

#### Scenario: Clean verdict caching and policy-driven failure handling

- **GIVEN** an enabled scan policy configuring block-or-allow behavior for unscannable and temporarily unavailable files (both defaulting to block)
- **WHEN** a scan returns clean, unscannable, temporarily unavailable, or an authentication/quota failure
- **THEN** clean verdicts are cached for the configured TTL (default 24 hours), unscannable and transient failures follow the configured policy (retrying asynchronously for dataset indexing and returning retryable pending status for synchronous KnowledgeFS claims), and authentication or quota failures always block without retry and mark the scanner in error

### Requirement: Reclaim and clean up stored files safely

Deleting datasets, documents, segments, conversations, or apps SHALL reclaim uploaded files and extracted images via reference counting so shared files are preserved. App deletion SHALL remove app-exclusive files before database references while keeping account uploads, shared triggers, and telemetry. Scheduled retention SHALL sweep expired transient files and retired workspaces, and temporary local files SHALL be cleaned up on completion or error.

#### Scenario: Shared uploaded file survives deletion of one referencing record

- **GIVEN** a stored upload referenced by two records
- **WHEN** one referencing document or segment is deleted
- **THEN** the stored file is retained until the last reference is removed

#### Scenario: App deletion removes app-exclusive files while preserving account uploads

- **GIVEN** an app with paused workflow state, unshared execution offloads, draft variable files, app-exclusive tool files, legacy trace objects, archive bundles, and an account-owned upload
- **WHEN** the app is deleted
- **THEN** app-exclusive stored files are deleted before database references are removed, while the account-owned upload remains intact

#### Scenario: Scheduled retention removes expired transient files and archives expired free-plan records

- **GIVEN** expired or orphaned file transfers, trace payloads older than 2 days, unreferenced website crawl receipts older than 48 hours, retired agent workspaces, and expired free-plan records
- **WHEN** scheduled retention runs
- **THEN** expired transient files and retired workspaces are deleted, and expired free-plan records are archived under `free_plan_tenant_expired_logs/` before database removal
