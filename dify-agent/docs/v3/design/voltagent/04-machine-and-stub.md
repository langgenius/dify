# VoltAgent Runtime Design 04: `ResourceGroup`, Logical `Machine` Abstraction, and Zero-Secrets Transport Boundary

Back to VoltAgent Overview: [README.md](./README.md) | Core Concepts: [concepts.md](./concepts.md) | Transport, MCP & OAR: [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) | OpenSOL Shared Implementation: [07-machine-opensol-and-transport.md](./07-machine-opensol-and-transport.md) §2 | Global Decision Log: [../decisions.md](../decisions.md) (Related: **LD-5 / LD-6 / LD-7 / LD-9 / LD-12 / LD-13**)

---

## 1. Resource Model: `ResourceGroup` + Logical `Machine` (LD-7)

Many runtime systems attempt to detach a mutable working directory from its compute instance + `$HOME` and hot-plug it independently across distinct VMs. In real sandbox backends, however:
- **Self-contained VM/container backends** (Docker, E2B, OpenShell, Kubernetes `agent-sandbox`, and managed cloud VMs) bind filesystem and compute into a single isolated instance and cannot cleanly detach or share mutable volumes across arbitrary independent VMs;
- Meanwhile, real-world workloads genuinely require **multiple agents collaborating inside the same physical sandbox** (e.g., main agent + subagent coding and running tests in the same repository) as well as **a single `Thread` mounting multiple execution environments** (e.g., a standard app machine + a GPU machine, or an ephemeral working machine + a long-lived persistent machine).

VoltAgent avoids the false abstraction of "hot-plugging volumes across independent VMs" and establishes a 100% backend-homogeneous resource abstraction and mapping following [concepts.md](./concepts.md) §2-3:

| Entity | Definition & Role | Typical Backend Mapping |
| --- | --- | --- |
| **`ResourceGroup`** | **Purely logical, flat lifecycle and risk-control group** (analogous to a Kubernetes Namespace or Linux process group, with no parent-child hierarchy between groups): bundles 1..N `Thread`s, 0..N owned `Machine`s, and `Channel`s belonging to the same host unit into a single fate-sharing reclamation boundary, and holds `auto_wake_paused` plus optional `auto_wake_credits` | Exists solely in VoltAgent PostgreSQL (corresponds to no physical disk directory) |
| **`Machine`** | **Logically isolated execution and tool space** (strictly owned by a **single owner `ResourceGroup`**; not equivalent to bare-metal hardware): atomically encapsulates a complete runtime environment, `$HOME`, `/workspace`, and command execution entrypoint; **operable independently of any `Thread` via Direct APIs**, with an **M:N mount relationship** to `Thread`s (same-group mounting only by default; supports host-explicit `allow_cross_group_mount` for controlled cross-group mounts) | - **Local**: A Landlock-isolated `(home_dir, workspace_dir)` logical space on the local host;<br/>- **Docker / E2B / OpenShell / Kubernetes (`agent-sandbox`)**: 1 independent container / microVM / sandbox CR instance;<br/>- **SSH / Custom backends**: Remote managed execution host or host-registered backend plugin |
| **`Snapshot`** | Immutable initial filesystem seed (`snapshot_ref`), scoped to `namespace` (optionally tagged by caller metadata) | Portable `ArtifactStore` archive / Local CoW snapshot / native backend snapshot; backends without snapshot support honestly return `None` |

---

## 2. Purely Logical `Machine`, Transparent Physical Liveness, and the `MachineBackend` Contract

### 2.1 Consolidated 4-Method Backend Protocol

VoltAgent defines a single, minimal, 100% backend-homogeneous 4-method `MachineBackend` protocol with no backend-specific workspace detachment or volume-preservation flags:

```text
MachineBackend (100% homogeneous across Local Landlock / Docker / E2B / OpenShell / K8s / SSH / Custom backends):
  - create_machine(namespace, resource_group_id, machine_id, snapshot_ref: str | None) -> machine_ref: str
  - acquire(machine_ref: str) -> MachineLease   # Transparently wakes underlying instance (if sleeping) and starts in-memory keepalive to refresh active TTL
  - release(lease: MachineLease) -> None        # Stops only this caller's keepalive and closes local client/tunnel; may send an optional best-effort idle hint, never forces a hard pause
  - destroy_machine(machine_ref: str) -> None   # Unconditionally and idempotently destroys the entire Machine (used only for retire / tombstone)

SnapshotBackend:
  - create_from_runtime(spec, source: MachineLease) -> snapshot_ref: str | None
  - delete(snapshot_ref: str) -> None
```

- **Local backend homogeneous alignment**: Each `machine_id` receives an isolated `(home_dir, workspace_dir)` pair bounded by Landlock; `destroy_machine` atomically cleans up both in one shot, eliminating cross-Machine directory reuse semantics.

