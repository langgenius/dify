# VoltAgent Runtime Design 06: Standalone Reverse-H2 Transport, MCP-over-Tunnel, and OAR Machine-Hosted Execution

Back to VoltAgent Overview: [README.md](./README.md) | Core Concepts: [concepts.md](./concepts.md) | Machine Abstraction: [04-machine-and-stub.md](./04-machine-and-stub.md) | OpenSOL & Transport Implementation: [07-machine-opensol-and-transport.md](./07-machine-opensol-and-transport.md) | Global Decision Ledger: [../decisions.md](../decisions.md) (Related: **LD-2 / LD-3 / LD-5 / LD-6 / LD-7 / LD-13**)

---

## 1. Standalone VoltAgent Machine Reverse-H2 Transport Channel (LD-13)

### 1.1 Scope Boundary: What Is Included vs. Deliberately Excluded

VoltAgent isolates all Machine-to-Worker reverse communication into a dedicated, host-agnostic subsystem — **`Machine Reverse-H2 Transport` (`TransportTunnel`)** — with a strict boundary between pure transport/proxying and concerns intentionally kept out:

| Category | Included in VoltAgent Standalone Transport | Deliberately Excluded from VoltAgent Transport |
| --- | --- | --- |
| **Control & Framing** | Outbound WebSocket dial from Worker to `Machine` (`TunnelDialConfig`: WS URL derivation, duplicate-free `Host` header override, optional mTLS `SSLContext`, Bearer auth, `use_env_proxy`, `compression=None`); Reversed HTTP/2 (`h2c`) multiplexed over binary WebSocket frames | **Daemon-side process/job managers & terminal multiplexers**: job-queue APIs (`/v1/jobs/*` `run`, `wait`, `input`, `tail`, `terminate`, `delete`), tmux session wrapping, SQLite job ledgers, and offset-based PTY polling loops |
| **Local Proxy & Isolation** | Per-tunnel 128-bit `tunnel_id` + 256-bit CSPRNG `tunnel_token` (indexed only by SHA-256 hash in daemon memory, written atomically `0600` to disk, Landlock-scoped per process on Linux); unbuffered streaming reverse proxy (`FlushInterval = -1`, `DisableCompression = true`); unconditional stripping of local auth & hop-by-hop headers | **Host-specific business routes & auth fallbacks**: hardcoded vendor path allowlists, direct unauthenticated or JWE HTTP fallbacks, public metadata bypasses (`/_catalog`, `/_version`), host-specific session rotation hooks, and vendor-prefixed headers/env vars |
| **Worker Dispatch & Resilience** | In-process `h2` server bridged to a pluggable ASGI Transport Router with H2 flow-control backpressure, double-decode path-traversal defense, WS keepalive pings, reconnect grace window (`30s`) with generation fencing, and fail-fast non-retry on disconnect | Any direct coupling to host APIs, user identity models, or hardcoded tool endpoints (host adapters mount optional reverse routes via the generic `/host/*` SPI hook) |

> **Naming boundary**: To avoid collision with `Channel` (the scoped durable message bus primitive in [concepts.md](./concepts.md) §2), VoltAgent names each reverse transport instance a **`TransportTunnel`** identified by **`tunnel_id`**.

### 1.2 Dual-Plane Communication Topology Between Worker and `Machine`

`voltagent-worker` exposes **zero inbound listening ports** (**LD-5**), and `Machine` instances operate behind NAT or strict egress policies. All communication between Worker and `Machine` therefore runs over two clean, complementary outbound planes initiated by Worker:

```mermaid
flowchart LR
    subgraph WK["voltagent-worker (Zero Inbound Ports · Holds Lease & Ephemeral Credentials)"]
        Driver["Thread Control Shell<br/>OAR Driver / Direct Machine Client"]
        H2Srv["Worker Reverse-H2 Server<br/>(h2 server over outbound binary WS)"]
        Router["Pluggable ASGI Transport Router<br/>(Injects trusted TunnelContext per stream)"]
        LLM["/llm/* Proxy<br/>-> ModelGateway SPI"]
        MCP["/mcp/* Server & Proxy<br/>-> EgressGate / PendingAction / Upstream MCP"]
        ART["/artifacts/* Proxy<br/>-> ArtifactStore SPI"]
        HOST["/host/* Optional Mount<br/>-> Host Adapter SPI"]

        H2Srv --> Router
        Router --> LLM
        Router --> MCP
        Router --> ART
        Router --> HOST
    end

    subgraph MCH["Machine (Local Landlock / Docker / E2B / OpenShell / K8s / Custom)"]
        TD["VoltAgent Machine Transport Daemon<br/>(Tunnel Control + H2 Client over WS<br/>+ Local Reverse Proxy: Loopback TCP & UDS)"]
        OAR["OAR Runner + Coding Harness<br/>(Claude Code / Codex / OpenCode / Pi)"]
        PROC["Local Shell / CLI / MCP Clients"]

        OAR -- "HTTP/1.1 + Streamable HTTP MCP<br/>Bearer tunnel_token" --> TD
        PROC -- "HTTP/1.1 / UDS<br/>Bearer tunnel_token" --> TD
    end

    Driver -- "Plane 1: Forward Data Plane (Worker -> Machine)<br/>Tunnel CRUD · Direct files/exec · OAR Control Stream" --> TD
    H2Srv -- "Plane 2: Reverse-H2 Tunnel (Worker dials WS -> Machine)<br/>Reversed H2 Client (Machine) -> H2 Server (Worker)" --> TD
```

- **Plane 1 — Forward Data Plane (Worker -> `Machine`)**: Uses each `MachineBackend`'s native outbound data-plane endpoint (Local socket/loopback, Docker network, E2B host port, OpenShell `ExposeService`, Kubernetes service, SSH forward, or custom backend proxy). Carries tunnel lifecycle calls (`POST /v1/tunnels`, `DELETE /v1/tunnels/{tunnel_id}`), Direct Machine `files`/`exec` operations, and the Worker-to-OAR control/record stream (§3).
- **Plane 2 — Reverse-H2 Transport Tunnel (`Machine` -> Worker over Worker-dialed WS)**: Worker allocates a `tunnel_id` and dials `GET /v1/tunnels/{tunnel_id}/stream` (WebSocket upgrade). Inside that single binary WebSocket, roles invert at the HTTP/2 layer: the `Machine` daemon acts as an **HTTP/2 Client** (`h2c` over `websocket.NetConn`), while `voltagent-worker` acts as an **HTTP/2 Server** (`h2.connection.H2Connection(client_side=False)`). Every concurrent outbound call from inside the `Machine` (LLM streaming, MCP tool calls, persistent MCP SSE notifications, Artifact uploads) multiplexes onto independent H2 streams over that single WebSocket.

### 1.3 Wire Protocol, Local Exposure, and Security Contract

1. **Tunnel allocation & cryptographic isolation (Machine side)**:
   - `POST /v1/tunnels` allocates a 128-bit hex `tunnel_id` and a 256-bit CSPRNG `tunnel_token`.
   - `tunnel_token` is never returned over the network; it is indexed solely by its SHA-256 digest (`byTokenHash`) in daemon memory and written atomically (`0600`) to `<runtime_dir>/tunnels/<tunnel_id>/token`.
   - On Linux/Landlock backends, only processes spawned for that `tunnel_id` receive read-only access to its token file, preventing sibling `Thread`s sharing the same `Machine` from spoofing another `Thread`'s tunnel.
2. **Dual local proxy listeners (Loopback TCP + UDS)**:
   - The VoltAgent Machine Transport Daemon serves the local reverse proxy on **both**:
     - **Loopback TCP (`http://127.0.0.1:<port>`)**: required for standard LLM SDKs (`OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL`), OAR harnesses, and standard Streamable HTTP MCP clients that speak plain loopback HTTP;
     - **Unix Domain Socket (`<runtime_dir>/proxy.sock`, `0600`)**: retained for UDS-native local CLI clients.
   - Both listeners require `Authorization: Bearer <tunnel_token>` or `X-Tunnel-Token: <tunnel_token>` on every request (fail-closed `401 tunnel_unauthorized`; zero unauthenticated fallback routes).
