# VoltAgent Runtime Design 08: Shared SPI Plumbing and Built-in `StandaloneAdapter`

Back to VoltAgent Overview: [README.md](./README.md) · Interfaces & 5 SPIs: [05-interfaces.md](./05-interfaces.md) §3 · Shared Machine & Transport Implementations: [07-machine-opensol-and-transport.md](./07-machine-opensol-and-transport.md) · Global Decision Ledger: [../decisions.md](../decisions.md) (Related: **LD-4 / LD-6 / LD-9 / LD-12 / LD-13**)

> **Two-Layer Distinction Inside the 5 Outbound SPIs**:
> 1. **Shared SPI Plumbing (§1)**: Host-agnostic runtime machinery built into `apps/voltagent/server` and **used by every host** regardless of which SPI plugin is selected via `VOLTAGENT_INTEGRATION`;
> 2. **Built-in Reference `StandaloneAdapter` (§2)**: Zero-host-dependency default implementations of the 5 SPIs (`VOLTAGENT_INTEGRATION=standalone`) shipped inside `apps/voltagent/server` so VoltAgent runs standalone out of the box. External hosts select their own SPI implementation package at startup via `VOLTAGENT_INTEGRATION=<name | module:factory>` (see [05-interfaces.md](./05-interfaces.md) §3.1).

---

## 1. Shared SPI Plumbing Built Into VoltAgent Core (Used by All Hosts)

Every host relies on the same five host-agnostic runtime subsystems surrounding the SPI boundaries:

| Subsystem | Shared Responsibility in VoltAgent Core | Host SPI Plug-In Boundary |
| --- | --- | --- |
| **Admission Lifecycle & Caching Guard** | Calls `AdmissionProvider` on every wake, approved `PendingAction` execution, and long-turn TTL approach (~15m); enforces fail-closed permanent denial (`401/403/404` -> `admission_denied` + mark inbox `dropped`) vs. transient backoff (`5xx` -> `next_wake_at`); stores ephemeral credentials strictly in Worker process memory (`TunnelContext`) | Loaded SPI plugin supplies authorization check, effective Turn `runtime_config` resolution (including any host-side version or pinning policy), and ephemeral credentials (built-in `FileAdmissionProvider` or an external host's `AdmissionProvider` calling its control plane) |
| **Cross-Provider History Sanitizer & `/llm/*` Loopback Proxy** | 1) Strips vendor-private opaque fields (`provider_details`, thinking signatures, encrypted reasoning blocks) whenever a turn-boundary config change switches LLM provider families (**LD-9**);<br/>2) Serves unbuffered streaming `/llm/{provider}/*` over `TransportTunnel` for Machine-hosted OAR harnesses, authenticating via `TunnelContext` and side-parsing SSE `usage` frames into `TelemetrySink` | `ModelGateway` executes the actual upstream inference call (direct providers or a host's centralized model gateway) |
| **`/artifacts/*` Tunnel Proxy & `Snapshot` Archiver** | Exposes `/artifacts/*` over `TransportTunnel` and `/mcp/runtime` (`upload_artifact` / `download_artifact`), enforces size/SHA-256 verification, and provides the portable `tar.zst` snapshot archiver excluding `/var/lib/voltagent/harness-sessions/*` | `ArtifactStore` supplies pre-signed URLs, immutable URI resolution, and Stage 3 `tombstone` blob deletion |
| **Non-Blocking Callback Dispatcher** | Decouples external `ExecutionActor` `handoff`/`report` callbacks from the `Thread` lease via an async outbox / bounded retry dispatcher so slow external endpoints never stall lease release | `ActorCallbackSink` performs the actual delivery (HMAC Webhook or a host's internal actor-callback RPC) |
| **Standard OTel & Prometheus Instrumentation** | Emits consistent OTel spans (`thread.turn`, `admission.check`, `model.invoke`, `tool.call`, `mcp.call`, `machine.acquire`, `machine.exec`, `oar.turn`, `egress.commit`) with secret scrubbing, plus Prometheus `/metrics` (`voltagent_pending_work_queue_depth`, `voltagent_worker_active_leases`, `voltagent_ws_active_subscriptions`, `voltagent_machine_idle_stops_total`, `voltagent_machine_lost_total`) and accurate `machine_owner_rg_id` billing attribution for cross-group mounts ([04-machine-and-stub.md](./04-machine-and-stub.md) §3.2) | `TelemetrySink` exports to OTLP/Prometheus or forwards host-specific billing/trace batches |

---

## 2. Built-in Reference `StandaloneAdapter` (Default 5 SPI Implementations)

When VoltAgent runs without an external host platform (single-node dev, CI, or self-hosted headless deployments), VoltAgent ships concrete default adapters for all 5 SPIs defined in [05-interfaces.md](./05-interfaces.md) §3:

### 2.1 `FileAdmissionProvider` (Declarative Minimal `AdmissionProvider`)

- **Purpose**: Zero-database standalone configuration for bare VoltAgent local development, CI, and static deployments (`VOLTAGENT_INTEGRATION=standalone`); external hosts with dynamic databases or multi-namespace control planes supply their own `AdmissionProvider` plugin via `VOLTAGENT_INTEGRATION`.
- **Sources**: Reads declarative YAML/JSON manifests (`profiles`, `providers`, `machine_profiles`, `mcp_servers`) keyed by optional `profile_id`, plus optional inline `runtime_config` passed on `POST /v3/threads`.
- **Secret hygiene (LD-6)**: Manifests reference secrets exclusively via `env://VAR_NAME` or `file:///run/secrets/...` indirections resolved into Worker memory at wake time (literal secrets rejected or flagged); nothing is written to VoltAgent PostgreSQL or Redis.
- **Turn-boundary config refresh (LD-9)**: Computes deterministic `config_hash = "sha256:<canonical-digest>"`; reloading manifests seamlessly applies the updated `runtime_config` on the next turn without disrupting active turns (emitting `config_changed` in `voltagent_thread_events`).

### 2.2 `DirectModelGateway` (`ModelGateway`)

- **Worker-hosted `pydantic-ai` path**: Uses `pydantic-ai-slim` native adapters (`OpenAI`, `Anthropic`, `Google Gemini`, generic `OpenAI-Compatible` including LiteLLM Proxy / OpenRouter / vLLM, Bedrock, Vertex) parameterized strictly by ephemeral in-memory credentials from `AdmissionProvider`.
- **OAR `/llm/{provider}/*` path**: Injects the resolved provider's upstream base URL and ephemeral API key into the shared streaming loopback proxy (§1), forwarding native vendor wire formats unbuffered (`FlushInterval = -1`) and reporting extracted token usage to `TelemetrySink`.

### 2.3 `S3ArtifactStore` & `LocalFsArtifactStore` (`ArtifactStore`)

Both adapters expose the identical immutable URI scheme `artifact://<uuidv7>` (binary payloads never enter VoltAgent PostgreSQL):

| Adapter | Target Deployment | Upload / Download Mechanism | Stage 3 `tombstone` GC |
| --- | --- | --- | --- |
| **`S3ArtifactStore`** | Distributed production (AWS S3 / MinIO / R2 / GCS S3-interop) | Short-lived pre-signed `PUT` / `GET` URLs (5–15m TTL) with `Content-Length` cap and optional SHA-256 verification | Deletes objects matching `(namespace, resource_group_id)` prefix or host artifact index upon `purge_scope(scope_type, scope_id)` |
| **`LocalFsArtifactStore`** | Single-node `MODE=all` / local dev (zero MinIO required) | Stores immutable blobs under `<data_dir>/artifacts/<namespace>/<resource_group_id>/<artifact_id>`; issues short-lived HMAC-signed URLs served via Gateway `/v3/artifacts/blob/{token}` and Worker `/artifacts/*` tunnel proxy | Removes matching namespace/group directories atomically on `purge_scope` |

### 2.4 `WebhookActorCallbackSink` & Pluggable `/host/*` (`ActorCallbackSink` & Tool Tunnel)

- **Signed Webhook delivery**: When a standalone webhook callback URL is configured for `ActorCallbackSink`, delivers `thread.turn_ended`, `thread.cancelled`, `thread.archived`, and `actor.handoff` events keyed by `(namespace, resource_group_id, channel_id, thread_id, correlation_id)` via the shared non-blocking outbox (§1):
  - `POST <url>` (`connect=5s, read=15s`), headers `X-VoltAgent-Event-Id` (idempotency key), `X-VoltAgent-Timestamp`, `X-VoltAgent-Signature: v1=<HMAC-SHA256(secret, f"{ts}.{raw_body}")>`;
  - Bounded exponential backoff retries (e.g., up to 6 attempts) on network errors / `429` / `5xx`; immediate stop + audit log on other `4xx`.
- **`/host/*` Reverse-H2 mount**: Disabled by default (`404`, least privilege); exposes a clean `register_host_asgi(app)` hook for host plugins that need custom reverse HTTP routes inside `Machine`s.

### 2.5 `OtelTelemetrySink` (`TelemetrySink`)

- Standard `OTEL_EXPORTER_OTLP_ENDPOINT` (gRPC/HTTP, directly compatible with Logfire, Jaeger, Tempo, Honeycomb) plus Prometheus `/metrics` scraping endpoint.
- Can run standalone or be composed alongside a host-specific `TelemetrySink` (allowing host deployments to observe standard OTel/Prometheus runtime telemetry alongside host-specific billing/tracing pipelines).
