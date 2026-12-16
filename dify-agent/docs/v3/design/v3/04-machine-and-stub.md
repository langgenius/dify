# `v3` Runtime Design 04: `ResourceGroup`, Logical `Machine` Abstraction, and Zero-Secrets Transport Boundary

Back to v3 Overview: [README.md](./README.md) | Core Concepts: [concepts.md](./concepts.md) | Transport, MCP & OAR: [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) | Global Decision Log: [../decisions.md](../decisions.md) (Related: **LD-5 / LD-6 / LD-7 / LD-9 / LD-12 / LD-13**)

---

## 1. Why Refactor the v2 Resource Model: `ResourceGroup` + Logical `Machine` (LD-7)

v2 (`dify-agent/src/dify_agent/runtime_backend/protocols.py`) forced the assumption that a mutable working directory (`Workspace`) could be detached from the compute instance + `$HOME` (`ExecutionBinding`) and independently plugged/unplugged across multiple distinct VMs (`existing_workspace_ref` / `destroy_workspace=False`). In real backends, however:
- **E2B, OpenShell, and Enterprise** are physically self-contained isolated VMs/containers that unconditionally raise `SharedWorkspaceUnsupportedError` and `WorkspacePreservationUnsupportedError`;
- Only **Local** isolates `(home_dir, workspace_dir)` by filesystem path under a single `shellctl` daemon;
- Meanwhile, real-world workloads genuinely require **multiple agents collaborating inside the same physical sandbox** (e.g., main agent + subagent coding and running tests in the same repository) as well as **a single `Thread` mounting multiple execution environments** (e.g., a standard app machine + a GPU machine, or an ephemeral working machine + a long-lived persistent machine).

v3 completely abandons the false abstraction of "hot-plugging volumes across independent VMs" and establishes a 100% backend-homogeneous resource abstraction and mapping following [concepts.md](./concepts.md) §2-3:

| Entity | Definition & Role | Typical Backend Mapping |
| --- | --- | --- |
| **`ResourceGroup`** (replaces v2 Workspace's logical container role) | **Purely logical, flat lifecycle and risk-control group** (analogous to a Kubernetes Namespace or Linux process group, with no parent-child hierarchy between groups): bundles 1..N `Thread`s, 0..N owned `Machine`s, and `Channel`s belonging to the same host unit into a single fate-sharing reclamation boundary, and holds `auto_wake_paused` plus optional `auto_wake_credits` | Exists solely in `v3` PostgreSQL (corresponds to no physical disk directory) |
| **`Machine`** (replaces v2 `Workspace + ExecutionBinding`) | **Logically isolated execution and tool space** (strictly owned by a **single owner `ResourceGroup`**; not equivalent to bare-metal hardware): atomically encapsulates a complete runtime environment, `$HOME`, `/workspace`, and command execution entrypoint; **operable independently of any `Thread` via Direct APIs**, with an **M:N mount relationship** to `Thread`s (same-group mounting only by default; supports host-explicit `allow_cross_group_mount` for controlled cross-group mounts) | - **Local**: A Landlock-isolated `(home_dir, workspace_dir)` logical space on a shared local transport host;<br/>- **E2B / OpenShell / Enterprise**: 1 independent microVM / container instance;<br/>- **Future extensions**: SSH / remote managed execution hosts |
| **`HomeSnapshot`** | Immutable initial `$HOME` seed snapshot belonging to a logical Agent (`tenant_id, agent_id`) | E2B Snapshot / Local Snapshot directory; backends without snapshot support (such as OpenShell) honestly return `None` |

---

## 2. Purely Logical `Machine`, Transparent Physical Liveness, and the `MachineBackend` Contract

### 2.1 Consolidated 4-Method Backend Protocol

Compared to v2 `protocols.py`, this completely removes `existing_workspace_ref`, `workspace_ref`, `destroy_workspace: bool`, the dual fields of `ExecutionBindingAllocation`, and `SharedWorkspaceUnsupportedError` / `WorkspacePreservationUnsupportedError`:

```text
MachineBackend (100% homogeneous across Local Landlock / E2B / OpenShell / Enterprise with zero special cases):
  - create_machine(tenant_id, resource_group_id, machine_id, home_snapshot_ref: str | None) -> machine_ref: str
  - acquire(machine_ref: str) -> MachineLease   # Transparently wakes underlying instance (if sleeping) and starts in-memory keepalive to refresh active TTL
  - release(lease: MachineLease) -> None        # Stops only this caller's keepalive and closes local client/tunnel; may send an optional best-effort idle hint, never forces a hard pause
  - destroy_machine(machine_ref: str) -> None   # Unconditionally and idempotently destroys the entire Machine (used only for retire / tombstone)

HomeSnapshotBackend (retains v2 semantics):
  - create_from_runtime(spec, source: MachineLease) -> snapshot_ref: str | None
  - delete(snapshot_ref: str) -> None
```

- **Local backend homogeneous alignment**: Each `machine_id` receives an isolated `(home_dir, workspace_dir)` pair bounded by Landlock; `destroy_machine` atomically cleans up both in one shot, eliminating cross-Machine directory reuse semantics.

### 2.2 Transparent Physical Liveness, Single-Tier Physical Idle-Sleep TTL, and 4-Backend Adaptation Matrix

v3 explicitly defines that **a `Machine` always appears to upper layers (`Thread`, Direct API, host) as a purely logical entity (only 3 states: `active | retired | destroyed`; its logical lifespan strictly follows its owner `ResourceGroup` or explicit single-machine `retire`, with no automatic cold eviction). Whether the underlying physical instance is currently running hot or sleeping is 100% transparent to callers**.

- **No `pause`/`resume` control APIs exposed, and no distributed Machine lease refcount table maintained**:
  - Any access calls `acquire(machine_ref)`, which transparently wakes a sleeping instance and updates `v3_machines.last_used_at`;
  - While holding a `MachineLease`, the Worker runs a periodic in-memory keepalive to renew the backend's inactivity timeout;
  - `release(lease)` only stops this caller's keepalive and closes the local client and `tunnel_id` (at most sending an optional best-effort `idle` hint to backends that support safe cooperative hinting; **never forces a hard `pause`**);
  - **Only a single physical idle-sleep TTL (minute-scale) exists system-wide**: once all concurrent callers release or a Worker crashes and nobody renews the keepalive, the instance automatically sleeps (releasing CPU/memory while preserving `$HOME` and `/workspace`, with logical status remaining `active`);
  - **Honest error on unilateral external reclamation (`MachineLostError`)**: if an external cloud provider unilaterally purges a long-paused instance (e.g., E2B exceeding its 30-day pause retention limit, or the Enterprise gateway returning `sandbox_expired`), `acquire()` honestly raises `MachineLostError` instead of silently fabricating a blank machine, allowing the host or user to explicitly decide whether to rebuild.

The concrete adaptation details across the 4 existing backends mapped against the repository code (`dify-agent/src/dify_agent/runtime_backend/`) are as follows:

| Backend | Fit | Physical Idle-Sleep TTL Execution & Code Changes |
| --- | --- | --- |
| **Local** (`local.py`) | **Direct fit (zero changes)** | Landlock-isolated directory pair `(home_dir, workspace_dir)` on a shared always-on local transport daemon with no physical boot/sleep state; `acquire` verifies directories and `release` only closes connections |
| **Enterprise** (`enterprise.py`) | **Direct fit (already uses this model)** | `acquire` transparently wakes via `health()`; already runs `_keepalive` (every 60s) during lease ownership to refresh the Gateway inactivity timer; `release` only stops `_keepalive` and closes the client, delegating sleep entirely to Gateway native TTL |
| **E2B** (`e2b.py`) | **Strong fit (2 adapter changes)** | Natively supports `on_timeout: {action: "pause", mode: "full"}` and `connect(..., on_resume="restore")`; requires **removing the unconditional hard `pause()` inside `release()`**, shortening per-call `active_timeout_seconds` (e.g., 180-300s), and attaching an in-memory `_keepalive` during `MachineLease` ownership (as in `enterprise.py`) to periodically refresh `set_timeout` (naturally staying warm across multi-turn chats without cold starts, then automatically full-pausing after 2-3 minutes of inactivity) |
| **OpenShell** (`openshell.py`) | **Requires internal Worker Idle Stopper** | `openshell.py` already implements transparent `start_sandbox` + transport daemon bootstrap + `expose_service` refresh in `acquire`, and does not stop the sandbox in `release()`; however, upstream OpenShell currently lacks a native inactivity `stop` TTL (its #2591 expiration deletes sandboxes outright). Inside the backend adapter layer, a background Worker sweep queries `backend_type = 'openshell' AND status = 'active' AND last_used_at < now() - openshell_idle_stop_ttl AND (awake_until IS NULL OR awake_until < now())` (e.g., 10-15 minutes, with active keepalives refreshing `last_used_at` every 60s) and invokes `stop_sandbox(machine_ref)` on its behalf. Logical status remains `active` and 100% transparent to upper layers (if `acquire` hits the rare `stop` race, it automatically retries once) |

### 2.3 Optional Bounded Keep-Awake (`keep_awake`)

Phase 1 **does not expose physical sleep/restart awareness and provides no read-only synchronous live runtime-status query API**. Each backend's static capabilities (`sleep_behavior: none | freeze_memory | terminate_processes`, `default_idle_sleep_seconds`, `supports_keep_awake`, `max_keep_awake_seconds`) can be supplied to the model alongside mount descriptions. For workloads that need asynchronous background processes (builds, test suites, temporary servers), v3 provides only one minimalist **optional bounded keep-awake (`keep_awake`)** primitive:

- **Unified semantics**: Until `v3_machines.awake_until` expires, the backend will not trigger physical sleep/stop, guaranteeing continuous CPU execution so async background processes keep running;
- **Invocation surface**: Exposed as an optional Direct API parameter (`keep_awake_seconds`), a standalone endpoint `POST /v3/machines/{machine_id}/keep-awake`, and an optional model-facing tool `machine_keep_awake(duration_seconds, machine?)` (passing `0` cancels early; unsupported backends honestly return `supported: false`);
- **Backend implementation & hard guardrails**: E2B calls native `set_timeout(min(duration, max_keep_awake_seconds))`; OpenShell's Idle Stopper checks `awake_until` and skips stopping; Enterprise pushes the timeout or relies on lightweight Worker sweeps to renew until `awake_until`; Local is a no-op;
- **Mandatory upper bound & retirement precedence**: Must enforce a hard `max_keep_awake_seconds` cap (e.g., default 1800-3600s) and tenant quotas; as soon as the `ResourceGroup` or the `Machine` itself is retired, destruction proceeds immediately regardless of `awake_until`.

### 2.4 Configuration Version Evolution, Single-Machine Retirement, and `HomeSnapshot` Decoupling (LD-9 / LD-12)

- **Routine config publishes do not recreate existing `Machine`s**: Newly created `Machine`s use the latest `home_snapshot_id`; already-active `Machine`s are merely flagged `home_outdated = true` to protect in-progress `/workspace` files;
- **Breaking environment upgrades (`env_generation`)**: When a config increments `env_generation` or triggers "Rebuild Machine", the old `Machine` is explicitly retired and a new `Machine` is created to replace the `v3_thread_machines` mount;
- **Transparent context notification & `HomeSnapshot` hygiene**: Whenever a single `Machine` is explicitly retired, replaced due to an `env_generation` rebuild, or unilaterally lost by the underlying cloud (`MachineLostError`), affected `Thread`s receive a clear notification in context or an explicit error (see [02-agent-loop.md](./02-agent-loop.md) §2.2; if that `Machine` also hosted a `machine_local` OAR Checkpoint, the Checkpoint pointer is invalidated and rebuilt via `Channel Replay Projection`). In addition, `HomeSnapshot` capture (`POST /v3/machines/{machine_id}/snapshots`) strictly excludes per-`Thread` isolated OAR harness session directories (`/var/lib/dify-agent/harness-sessions/*`, see [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.4) so private conversation state never leaks into shared Agent templates.

---

## 3. `Thread <-> Machine` M:N Mounting and Multi-Agent Collaboration Model

`v3_thread_machines(thread_id, machine_id, alias, is_default, is_execution_host, permissions: rw | ro, mounted_at)` covers all topologies (`0`, `1:1`, `1:N`, `N:1`, and `M:N`) with a single join table (`is_execution_host` designates the sole `rw` host machine for `machine_local` OAR harnesses; see [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.4):

### 3.1 Zero-Friction LLM Tool Ergonomics and Lazy Per-Machine `acquire`

1. **Adaptive tool surface by mount count**:
   - **0 mounts**: Shell and file tools are not exposed; if auto-provisioning on demand is enabled in config, the first shell tool call lazily creates 1 `Machine` in the same `ResourceGroup` with `alias = "default"` and `is_default = true` and mounts it;
   - **1 mount (95% of common cases)**: Tool calls omit the `machine` parameter and automatically route to the `is_default = true` `Machine`;
   - **2+ mounts**: The system prompt lists every mounted `Machine`'s `alias`, summary, and read/write permissions (`rw | ro`), and tools accept an explicit `machine="<alias>"` parameter (defaulting to the default machine when omitted).
2. **Lazy per-machine `acquire`**:
   - When a `Thread` wakes into `running`, it **does not preemptively wake all of its mounted `Machine`s**; only when the current turn actually invokes a tool targeting a specific `Machine` does it call `acquire(machine_ref)` (transparently waking the backend and starting in-memory keepalive) and establish a dedicated reverse tunnel;
   - On turn completion or cancellation, `release(lease)` is called for all acquired machines to stop this turn's keepalive and close local clients/tunnels (physical sleep is left to the backend's inactivity TTL).

### 3.2 Security and Concurrency Boundaries for Multiple `Thread`s Sharing One `Machine`

1. **Single-owner ownership and cross-group mount red lines (default same-group hard isolation + explicit opt-in cross-group mount)**:
   - **Unique owner `ResourceGroup` (preserving group-wide synchronous lifecycle)**: Every `Machine` strictly belongs to a single owner `v3_machines.resource_group_id`. When a borrowing `ResourceGroup` is retired, it only detaches mounts (`DELETE FROM v3_thread_machines`) and **never destroys** the external owner's `Machine`. Only when the owner `ResourceGroup` is retired (or on explicit single-machine `retire`) is the physical `Machine` destroyed, forcefully detaching all `v3_thread_machines` pointing to it (including cross-group borrowers, reusing the §2.4 retirement notification mechanism);
   - **Default same-group hard isolation (`allow_cross_group_mount = false`)**: All standard ephemeral/private `Machine`s default to `allow_cross_group_mount = false`, enforcing `thread.resource_group_id == machine.resource_group_id` at the `v3` DB layer (violations return `403`);
   - **Controlled explicit cross-group mount (`allow_cross_group_mount = true`)**: Only when the host explicitly declares `allow_cross_group_mount = true` when creating a long-lived shareable/persistent `Machine` may the host -- after performing its own authorization checks -- mount it across groups onto `Thread`s in other `ResourceGroup`s within the **same `tenant_id`** (`thread.tenant_id == machine.tenant_id`, supporting `rw | ro`). The LLM cannot initiate cross-group mounts on its own, and lazy default machine creation always provisions inside `thread.resource_group_id`;
   - **Billing attribution**: `Machine` usage during cross-group borrowing (reported via `TelemetrySink`) is uniformly attributed to the `Machine`'s owner `ResourceGroup` and tenant.
2. **Shared-container trust domain and command/tunnel isolation**:
   - Every `(thread, machine)` execution allocates an isolated `TransportTunnel` (`tunnel_id` + 256-bit `tunnel_token` scoped per process under Landlock on Linux) and an isolated process group / OAR runner session (dropping legacy `shellctl` job/tmux management; see [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1, §3.4): when `Thread` A is `force`-cancelled, the Worker terminates only `Thread` A's active process group and deletes its `tunnel_id`, **never interfering with `Thread` B's active execution or tunnels on the same `Machine`**;
   - However, processes and filesystems inside the same Linux container / OS UID share OS-level visibility: sharing a `Machine` is appropriate only for **same-trust-domain collaboration** (e.g., main agent + delegated subagent working in the same repository, or same-tenant collaborative group chat). If multiple agents hold vastly different external privileges and require strong isolation, they should mount separate `Machine`s by default.
3. **`HomeSnapshot` and image consistency**:
   - A single physical VM/container can only be initialized from one base image / `HomeSnapshot`; `Thread`s sharing a `Machine` share its environment and `/workspace`. If two agents depend on mutually incompatible toolchain images, each should use its own `Machine` (and exchange files via the §4 Artifact Bus).
4. **Concurrent read/write control**:
   - Mounts support declaring `permissions = "ro"` (e.g., a code-review or audit agent mounting a shared `Machine` read-only, enforced by the tool layer and backends supporting Landlock / read-only policies);
   - `v3_machines.access_mode` supports `concurrent` (default, allowing parallel read/write on the same machine, e.g., one agent editing code while another analyzes logs) and `exclusive_shell` (optional, serializing shell commands on the same machine to prevent file overwrites).

---

## 4. Cross-`Machine` File Collaboration (Artifact / File Bus)

When two agents each mount separate `Machine`s (e.g., across different `ResourceGroup`s without explicit cross-group mounting, or an agent collaborating with an external orchestrator node), file transfer goes uniformly through the **`ArtifactStore` SPI** ([05-interfaces.md](./05-interfaces.md) §3) using **immutable managed file references (generic Artifact URIs, such as S3/MinIO URIs in standalone mode or a host-customized scheme)**:

1. **Artifact upload**: Agent A uploads files as immutable managed objects through `ArtifactStore` via `reply_to(..., attachments=["/workspace/report.pdf"])` or a file upload tool, obtaining a generic `artifact_uri` (e.g., `artifact://<id>` or a host-defined prefix);
2. **Metadata envelope transfer**: `MessageEnvelope.content.attachments` carries only immutable references and metadata (`uri`, `name`, `mime`, `size`; binary data is never stored in `v3` PostgreSQL);
3. **On-demand pull**: Agent B (or an external orchestrator node) pulls the file on demand into its own `Machine` via a pre-signed download URL from `ArtifactStore`.

---

## 5. Standalone Reverse-H2 Transport (`TransportTunnel`) and Zero-Secrets-at-Rest Memory Model (LD-5 / LD-6 / LD-13)

1. **Pure transport extracted from legacy `agent-stub` / `shellctl`**: v3 extracts only the reversed HTTP/2-over-WebSocket transport channel into a standalone, host-agnostic **`Machine Reverse-H2 Transport`** layer (`TransportTunnel`, **excluding `shellctl` process/job management and `agent-stub` business routes**; full wire protocol, loopback TCP/UDS listeners, MCP-over-Tunnel, and OAR integration are detailed in [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1-2). The lease-holding `dify-agent-worker` lazily dials an isolated `tunnel_id` per `(thread, machine)` to serve `/llm/*`, `/mcp/*`, `/artifacts/*`, and optional host-mounted `/host/*` routes inside the `Machine`; **Workers never expose any inbound listening ports**.
2. **Zero secrets at rest**: `v3` PostgreSQL and Redis strictly prohibit persisting any plaintext tokens, API keys, or signing keys.
3. **Wake admission exchanges for short-lived in-memory credentials**: Before a Worker claims an `idle` / `interrupted` `Thread` to start a turn or execute an approved `PendingAction`, it must invoke the `AdmissionProvider` SPI (see [05-interfaces.md](./05-interfaces.md) §3) to obtain short-lived runtime credentials with a 15-30 minute TTL. These reside exclusively in Worker process memory inside `TunnelContext` and are never written to `Machine` environment variables or disk (`DIFY-SEC-05`); processes inside the `Machine` see only the ephemeral local `tunnel_token` bound to their `TransportTunnel`.
4. **Permanent denial vs. transient backoff**:
   - `401 / 403 / 404` (revocation, invalid credentials, archived agent, tombstone): writes an `admission_denied(reason)` fact, marks pending `v3_inbox_deliveries` as `dropped(reason="admission_denied")`, clears `has_pending_work`, and releases the lease -- **never retrying infinitely**;
   - `5xx` or timeout: schedules retries using bounded exponential backoff via `v3_threads.next_wake_at`.
5. **Proactive renewal for long turns and dual-layer revocation**: Before a single turn approaches the credential TTL (e.g., 15 minutes), the Worker proactively renews and re-verifies permissions via `AdmissionProvider`, immediately issuing a `force` cancel and tearing down the `TransportTunnel` if renewal is denied. Simultaneously, `POST /v3/revocations` nudges the lease-holding Worker to re-verify/abort immediately, reinforced by real-time host-side authorization on every outbound call.