### 2.2 Transparent Physical Liveness, Single-Tier Physical Idle-Sleep TTL, and Backend Dormancy Patterns

VoltAgent explicitly defines that **a `Machine` always appears to upper layers (`Thread`, Direct API, host) as a purely logical entity (only 3 states: `active | retired | destroyed`; its logical lifespan strictly follows its owner `ResourceGroup` or explicit single-machine `retire`, with no automatic cold eviction). Whether the underlying physical instance is currently running hot or sleeping is 100% transparent to callers**.

- **No `pause`/`resume` control APIs exposed, and no distributed Machine lease refcount table maintained**:
  - Any access calls `acquire(machine_ref)`, which transparently wakes a sleeping instance and updates `voltagent_machines.last_used_at`;
  - While holding a `MachineLease`, the Worker runs a periodic in-memory keepalive to renew the backend's inactivity timeout;
  - `release(lease)` only stops this caller's keepalive and closes the local client and `tunnel_id` (at most sending an optional best-effort `idle` hint to backends that support safe cooperative hinting; **never forces a hard `pause`**);
  - **Only a single physical idle-sleep TTL (minute-scale) exists system-wide**: once all concurrent callers release or a Worker crashes and nobody renews the keepalive, the instance automatically sleeps (releasing CPU/memory while preserving `$HOME` and `/workspace`, with logical status remaining `active`);
  - **Honest error on unilateral external reclamation (`MachineLostError`)**: if an external cloud provider unilaterally purges a long-paused instance (e.g., E2B exceeding its 30-day pause retention limit, or a managed sandbox provider returning a permanent expiry / `NotFound` error), `acquire()` honestly raises `MachineLostError` instead of silently fabricating a blank machine, allowing the host or user to explicitly decide whether to rebuild.

All backends fit into one of three uniform physical dormancy patterns (see [07-machine-opensol-and-transport.md](./07-machine-opensol-and-transport.md) §2.3 for the concrete 6-backend built-in `OpenSolMachineBackend` matrix; host-registered custom `MachineBackend` plugins follow the exact same rules):

| Dormancy Pattern | Typical Backends | Execution & Keepalive Behavior |
| --- | --- | --- |
| **Always-on / Non-sleeping (`sleep_behavior = none`)** | `local` (Landlock dirs), `ssh` | No physical sleep/stop state; `acquire` validates target reachability and `release` closes local handles |
| **Native idle-sleep TTL (`native_idle_ttl = true`)** | `e2b` (`auto_pause` full memory freeze), managed cloud gateways with native inactivity timers | `acquire` transparently wakes the instance and attaches an in-memory `_keepalive` coroutine to refresh the provider's inactivity TTL while leased; `release` stops `_keepalive` and delegates sleep to the provider's native TTL |
| **Generalized Worker Idle Stopper (`native_idle_ttl = false`, stop supported)** | `docker`, `openshell`, Kubernetes `agent-sandbox` | `acquire` transparently starts stopped instances and `_keepalive` periodically refreshes `voltagent_machines.last_used_at`; a background Worker sweep queries `status = 'active' AND last_used_at < now() - idle_stop_ttl AND (awake_until IS NULL OR awake_until < now())` and calls `stop` while leaving logical `voltagent_machines.status = 'active'` (rare `acquire`/`stop` races retry once) |

### 2.3 Optional Bounded Keep-Awake (`keep_awake`)

Phase 1 **does not expose physical sleep/restart awareness and provides no read-only synchronous live runtime-status query API**. Each backend's static capabilities (`sleep_behavior: none | freeze_memory | terminate_processes`, `default_idle_sleep_seconds`, `supports_keep_awake`, `max_keep_awake_seconds`) can be supplied to the model alongside mount descriptions. For workloads that need asynchronous background processes (builds, test suites, temporary servers), VoltAgent provides only one minimalist **optional bounded keep-awake (`keep_awake`)** primitive:

- **Unified semantics**: Until `voltagent_machines.awake_until` expires, the backend will not trigger physical sleep/stop, guaranteeing continuous CPU execution so async background processes keep running;
- **Invocation surface**: Exposed as an optional Direct API parameter (`keep_awake_seconds`), a standalone endpoint `POST /v3/machines/{machine_id}/keep-awake`, and an optional model-facing tool `machine_keep_awake(duration_seconds, machine?)` (passing `0` cancels early; unsupported backends honestly return `supported: false`);
- **Backend implementation & hard guardrails**: Backends with native inactivity timeouts (e.g., E2B) extend their native timeout via `set_timeout` / keepalive sweeps; backends managed by the Generalized Worker Idle Stopper (e.g., Docker, OpenShell, Kubernetes `agent-sandbox`) check `awake_until` and skip stopping; custom backends extend native timers or rely on lightweight Worker sweeps until `awake_until`; non-sleeping backends (`local`, `ssh`) are no-ops;
- **Mandatory upper bound & retirement precedence**: Must enforce a hard `max_keep_awake_seconds` cap (e.g., default 1800-3600s) and namespace quotas; as soon as the `ResourceGroup` or the `Machine` itself is retired, destruction proceeds immediately regardless of `awake_until`.

