# VoltAgent Runtime Design 07: Shared `Machine` (`opensol`) and Transport/OAR Implementations

Back to VoltAgent Overview: [README.md](./README.md) · Core Concepts: [concepts.md](./concepts.md) · Machine Abstraction: [04-machine-and-stub.md](./04-machine-and-stub.md) · Transport, MCP & OAR: [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) · Global Decision Ledger: [../decisions.md](../decisions.md) (Related: **LD-2 / LD-3 / LD-5 / LD-6 / LD-7 / LD-9 / LD-12 / LD-13**)

> **Shared Scope**: This document specifies the **host-agnostic runtime implementations** built directly into the VoltAgent product and **shared by all hosts**: `OpenSolMachineBackend` (`packages/opensol`) and host-neutral Tier 2 `voltagent-transportd` / `voltagent-oar-runner` wiring. External host integration packages supply configuration profiles and ephemeral credentials via `AdmissionProvider` (and optionally register proprietary `MachineBackend` or `/host/*` plugins), without duplicating sandbox clients or reverse-tunnel daemons.
>
> **Deferred Scope (`mcp_gateway`)**: Integrating `packages/mcp_gateway` is **explicitly out of current VoltAgent scope**. Worker-hosted `pydantic-ai` loops connect to configured upstream MCP servers directly via native MCP clients, and Tier 2 `/mcp/ext/*` proxying uses direct per-server forwarding inside `voltagent-worker`. Future adoption of `packages/mcp_gateway` is deferred until resident/persistent upstream session support lands.

---

## 1. Dependency Direction and Ownership Boundaries

```text
Host Control Plane (External Host Applications / Custom Clients)
  └── connects to VoltAgent via external HTTP (/v3/*) + WS (/v3/stream)

VoltAgent Runtime Core & Shared Integrations (apps/voltagent/)
  ├── apps/voltagent/server (FastAPI + SQLModel/Alembic + Redis, uv + pyrefly)
  │     ├── OpenSolMachineBackend  ──> packages/opensol (Rust async core + Python Async* SDK; zero VoltAgent/DB deps)
  │     └── voltagent.spi.loader          ──> startup-configured SPI plugin (standalone | installed voltagent.integrations pkg | module:factory)
  └── apps/voltagent/transportd           ──> independent Go static binary inside Machine (Reverse-H2 + proxy + files + OAR ctrl)
```

Three strict boundary rules apply across every host:
1. **One-way dependencies**: `packages/opensol` remains a completely independent package with **zero dependency on VoltAgent, PostgreSQL, Redis, or host concepts**. All VoltAgent-specific lifecycle (`ResourceGroup` GC, `voltagent_tool_effects`, `voltagent_pending_actions`, `fencing_token`) lives in VoltAgent's adapter layer.
2. **Pluggable backend registry**: `OpenSolMachineBackend` is VoltAgent's built-in default implementation covering standard backends (`local`, `docker`, `e2b`, `openshell`, `agent-sandbox`, `ssh`), while `MachineBackend` remains an open registry so any host integration can register proprietary backends alongside it.
3. **Two-tier activation (no forced in-sandbox daemon)**:
   - **Tier 1 (OpenSOL-only, zero in-sandbox daemon)**: Built-in Worker-hosted `pydantic-ai` Loops and Direct `Machine` API (`exec`, bounded `files/*`, `keep-awake`, `snapshots`) operate directly over `opensol.AsyncSandboxManager` + `opensol.AsyncConnection` (+ optional `AsyncProcessManager`).
   - **Tier 2 (`voltagent-transportd` + Reverse-H2 + OAR)**: Activated lazily only when a `Thread` runs Machine-hosted **OAR** (`harness.type = "oar"`) or sandbox processes must call back into Worker's `/llm/*`, `/mcp/*`, `/artifacts/*`, or `/host/*` routes.

---

## 2. Shared `Machine` Implementation: `OpenSolMachineBackend` (`packages/opensol`)

Reference package docs: `packages/opensol/README.md` · Python bindings: `packages/opensol/bindings/python/README.md`.

### 2.1 Profile vs. `voltagent_machines.machine_ref` Separation (LD-6)

