# `dify-agent` v3 Standalone Product Architecture Overview

Back to Global Overview: [../README.md](../README.md) · Core Concepts: [concepts.md](./concepts.md) · Global Decision Ledger: [../decisions.md](../decisions.md) · Dify Host Integration: [../v3_dify_integration/README.md](../v3_dify_integration/README.md)

---

## 1. Product Positioning: Host-Agnostic Headless Persistent Agent Runtime

`dify-agent` v3 is a **standalone persistent agent runtime and orchestration engine** delivered as a single container image (supporting `MODE=gateway | worker | all`), built by default on `pydantic-ai` (2.78+) with bridge support for multiple external harnesses:

> **Positioning Analogy**: An infrastructure-grade developer product (analogous to **Temporal + Fly Machines + Scoped Durable Message Bus** for the agent domain) -- capable of running standalone via `StandaloneAdapter` without any upper-layer platform, while also serving as the underlying engine for any host control plane (with Dify as its flagship host; see [../v3_dify_integration/README.md](../v3_dify_integration/README.md) for the integration design).

### 1.1 Core Capability Boundaries of the Standalone `v3` Product

- **What it fully owns**:
  - Dedicated PostgreSQL authoritative runtime state (15 core tables + independent Alembic migrations) and a Redis real-time fan-out and wake-nudge channel;
  - Decoupled stateless Gateway and stateful Worker pool (PG `FOR UPDATE SKIP LOCKED` + `Lease/Fencing Token` single-writer mutual exclusion + Lease Reaper crash recovery);
  - Five domain-agnostic runtime primitives: **`ResourceGroup` / `Machine` / `Channel` / `Thread` / `Checkpoint`**;
  - Harness-agnostic standalone `EgressGate` (dual-track delivery via direct plain-text `@to:`/`DONE` + `reply_to`, 4-state first-line buffering, zero-rewrite recovery via `deliver_draft`);
  - Multi-backend `Machine` pool with transparent physical online/sleep state (Local Landlock / E2B / OpenShell / Enterprise + M:N mounting + Direct Machine API + optional bounded `keep_awake` + background GC);
  - Standalone **Machine Reverse-H2 Transport** (`TransportTunnel`, extracted without legacy `shellctl` job management or `agent-stub` business logic), Streamable HTTP **MCP-over-Tunnel** (`/mcp/runtime` & `/mcp/ext/*`), and **OAR Machine-hosted execution** (`machine_local` Checkpoint locality);
  - Multiplexed `WS /v3/stream` with lossless streaming replay and backpressure isolation;
  - Zero static-credentials-at-rest memory model and 5 pluggable outbound SPIs.
- **What it intentionally excludes (left entirely to the host control plane)**:
  - End-user / account systems, caller isolation domains, product-level RBAC, and multi-client public authentication;
  - `Agent` asset catalogs, publishing workflows, billing, RAG knowledge bases, and frontend UI;
  - Higher-level host business entities (applications, user-facing conversations, workflow orchestration, debug drafts, etc.).

### 1.2 Three Foundational Contracts Adopted from OAR (`botiverse/oar`)

v3 does not bind to a specific OAR SDK, but adopts three foundational design principles battle-tested across multiple runtimes:

1. **Single ordered Record Stream**: Control commands and execution milestone facts share a monotonically increasing sequence number `seq`; state is derived deterministically by folding records, avoiding multiple drifting state machines.
2. **Unified `deliver(input, { when, origin })` semantics**: Explicitly distinguishes four delivery timings (`now` / `after_turn` / `when_idle` / `interrupt`) and three origin types (`user` / `notification` / `automation`).
3. **Honest liveness and Resume/Replay separation**: `resume` restores model context, while `replay` replays persisted facts by `after_seq`; crashes, forced terminations, and lease expirations are recorded as explicit facts in the record stream, and tool outcomes are never fabricated.

---

## 2. Standalone Runtime Internal Architecture