### 2.4 Configuration Version Evolution, Single-Machine Retirement, and `Snapshot` Decoupling (LD-9 / LD-12)

- **Routine config publishes do not recreate existing `Machine`s**: Newly created `Machine`s are seeded from the requested `snapshot_ref` (recorded factually in `voltagent_machines.base_snapshot_id`); already-active `Machine`s are never forcibly recreated on routine config updates so in-progress `/workspace` files remain protected;
- **Explicit Machine rebuild / rotation**: Whether an existing `Machine` should be rebuilt onto a newer `Snapshot` or base image is a host-side policy decision (hosts can compare `voltagent_machines.base_snapshot_id` against their current target snapshot or react to an explicit "Rebuild Machine" action). When rebuilding, the host explicitly retires the old `Machine` (`POST /v3/machines/{machine_id}/retire`), creates a replacement `Machine` with the new `snapshot_ref`, and updates `voltagent_thread_machines` mounts;
- **Transparent context notification & `Snapshot` hygiene**: Whenever a single `Machine` is explicitly retired, replaced, or unilaterally lost by the underlying cloud (`MachineLostError`), affected `Thread`s receive a clear notification in context or an explicit error (see [02-agent-loop.md](./02-agent-loop.md) §2.2; if that `Machine` also hosted a `machine_local` OAR Checkpoint, the Checkpoint pointer is invalidated and rebuilt via `Channel Replay Projection`). In addition, `Snapshot` capture (`POST /v3/machines/{machine_id}/snapshots`) strictly excludes per-`Thread` isolated OAR harness session directories (`/var/lib/voltagent/harness-sessions/*`, see [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.4) so private conversation state never leaks into shared Agent templates.

---

## 3. `Thread <-> Machine` M:N Mounting and Multi-Agent Collaboration Model

`voltagent_thread_machines(thread_id, machine_id, alias, is_default, is_execution_host, permissions: rw | ro, mounted_at)` covers all topologies (`0`, `1:1`, `1:N`, `N:1`, and `M:N`) with a single join table (`is_execution_host` designates the sole `rw` host machine for `machine_local` OAR harnesses; see [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.4):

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
   - **Unique owner `ResourceGroup` (preserving group-wide synchronous lifecycle)**: Every `Machine` strictly belongs to a single owner `voltagent_machines.resource_group_id`. When a borrowing `ResourceGroup` is retired, it only detaches mounts (`DELETE FROM voltagent_thread_machines`) and **never destroys** the external owner's `Machine`. Only when the owner `ResourceGroup` is retired (or on explicit single-machine `retire`) is the physical `Machine` destroyed, forcefully detaching all `voltagent_thread_machines` pointing to it (including cross-group borrowers, reusing the §2.4 retirement notification mechanism);
   - **Default same-group hard isolation (`allow_cross_group_mount = false`)**: All standard ephemeral/private `Machine`s default to `allow_cross_group_mount = false`, enforcing `thread.resource_group_id == machine.resource_group_id` at the VoltAgent DB layer (violations return `403`);
   - **Controlled explicit cross-group mount (`allow_cross_group_mount = true`)**: Only when the host explicitly declares `allow_cross_group_mount = true` when creating a long-lived shareable/persistent `Machine` may the host -- after performing its own authorization checks -- mount it across groups onto `Thread`s in other `ResourceGroup`s within the **same `namespace`** (`thread.namespace == machine.namespace`, supporting `rw | ro`). The LLM cannot initiate cross-group mounts on its own, and lazy default machine creation always provisions inside `thread.resource_group_id`;
   - **Billing attribution**: `Machine` usage during cross-group borrowing (reported via `TelemetrySink`) is uniformly attributed to the `Machine`'s owner `ResourceGroup` and `namespace`.
2. **Shared-container trust domain and command/tunnel isolation**:
   - Every `(thread, machine)` execution allocates an isolated `TransportTunnel` (`tunnel_id` + 256-bit `tunnel_token` scoped per process under Landlock on Linux) and an isolated process group / OAR runner session (with zero shared job-queue or terminal-multiplexer coupling; see [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1, §3.4): when `Thread` A is `force`-cancelled, the Worker terminates only `Thread` A's active process group and deletes its `tunnel_id`, **never interfering with `Thread` B's active execution or tunnels on the same `Machine`**;
   - However, processes and filesystems inside the same Linux container / OS UID share OS-level visibility: sharing a `Machine` is appropriate only for **same-trust-domain collaboration** (e.g., main agent + delegated subagent working in the same repository, or same-namespace collaborative group chat). If multiple agents hold vastly different external privileges and require strong isolation, they should mount separate `Machine`s by default.
3. **`Snapshot` and image consistency**:
   - A single physical VM/container can only be initialized from one base image / `Snapshot`; `Thread`s sharing a `Machine` share its environment and `/workspace`. If two agents depend on mutually incompatible toolchain images, each should use its own `Machine` (and exchange files via the §4 Artifact Bus).
4. **Concurrent read/write control**:
   - Mounts support declaring `permissions = "ro"` (e.g., a code-review or audit agent mounting a shared `Machine` read-only, enforced by the tool layer and backends supporting Landlock / read-only policies);
   - `voltagent_machines.access_mode` supports `concurrent` (default, allowing parallel read/write on the same machine, e.g., one agent editing code while another analyzes logs) and `exclusive_shell` (optional, serializing shell commands on the same machine to prevent file overwrites).

---

## 4. Cross-`Machine` File Collaboration (Artifact / File Bus)

When two agents each mount separate `Machine`s (e.g., across different `ResourceGroup`s without explicit cross-group mounting, or an agent collaborating with an external orchestrator node), file transfer goes uniformly through the **`ArtifactStore` SPI** ([05-interfaces.md](./05-interfaces.md) §3) using **immutable managed file references (generic Artifact URIs, such as S3/MinIO URIs in standalone mode or a host-customized scheme)**:

1. **Artifact upload**: Agent A uploads files as immutable managed objects through `ArtifactStore` via `reply_to(..., attachments=["/workspace/report.pdf"])` or a file upload tool, obtaining a generic `artifact_uri` (e.g., `artifact://<id>` or a host-defined prefix);
2. **Metadata envelope transfer**: `MessageEnvelope.content.attachments` carries only immutable references and metadata (`uri`, `name`, `mime`, `size`; binary data is never stored in VoltAgent PostgreSQL);
3. **On-demand pull**: Agent B (or an external orchestrator node) pulls the file on demand into its own `Machine` via a pre-signed download URL from `ArtifactStore`.

---

## 5. Standalone Reverse-H2 Transport (`TransportTunnel`) and Zero-Secrets-at-Rest Memory Model (LD-5 / LD-6 / LD-13)

1. **Dedicated pure Reverse-H2 transport**: VoltAgent isolates all Machine-to-Worker reverse communication into a standalone, host-agnostic **`Machine Reverse-H2 Transport`** layer (`TransportTunnel`, strictly scoped to transport, local proxying, streaming files, and OAR control; full wire protocol, loopback TCP/UDS listeners, MCP-over-Tunnel, and OAR integration are detailed in [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1-2). The lease-holding `voltagent-worker` lazily dials an isolated `tunnel_id` per `(thread, machine)` to serve `/llm/*`, `/mcp/*`, `/artifacts/*`, and optional host-mounted `/host/*` routes inside the `Machine`; **Workers never expose any inbound listening ports**.
2. **Zero secrets at rest**: VoltAgent PostgreSQL and Redis strictly prohibit persisting any plaintext tokens, API keys, or signing keys.
3. **Wake admission exchanges for short-lived in-memory credentials**: Before a Worker claims an `idle` / `interrupted` `Thread` to start a turn or execute an approved `PendingAction`, it must invoke the `AdmissionProvider` SPI (see [05-interfaces.md](./05-interfaces.md) §3) to obtain short-lived runtime credentials with a 15-30 minute TTL. These reside exclusively in Worker process memory inside `TunnelContext` and are never written to `Machine` environment variables or disk; processes inside the `Machine` see only the ephemeral local `tunnel_token` bound to their `TransportTunnel`.
4. **Permanent denial vs. transient backoff**:
   - `401 / 403 / 404` (revocation, invalid credentials, archived agent, tombstone): writes an `admission_denied(reason)` fact, marks pending `voltagent_inbox_deliveries` as `dropped(reason="admission_denied")`, clears `has_pending_work`, and releases the lease -- **never retrying infinitely**;
   - `5xx` or timeout: schedules retries using bounded exponential backoff via `voltagent_threads.next_wake_at`.
5. **Proactive renewal for long turns and dual-layer revocation**: Before a single turn approaches the credential TTL (e.g., 15 minutes), the Worker proactively renews and re-verifies permissions via `AdmissionProvider`, immediately issuing a `force` cancel and tearing down the `TransportTunnel` if renewal is denied. Simultaneously, `POST /v3/revocations` nudges the lease-holding Worker to re-verify/abort immediately, reinforced by real-time host-side authorization on every outbound call.
