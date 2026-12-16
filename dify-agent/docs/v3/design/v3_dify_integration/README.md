# Dify Host Integration Architecture Overview (`v3_dify_integration`)

Back to Overview: [README.md](../README.md) · Standalone `v3` Product: [v3/README.md](../v3/README.md) · `v3` Core Concepts: [v3/concepts.md](../v3/concepts.md) · Decision Ledger: [decisions.md](../decisions.md)

---

## 1. Positioning and Two-Layer Evolution Split

`dify-agent` v3 is a **host-agnostic standalone Headless Persistent Agent Runtime** (see [v3/README.md](../v3/README.md)). Internally, it maintains only 5 orthogonal runtime primitives and decouples from the control plane through 5 outbound SPIs.

This directory (`v3_dify_integration/`) presents the complete architectural design for **integrating `dify-agent` v3 into Dify as its flagship host platform (spanning `api/`, `api_websocket`, `web/`, `docker/`, and `nginx/`)**. Following the principle of "stabilize the runtime foundation first, then iterate the product layer", the integration is strictly split into **two layers**:

- **Layer 1 ([foundation/](./foundation/README.md) · Module 3) -- Product layer unchanged, all existing products running on the `v3` foundation**:
  - Focuses on host adaptation (the 5 `DifyHostAdapter` SPIs), the identity and authorization loop (`Agent` + mandatory bound PAT + `CallerScope` 100% encapsulated inside `api/` + `wake-admission` + real-time revocation), dual-database source-of-truth boundaries (zero dual-writes to `api.messages` + thin `agent_v3_sessions` index), host mappings for existing products (Workflow / Chatflow / Conversation / Preview / Build / Eval) with synchronous compatibility bridges (SSE `/chat-messages` and transitional synchronous `DifyAgentNode`), and `api_websocket` (Option B2) + Docker / Nginx orchestration;
  - Acceptance criteria: **Zero breaking changes to the existing Dify frontend and legacy integrators**; all existing products transition stably onto the persistent `v3` foundation with full retirement/reclamation and observability capabilities.
- **Layer 2 ([evolution/](./evolution/README.md) · Module 4) -- Evolve Dify product capabilities on top of native `v3` primitives**:
  - Builds on Layer 1 (Foundation) to introduce a folded product object model for the frontend, end users, and developers (**`Agent` / `Channel` / `Participant` / `Machine`** + a single unified `WS /ws/agent/v3` supporting `include_execution_steps`), launching an asynchronous real-time collaboration workbench (`steer` / withdraw / dual-mode `cancel` / non-blocking approval cards / `compact` / `rebuild` / `fork`), zero-migration 1:1 upgrades to Multi-Agent collaboration rooms (`owner_type = ROOM`), a bidirectional asynchronous `ExecutionActor` loop with Workflow (`DifyAgentNode` integrated with Graphon `ExternalWait` + asynchronous `spawn_workflow`/`resume_workflow` replacing synchronous `WorkflowTool`), `/openapi/v1` `AppMode.AGENT` and `PAT` extensions, direct managed `Machine` interaction experiences, and a future extension path for cross-session persistent personal `Machine`s owned by `CallerScope`.

---

## 2. Layer 1 (Foundation) vs. Layer 2 (Evolution) Boundary Matrix

| Capability Dimension | Layer 1 (Foundation): [foundation/](./foundation/README.md) (Product Unchanged, Foundation Cutover) | Layer 2 (Evolution): [evolution/](./evolution/README.md) (Product Iteration, Native Capabilities) |
| --- | --- | --- |
| **Host Adaptation & Auth** | 5 `DifyHostAdapter` SPIs, `Agent` entity identity, `api/`-internal `CallerScope`, mandatory PAT and health gating, `wake-admission`, dual-path revocation broadcast, config version pointer, and `env_generation` | Complete `/openapi/v1` `AppMode.AGENT` and v3 routes, full `PersonalAccessTokenPolicy` coverage, and `pat_resource_type` migration adding `'agent'` |
| **Storage & Host Ownership** | Zero dual-writes to `api.messages`, thin `agent_v3_sessions` index, all existing products (WebApp/Console Preview & Build/Chatflow/Workflow/Eval) mapped to flat `ResourceGroup`s + `retire`/`tombstones` lifecycle closure | Add Multi-Agent `ROOM` host; reserve future `owner_type = CALLER_SCOPE` cross-session persistent personal `Machine` (`0` Channels + explicit cross-group mount) and an orthogonal boundary for unified `Agent` Memory |
| **Frontend Real-Time Interaction** | Retain thin synchronous SSE compatibility bridges at the `api/` edge for existing `/chat-messages` frontends and legacy Service APIs; bring `api_websocket` + Nginx WS routing into standard deployment readiness in parallel | Switch fully to "lightweight, short-lived HTTP control writes + a single `WS /ws/agent/v3` (with tiered `include_execution_steps` toggle)", launching `steer`, withdraw, approval cards, `compact`/`rebuild`/`fork`, and multi-Agent group chat |
| **Workflow Orchestration** | Connect `DifyAgentNode` to `v3` first via a thin synchronous compatibility bridge (allowing existing Workflows/Chatflows to run with zero changes); keep `WorkflowTool` as-is | Integrate `DifyAgentNode` with Graphon `ExternalWait` to release Celery workers; replace synchronous `WorkflowTool` with asynchronous `spawn_workflow`/`resume_workflow`; enable the bidirectional `actor-callbacks -> enqueue_resume` loop and `credit_pool_group_id` propagation |
| **Managed `Machine` Exposure** | Proxy-replace the existing Console Sandbox file browser and Build `HomeSnapshot` panel | Expose `Machine` as a first-class product object: multi-machine M:N mounts (`rw|ro`), direct `exec`, bounded `keep_awake`, and single-machine `retire`/rebuild |
| **Core Compliance Rules** | `DIFY-EXT-01/02`, `DIFY-SEC-01/03/04/05/10` | Preserve all security and single-write-ownership invariants without leaking any host coupling into `v3/` |

