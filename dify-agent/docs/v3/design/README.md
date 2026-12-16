# VoltAgent (API v3) & Dify Host Integration Architecture Design Overview

> **Status**: Architecture freeze draft (all 13 core decisions **LD-1 ~ LD-13** are locked; OpenAPI / WS schemas and PostgreSQL DDL to be detailed next)
>
> **Document Organization (2 Domains x 4 Modules)**: This design suite cleanly separates **VoltAgent (API v3) as a host-agnostic standalone runtime product (`voltagent/`)** from **Dify platform host integration (`voltagent_dify_integration/`)**. Dify integration is further divided into **Layer 1 (Foundation) -- product unchanged, all existing products running on the VoltAgent runtime (`foundation/`)** and **Layer 2 (Evolution) -- iterating Dify products for native VoltAgent capabilities (`evolution/`)**, forming four distinct modules:
> 1. **Module 1**: [voltagent/concepts.md](./voltagent/concepts.md) -- Core concepts, ownership, and lifecycle of the standalone VoltAgent product (API v3)
> 2. **Module 2**: [voltagent/](./voltagent/README.md) (`01`–`08`) -- Architecture, interfaces, standalone Reverse-H2 transport, MCP-over-Tunnel, OAR execution, OpenSOL `MachineBackend`, and shared SPI plumbing of the standalone VoltAgent product (API v3)
> 3. **Module 3**: [voltagent_dify_integration/foundation/](./voltagent_dify_integration/foundation/README.md) -- Dify Integration Layer 1 (Foundation): product layer unchanged, existing products migrate seamlessly to the VoltAgent runtime (including Dify-owned config versioning, `env_generation`, `EnterpriseMachineBackend`, and v2 migration deltas)
> 4. **Module 4**: [voltagent_dify_integration/evolution/](./voltagent_dify_integration/evolution/README.md) -- Dify Integration Layer 2 (Evolution): product-layer evolution, `agent_actor_links` bidirectional workflows, multi-Agent rooms, and open ecosystem for native VoltAgent capabilities

---

## 1. Evolution Goals and Standalone Product Boundaries

**VoltAgent** (API v3) is an independently runnable persistent agent runtime built by default on `pydantic-ai` (2.78+) (`apps/voltagent/server` in Python FastAPI + SQLModel/Alembic + Redis/Valkey, plus standalone Go `apps/voltagent/transportd`), evolving from legacy single-process stateless single-Run executors into:

> **A Standalone Headless Persistent Agent Runtime**: decoupled Gateway and Loop Worker processes, dedicated PostgreSQL persistent runtime state (14 core tables), continuous Checkpoints with interrupt/cold-rebuild recovery, fully non-blocking async wait and wake, a single isomorphic `Channel`-scoped persistent message bus (strict `N:1` Thread ownership), flat `ResourceGroup` + physically transparent purely logical `Machine` M:N mounting over OpenSOL and pluggable backends, and a long-running Agent runtime pluggable across multiple Harnesses (built-in `pydantic-ai` and Machine-hosted OAR).

The `voltagent/` kernel **strips out all Dify product concepts** (no `CallerScope` / `Conversation` / `Chatflow` / `BuildDraft` / `App` / `Agent` catalog / `env_generation` / `actor_links` / static credentials) and decouples from its host via **5 pluggable outbound SPIs** loaded at startup via `VOLTAGENT_INTEGRATION` (`AdmissionProvider` / `ModelGateway` / `ArtifactStore` / `ActorCallbackSink` / `TelemetrySink`; see [voltagent/05-interfaces.md](./voltagent/05-interfaces.md) §3). It runs standalone out of the box with `StandaloneAdapter`, or is consumed by Dify as its flagship host control plane through `DifyHostAdapter`.

### 1.1 Current Repository (v2) Baseline and Gaps

