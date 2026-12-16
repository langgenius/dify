# Layer 2 (03): OpenAPI v3 Ecosystem, Direct Managed `Machine` Experience, and Future Persistent Machines

Back to Overview: [README.md](../../README.md) · Layer 2 Overview: [evolution/README.md](./README.md) · External Product Concepts: [01-product-concepts-and-workbench.md](./01-product-concepts-and-workbench.md) · Layer 1 Auth Baseline: [foundation/01-host-adapter-and-auth.md](../foundation/01-host-adapter-and-auth.md) · VoltAgent Machine Contract: [voltagent/04-machine-and-stub.md](../../voltagent/04-machine-and-stub.md) · Decision Ledger: [decisions.md](../../decisions.md) (related: **LD-7 / LD-8 / LD-12**)

---

## 1. `/openapi/v1` v3 Route Extensions and PAT Model Gaps (LD-8)

In Layer 1 (Foundation), central server-side Agents reuse the existing `AgentDifyctlPatService` (`dpat_`) gated by `wake-admission` health checks (see [foundation/01-host-adapter-and-auth.md](../foundation/01-host-adapter-and-auth.md) §3). Layer 2 opens the full first-class OpenAPI contract built around `Agent` / `Channel` / `Participant` / `Machine` / async `Workflow` for external integrators, the `difyctl` CLI, and cross-Agent calls (via `/host/difyctl/* -> /openapi/v1/*` over VoltAgent's `TransportTunnel`), closing three targeted gaps in the current repository:

| Target File | Current Gap | Layer 2 Engineering Changes |
| --- | --- | --- |
| **`api/controllers/openapi/app_run.py`** (plus new v3 OpenAPI route module) | Only exposes `WORKFLOW` / `CHAT` / `AGENT_CHAT` / `ADVANCED_CHAT` / `COMPLETION`; `AppMode.AGENT` is missing | Expose canonical `AppMode.AGENT` and v3 OpenAPI endpoints for `Channel` / `Participant` / `Machine` / `Deliver` / `Cancel` / `PendingAction` / async `spawn_workflow` & `resume_workflow`, so external clients, `difyctl`, and cross-group multi-Agent calls share one strongly typed contract and RBAC guardrail |
| **Decorators on new v3 OpenAPI endpoints** | Calling an endpoint without a declared `PersonalAccessTokenPolicy` using a `dpat_` token immediately returns `403 personal_access_token_not_supported` | Explicitly declare `PersonalAccessTokenPolicy` and the least-privilege resource permissions on every new v3 `Agent` / `Channel` / `Participant` / `Machine` / async `Workflow` OpenAPI endpoint; never relax the default-deny policy |
| **`api/models/personal_access_token.py`** (Alembic migration) | Line 41 `pat_resource_type` CHECK constraint only allows `('app', 'dataset', 'app_deployment')` | Agent-to-Agent calls authorized via an associated `app_id` can reuse `'app'`. To support fine-grained authorization for standalone Roster `Agent`s without a backing App, extend the `pat_resource_type` CHECK constraint via an Alembic migration to include `'agent'`, and update the PAT resource resolution and RBAC validation chain accordingly (adhering to `AgentBehindApp` rules) |

> **Security Boundary**: All cross-Agent and cross-App invocations through `/openapi/v1` continue enforcing the real-time permission intersection defined in [foundation/01-host-adapter-and-auth.md](../foundation/01-host-adapter-and-auth.md) §3 (`PAT explicit scopes ∩ issuer's live RBAC and tenant membership`, `DIFY-SEC-03/04`) alongside dual-principal auditing (recording both `authority` and `initiator`).

---

## 2. Direct Managed `Machine` Product Experience and Multi-Machine Collaboration (LD-7)

Layer 1 already replaced the existing Console workspace file panel seamlessly using VoltAgent's Direct `Machine` file APIs (see [foundation/02-existing-products-and-storage.md](../foundation/02-existing-products-and-storage.md) §5). Layer 2 promotes `Machine` into a first-class managed cloud-computer capability operable directly across Console, WebApp (permission-gated), and OpenAPI:

| Product Action | Conceptual Endpoint Shape | Backend Mapping & Product Experience |
| --- | --- | --- |
| **Inspect / create / multi-machine mount** | `GET / POST .../channels/{id}/machines`<br/>`DELETE .../channels/{id}/machines/{machine_id}` | Supports attaching 0, 1, or multiple logical `Machine`s to a single session or group room (with `alias` such as `"repo"` / `"browser"` and `permissions: rw \| ro`); supports passing artifacts between independent `Machine`s via managed file references (`ArtifactStore` SPI); unmounting an externally mounted machine never destroys that external machine |
| **File browsing and transfer** | `GET / POST .../machines/{id}/files/{list,read,write,upload,download}` | **Underlying physical online/dormant state is completely transparent** (neither UI nor API exposes start/pause/resume toggles or pseudo-live "running" indicators); access transparently wakes the machine, and idle dormancy falls back to backend inactivity TTL or the Generalized Worker Idle Stopper (see [voltagent/04-machine-and-stub.md](../../voltagent/04-machine-and-stub.md) §2.2). `api/` strictly enforces host ownership to prevent cross-context unauthorized access |
| **Direct controlled command execution and bounded keep-awake** | `POST .../machines/{id}/exec`<br/>`POST .../machines/{id}/keep-awake` | Enables users or automation scripts to execute commands directly on a `Machine`. For long-running background builds or dev preview servers, provides an optional server-capped `keep_awake` (`retire` overrides it immediately to prevent unbounded zombie billing; see [voltagent/04-machine-and-stub.md](../../voltagent/04-machine-and-stub.md) §2.3) |
| **Single-machine reset / save environment template** | `POST .../machines/{id}/retire`<br/>`POST .../machines/{id}/snapshots` | Destroys a broken or polluted `Machine` individually and rebuilds a clean environment at the latest Dify `env_generation` (see [foundation/01-host-adapter-and-auth.md](../foundation/01-host-adapter-and-auth.md) §5.2; Console dynamically computes staleness from `machine.base_snapshot_id != agent.active_snapshot_id`) **without losing `Channel` conversation history or `Participant` identity**. In Console Build mode, captures a `Snapshot` back into the `Agent`'s initial template |

---

## 3. Reserved Future Evolution: `CallerScope`-Owned Cross-Session Persistent `Machine`s and Unified `Agent` Memory (LD-7 / LD-12)

### 3.1 Why This Preserves `1 Conversation = 1 ResourceGroup` Semantics

Currently (across Layer 1 and initial Layer 2), all conversational products (Agent Chat / Chatflow / central Agent DM) strictly follow **`1 Conversation = 1 ResourceGroup`**, guaranteeing a crystal-clear rule: archiving or deleting a conversation synchronously reclaims its own billable `Machine`s as a single group.

When the product later needs to offer a single caller (an EndUser or workspace Account) a **personal persistent cloud computer retained across multiple conversations** (such as a fixed personal dev environment or long-lived file workspace), no core VoltAgent runtime constraint needs to change. Instead, it reuses the **`0`-Channel `ResourceGroup` + explicit cross-group mount (`allow_cross_group_mount = true`)** mechanism already built natively into VoltAgent (see [voltagent/concepts.md](../../voltagent/concepts.md) §3 and [voltagent/04-machine-and-stub.md](../../voltagent/04-machine-and-stub.md) §3.2):

```text
[Long-Lived Personal ResourceGroup - mapped only on api/ side as owner_type = CALLER_SCOPE]
  ResourceGroup (personal_rg) -- 0 Channels -- 1..N persistent Machines (allow_cross_group_mount = true)
                                                        ^
                                                        | api/ verifies same CallerScope, then
                                                        | mounts explicitly across groups (rw | ro)
[Standard Short-Lived Conversation Groups - 1 Conversation = 1 ResourceGroup stays pure]
  ResourceGroup (conv_1) -- Channel 1 -- Thread 1 ------+  (deleting conv_1 only unmounts; never destroys personal_rg's persistent Machine)
  ResourceGroup (conv_2) -- Channel 2 -- Thread 2 ------+  (can share or mount the same personal persistent Machine read-only)
```

Key boundary invariants:
1. **Unfragmented single-owner model**: `personal_rg` (`owner_type = CALLER_SCOPE`) remains the sole owner of the personal persistent `Machine`, and all usage and billing accrue exclusively to `personal_rg`;
2. **100% deterministic reclamation**: Retiring a borrowing conversation (`conv_1` / `conv_2`) automatically unmounts the cross-group attachment and **never destroys** the personal persistent machine. Only when the user explicitly resets or deletes that long-lived personal environment (running `retire` / `tombstone` on `personal_rg`) is the persistent machine destroyed and all external mount edges force-cleared;
3. **Zero `api/` domain guard leakage**: VoltAgent remains completely unaware of `CallerScope` (enforcing only same-`namespace` + `allow_cross_group_mount = true` at the runtime layer, where Dify maps `tenant_id -> namespace`); all checks determining whether a conversation belongs to the same `CallerScope` and is authorized to mount that machine remain 100% inside `api/`.

### 3.2 Orthogonal Boundary with the Future Unified `Agent` Memory System

When Dify's unified Memory system is designed and landed, it stays cleanly orthogonal to existing VoltAgent concepts:
- **Owned by `api/`-side `Agent` (and its business scopes)**: Unified Memory represents cross-session long-term knowledge state whose source of truth and write authority belong to `api/` -- it is never stuffed into VoltAgent `Checkpoint`s or `Channel`s;
- **Runtime consumption path**: During Turn execution, `voltagent-worker` reads and writes Memory on demand through `ModelGateway` / tool calls (`/host/difyctl/* -> /openapi/v1/*` or host tools). Archiving a `Channel`, rebuilding a `Thread` (`rebuild`), or destroying a `Machine` has zero effect on the `Agent`'s long-term Memory.