3. **Header sanitization & path-traversal defense**:
   - The Machine proxy unconditionally strips `Authorization`, `X-Tunnel-Token`, and RFC hop-by-hop headers (`Connection`, `Upgrade`, `Te`, `Keep-Alive`, `Transfer-Encoding`, `Proxy-*`) before forwarding over H2 so local tokens never leak upstream and sandbox processes cannot spoof Worker credentials.
   - The Worker H2 server re-strips sensitive and `X-Forwarded-*` headers, normalizes and validates paths across double URL-decoding (`%252e%252e`), rewrites `:authority`/`Host` to a fixed internal authority (`voltagent-transport.internal`), and dispatches strictly against registered route prefixes (`/llm/`, `/mcp`, `/artifacts/`, `/host/`).
4. **H2 multiplexing, flow control, and streaming parameters**:
   - `MAX_CONCURRENT_STREAMS`: default `64` (configurable up to `128`) so concurrent LLM requests, persistent `GET /mcp` SSE streams, parallel `POST /mcp` tool calls, and artifact transfers never starve one another.
   - `ENABLE_PUSH = 0`; per-stream H2 window flow control (`local_flow_control_window` / `acknowledge_received_data`) enforces backpressure end to end.
   - Unbuffered streaming: Machine proxy sets `FlushInterval = -1` and `DisableCompression = true`, with **no idle write timeout killing long-lived SSE streams** (liveness is governed by WS pings + SSE heartbeat comments).
   - Route-scoped request body caps (e.g., `16 MiB` for `/llm/*` prompt payloads, `4 MiB` for `/mcp/*` JSON-RPC payloads, streaming chunked limit for `/artifacts/*`).
5. **Trusted `TunnelContext` injection (Worker side)**:
   - On every inbound H2 stream, the Worker resolves a dynamic, in-memory `TunnelContext(tunnel_id, namespace, resource_group_id, thread_id, machine_id, fencing_token, credential_resolver)` and injects it into the ASGI scope. All downstream services (`/llm/*`, `/mcp/*`, `/artifacts/*`, `/host/*`) read identity and short-lived credentials exclusively from `TunnelContext` (**LD-6**).
6. **Keepalive, reconnect grace, and strict non-retry semantics**:
   - Bidirectional WebSocket keepalive pings (`20s` interval / `10s` timeout).
   - On unexpected WS drop, the Machine daemon keeps the `tunnel_id` alive for a bounded `graceWindow` (`30s`) with a monotonic generation counter (`gen++`). Incoming local requests block up to `pendingWaitTimeout` (`5s`) awaiting Worker reconnection and then fail cleanly with `503 tunnel_unavailable`.
   - Requests already in flight when the stream drops immediately return `502 tunnel_disconnected` and are **never auto-retried** by the transport layer (preventing duplicate non-idempotent side effects).
   - On Turn completion, lease loss, or `force` cancel, Worker closes the WS, drains/cancels in-flight ASGI streams, and calls `DELETE /v1/tunnels/{tunnel_id}` (idempotent), immediately invalidating `byTokenHash` and deleting the token file without disturbing any sibling `Thread` sharing the same `Machine`.

---

## 2. MCP Over the Reverse-H2 Transport Channel (LD-2 / LD-3 / LD-13)

### 2.1 Streamable HTTP MCP Over Reversed H2-over-WS

VoltAgent standardizes all MCP traffic across the Worker <-> `Machine` boundary on the **MCP Streamable HTTP** transport riding directly over the Reverse-H2 Transport Tunnel's loopback TCP listener (`http://127.0.0.1:<port>/mcp/...`):