| Dimension | Current Baseline | Key Gaps (Solved by VoltAgent + Dify Integration) |
| --- | --- | --- |
| **Process & State** | `dify-agent` has no SQL DB and stores short-lived Run state only in non-Cluster Redis (`dify-agent/src/dify_agent/storage/redis_run_store.py`); scheduling runs on in-process `asyncio.Task`s (`dify-agent/src/dify_agent/runtime/run_scheduler.py`) co-located with the HTTP/SSE gateway | No cross-process takeover, no crash recovery, no `steer`; gateway deploys directly interrupt active Runs, and heavy tasks degrade long-lived connections |
| **Persistent Ledger & Resources** | Product and runtime ledgers live entirely in `api` DB (`api/models/agent.py`); v2 established mature `WorkspaceOwnerScope` host mappings (Workflow / Chatflow / Conversation / BuildDraft / Eval) | v2 `AgentWorkspace` + `AgentWorkspaceBinding` assumes a physical `/workspace` directory can be detached and shared across VMs, whereas E2B / OpenShell / Enterprise are self-contained containers/VMs; resources upgrade to purely logical `Machine`s backed by shared `OpenSolMachineBackend` plus Dify's `EnterpriseMachineBackend` plugin, with M:N `Thread` mounting and direct control APIs |
| **Reusable Capabilities** | `event_coalescer.py` (100ms / 4096 chars); `TieredCompaction` (`ClearToolResults` + `SummarizingCompaction`); `close_tool_admission()`; `agent-stub` reverse H2-over-WS tunnel with isolated `tunnel_id`; `pydantic-ai-slim==2.78.0` and `pydantic-ai-harness>=0.78.0` | Evolves from single-Run abstraction to long-lived persistent `Thread`s, a Harness-independent standalone `EgressGate`, standalone Go `voltagent-transportd` (stripped of `shellctl` job/tmux management and `agent-stub` business routes), and physically transparent logical `Machine`s |
| **Workflow & Auth** | `graphon` already introduces `ExternalWait`; BYOA `ExternalAgentNode` and Human Input v2 implement `PauseRequestedEvent -> WorkflowPause -> enqueue_resume`; `AgentDifyctlPatService` supports zero-zero scope PATs; `docker-compose.yaml` already includes a dedicated `api_websocket` (`GeventWebSocketWorker`) | `DifyAgentNode` still blocks synchronously; `WorkflowTool` hardcodes pausing off; `/openapi/v1` lacks `AppMode.AGENT` endpoints and PAT Policy; `pat_resource_type` lacks `'agent'`; `api_websocket` is currently gated under the `collaboration` profile |

---

## 2. End-to-End Global Architecture (Standalone VoltAgent Product (API v3) x Dify Host Integration)

```mermaid
flowchart TB
    subgraph ClientSide["Clients and Public Ingress"]
        Client["Browser / External Client<br/>Console Cookie · WebApp Passport · Bearer"]
        Nginx["Nginx<br/>HTTP + WS Upgrade"]
        Client --> Nginx
    end

    subgraph DifyHost["Domain 2: Dify Host Integration (voltagent_dify_integration: api/ · api_websocket · web/)"]
        API["Dify API (HTTP / OpenAPI / Workflow / Celery)<br/>DifyHostAdapter · Agent + Required PAT · CallerScope Isolation<br/>Product Host -> ResourceGroup · agent_v3_sessions · agent_actor_links<br/>Layer 1 Compat Bridge -> Layer 2 ExternalWait / Async Workbench / Multi-Agent Room"]
        APIWS["api_websocket (GeventWebSocketWorker Edge Pool)<br/>Native Auth · Live RBAC per subscribe · 4003 Revocation Disconnect"]
        APIDB[("Dify api PostgreSQL")]
        API <--> APIDB
        APIWS --> APIDB
        API -. "Revocation broadcast (Redis)" .-> APIWS
    end

    subgraph VoltAgentProduct["Domain 1: VoltAgent Standalone Product (voltagent/ · API v3 · 100% Host-Agnostic)"]
        GW["voltagent-gateway (MODE=gateway · Stateless · N Replicas)<br/>5 Inbound HTTP Control APIs · Direct Machine Ingress · Multiplexed WS /v3/stream<br/>DB after_seq Replay + Redis Live Dedup Fan-Out"]
        PG[("VoltAgent PostgreSQL<br/>Dedicated DB/Schema (SQLModel + Alembic · 14 Tables)<br/>ResourceGroups · Machines · ThreadMachines (M:N)<br/>Threads · Channels · Messages · Events · Checkpoints · PendingActions")]
        REDIS[("VoltAgent Redis / Valkey<br/>Real-Time Delta Pub/Sub · Lightweight Wake/Steer/Cancel Nudges")]
        WK["voltagent-worker (MODE=worker · Execution Pool · M Replicas)<br/>SKIP LOCKED + Lease/Fencing · Thread Loop / OAR Driver · Machine Execution Proxy<br/>Standalone EgressGate · Reverse-H2 Transport & MCP Proxy · Reaper & GC · 5 Outbound SPIs"]
        MCH["Pluggable Machine Backends (Built-in OpenSolMachineBackend + Custom Plugins)<br/>Local (Landlock) / Docker / E2B / OpenShell / K8s agent-sandbox / SSH / Dify Enterprise"]

        GW <--> PG
        GW <--> REDIS
        WK <--> PG
        WK <--> REDIS
        WK <--> MCH
    end

    Nginx -- "HTTP / OpenAPI" --> API
    Nginx -- "Client WebSocket" --> APIWS
    API -- "Inbound HTTP Control API<br/>(Bearer VOLTAGENT_API_TOKEN)" --> GW
    APIWS -- "Multiplexed Internal WS /v3/stream<br/>(Bearer VOLTAGENT_API_TOKEN)" --> GW
    WK -- "5 Pluggable Outbound SPIs (VOLTAGENT_INTEGRATION)<br/>(DifyHostAdapter -> Inner API + /openapi/v1/*;<br/>or StandaloneAdapter -> Models/S3/Webhook)" --> API
```

