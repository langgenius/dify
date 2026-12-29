# Coverage gaps: File handling

| Scenario | Status | Note |
| --- | --- | --- |
| Workspace isolation and storage configuration | untested | Check the default backend, unsupported providers, presigning failures and workspace isolation together. |
| Internal versus external link generation and re-signing | untested | Compare the base URLs for consumers, legacy references and refresh behavior for expired and forged links. |
| Expired, tampered, or cross-tenant access is denied | untested | Check the distinct preview and tool error responses and confirm no bytes are returned across tenants. |
| Loopback short-circuit, SSRF proxying, and multimodal delivery | untested | Exercise local resolution, proxy routing and both multimodal input formats with valid and expired links. |
| Reference generation across managed file producers | untested | Check canonical reference generation for each producer and conversion of legacy Agent inputs. |
| Storage and write-time persistence validation | untested | Attempt to save both reference formats with missing or foreign upload records. |
| Internal consumption | untested | Compare malformed references and raw UUIDs on canonical-only and legacy-compatible surfaces. |
| External consumption | untested | Verify serialization, authorization and content headers on the external delivery surfaces. |
| Active content is forced into a sandboxed download while passive attachments stay unaltered | untested | Compare sandbox, MIME and disposition headers for active and passive content. |
| Inline SVG is sandboxed only on permitted surfaces | untested | Compare SVG preview, permitted inline surfaces and explicit downloads. |
| Deployed-app file delivery restricts inline rendering without CSP | untested | Check raster and active content on deployed apps, including the absence of a CSP header. |
| Clean verdict caching and policy-driven failure handling | partial | Verify at the ingestion task boundary that a blocked document fails without automatic re-queue. |
| Validate direct and remote uploads before storage | untested | Compare metadata, hashes and storage side effects for accepted and rejected direct and remote files. |
| Authorize previews of user uploads for each delivery surface | untested | Verify scoped storage access and the correct signed link on each upload preview surface. |
| Preserve user uploads while other references remain | untested | Remove references one at a time and delete the app while retaining account-owned files. |
| Extract and deduplicate document images by source format | untested | Repeat PDF, Excel and Word extractions and check the size cap on downloaded markdown images. |
| Read extracted images during retrieval and preview | untested | Compare scoped reads for indexing with signed preview access. |
| Reclaim extracted images and temporary extraction files | untested | Verify last-reference cleanup and temporary file removal on success and failure. |
| Ingest tool outputs and datasource or webhook files | untested | Check how binary outputs, local signed links and remote URLs reach storage. |
| Deliver tool and datasource files to plugins and external clients | untested | Compare plugin and browser base URLs and the headers for active content. |
| Delete tool files with their owning conversation or app | untested | Delete conversations and apps separately and check retained account-owned tool files. |
| Validate a signed plugin upload before storing bytes | partial | Verify that a correctly signed but expired ticket fails before writing any bytes. |
| Apply tool file delivery and cleanup rules to plugin uploads | untested | Exercise internal delivery, external delivery and deletion for a file created by a plugin upload. |
| Persist model images and process speech in memory | untested | Check image ownership, storage-free audio streaming and size and media validation before transcription. |
| Refresh signed links for model images in assistant messages | untested | Reload a message after link expiry and compare the new external link with the scoped internal read. |
| Retain model images across conversation deletion and discard audio | untested | Check image retention across conversation and app deletion and release of transient audio buffers. |
| Attach existing workspace files to an Agent configuration version | untested | Attach one file to multiple versions and verify that the bytes are stored once. |
| Resolve missing and available Agent configuration files | untested | Compare import-time missing files with later record removal and check version boundaries. |
| Keep shared files when editing Agent configuration references | untested | Remove a reference and read the original file through an unchanged snapshot. |
| Store immutable skill archives on attachment or publication | untested | Compare draft references with immutable attachment and published archives, manifests and hashes. |
| Resolve published skills and export authorized archives | untested | Check runtime precedence, published versions and workspace authorization for archive exports. |
| Retain archived files after workspace skill deletion | untested | Delete a workspace skill, resolve it again and verify that an orphan sweep preserves its archive. |
| Export a sandbox file as a managed tool file | untested | Check the signed upload, returned reference and lifetime of an unexported sandbox file. |
| Download managed files and inspect Agent sandboxes | untested | Verify link routing, filename collisions, isolated file listing and signed downloads. |
| Retire execution workspaces without deleting exported files | untested | Retire a workspace and verify that exported files remain subject to tool file retention. |
| Authorize transient transfers with an unexpired token | partial | Check query parameter handling at both public endpoints and constant-time digest comparison. |
