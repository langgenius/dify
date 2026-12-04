# File Handling, Storage Organization, and Access Control

## Purpose

Define the observable behavior of file handling across Dify: storage backend selection, object-storage and sandbox directory organization, upload validation, lifecycle contracts for all file categories (user-uploaded files, tool files, datasource files, model-created and transient audio files, agent configuration assets, skill archives, agent-created sandbox files, KnowledgeFS virtual files, transient file transfers, and exports/packages), internal versus external access and URL signing, active-content security hardening, opt-in malware scanning, and retention/cleanup. Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Select and isolate storage backends

The system SHALL select its unified storage backend from `STORAGE_TYPE` (`opendal` with `OPENDAL_SCHEME="fs"` by default, or any supported cloud object-storage backend) and reject unsupported types on startup. Presigned storage URLs SHALL be supported only on `s3`. Paid-plan workflow run archives SHALL use a separate S3-only archive client, and the plugin daemon SHALL use its own storage backend.

#### Scenario: Default storage backend uses local filesystem via OpenDAL

- **GIVEN** no `STORAGE_TYPE` setting is specified
- **WHEN** the application initializes its storage extension
- **THEN** it selects `opendal` with `fs` scheme rooted at `storage`

#### Scenario: Supported storage backends and unsupported backend rejection

- **GIVEN** a deployment configuring `STORAGE_TYPE`
- **WHEN** `STORAGE_TYPE` is one of `opendal`, `local` (deprecated alias), `s3`, `aliyun-oss`, `azure-blob`, `baidu-obs`, `clickzetta-volume`, `google-storage`, `huawei-obs`, `oci-storage`, `supabase`, `tencent-cos`, or `volcengine-tos`
- **THEN** initialization succeeds for that backend
- **AND** any other `STORAGE_TYPE` value fails initialization with a configuration error

#### Scenario: Presigned storage URLs are restricted to S3

- **GIVEN** a non-`s3` storage backend is configured
- **WHEN** a caller requests a storage-level presigned URL
- **THEN** the operation fails with an unsupported-operation error

#### Scenario: Archive storage and plugin daemon storage remain isolated

- **GIVEN** a deployment with unified storage, `ARCHIVE_STORAGE_*`, and `PLUGIN_STORAGE_TYPE` configured
- **WHEN** workflow run archives or plugin packages, assets, and KV persistence are written
- **THEN** workflow run archives are written only to the archive storage buckets and plugin artifacts are written only to the plugin daemon storage backend

### Requirement: Organize object storage keys with tenant isolation

Every persisted object in Dify's storage backends SHALL be stored under a deterministic key prefix matching its domain, with tenant-scoped prefixes (`{tenant_id}`) isolating workspace data wherever the domain is tenant-owned.

#### Scenario: Inventory of unified object storage prefixes

- **GIVEN** a Dify deployment operating across all features
- **WHEN** enumerating all object keys persisted in unified storage (`ext_storage`)
- **THEN** tenant-scoped objects are organized under:
  - `upload_files/{tenant_id}/{uuid}.{ext}` — user uploads, remote-fetched uploads, extracted/generated text uploads, offloaded workflow draft variables and node execution I/O, KnowledgeFS staged uploads and query images, synced IM contact avatars, and imported agent package files/icons
  - `image_files/{tenant_id}/{uuid}.{ext}` — images extracted from documents (PDF, DOCX, XLSX) during indexing
  - `tools/{tenant_id}/{uuid}.{ext}` — tool-generated outputs, multimodal LLM generated images, webhook/plugin runtime uploads, agent-uploaded sandbox files, URL-fetched datasource files, and normalized skill `.zip` archives
  - `datasources/{tenant_id}/{uuid}.{ext}` — raw files fetched by online datasource plugins
  - `privkeys/{tenant_id}/private.pem` — local-provider per-tenant RSA private keys
  - `keyword_files/{tenant_id}/{dataset_id}.txt` — file-backed Jieba keyword index tables
  - `website_files/{tenant_id}/{provider}/{provider_instance_id_hash}/{job_id_hash}.json` and `.receipt.json` — website crawl caches and ownership receipts
  - `evaluation_results/{tenant_id}/{uuid}.xlsx` — evaluation run Excel reports
  - `telemetry/{tenant_id}/{event_id}.json` — offloaded enterprise telemetry payloads exceeding 1 MB
  - `knowledge_fs/initial_source_previews/{tenant_id}/{account_id}/{job_id}/{url_hash}.md` — temporary KnowledgeFS initial-source crawl previews
  - `free_plan_tenant_expired_logs/{tenant_id}/{table_name}/{YYYY-MM-DD}-{timestamp}.json` — archived free-plan expired database rows