---

## 3. Document Navigation

### Module 3: Layer 1 (Foundation) -- Seamless Runtime Foundation Cutover (`foundation/`)

| Document | Target Module | Core Contents |
| --- | --- | --- |
| [foundation/README.md](./foundation/README.md) | Overview | Layer 1 goals, zero-breakage principles, and document inventory |
| [foundation/01-host-adapter-and-auth.md](./foundation/01-host-adapter-and-auth.md) | `api/` + `dify-agent` adapter layer | 5 `DifyHostAdapter` SPI mappings, `Agent` and `api/`-internal `CallerScope` isolation, mandatory bound PAT and Workspace RBAC, `wake-admission` and dual-path real-time revocation push, config version pointer, and `env_generation` |
| [foundation/02-existing-products-and-storage.md](./foundation/02-existing-products-and-storage.md) | `api/` | Zero dual-writes to `api.messages`, existing product host -> `ResourceGroup` ownership matrix, thin compatibility bridges for legacy SSE and `DifyAgentNode`, thin `agent_v3_sessions` index table, Console logs/search/export/Sandbox panel, and `retire`/`tombstones` lifecycle closure |
| [foundation/03-ws-edge-and-deployment.md](./foundation/03-ws-edge-and-deployment.md) | `api_websocket` / `docker/` / `nginx/` | `api_websocket` native auth edge tier (Option B2), `4003` revocation disconnect and upstream `unsubscribe`, `docker-compose.yaml` service orchestration (`api_websocket` + `MODE=gateway|worker`), and Nginx WS Upgrade routing |

### Module 4: Layer 2 (Evolution) -- Product-Layer Evolution (`evolution/`)

| Document | Target Module | Core Contents |
| --- | --- | --- |
| [evolution/README.md](./evolution/README.md) | Overview | Layer 2 evolution goals, prerequisites, and Phase 2A/2B/2C delivery cadence |
| [evolution/01-product-concepts-and-workbench.md](./evolution/01-product-concepts-and-workbench.md) | `web/` + `api/` + `api_websocket` | External product concept spine (`Agent` / `Channel` / `Participant` / `Machine` + single unified WS `include_execution_steps`), asynchronous real-time collaboration workbench interactions (`steer` / withdraw / approval cards / dual-mode `cancel` / `compact` / `rebuild` / `fork`), Multi-Agent `ROOM`, and evolution mapping across 6 entry points |
| [evolution/02-workflow-bidirectional-actors.md](./evolution/02-workflow-bidirectional-actors.md) | `api/` (Workflow / Graphon) | 5 unified `ExecutionActor` primitives, deadlock-free bidirectional Agent <-> Workflow suspension loop, `DifyAgentNode` Graphon `ExternalWait` integration and 4 host boundaries, asynchronous Workflow triggering replacing synchronous `WorkflowTool`, `actor-callbacks -> enqueue_resume`, cross-App trust boundaries, and `credit_pool_group_id` propagation |
| [evolution/03-openapi-and-persistent-machines.md](./evolution/03-openapi-and-persistent-machines.md) | `api/` (OpenAPI / PAT) + `web/` | `/openapi/v1` `AppMode.AGENT` and v3 routes, `PersonalAccessTokenPolicy`, `pat_resource_type` support for `'agent'`; direct managed `Machine` experience; future `owner_type = CALLER_SCOPE` cross-session persistent personal `Machine` and unified `Agent` Memory boundary |