| MCP Operation | Wire Mapping Over `TransportTunnel` | Flow & Lifecycle Semantics |
| --- | --- | --- |
| **Initialize / Tool & Resource RPC** | `POST http://127.0.0.1:<port>/mcp/<mount>`<br/>`Authorization: Bearer <tunnel_token>`<br/>`Accept: application/json, text/event-stream`<br/>`Mcp-Session-Id: <sid>` | Machine proxy validates & strips `<tunnel_token>` -> forwards on a dedicated H2 stream -> Worker ASGI MCP Router validates `TunnelContext` and responds with `application/json` (fast RPC) or streamed `text/event-stream` (long-running call with progress notifications) |
| **Server-Push Notifications** | `GET http://127.0.0.1:<port>/mcp/<mount>`<br/>`Accept: text/event-stream` | Occupies 1 concurrent H2 stream for pushing `notifications/tools/list_changed` (e.g., after turn-boundary config reload or dynamic machine mount) and periodic `: keepalive\n\n` comments; does not block parallel `POST` calls |
| **Session Teardown** | `DELETE http://127.0.0.1:<port>/mcp/<mount>` | Explicitly releases the in-memory `Mcp-Session-Id` state on the Worker (also reclaimed automatically when the `TransportTunnel` closes at turn end) |
| **Legacy `stdio`-Only Clients** | Local `voltagent-mcp-stdio-bridge` shim -> same `http://127.0.0.1:<port>/mcp/<mount>` | Optional thin local shim inside the `Machine` for any CLI/tool that only speaks stdio MCP, keeping the wire transport 100% unified on Streamable HTTP |

### 2.2 Three MCP Namespaces Exposed by Worker

Worker's in-process MCP ASGI Router mounts logical MCP servers onto the active `TransportTunnel` according to the `Thread`'s effective `runtime_config` (from `AdmissionProvider` SPI) and mounted `Machine` list:

| Mount Path | Logical Server | Capabilities Exposed to the `Machine` |
| --- | --- | --- |
| **`/mcp/runtime`** | **Built-in VoltAgent Runtime MCP Server** | 1) **Messaging & Egress**: `reply_to(to, content, attachments?)`, `deliver_draft(draft_id, to)`, `discard_draft(draft_id)` -> directly calls Worker's standalone `EgressGate` (**LD-3**);<br/>2) **`ExecutionActor` Orchestration**: `spawn_subagent(...)`, `deliver_actor(...)` -> returns immediate non-blocking handles (**LD-2**);<br/>3) **Multi-Machine Peer Access** (auto-exposed when the `Thread` mounts `2+` `Machine`s): `remote_machine_exec(machine="<alias>", ...)`, `remote_machine_files_*(machine="<alias>", ...)` -> Worker executes on peer mounted `Machine`s while enforcing `rw \| ro` mount permissions;<br/>4) **Artifact Bus**: `upload_artifact`, `download_artifact` -> backed by `ArtifactStore` SPI;<br/>5) **Bounded Keep-Awake**: `machine_keep_awake(duration_seconds, machine?)` (**LD-7**);<br/>6) **Optional Policy-Gated Self-Service Tools** (disabled by default; opt-in via `runtime_config`, optionally gated by `PendingAction`; see [05-interfaces.md](./05-interfaces.md) §4.3): `read_channel_messages` / `search_channel_messages`, `cancel_subagent`, `compact_context`, and same-group `create_machine` / `retire_machine` / `capture_snapshot`. Host-only `/v3/*` control endpoints and `VOLTAGENT_API_TOKEN` are **never** exposed over `TransportTunnel` ([05-interfaces.md](./05-interfaces.md) §4.1) |
| **`/mcp/ext/{server_id}`** | **Zero-Secrets Upstream MCP Proxy** | Proxies remote SaaS, enterprise, or host-provided MCP servers configured for the `Agent`. The `Machine` **never receives upstream MCP OAuth/PAT/API credentials and needs no direct network egress to upstream MCP servers**: Worker resolves short-lived credentials in memory via `AdmissionProvider` SPI, injects upstream auth headers on the Worker side, and streams responses back over H2 |
| **`/mcp`** *(optional)* | **Aggregated Virtual MCP Gateway** | Optional single-endpoint facade combining `/mcp/runtime` and `/mcp/ext/*` with server-prefixed tool names for harnesses or deployments that prefer a single MCP URL |