```mermaid
flowchart TB
    Host["Host Control Plane / Edge Gateway / Standalone Client<br/>(HTTP Control API + Multiplexed WS /v3/stream)"]

    subgraph V3["dify-agent v3 Standalone Runtime"]
        GW["dify-agent-gateway (MODE=gateway · Stateless · N Replicas)<br/>HTTP Control API · Direct Machine Entry · Multiplexed WS /v3/stream<br/>PG after_seq Replay + Redis Live Deduplicated Fan-Out"]
        PG[("v3 PostgreSQL<br/>Dedicated DB/Schema · Authoritative Runtime State<br/>ResourceGroups · Machines · ThreadMachines(M:N)<br/>Channels · ChannelMessages · Threads · ThreadEvents · Checkpoints · PendingActions")]
        REDIS[("v3 Redis<br/>Real-Time Delta Pub/Sub · Wake/Steer/Cancel/Revocation Nudges")]
        WK["dify-agent-worker (MODE=worker · Execution Pool · M Replicas)<br/>SKIP LOCKED + Lease/Fencing · Thread Loop / OAR Driver · Machine Execution Proxy<br/>Standalone EgressGate · Reverse-H2 Transport & MCP Proxy · Reaper & GC"]
        MCH["Machine Backend Pool (Logically Isolated Execution & Tool Spaces)<br/>Local (Landlock) / E2B / OpenShell / Enterprise"]

        GW <--> PG
        GW <--> REDIS
        WK <--> PG
        WK <--> REDIS
        WK <--> MCH
    end

    SPI["5 Pluggable Outbound SPIs (StandaloneAdapter / HostAdapter)<br/>1. AdmissionProvider  2. ModelGateway  3. ArtifactStore<br/>4. ActorCallbackSink & Tool Tunnel  5. TelemetrySink"]

    Host -- "Bearer API Token<br/>HTTP Control + WS /v3/stream" --> GW
    WK -- "Zero Static Credentials · Ephemeral In-Memory Injection Only" --> SPI
```

---

## 3. Documentation Guide (Module 1 & Module 2)

| Module | Document | Core Content |
| --- | --- | --- |
| **Module 1: Core Concepts** | [concepts.md](./concepts.md) | The 5 runtime primitives of the standalone `v3` product (`ResourceGroup` / `Machine` / `Channel` / `Thread` / `Checkpoint`) + host external identifier conventions, ownership vs. reference edges, three-stage lifecycle, and core invariants |
| **Module 2: Subsystem Architecture** | [01-runtime-and-storage.md](./01-runtime-and-storage.md) | `MODE=gateway\|worker\|all` process split, PG `SKIP LOCKED` + `Lease/Fencing Token`, Lease Reaper, 15 core tables, three-stage lifecycle, and background GC |
| **Module 2: Subsystem Architecture** | [02-agent-loop.md](./02-agent-loop.md) | `Thread` (stable logical identity) vs. `Checkpoint / Harness Session` (disposable physical state), 4-state machine, continuous Checkpoint + `ToolEffect`, `Channel Replay Projection`, fully non-blocking `PendingAction`, Cancel/Steer, Compaction, and turn-boundary config hot-switching |
| **Module 2: Subsystem Architecture** | [03-egress-and-messaging.md](./03-egress-and-messaging.md) | Harness-agnostic standalone `EgressGate` (direct plain-text `@to:`/`DONE` + `reply_to`, 4-state first-line buffering, `deliver_draft`), single-thread observation stream vs. scoped message bus, Write-Ahead Log + Live Fan-Out, default single primary `Channel` per group, explicit Router roles (`member\|moderator\|direct`), cross-group communication and outbound mirroring, and optional anti-loop policies |
| **Module 2: Subsystem Architecture** | [04-machine-and-stub.md](./04-machine-and-stub.md) | `ResourceGroup` + purely logical `Machine`, 4-method `MachineBackend` protocol, transparent physical hibernation across 4 backends with optional bounded `keep_awake`, `Thread <-> Machine` M:N mounting (same-group by default + explicit `allow_cross_group_mount`), generic Artifact File Bus, and zero static-credentials-at-rest memory model |
| **Module 2: Product Boundary Contracts** | [05-interfaces.md](./05-interfaces.md) | Complete boundary of the standalone `v3` product: 5 inbound HTTP Control API groups (`ResourceGroup` / `Machine` / `Thread` / `Channel` / `Governance & Ops`) + multiplexed `WS /v3/stream` + 5 pluggable outbound SPIs |
| **Module 2: Transport, MCP & OAR** | [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) | Standalone Machine Reverse-H2 Transport (`TransportTunnel`, cleanly stripped of `shellctl` process management and `agent-stub` business logic), Streamable HTTP MCP-over-Tunnel (`/mcp/runtime` & `/mcp/ext/*` with `ToolEffect` and non-blocking `PendingAction`), and OAR Machine-hosted execution (`machine_local` Checkpoint soft affinity `host_machine_id`) |