`opensol` separates serializable access configuration (`BackendConfig`, containing credentials redacted in `repr`) and creation requests (`SandboxSpec`) from credential-free resource identities (`SandboxRef(backend, id)`). VoltAgent mirrors this exact split:

- **`MachineBackendProfile`** (owned by the host control plane and resolved ephemerally in Worker memory via `AdmissionProvider`, never stored in VoltAgent DB):
  - `profile_id`, `backend` (`local | docker | e2b | openshell | agent-sandbox | ssh`);
  - Ephemeral `opensol.BackendConfig` (with decrypted credentials in memory only) + default `opensol.SandboxSpec` template;
  - Optional Layer-3 `process_manager_config` (`pueue` / `tmux` over injected `Connection`) and optional `connection_override_template` (e.g., `SandboxdConfig` for Kubernetes `agent-sandbox`);
  - Physical dormancy policy: `idle_stop_ttl_seconds`, `active_keepalive_seconds`, `max_keep_awake_seconds`;
  - Tier 2 `transport_dial_mode`: `none | local_uds | docker_net | e2b_port | openshell_expose | k8s_service | ssh_forward`.
- **`voltagent_machines` columns**:
  - `voltagent_machines.backend_type`: open text identifier matching the backend key (`local`, `docker`, `e2b`, `openshell`, `agent-sandbox`, `ssh`, or any host-registered custom backend key) rather than a rigid PG enum;
  - `voltagent_machines.machine_ref`: versioned credential-free JSON:
    ```json
    {
      "v": 1,
      "profile_id": "e2b-code",
      "sandbox_ref": { "backend": "e2b", "id": "sbx_019abc..." },
      "local_layout": null,
      "connection_endpoint": null
    }
    ```
    For `local` (which has no OpenSOL `SandboxManager`), `sandbox_ref` is `null` and `local_layout` stores validated `(root_dir, home_dir, workspace_dir)` under the Worker's configured sandbox root.

### 2.2 Mapping the 4-Method `MachineBackend` Protocol onto `opensol`

| `MachineBackend` Method | `OpenSolMachineBackend` Behavior | Contracts & Error Semantics |
| --- | --- | --- |
| **`create_machine(...)`** | 1. Build memory-only `AsyncBackend(config)` and `SandboxSpec` carrying audit/reconciliation labels (`voltagent.namespace`, `voltagent.rg_id`, `voltagent.machine_id`);<br/>2. **Lifecycle backends** (`docker`/`e2b`/`openshell`/`agent-sandbox`): call `sandbox = await AsyncSandboxManager(backend).create(spec)`; if `docker` (OpenSOL `create` produces a stopped container), call `await sandbox.start()`; poll `await sandbox.inspect()` within an overall `asyncio.timeout` until `state == "running"`;<br/>3. **`local`**: atomically allocate `<local_root>/<namespace>/<machine_id>/{home,workspace}` (`0700`);<br/>4. If `snapshot_ref` is set, restore via `SnapshotBackend` (§2.5);<br/>5. Return serialized `machine_ref`. | `opensol` `create()` only guarantees the native request returned (not readiness) and never auto-retries; `state in {"failed", "completed"}` aborts immediately with compensating `delete()`. Timeouts reconcile via `labels["voltagent.machine_id"]` during GC. |
| **`acquire(machine_ref)`** | 1. Parse `machine_ref` and locally bind `sandbox = manager.get(SandboxRef(...))` (zero I/O);<br/>2. Call `info = await sandbox.inspect()`:<br/>   - `opensol.NotFoundError` or `info.state in {"failed", "completed"}` -> **raise `MachineLostError`** (never silently recreate, **LD-7**);<br/>   - `info.state == "stopped"` -> call `await sandbox.start()` and poll `inspect()` until `running` within `asyncio.timeout` (retry once on rare `ConflictError` race with Idle Stopper);<br/>3. Update `voltagent_machines.last_used_at = now()`;<br/>4. Bind `AsyncConnection(backend, target=ref)` (or `SandboxdConfig` for K8s) + optional `AsyncProcessManager`;<br/>5. Start in-memory `_keepalive` coroutine and return `OpenSolMachineLease`. | Lazy per-machine acquisition ([04-machine-and-stub.md](./04-machine-and-stub.md) §3.1). `PermissionError` / `TransportError` / `TimeoutError` propagate as transient/ops errors and are **never** misclassified as `MachineLostError`. |
| **`release(lease)`** | Cancel in-memory `_keepalive`, tear down any active `TransportTunnel` and `AsyncOutputSubscription.aclose()`, and drop local handles. | **Never calls `sandbox.stop()` on `release()`** — preserves concurrent multi-`Thread` sharing and transparent physical dormancy (**LD-7**). |
| **`destroy_machine(machine_ref)`** | **Lifecycle backends**: call `await manager.get(ref).delete()` (`NotFoundError` treated as idempotent success), then confirm disappearance via bounded `inspect()` -> `NotFoundError` polling before marking `destroyed`; **`local`**: terminate stray process group and remove directory pair. | Invoked only by Stage 2 `retire` GC or Stage 3 `tombstone` GC; overrides `awake_until`. |