- **AND** logical or non-tenant-prefixed objects are organized under:
  - `knowledge-fs/objects/{logical_key}` and `knowledge-fs/object-metadata/{sha256[:2]}/{sha256[2:4]}/{sha256}.json` — KnowledgeFS objects (max 64 MiB) and metadata sidecars (with tenant scoping enforced in `{logical_key}` and adopted `upload_files/{tenant_id}/` sources)
  - `file_transfers/{transfer_id}` — short-lived parked OpenAPI/CLI file transfers
  - `workflow-state-{uuid}.json` — serialized paused workflow execution state
  - `triggers/{request_id}.raw` and `triggers/{request_id}.payload` — inbound plugin trigger raw HTTP requests and parsed payloads
  - `trace_payloads/{YYYY-MM-DD}/events/{event_id}.json` and `trace_payloads/{YYYY-MM-DD}/exports/{uuid}.json` — offloaded trace events (> 256 KB) and retry export payloads
  - `ops_trace/{app_id}/{file_id}.json` — legacy retired trace payloads (drain/cleanup only)
  - `.dify_secret_key` — auto-generated fallback signing secret when `SECRET_KEY` is unset
  - `{caller_relative_filename}.jsonl.gz` — CLI conversation message exports when cloud-storage export mode is enabled

#### Scenario: Inventory of archive storage and plugin daemon prefixes

- **GIVEN** a deployment using workflow run archiving and the plugin daemon
- **WHEN** enumerating keys in their dedicated storage backends
- **THEN** archive storage organizes objects under:
  - `workflow-runs/v2/tenant_prefix={tenant_id[0]}/tenant_id={tenant_id}/year={YYYY}/month={MM}/...` for archived Parquet bundles and manifests
  - `{ARCHIVE_DOWNLOAD_ROOT_PREFIX}tenant_prefix={tenant_id[0]}/tenant_id={tenant_id}/year={YYYY}/month={MM}/{download_id}/{execution_id}.zip` for prepared CSV ZIP exports
- **AND** the plugin daemon organizes objects under:
  - `{PLUGIN_INSTALLED_PATH}/{plugin_unique_id}`, `{PLUGIN_PACKAGE_CACHE_PATH}/{plugin_unique_id}`, and `{PLUGIN_MEDIA_CACHE_PATH}/{sha256}{ext}` globally
  - `{PERSISTENCE_STORAGE_PATH}/{tenant_id}/{plugin_checksum}/{key}` per tenant (subject to `PERSISTENCE_STORAGE_MAX_SIZE`, default 100 MB)

### Requirement: Validate and persist user-uploaded files

All user upload surfaces (Console, WebApp, Service API, OpenAPI, Human-Input forms, AppDeploy, and remote URL ingestion) SHALL enforce a shared upload policy before persisting bytes under `upload_files/{tenant_id}/{uuid}.{ext}` with a `sha3_256` hash. The policy SHALL reject path separators in filenames, truncate stems over 200 characters, reject blacklisted extensions, restrict dataset uploads to `DOCUMENT_EXTENSIONS`, and enforce category size limits.

#### Scenario: Valid user upload persists file and returns signed preview metadata

- **GIVEN** an authenticated Console (`/console/api/files/upload`), WebApp (`/api/files/upload`), Service API (`/v1/files/upload`), OpenAPI (`/openapi/v1/apps/<app_id>/files` or inline multipart), Human-Input, or AppDeploy caller uploading a permitted file within its category size limit (defaults: 15 MiB general, 10 MiB image, 50 MiB audio, 100 MiB video, 2 MiB chunk attachment, 50 MiB skill archive)
- **WHEN** the upload request is processed
- **THEN** the file bytes are stored at `upload_files/{tenant_id}/{uuid}.{ext}`, a `sha3_256` hash and metadata record are persisted, and the response returns status `201` with file metadata and a signed preview/source URL

#### Scenario: Path separators, blacklisted extensions, and disallowed dataset types are rejected