---

## 3. Module Responsibility Boundary Matrix

Strictly follows repository architecture rules `DIFY-EXT-01/02` (strongly typed boundaries, single write ownership) and `DIFY-SEC-01/03/04/05/10` (centralized live authorization, non-cacheable decisions, immediate revocation, zero static credentials, no long-lived tokens in query strings):

| Responsibility Area | Domain 1: VoltAgent Standalone Product (`voltagent/`, API v3) Owns | Domain 2: Dify Host Integration (`voltagent_dify_integration/`) Owns |
| --- | --- | --- |
| **Core Concept Boundaries** | 5 host-agnostic runtime primitives (`ResourceGroup` / `Machine` / `Channel` / `Thread` / `Checkpoint`), `namespace` partitioning, and optional opaque `profile_id` tags (see [voltagent/concepts.md](./voltagent/concepts.md)) | Host identity & product folding: first-class `Agent` + `api/`-internal `CallerScope` + `config_version_policy` + `env_generation` (Layer 1), and externally folded `Agent` / `Channel` / `Participant` / `Machine` product model (Layer 2) |
| **Runtime State & Conversation Source of Truth** | Dedicated PostgreSQL DB/Schema + Alembic migrations (14 core tables): all runtime state, messages, events, Checkpoints, `ToolEffect`, `PendingAction`, `ResourceGroup` / `Machine` / M:N mounts, `namespace \| resource_group` tombstones, and background GC | **Zero double-writing of message bodies to `api.messages`**; maintains product catalogs, host-to-`ResourceGroup` ownership mappings (`agent_v3_sessions` thin index), cross-engine `agent_actor_links`, Agent-to-`resource_group` tombstone fan-out, and incremental billing/monitoring aggregates |
| **Execution, Orchestration & Machine** | Gateway/Worker split, single-writer leases, persistent Agent Loop & OAR Machine-hosted driver, Harness-independent standalone `EgressGate`, unified `Channel`-scoped bus (strict `N:1`), optional credit-bucket anti-loop, purely logical `Machine` (`OpenSolMachineBackend` + pluggable registry + Generalized Idle Stopper), standalone Go `voltagent-transportd` + Streamable HTTP MCP-over-Tunnel, and 5 outbound SPIs (`VOLTAGENT_INTEGRATION`) | `DifyHostAdapter` (`VOLTAGENT_INTEGRATION=dify`), proprietary `EnterpriseMachineBackend` plugin, `/host/difyctl/*` reverse mount, product host lifecycle decisions (`retire`/`tombstones`), Layer 1 compatibility bridges (SSE & sync `DifyAgentNode`) -> Layer 2 Graphon `ExternalWait` + `agent_actor_links` + async `spawn_workflow`/`resume_workflow` + `actor-callbacks` |
| **Identity, RBAC & Credentials** | Zero persisted static credentials; **unaware of `CallerScope`, `user_from/user_id`, `app_id`, and `agent` assets**; consumes short-lived in-memory credentials supplied by `AdmissionProvider`; aborts affected runtime state upon `POST /v3/revocations` | `Agent` existence identity and `api/`-internal `CallerScope` isolation, required bound PAT (`AgentDifyctlPatService`), `wake-admission` live authorization and version resolution, `/openapi/v1` `AppMode.AGENT` and `PAT` Policy extensions |
| **Real-Time Streaming & Public Ingress** | Multiplexed `WS /v3/stream`: sole implementation of `DB after_seq -> replay_end -> Redis live` dedup state machine, loop-side coalescing/debouncing, and `include_execution_steps` trajectory piggybacking | `api_websocket` terminates public WS (natively reusing full Dify auth and real-time RBAC, maintaining a small pool of multiplexed internal connections, role-locking `message_kinds` / `include_execution_steps`, disconnecting with `4003` on revocation); Nginx & Docker Compose orchestration |