### 2.3 Security, `ToolEffect` Tracking, and Non-Blocking `PendingAction` on MCP Calls

Because every `/mcp/*` invocation passes synchronously through `voltagent-worker`, all core VoltAgent runtime guarantees apply natively — even when the Agent Loop itself executes inside a `Machine`:

1. **Two-phase `voltagent_tool_effects` ledger**: Before executing or forwarding any MCP `tools/call`, Worker atomically records `ToolEffect(tool_call_id, tool_name, idempotency_class, status="started")` guarded by `fencing_token`, and updates it to `"completed" | "failed"` upon completion.
2. **Native non-blocking high-risk tool gate (`PendingAction`, LD-2)**: When a call to `/mcp/ext/*` or a gated `/mcp/runtime` tool requires human approval, Worker's MCP interceptor halts before forwarding upstream, freezes validated arguments into `voltagent_pending_actions` (with `(thread_id, tool_name, args_hash)` deduplication), writes an `action_card` to the owning `Channel`, and immediately returns a closed MCP `CallToolResult` (`{"status": "pending_approval", "action_id": "..."}`). The harness closes the tool step cleanly, finishes the turn back to `idle`, releases the `TransportTunnel`, and allows the `Machine` to sleep via backend TTL while waiting for human approval.
3. **Fencing and instant cancellation cutoff**: When a `Thread` loses its lease or receives a `force` cancel, Worker immediately closes the `TransportTunnel` (cancelling all in-flight MCP ASGI handlers and invalidating `tunnel_token` on the `Machine`). Any lingering process inside the `Machine` immediately receives `401`/`502` on subsequent MCP, LLM, or Artifact calls.
4. **Disconnect semantics**: `Mcp-Session-Id` state is scoped to the `TransportTunnel` lifetime in Worker memory. If the WebSocket disconnects mid-`tools/call`, the transport fails fast with `502 tunnel_disconnected` (no silent proxy replay) while `voltagent_tool_effects` preserves the honest `started` fact.

---

## 3. OAR Machine-Hosted Agent Loop and `Checkpoint <-> Machine` Locality (LD-13)

### 3.1 Why OAR Only (Phase Scope)

For external harnesses running **inside a `Machine`**, VoltAgent standardizes exclusively on **OAR (`@botiverse/oar`)** alongside the built-in Worker-hosted `pydantic-ai` loop (other wire protocols such as ACP are intentionally deferred to keep one unified control surface):

- OAR already provides a single provider-independent abstraction over major coding-agent CLIs (Claude Code, Codex, OpenCode, Pi, etc.) with a unified ordered record stream (`open`, `prompt`, `steer`, `queue`, `withdraw`, `abort`, `compact`, `dispose`) and **strict upfront capability checking**;
- Its record-stream contract maps directly onto VoltAgent's `voltagent_thread_events`, `deliver(when=...)`, `withdraw`, and `EgressGate` semantics without inventing a second control vocabulary.

### 3.2 Execution Topology: Worker Control Shell + Machine-Side OAR Runner

When a `Thread` is configured with `harness.type = "oar"`, **`voltagent-worker` remains the sole lease-holding Thread Control Shell** while a lightweight **`voltagent-oar-runner`** process executes inside the designated `Machine`:

```mermaid
sequenceDiagram
    participant PG as VoltAgent PostgreSQL
    participant WK as voltagent-worker (Control Shell)
    participant TD as Machine Transport Daemon
    participant OAR as voltagent-oar-runner (inside Machine)
    participant SPI as ModelGateway / Upstream MCP

    WK->>PG: Claim Thread (SKIP LOCKED + Lease/Fencing)
    WK->>WK: AdmissionProvider SPI -> config + ephemeral in-memory creds
    WK->>TD: acquire(host_machine_id) + POST /v1/tunnels
    WK->>TD: Dial Reverse-H2 WS (/v1/tunnels/{id}/stream)
    WK->>TD: Forward Data Plane: attach/open OAR session<br/>(harness_session_id, session_dir, /llm/* & /mcp/* loopback URLs)
    TD->>OAR: Spawn/resume OAR runtime (cwd=/workspace, token file via Landlock)

    WK->>OAR: prompt(MessageEnvelope) [or mid-turn steer / abort]
    OAR->>TD: POST http://127.0.0.1:{port}/llm/* (Bearer tunnel_token)
    TD->>WK: Reverse-H2 stream (stripped token)
    WK->>SPI: ModelGateway SPI (ephemeral in-memory key)
    SPI-->>WK: Token stream -> TelemetrySink
    WK-->>OAR: Streamed LLM response

    OAR->>TD: POST http://127.0.0.1:{port}/mcp/runtime (reply_to / tools/call)
    TD->>WK: Reverse-H2 stream
    WK->>WK: EgressGate / ToolEffect / PendingAction -> Channel DB write
    WK-->>OAR: Closed MCP CallToolResult

    OAR-->>WK: OAR Record Stream (tool events, text deltas, turn_ended)
    WK->>WK: EgressGate 4-state filter -> voltagent_channel_messages + voltagent_thread_events
    WK->>PG: Persist machine_local Checkpoint metadata + last_consumed_channel_seq
    WK->>TD: Close OAR turn + DELETE /v1/tunnels/{id} + release(MachineLease)
```

### 3.3 `Checkpoint` <-> `Machine` Relationship: Ownership Unchanged, Explicit Storage Locality

Running OAR inside a `Machine` **does not transfer `Checkpoint` ownership to `Machine`**. `Thread` remains the sole owner of `Checkpoint / Harness Session`, and `Channel` remains the sole lossless source of truth. Instead, `voltagent_thread_checkpoints` introduces an explicit **storage locality discriminator** (`locality`):

| Checkpoint Locality | Backing Execution Mode | Where Session Payload Lives | Persisted in `voltagent_thread_checkpoints` | Relationship to `Machine` |
| --- | --- | --- | --- | --- |
| **`control_plane`** (default) | Built-in `pydantic-ai` loop in `voltagent-worker` | VoltAgent PostgreSQL (`snapshot_payload`) | Full serialized `ContinuableSnapshot`, `config_hash`, `state` | **None** (`host_machine_id = NULL`); retiring or losing any `Machine` never invalidates the Checkpoint |
| **`machine_local`** | OAR runner inside a `Machine` | Local disk of `host_machine_id` inside an isolated `session_dir` | Pointer metadata only: `harness_type = "oar"`, `oar_runtime`, `harness_session_id`, `host_machine_id` (nullable soft ref), `session_dir`, `last_consumed_channel_seq` | **Soft execution & storage affinity**: `Machine` hosts the disposable hot cache, never owns `Thread` state |

Because `Checkpoint / Harness Session` is already modeled as disposable physical state across turns ([02-agent-loop.md](./02-agent-loop.md) §1.1, §2.3), every lifecycle event stays deterministic without brittle cross-VM session tarball syncing:

1. **Normal sleep and wake**: When the turn ends, `Thread` returns to `idle`, Worker tears down the `TransportTunnel` and stops keepalive, and `host_machine_id` sleeps via backend TTL with its filesystem intact. On the next wake, Worker calls `acquire(host_machine_id)` and opens OAR with `resume(harness_session_id)` for instant hot resumption and Prompt Cache continuity.
2. **Host `Machine` retired, replaced, detached, or lost (`MachineLostError`)**:
   - The `machine_local` Checkpoint pointer is immediately invalidated (`invalidated_reason = "host_machine_detached | retired | lost"`, `host_machine_id = NULL`);
   - **`Thread` (`thread_id`), `Channel` history, `voltagent_thread_events`, and all other mounted `Machine`s remain intact**;
   - On the next wake (once a replacement `rw` `execution_host` `Machine` is mounted, or if the `Thread` switches back to `pydantic-ai`), Worker automatically executes **`Channel Replay Projection`** ([02-agent-loop.md](./02-agent-loop.md) §2.3), seeds a fresh OAR `open` session up to `last_consumed_channel_seq`, and appends `harness_session_rebuilt` to `voltagent_thread_events`.