- **GIVEN** an upload whose filename contains `/` or `\`, whose extension is in `UPLOAD_FILE_EXTENSION_BLACKLIST`, or a non-document file uploaded with `source="datasets"`
- **WHEN** the upload is validated
- **THEN** the request fails (`400` for invalid filename or blocked extension, `415` for unsupported dataset file type) and no object is left in storage

#### Scenario: Oversized file upload is rejected

- **GIVEN** an upload exceeding the configured size limit for its file category
- **WHEN** the upload is processed
- **THEN** the request fails with `413` and no object is persisted

#### Scenario: Remote URL ingestion uses SSRF proxy with bounded streaming

- **GIVEN** a caller submits a remote URL to `/remote-files/upload`
- **WHEN** the server fetches the remote resource
- **THEN** the fetch is routed through the SSRF proxy, aborts with `413` if streamed bytes exceed the category size limit, and stores the file under `upload_files/{tenant_id}/{uuid}.{ext}` with `source_url` recorded

### Requirement: Persist tool files, datasource files, and signed plugin uploads

Files created by tools, plugins, webhooks, or online datasources SHALL be stored under `tools/{tenant_id}/{uuid}.{ext}` (as `ToolFile`) or `datasources/{tenant_id}/{uuid}.{ext}` (as `UploadFile` for raw datasource payloads). Signed plugin runtime uploads (`POST /files/upload/for-plugin`) SHALL verify HMAC signature, expiration, owner existence, and optional `max_size` before persisting as a `ToolFile`.

#### Scenario: Tool blob and image outputs are persisted as ToolFiles

- **GIVEN** a tool or image-generation plugin returns raw bytes (`BLOB`) or an image URL (`IMAGE`)
- **WHEN** Dify transforms the tool invocation message
- **THEN** the payload is persisted under `tools/{tenant_id}/{uuid}.{ext}` (resolving Dify-signed URLs locally and external URLs through the SSRF proxy) and emitted as a signed link

#### Scenario: Signed plugin upload enforces HMAC signature and max_size

- **GIVEN** a request to `POST /files/upload/for-plugin`
- **WHEN** the HMAC signature is invalid or expired, the owning user does not exist, or the uploaded body exceeds the signed `max_size` claim
- **THEN** the request is rejected without writing to storage

#### Scenario: Online datasource raw files are stored under datasources prefix

- **GIVEN** an online datasource plugin yields raw file bytes
- **WHEN** the datasource file is persisted
- **THEN** the bytes are stored at `datasources/{tenant_id}/{uuid}.{ext}` as an `UploadFile` record with transfer method `datasource_file`

### Requirement: Handle model-created files, document extraction artifacts, and transient audio

Multimodal LLM image outputs SHALL be persisted as `ToolFile` records under `tools/{tenant_id}/{uuid}.{ext}` and linked via `MessageFile` (`belongs_to="assistant"`). Images extracted from documents during indexing SHALL be persisted under `image_files/{tenant_id}/{uuid}.{ext}` with deterministic deduplication identity. Text-to-Speech (TTS) and Speech-to-Text (STT) audio SHALL remain transient in memory without writing to object storage.

#### Scenario: Multimodal LLM image output is persisted as an assistant ToolFile

- **GIVEN** an LLM response includes an image content block (URL or base64 data)
- **WHEN** the app runner processes the response
- **THEN** the image is stored at `tools/{tenant_id}/{uuid}.{ext}` as a `ToolFile` and linked to the response via a `MessageFile` with `belongs_to="assistant"` and `transfer_method="tool_file"`

#### Scenario: TTS and STT audio are not persisted to object storage

- **GIVEN** a text-to-audio or audio-to-text request
- **WHEN** the audio service executes the model call
- **THEN** TTS streams audio directly over HTTP or base64 SSE chunks without writing to object storage, and STT transcribes the in-memory audio buffer without writing to object storage

#### Scenario: STT rejects oversized or unsupported audio

- **GIVEN** an audio-to-text upload larger than 30 MiB or with a MIME type not matching `AUDIO_EXTENSIONS`
- **WHEN** the request is validated
- **THEN** the request fails with a validation error before invoking the model

#### Scenario: Document extraction persists embedded images under image_files

- **GIVEN** a PDF, DOCX, or XLSX document containing embedded images is indexed
- **WHEN** extraction runs
- **THEN** each extracted image is stored at `image_files/{tenant_id}/{uuid}.{ext}` as an `UploadFile` (reusing existing records on re-indexing) and referenced in extracted Markdown via `/files/{id}/file-preview`

### Requirement: Manage agent configuration files and assets

Agent V2 configuration assets (`config_files`, `config_skills`, `config_note`, `prompt`, `env`) SHALL be version-scoped across immutable `snapshot`, shared `draft`, and owner-only `build_draft`. `config_files` SHALL reference tenant-scoped `UploadFile` or `ToolFile` records using single-segment filenames. Inside a sandbox, assets SHALL materialize under `./.dify_conf/`, and Agent Stub writes SHALL be restricted exclusively to the caller's own `build_draft`.

#### Scenario: Version write guards enforce immutability and Stub scoping

- **GIVEN** an agent with a published `snapshot`, a shared `draft`, and an owned `build_draft`
- **WHEN** a Console caller attempts to mutate `snapshot`, or an Agent Stub caller attempts to mutate `snapshot` or shared `draft`
- **THEN** the write is rejected (`403 config_not_writable`), while Agent Stub writes to the caller's signed `build_draft` succeed

#### Scenario: Atomic batch upload and cross-tenant isolation

- **GIVEN** a Console batch push of `config_files` where any file ID belongs to another tenant or uses a filename containing `/`, `\`, `.`, `..`, or control characters
- **WHEN** the batch push is processed
- **THEN** the entire batch fails without modifying existing `config_files`

#### Scenario: Missing config asset reference fails download with 409

- **GIVEN** a config asset whose underlying `UploadFile` or `ToolFile` no longer exists (removing a config reference does not delete the underlying blob)
- **WHEN** the asset manifest is read or a download/preview is requested
- **THEN** the manifest marks the entry `is_missing: true` and download/preview fails with `409`

#### Scenario: Sandbox config materialization under .dify_conf

- **GIVEN** an agent with configured files, skills, note, and prompt starting a fresh run
- **WHEN** configuration assets are pulled into the sandbox
- **THEN** they materialize under `./.dify_conf/files/<name>`, `./.dify_conf/skills/<name>.zip`, `./.dify_conf/skills/<name>/SKILL.md`, `./.dify_conf/note.md`, and `./.dify_conf/prompt.md`, with prompt-referenced files and skills eagerly pulled before first model invocation

### Requirement: Validate, normalize, and serve skill archives

Dify SHALL support directly attached agent `config_skills` and workspace-level reusable skills, publishing normalized `.zip` archives as immutable `ToolFile` records under `tools/{tenant_id}/{uuid}.{ext}`. Skill archives SHALL enforce size, entry-count, path-safety, and `SKILL.md` frontmatter validation. At runtime, workspace skills SHALL resolve to their latest published version only, and direct `config_skills` SHALL override same-named workspace skills.

#### Scenario: Valid skill archive is normalized and published as an immutable ToolFile

- **GIVEN** a `.zip` or `.skill` archive within limits (50 MiB compressed, 200 MiB uncompressed, 5000 entries, 1 MiB `SKILL.md`) with valid UTF-8 YAML frontmatter (`name` matching `^[a-z0-9]+(?:-[a-z0-9]+)*$` up to 64 chars, non-empty `description` up to 1024 chars)
- **WHEN** the archive is uploaded or a workspace skill draft (inline `TEXT` or `TOOL_FILE` entries) is published
- **THEN** paths are normalized relative to the shallowest `SKILL.md` and persisted as an immutable `.zip` `ToolFile` under `tools/{tenant_id}/{uuid}.{ext}` with a manifest and content hash

#### Scenario: Unsafe archive or invalid SKILL.md is rejected

- **GIVEN** a skill archive containing `..`, an absolute path, backslash, null byte, uncompressed size over 200 MiB, or missing/invalid `SKILL.md` frontmatter
- **WHEN** validation runs
- **THEN** the upload is rejected with a validation error and no `ToolFile` is persisted

#### Scenario: Runtime skill resolution excludes unpublished drafts and applies precedence

- **GIVEN** an agent bound to a workspace skill with an unpublished draft edit, plus a directly attached `config_skill` sharing a name with another bound workspace skill
- **WHEN** the agent resolves available skills at runtime
- **THEN** the workspace skill resolves to its latest published version (never unpublished drafts), the directly attached `config_skill` overrides the same-named workspace skill, and on-demand reads extract bundled files into `./.dify_conf/skills/<name>/`

### Requirement: Manage agent-created sandbox files and transfers

Agent sandboxes SHALL start commands with `cwd = workspace_dir`, `HOME = home_dir`, and `TMPDIR = workspace_dir`, and home snapshots SHALL capture only `home_dir`. Agents SHALL export sandbox files to users via signed `/files/upload/for-plugin` uploads creating `ToolFile`s and import managed files via `sandbox_files_base_url`. Console sandbox inspection (`list`, `read`, `download`) SHALL authorize strictly by exact product context and enforce regular-file and symlink safety.

#### Scenario: Sandbox directory layout by runtime backend

- **GIVEN** an agent running on a configured sandbox backend
- **WHEN** a command executes in the sandbox
- **THEN** `home_dir` and `workspace_dir` resolve to `/home/dify/<binding_id>` and `/workspace/<workspace_id>` on Local, `/home/dify` and `/workspace` on E2B and Enterprise, and `/home/dify` and `/home/dify/workspace` on OpenShell
- **AND** home snapshots never include `workspace_dir`

#### Scenario: Agent exports a sandbox-created file and imports a managed file

- **GIVEN** an agent running inside a sandbox
- **WHEN** it runs `dify-agent file upload <path>` or `dify-agent file download <method> <ref_or_url>`
- **THEN** upload streams bytes to `/files/upload/for-plugin` creating a `ToolFile` (`tools/{tenant_id}/{uuid}.{ext}`) and returning `dify-file-ref:...` plus an optional `FILES_URL` download link
- **AND** download resolves managed `/files/*` URIs against `sandbox_files_base_url` (passing validated `remote_url` unchanged) with filename sanitization and collision suffixing

#### Scenario: Console sandbox inspection enforces context authorization and file safety

- **GIVEN** a Console user inspecting an agent or workflow node sandbox
- **WHEN** listing, reading, or downloading files
- **THEN** authorization binds strictly to the caller's product context (never a caller-supplied Binding ID or fallback Binding), file opens use `O_NOFOLLOW`, reading a FIFO or special file fails with `400 invalid_binding_path`, and downloads stage bytes via `ToolFile` to return a signed `FILES_URL` attachment link

### Requirement: Expose KnowledgeFS files through a read-only virtual CLI

KnowledgeFS documents SHALL be exposed to agents exclusively as a read-only virtual `/knowledge` CLI namespace (`dify-agent knowledge`) rather than a POSIX or FUSE mount, backed by `knowledge-fs/objects/` (64 MiB object cap) and staged uploads (24-hour TTL). Image evidence SHALL be delivered out-of-band with verified artifact hashes only when the agent's model supports vision.

#### Scenario: KnowledgeFS enforces read-only virtual CLI and vision gating

- **GIVEN** an agent with KnowledgeFS spaces configured
- **WHEN** the agent executes `dify-agent knowledge` commands
- **THEN** only read-only commands are permitted within per-run command and response budgets, config drift is rejected with `409 KNOWLEDGE_CONFIG_CHANGED`, and image evidence is delivered out-of-band with verified artifact hash only if vision is enabled

### Requirement: Separate internal and external file access with HMAC signing

The system SHALL use `FILES_URL` for external browser links (`for_external=True`) and `INTERNAL_FILES_URL` (falling back to `FILES_URL`) for internal service and plugin links (`for_external=False`, always used for plugin parameters). Managed file references SHALL use opaque `dify-file-ref:<urlsafe-b64-json>` values while remaining compatible with legacy raw UUIDs. Signed URLs SHALL be verified via HMAC-SHA256 using `SECRET_KEY` and `FILES_ACCESS_TIMEOUT` (default `300` seconds).

#### Scenario: Internal plugin parameters use INTERNAL_FILES_URL while external links use FILES_URL

- **GIVEN** both `FILES_URL` and `INTERNAL_FILES_URL` are configured to distinct origins
- **WHEN** a managed file is serialized for a plugin parameter versus returned to a browser client
- **THEN** the plugin parameter receives a signed URL rooted at `INTERNAL_FILES_URL` and the browser client receives a signed URL rooted at `FILES_URL`

#### Scenario: Expired, tampered, or unauthorized signed URLs are rejected

- **GIVEN** a signed URL for `/files/<id>/file-preview`, `/files/<id>/image-preview`, `/files/tools/<id>.<ext>`, `/files/datasources/<id>.<ext>`, or `/files/upload/for-plugin`
- **WHEN** the timestamp exceeds `FILES_ACCESS_TIMEOUT`, the HMAC signature is tampered, or a `byoa.`-prefixed nonce fails live authorization
- **THEN** the server rejects the request with `403`

#### Scenario: Answer re-signing refreshes valid expired links and ignores forged links

- **GIVEN** a persisted message containing an expired legitimately signed `/files/...` URL and a forged `/files/...` URL
- **WHEN** the message is serialized for external display
- **THEN** the legitimate URL is verified ignoring expiry under the current `SECRET_KEY` and rewritten to a fresh external `FILES_URL` signed link, while the forged URL is not re-signed

### Requirement: Short-circuit internal fetches, proxy remote URLs, and scope runtime access

Internal fetches of URLs matching `FILES_URL` or `INTERNAL_FILES_URL` with a valid HMAC signature and TTL SHALL resolve directly from object storage without HTTP loopback, whereas all other remote URLs SHALL route through the SSRF proxy with request-scoped cookies and bounded response reading. Multimodal prompt serialization SHALL follow `MULTIMODAL_SEND_FORMAT` (`base64` default, or `url`). Runtime file lookups SHALL enforce tenant isolation and end-user ownership or grant scoping.

#### Scenario: Internal remote fetcher short-circuits Dify-signed URLs and proxies external URLs

- **GIVEN** an internal component fetches a valid Dify-signed URL matching `FILES_URL` or `INTERNAL_FILES_URL` versus a third-party URL
- **WHEN** the fetch executes
- **THEN** the Dify-signed URL is read directly from object storage without HTTP loopback, and the third-party URL is fetched through the SSRF proxy

#### Scenario: Cross-tenant or unauthorized end-user file resolution is denied

- **GIVEN** a runtime execution scoped to tenant A (or end-user X)
- **WHEN** resolution of a file belonging to tenant B (or an ungranted file of another end-user) is attempted
- **THEN** the lookup fails without returning file bytes

### Requirement: Harden file delivery against active-content attacks and enforce delivery auth

All file preview and download endpoints SHALL emit `X-Content-Type-Options: nosniff` and harden active content (`text/html`, XML/`*+xml`, missing MIME, or `.html`/`.svg`/`.svgz`/`.xml`/`.xsl`/`.xslt`) by forcing sandboxed attachment downloads except where inline `.svg` (never `.svgz`) is explicitly allowed under a script-free sandbox CSP. Audio and video previews SHALL advertise `Accept-Ranges: bytes`. Each delivery endpoint SHALL enforce its designated authentication contract.

#### Scenario: HTML upload is forced to sandboxed download

- **GIVEN** an uploaded `.html` file requested via `/files/<id>/file-preview` with a valid signature
- **WHEN** the response is returned
- **THEN** headers include `X-Content-Type-Options: nosniff`, `Content-Type: application/octet-stream`, `Content-Disposition: attachment`, and `Content-Security-Policy: default-src 'none'; sandbox`

#### Scenario: SVG is sandboxed inline on allowed endpoints and forced to attachment on file-preview

- **GIVEN** a valid `.svg` image requested via `/files/<id>/image-preview`, `/files/workspaces/<id>/webapp-logo`, or `/files/tools/<id>.svg` (without `as_attachment=true`) versus `/files/<id>/file-preview` or with `as_attachment=true`
- **WHEN** each response is returned
- **THEN** allowed endpoints serve `image/svg+xml` inline with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox`, while `file-preview` and `as_attachment=true` force `application/octet-stream` attachment download

#### Scenario: Delivery endpoints enforce their respective authentication models

- **GIVEN** requests to file delivery endpoints
- **WHEN** callers request `/v1/files/<id>/preview`, `/console/api/accounts/<id>/avatars/<file_id>`, `/files/appdeploy/<id>/content`, or `/files/workspaces/<id>/webapp-logo`
- **THEN** `/v1/files/<id>/preview` requires an App API token and verifies the file belongs to a message of that app, account avatar delivery requires Console authentication for the assigned avatar, AppDeploy requires a per-file token and restricts inline rendering to `image/{png,jpeg,gif,webp}`, and `webapp-logo` serves the workspace logo publicly

### Requirement: Support transient file transfers and specialized exports

OpenAPI/CLI transient file transfers (`/openapi/v1/transfers`) SHALL park single files or ZIP folders under `file_transfers/{transfer_id}` guarded by a SHA-256-hashed bearer token with TTL, size, per-owner, and concurrency caps. Cloud compliance downloads SHALL proxy a rate-limited external URL without reading object storage. App packages SHALL bundle referenced assets, and archive exports SHALL sanitize CSV formulas.

#### Scenario: File transfer enforces caps, eviction, and bearer token digest

- **GIVEN** an owner at `FILE_TRANSFER_MAX_PER_OWNER` (default `20`), with defaults `FILE_TRANSFER_TTL_SECONDS=1800`, `FILE_TRANSFER_MAX_BYTES=32 MiB`, and `FILE_TRANSFER_MAX_ACTIVE=2`
- **WHEN** a new transfer is created or accessed
- **THEN** expired transfers and then the oldest transfer are evicted to stay within the cap, oversized payloads are rejected, and access requires the matching bearer token

#### Scenario: Compliance download proxies external URL without object storage access

- **GIVEN** a Cloud workspace requesting `GET /console/api/compliance/download?doc_name=...`
- **WHEN** within per-account/workspace rate limits
- **THEN** the server returns a time-limited external URL from the billing service without reading local or object storage

### Requirement: Enforce opt-in malware scanning before knowledge ingestion

When `FILE_SCAN_ENABLED` and a Dataset or KnowledgeFS space's `FileScanPolicy` are enabled, files SHALL be scanned before ingestion. `MALWARE_DETECTED` SHALL always block, immediately delete the stored blob without a quarantine bucket, and cache the infected verdict permanently by `(tenant_id, provider_id, file_hash)`. Scanner auth or quota failures SHALL always block without retry and mark the provider `ERROR`.

#### Scenario: Infected file is blocked and immediately deleted from storage

- **GIVEN** `FILE_SCAN_ENABLED=True` and an enabled scan policy on a dataset or KnowledgeFS space
- **WHEN** the scanner returns `MALWARE_DETECTED`
- **THEN** ingestion is blocked, the blob is deleted from object storage immediately, and subsequent uploads with the same `(tenant_id, provider_id, file_hash)` are blocked from cache

#### Scenario: Clean verdict caching and policy-driven error handling

- **GIVEN** an enabled scan policy with configurable `on_unscannable` and `on_unavailable` (`block` default or `allow`)
- **WHEN** a scan returns clean, unscannable, transient unavailable, or auth/quota error
- **THEN** clean verdicts are cached for `FILE_SCAN_CLEAN_VERDICT_TTL_HOURS` (default `24`), unscannable and transient unavailable outcomes follow policy (with async dataset indexing retrying up to `FILE_SCAN_MAX_ATTEMPTS` and sync KnowledgeFS claims returning retryable `PENDING`), and auth/quota errors always block without retry and mark the provider `ERROR`

### Requirement: Reclaim and clean up file blobs safely

Deleting datasets, documents, segments, conversations, or apps SHALL reclaim `UploadFile` and `image_files/` blobs using reference-counted checks so shared blobs are not deleted prematurely. App deletion SHALL remove app-exclusive blobs before database references while retaining account-owned uploads, shared triggers, and tenant telemetry. Scheduled retention tasks SHALL sweep expired transient objects, and local temporary files SHALL be removed on completion or error.

#### Scenario: Shared UploadFile blob survives deletion of one referencing record

- **GIVEN** an `UploadFile` blob referenced by two records
- **WHEN** one referencing document or segment is deleted
- **THEN** the storage blob is retained until the last reference is removed

#### Scenario: App deletion cleans app-exclusive storage while preserving account uploads

- **GIVEN** an app with paused workflow state, unshared execution offloads, draft variable files, app-exclusive tool files, legacy `ops_trace` objects, archive bundles, and an account-owned upload
- **WHEN** the app is deleted
- **THEN** app-exclusive storage objects are deleted before database references are removed, while the account-owned upload remains intact

#### Scenario: Scheduled sweeps remove expired transient storage objects

- **GIVEN** expired or orphaned `file_transfers/` objects, `trace_payloads/` older than 2 days, unreferenced `website_files/` receipts older than 48 hours, and retired Agent V2 workspaces
- **WHEN** the scheduled retention tasks run
- **THEN** expired transient objects and retired workspaces are removed, and expired free-plan database rows are archived to `free_plan_tenant_expired_logs/` before database purge