---

## 4. Complete Navigation Across the Four Modules

### Global Risk & Decision Ledger

| Document | Contents |
| --- | --- |
| [decisions.md](./decisions.md) | Register of 8 key architectural risks (**R1–R8**) and ledger of 13 locked decisions (**LD-1 ~ LD-13**), tagged with Module 1–4 ownership and authoritative section links |

### Domain 1: VoltAgent Standalone Product (`voltagent/`, API v3, 100% Host-Agnostic)

| Module | Document | Core Contents |
| --- | --- | --- |
| **Overview** | [voltagent/README.md](./voltagent/README.md) | Standalone Headless Persistent Agent Runtime positioning, three OAR foundational contracts, and internal architecture overview |
| **Module 1: Core Concepts** | [voltagent/concepts.md](./voltagent/concepts.md) | **Five core runtime primitives (`ResourceGroup` / `Machine` / `Channel` / `Thread` / `Checkpoint`)**: ownership boundaries vs. reference/communication edges, three lifetime tiers & three-stage lifecycle, and five core runtime invariants |
| **Module 2: Kernel & Contracts** | [voltagent/01-runtime-and-storage.md](./voltagent/01-runtime-and-storage.md) | Process split (`MODE=gateway\|worker\|all`), PG `SKIP LOCKED` + `Lease/Fencing Token`, Redis lightweight nudges, Lease Reaper, 14 core SQLModel/Alembic tables, and three-stage background GC |
| **Module 2: Kernel & Contracts** | [voltagent/02-agent-loop.md](./voltagent/02-agent-loop.md) | `Thread` vs. `Checkpoint` separation, 4-state machine, two-phase `ToolEffect` ledger, cross-turn `Channel Replay Projection` rebuild, fully non-blocking `PendingAction`, dual-mode Cancel/Steer, Compaction, and intra-turn config lock / change detection |
| **Module 2: Kernel & Contracts** | [voltagent/03-egress-and-messaging.md](./voltagent/03-egress-and-messaging.md) | Harness-agnostic standalone `EgressGate` (dual-track output, 4-state first-line buffering, `deliver_draft`), single-thread trace vs. scoped bus decoupling, Write-Ahead Log + Live Fan-Out, unified `N:1 Channel` (`member\|moderator\|direct` explicit routing & end-to-end `message_kinds` filtering), cross-group messaging, and optional credit-bucket anti-loop |
| **Module 2: Kernel & Contracts** | [voltagent/04-machine-and-stub.md](./voltagent/04-machine-and-stub.md) | Flat `ResourceGroup` + purely logical `Machine` (physically transparent online state + uniform dormancy patterns + optional bounded `keep_awake`), 4-method `MachineBackend`, M:N mounting & controlled cross-group mounting, Artifact Bus, and zero-static-credential memory model |
| **Module 2: Kernel & Contracts** | [voltagent/05-interfaces.md](./voltagent/05-interfaces.md) | Standalone product boundary contract: 5 inbound HTTP API groups (`ResourceGroup` / `Machine` / `Thread` / `Channel` / `Governance & Ops`) + multiplexed `WS /v3/stream` + 5 pluggable outbound SPIs (`VOLTAGENT_INTEGRATION`) + Host-Only vs. Agent-Facing Runtime Tool surface (§4) |
| **Module 2: Kernel & Contracts** | [voltagent/06-transport-mcp-and-oar.md](./voltagent/06-transport-mcp-and-oar.md) | Standalone Machine Reverse-H2 Transport (`TransportTunnel` + Go `voltagent-transportd`), Streamable HTTP MCP-over-Tunnel (`/mcp/runtime` & `/mcp/ext/*`), and OAR Machine-hosted execution (`machine_local` Checkpoint soft affinity `host_machine_id`) |
| **Module 2: Shared Integrations** | [voltagent/07-machine-opensol-and-transport.md](./voltagent/07-machine-opensol-and-transport.md) | Built-in host-agnostic implementations: `OpenSolMachineBackend` (`packages/opensol` 6-backend adaptation, Generalized Idle Stopper, portable `SnapshotBackend`, gaps G1–G4) and independent Go `voltagent-transportd` / OAR wiring over OpenSOL |
| **Module 2: Shared SPIs** | [voltagent/08-standalone-adapter-and-shared-plumbing.md](./voltagent/08-standalone-adapter-and-shared-plumbing.md) | Shared SPI runtime plumbing used by all hosts + built-in reference `StandaloneAdapter` (5 default SPI implementations for `VOLTAGENT_INTEGRATION=standalone`) |