### 2.3 6-Backend OpenSOL Adaptation Matrix & Capability Projection

Static `Machine` capability metadata exposed to callers/models ([04-machine-and-stub.md](./04-machine-and-stub.md) §2.3) is projected directly from `opensol`'s synchronous local `.capabilities()` without hardcoding drift:
- `sleep_behavior`: `"none"` when `stop is None`, `"freeze_memory"` when `stop["preserves_memory"] == True`, `"terminate_processes"` when `stop["preserves_memory"] == False`.

| OpenSOL Backend | Lifecycle (`SandboxManager`) | Short Exec (`Connection`) | Optional `ProcessManager` | Projected `sleep_behavior` | Physical Dormancy Mechanism | Key Isolation / Guardrail |
| --- | --- | --- | --- | --- | --- | --- |
| **`local`** | VoltAgent directory pair `(home, workspace)` | `LocalConfig` (`request_target_termination` cleans Unix pgid on cancel) | Composable `Pueue` / `Tmux` | `none` | None (persistent dirs) | `opensol` Local is explicitly **not a sandbox**; VoltAgent wraps exec with Linux **Landlock** (`rw` scoped to `(home, workspace)`, `ro` read-only) |
| **`docker`** | `DockerConfig` (`create` stopped -> `start`; `delete` force-removes container, not external volumes) | `AsyncConnection(backend, target=ref)` | Composable `Pueue` / `Tmux` in container | `terminate_processes` | **Generalized Worker Idle Stopper** (`sandbox.stop()`) | `host_config` enforces CPU/memory/non-privileged/network boundaries |
| **`e2b`** | `E2bConfig` (`auto_pause=True`, `autoPauseMemory=True`, native `fork`) | `AsyncConnection(backend, target=ref)` (lazy read-only `envd` discovery) | Native `envd` (`AsyncProcessManager`, PTY + streaming + `SIGKILL`) | `freeze_memory` | **E2B native `auto_pause` TTL** + Worker `_keepalive` | Unilateral cloud expiry -> `NotFoundError` -> honest `MachineLostError` |
| **`openshell`** | `OpenShellConfig` (native gRPC `Create/Get/Start/Stop/Delete`) | `AsyncConnection(backend, target=ref)` (gRPC `ExecSandbox`) | None | `terminate_processes` | **Generalized Worker Idle Stopper** (`sandbox.stop()`) | Mandatory TLS/mTLS + Bearer in memory only |
| **`agent-sandbox`** (K8s) | `AgentSandboxConfig` (`kubectl` `agents.x-k8s.io/v1beta1` CR + PVC) | Explicit `SandboxdConfig` (`stdin=None`) or Tier 2 `voltagent-transportd` | None | `terminate_processes` | **Generalized Worker Idle Stopper** (`sandbox.stop()` -> Suspended CR, keeps PVC) | `inspect()` trusts current generation observed conditions only |
| **`ssh`** | None (pre-provisioned host or per-machine dir) | `SshConfig` (`BatchMode`, strict `known_hosts`) | Composable remote `Pueue` / `Tmux` | `none` | None | Exit code `255` reports `TransportError`; `destroy_machine` removes dir only |