3. **Switching harnesses (`pydantic-ai` <-> OAR or between OAR runtimes)**: Reuses the exact same `Channel Replay Projection` path within the same `thread_id`, recording `harness_switched` in `voltagent_thread_events`.

### 3.4 Four Mandatory Operational Guardrails for Machine-Hosted OAR

1. **Single `rw` `execution_host` under M:N mounting**:
   - `voltagent_thread_machines` adds `is_execution_host: bool` (default `false`; DB constraint enforces at most one `true` per `thread_id`, and `is_execution_host = true` requires `permissions = 'rw'`).
   - A `machine_local` OAR `Thread` cannot run with `0` mounted `Machine`s (either lazily creates a default `rw` `Machine` inside its own `ResourceGroup` with `is_execution_host = true` if auto-provisioning is enabled, or rejects execution with a clear validation error).
   - Any additional mounted `Machine`s (`N - 1` peer machines, `rw` or `ro`, same-group or explicitly cross-group mounted) are exposed to the OAR agent automatically through `/mcp/runtime` remote-machine tools.
2. **Per-`thread_id` isolated harness state directory and `Snapshot` exclusion**:
   - OAR's runner binds each `Thread`'s private harness session files to an isolated path **outside `$HOME`** (e.g., `/var/lib/voltagent/harness-sessions/<thread_id>`, injected via harness config/env overrides).
   - This simultaneously solves three hazards:
     - **Shared-`Machine` concurrency**: Multiple OAR `Thread`s sharing one `Machine` never contend on the same CLI SQLite database or session index;
     - **Clean cross-group detach & archive cleanup**: Unmounting a borrowed `Machine` or archiving a single `Thread` cleanly removes `/var/lib/voltagent/harness-sessions/<thread_id>` without touching peer `Thread`s or the owner's `/workspace`;
     - **`Snapshot` hygiene**: `POST /v3/machines/{machine_id}/snapshots` explicitly excludes any harness runtime session paths, guaranteeing private conversation histories are **never leaked into shared Agent `Snapshot` templates**.
3. **Zero-secrets LLM proxying**:
   - Real LLM API keys never enter `Machine` environment variables or disk. Worker configures the OAR runner with `http://127.0.0.1:<port>/llm/{provider}` and the turn-scoped `tunnel_token`; Worker translates inbound `/llm/*` requests to `ModelGateway` SPI and reports token metering via `TelemetrySink`.
4. **Explicit OAR capability matrix and deterministic degradation**:
   - Honoring OAR's strict capability checking, every OAR runtime declares its supported capabilities to the Worker Control Shell (`supports_mid_turn_steer`, `supports_compact`, `supports_pre_tool_effect_local`):
     - **Mid-turn `steer`**: Used natively when the underlying OAR runtime supports it; otherwise degrades deterministically to `after_turn` or `interrupt` (abort + re-prompt) per `Thread` delivery policy — never silently dropped.
     - **Two-phase `ToolEffect` & `PendingAction` boundary**: Worker-proxied `/mcp/*` tools always receive exact pre-execution `ToolEffect(status="started")` tracking and non-blocking `PendingAction` gating (§2.3). Local shell/file tools executed directly inside the OAR harness are recorded in `voltagent_thread_events` and coarse-grained `ToolEffect` entries from OAR's ordered record stream; local tool execution relies on the `Machine`'s OS/Landlock sandbox boundary rather than blocking the OAR process indefinitely on human approvals.
     - **Forced cancellation (`force`)**: Worker aborts the OAR runner session over the Forward Data Plane (terminating only this `Thread`'s OAR process group, never disturbing peer `Thread`s on a shared `Machine`) and immediately destroys the `TransportTunnel` (`DELETE /v1/tunnels/{tunnel_id}`).