### Domain 2: Dify Host Integration (`voltagent_dify_integration/`, Two-Layer Evolution)

| Module | Document | Core Contents |
| --- | --- | --- |
| **Overview** | [voltagent_dify_integration/README.md](./voltagent_dify_integration/README.md) | Two-layer evolution charter, Layer 1 vs. Layer 2 capability split table, and overall delivery roadmap |
| **Module 3: Layer 1 (Foundation)**<br/>*Product unchanged; existing products run on VoltAgent runtime* | [voltagent_dify_integration/foundation/README.md](./voltagent_dify_integration/foundation/README.md) | Layer 1 zero-breaking-change principles and rollout scope |
| **Module 3: Layer 1 (Foundation)** | [voltagent_dify_integration/foundation/01-host-adapter-and-auth.md](./voltagent_dify_integration/foundation/01-host-adapter-and-auth.md) | `DifyHostAdapter` (implementing all 5 SPIs + `/host/*` reverse mount), `Agent` existence identity and `api/`-internal `CallerScope` isolation, required bound PAT & Workspace RBAC, `wake-admission` and dual-path real-time revocation, Dify-owned `config_version_policy` & Agent-to-`ResourceGroup` tombstone fan-out (§5.1), and `env_generation` rotation policy & dynamic `base_snapshot_id` staleness (§5.2) |
| **Module 3: Layer 1 (Foundation)** | [voltagent_dify_integration/foundation/02-existing-products-and-storage.md](./voltagent_dify_integration/foundation/02-existing-products-and-storage.md) | Zero `api.messages` double-writes, existing product host -> `ResourceGroup` ownership matrix, thin compatibility bridges for legacy SSE `/chat-messages` and sync `DifyAgentNode`, `agent_v3_sessions` thin index table, Console logs/search/export/Sandbox panel, `retire`/`tombstones` closure, Dify proprietary `EnterpriseMachineBackend` plugin (§6.1), and legacy Dify v2 migration deltas (§6.2) |
| **Module 3: Layer 1 (Foundation)** | [voltagent_dify_integration/foundation/03-ws-edge-and-deployment.md](./voltagent_dify_integration/foundation/03-ws-edge-and-deployment.md) | `api_websocket` native-auth edge ingress layer (Option B2), `4003` revocation disconnect and backpressure isolation, `docker-compose.yaml` orchestration, and Nginx WS Upgrade config |
| **Module 4: Layer 2 (Evolution)**<br/>*Iterate Dify products for native VoltAgent capabilities* | [voltagent_dify_integration/evolution/README.md](./voltagent_dify_integration/evolution/README.md) | Layer 2 evolution goals, prerequisites, and Phase 2A/2B/2C delivery cadence |
| **Module 4: Layer 2 (Evolution)** | [voltagent_dify_integration/evolution/01-product-concepts-and-workbench.md](./voltagent_dify_integration/evolution/01-product-concepts-and-workbench.md) | Product-layer external concept folding (`Agent` / `Channel` / `Participant` / `Machine` + single unified WS `include_execution_steps`), real-time async collaboration workbench (`steer` / withdraw / approval cards / dual-mode `cancel` / `compact` / `rebuild` / `fork`), zero-migration 1:1-to-Multi-Agent `ROOM` promotion, and evolution comparison across 6 entry points |
| **Module 4: Layer 2 (Evolution)** | [voltagent_dify_integration/evolution/02-workflow-bidirectional-actors.md](./voltagent_dify_integration/evolution/02-workflow-bidirectional-actors.md) | Unified `ExecutionActor` 5 primitives, Dify-owned `agent_actor_links` cross-engine invocation graph in `api` DB (§2.1), deadlock-free bidirectional Agent <-> Workflow suspension loop, `DifyAgentNode` integration with Graphon `ExternalWait` and 4 host boundaries, async Workflow triggers replacing sync `WorkflowTool`, `actor-callbacks -> enqueue_resume`, cross-App trust boundaries, and `credit_pool_group_id` propagation |
| **Module 4: Layer 2 (Evolution)** | [voltagent_dify_integration/evolution/03-openapi-and-persistent-machines.md](./voltagent_dify_integration/evolution/03-openapi-and-persistent-machines.md) | `/openapi/v1` `AppMode.AGENT` and v3 routes, `PersonalAccessTokenPolicy`, `pat_resource_type` support for `'agent'`; direct managed `Machine` product experience; future `owner_type = CALLER_SCOPE` cross-session persistent personal `Machine`s and unified `Agent` Memory boundaries |