**Generalized Worker Idle Stopper**: Extending [04-machine-and-stub.md](./04-machine-and-stub.md) §2.2 beyond OpenShell alone, Worker GC scans `status = 'active' AND last_used_at < now() - idle_stop_ttl AND (awake_until IS NULL OR awake_until < now())` for **every** OpenSOL backend with `capabilities()["sandbox"]["stop"] is not None` and `native_idle_ttl == False` (`docker`, `openshell`, `agent-sandbox`), calling `sandbox.stop()` while keeping logical `voltagent_machines.status = 'active'`. During any `MachineLease`, `_keepalive` refreshes `last_used_at` periodically so active or shared machines are never stopped.

### 2.4 Direct Machine API (`exec`, `files/*`, `keep-awake`) & Optional `ProcessManager`

- **`exec` & cancellation**: Uses `AsyncConnection.exec(...)` / `.shell(...)` with bounded byte output caps (preventing OOM). Because non-`local` OpenSOL connections declare `cancellation = "no_target_termination_guarantee"`, VoltAgent uses `AsyncProcessManager.spawn()` + explicit `kill()`/`signal(15)` for deterministically cancellable commands when available, and honestly leaves `voltagent_tool_effects(status="started")` when cancellation cannot guarantee remote stop.
- **`files/{list,read,write,upload,download}`**:
  - Large files & cross-`Machine` transfers always use **`ArtifactStore` SPI** pre-signed URLs ([04-machine-and-stub.md](./04-machine-and-stub.md) §4);
  - **Tier 1 (zero daemon)**: bounded small-file operations (`<= 4 MiB`) run fixed controlled argv helpers over `AsyncConnection.exec(...)` with path-traversal and `rw | ro` enforcement; write checks `connection.capabilities()["stdin"]` first (rejecting raw writes over `sandboxd` where `stdin=None` in favor of `ArtifactStore` or Tier 2);
  - **Tier 2 (`voltagent-transportd`)**: streaming HTTP `/v1/files/*` over the Forward Data Plane.
- **Optional Layer-3 `ProcessManager`**: Strictly capability-gated from `AsyncProcessManager.capabilities()` (e.g., `terminal.screen` only for Tmux, `output.read` only for Pueue with `pueue_directory`, streaming `output.subscribe` only for `envd`). Tracked `ProcessRef`s are scoped to `thread_id` so `force` cancel terminates only that `Thread`'s processes on a shared `Machine`.

### 2.5 Portable `SnapshotBackend`

Since `opensol` does not define portable machine snapshots, VoltAgent provides a default `SnapshotBackend` backed by `ArtifactStore`:
- Captures the snapshot payload as a compressed `tar.zst` archive while **strictly excluding** `/var/lib/voltagent/harness-sessions/*` (OAR per-`Thread` state), `<runtime_dir>/tunnels/*`, and temp caches; uploads immutably to `ArtifactStore` (`snapshot://<artifact_id>`) and restores it during `create_machine`.
- `local` backend may optionally use host CoW/reflink directory snapshots with identical exclusion rules; unsupported/disabled backends honestly return `None`.

### 2.6 Verified OpenSOL Gaps and Minimal Upstream Extensions

Verified against `packages/opensol/crates/adapters/src/`:

| # | Gap | Verified Code Evidence | Impact & Resolution |
| --- | --- | --- | --- |
| **G1** | E2B `set_timeout` not yet exposed | `e2b.rs` supports `sandbox_timeout` and `auto_pause` on `create()`, but `start()` hardcodes `DEFAULT_SANDBOX_TIMEOUT = 300` and does not expose `POST /sandboxes/{id}/timeout` | Impacts custom `keep_awake` durations and clean keepalive on E2B. **Preferred**: add capability-gated `set_timeout` to `opensol` E2B adapter; **interim**: periodically refresh via `start()` (`connect` resets 300s) |
| **G2** | OpenShell `ExposeService` / `ForwardTcp` not yet wrapped | Both RPCs exist in `openshell.proto` (lines 208, 262) but `openshell.rs` wraps only lifecycle + `ExecSandbox` | **No impact on Tier 1**; needed for Tier 2 `voltagent-transportd` dialing on OpenShell |
| **G3** | `local` backend is non-sandboxed | `opensol` README explicitly states Local is not a sandbox | VoltAgent `OpenSolMachineBackend` wraps `local` execution in Linux Landlock + per-`machine_id` `(home_dir, workspace_dir)` |
| **G4** | `agent-sandbox` endpoint discovery & `sandboxd` `stdin=None` | `agent_sandbox.rs` manages CRs without guessing endpoints; `sandboxd.rs` declares `stdin=None` | K8s Profile sets `service=True` and derives `<name>.<ns>.svc.cluster.local:<port>` for `SandboxdConfig` / `voltagent-transportd`; file writes fall back to `ArtifactStore` / Tier 2 |

---

## 3. Shared Tier 2 `voltagent-transportd` Dialing over OpenSOL and OAR Integration

Implementing [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) across `OpenSolMachineBackend` with host-neutral naming (uniform across every host deployment):

### 3.1 Independent Go Daemon (`apps/voltagent/transportd`) & Per-OpenSOL-Backend Dial Matrix

- **Independent Go Program (`apps/voltagent/transportd/`)**: Implemented in **Go** and compiled as a zero-dependency static binary (`CGO_ENABLED=0`) for minimal footprint inside any Linux container/microVM (`net/http` + `h2c` over WebSocket + `httputil.ReverseProxy{FlushInterval: -1}` + Linux Landlock syscalls). Provides Forward Control Plane (`/v1/tunnels`, streaming `/v1/files/*`, OAR runner launch/control) and dual Loopback TCP / UDS local reverse proxy; strictly excludes daemon-side job-queue APIs, terminal multiplexers, and host-specific business routes.
- **Per-`Thread` OAR session isolation path**: `/var/lib/voltagent/harness-sessions/<thread_id>` (excluded from `Snapshot`, removed on `Thread` archive or `Machine` detach).

| OpenSOL Backend | `transport_dial_mode` | Worker Outbound Dial Target (Zero Worker Inbound Ports) |
| --- | --- | --- |
| `local` | `local_uds` | Local host UDS socket / loopback port with per-machine Landlock policy |
| `docker` | `docker_net` | Container IP + daemon port on internal Worker-reachable Docker network |
| `e2b` | `e2b_port` | `https://<daemon_port>-<sandbox_ref.id>.<e2b_config.sandbox_domain>` |
| `agent-sandbox` (K8s) | `k8s_service` | `http(s)://<cr_name>.<namespace>.svc.cluster.local:<daemon_port>` (`service=True`) |
| `openshell` | `openshell_expose` | Endpoint exposed via OpenShell `ExposeService` / `ForwardTcp` (Gap **G2**) |
| `ssh` | `ssh_forward` | Lease-scoped `ssh -W` / local port forward |

### 3.2 OAR (`@botiverse/oar`) Execution Wiring

When `harness.type == "oar"`, `voltagent-worker` acquires the single `is_execution_host = true` (`rw`) `Machine`, dials `voltagent-transportd`, creates a turn-scoped `TransportTunnel`, and opens/resumes `voltagent-oar-runner` with:
- `cwd = /workspace`, isolated `session_dir = /var/lib/voltagent/harness-sessions/<thread_id>`;
- `OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL` / `GEMINI_BASE_URL` -> `http://127.0.0.1:<port>/llm/{provider}` (authenticated solely via Landlock-scoped `tunnel_token` file; zero real API keys inside the `Machine`);
- MCP config -> `http://127.0.0.1:<port>/mcp/runtime` and `/mcp/ext/{server_id}` (with optional `voltagent-mcp-stdio-bridge` for stdio-only CLIs);
- Upfront OAR capability negotiation (`supports_mid_turn_steer`, `supports_compact`, `supports_pre_tool_effect_local`) and deterministic degradation (`steer -> after_turn | interrupt`).
- Retiring, detaching, replacing, or losing `host_machine_id` invalidates only the disposable `machine_local` Checkpoint and rebuilds cleanly on next wake via `Channel Replay Projection` ([02-agent-loop.md](./02-agent-loop.md) §2.3).
